#include "L3Book.hpp"
#include <algorithm>

namespace lmm {

namespace {
Side to_side(char c) { return c == 'B' ? Side::Buy : Side::Sell; }
}

void L3Book::add(std::uint64_t oid, Side s, Price px, Qty sz, Timestamp ts) {
    auto& lv = side_levels(s)[px];
    lv.q.push_back(L3Order{oid, s, px, sz, 0, next_key_++, ts});
    lv.total += sz;
    index_[oid] = std::prev(lv.q.end());
}

void L3Book::remove(std::uint64_t oid) {
    auto it = index_.find(oid);
    if (it == index_.end()) return;
    auto& levels = side_levels(it->second->side);
    auto lit = levels.find(it->second->px);
    lit->second.total -= it->second->size;
    lit->second.q.erase(it->second);
    if (lit->second.q.empty()) levels.erase(lit);
    index_.erase(it);
}

void L3Book::note_blocker_event(std::uint64_t oid, char action, Timestamp ts) {
    auto w = watch_.find(oid);
    if (w == watch_.end()) return;
    if (action == 'C') (ts == w->second ? st_.blocker_cancel_same_ts : st_.blocker_cancel_later)++;
    else if (action == 'F') st_.blocker_fill_later++;
    else st_.blocker_modify_later++;
    watch_.erase(w);
}

const L3Order* L3Book::apply(const MboRec& r) {
    ++st_.records;
    const L3Order* filled = nullptr;
    const auto ts = static_cast<Timestamp>(r.ts_event);
    const Side s = to_side(r.side);
    switch (r.action) {
    case 'R':
        ++st_.clears;
        bids_.clear(); asks_.clear(); index_.clear(); watch_.clear();
        break;
    case 'A':
        ++st_.adds;
        add(r.order_id, s, to_ticks(r.price), r.size, ts);
        break;
    case 'C': {
        ++st_.cancels;
        note_blocker_event(r.order_id, 'C', ts);
        auto it = index_.find(r.order_id);
        if (it == index_.end()) { ++st_.unknown_cancel; break; }
        L3Order& o = *it->second;
        Qty used = std::min<Qty>(r.size, o.pending);
        o.pending -= used;
        (used > 0 ? st_.cancel_after_fill : st_.cancel_voluntary)++;
        Qty dec = std::min<Qty>(r.size, o.size);
        o.size -= dec;
        side_levels(o.side)[o.px].total -= dec;
        if (o.size <= 0) remove(r.order_id);
        break;
    }
    case 'M': {
        ++st_.modifies;
        note_blocker_event(r.order_id, 'M', ts);
        auto it = index_.find(r.order_id);
        Price px = to_ticks(r.price);
        if (it == index_.end()) { ++st_.unknown_modify; add(r.order_id, s, px, r.size, ts); break; }
        L3Order& o = *it->second;
        if (px == o.px && static_cast<Qty>(r.size) <= o.size) {
            ++st_.modify_keep;
            Qty d = o.size - static_cast<Qty>(r.size);
            if (o.pending > 0 && d > 0) ++st_.modify_after_fill;
            o.pending -= std::min(o.pending, d);
            side_levels(o.side)[o.px].total -= d;
            o.size = r.size;
        } else {
            ++st_.modify_lose;
            remove(r.order_id);
            add(r.order_id, s, px, r.size, ts);
        }
        break;
    }
    case 'F': {
        ++st_.fills;
        note_blocker_event(r.order_id, 'F', ts);
        auto it = index_.find(r.order_id);
        if (it == index_.end()) { ++st_.unknown_fill; break; }
        L3Order& o = *it->second;
        if (r.price == kUndefPrice || to_ticks(r.price) != o.px) { ++st_.fill_aggressor_modify; break; }
        if (static_cast<Qty>(r.size) > o.visible()) ++st_.fill_exceeds_visible;
        const auto& q = side_levels(o.side).at(o.px).q;
        Qty ahead = 0;
        std::uint64_t blocker = 0;
        for (const auto& x : q) {
            if (x.oid == o.oid) break;
            if (x.visible() > 0) { ahead += x.visible(); if (!blocker) blocker = x.oid; }
        }
        if (blocker) {
            ++st_.fill_not_head;
            st_.fill_not_head_qty_ahead += ahead;
            watch_.emplace(blocker, ts);
        } else {
            ++st_.fill_head;
        }
        o.pending += r.size;
        filled = &o;
        break;
    }
    case 'T':
        ++st_.trades;
        if (r.side == 'N') ++st_.trade_side_none;
        break;
    default:
        break;
    }
    if (r.flags & kFlagLast) {
        ++st_.boundaries;
        if (has_bid() && has_ask() && best_bid() >= best_ask()) ++st_.crossed_boundaries;
    }
    return filled;
}

const L3Level* L3Book::level(Side s, Price px) const {
    const auto& lv = side_levels(s);
    auto it = lv.find(px);
    return it == lv.end() ? nullptr : &it->second;
}

Qty L3Book::level_total(Side s, Price px) const {
    auto* l = level(s, px);
    return l ? l->total : 0;
}

std::size_t L3Book::level_orders(Side s, Price px) const {
    auto* l = level(s, px);
    return l ? l->q.size() : 0;
}

std::vector<std::pair<Price, Qty>> L3Book::top(Side s, std::size_t n) const {
    std::vector<std::pair<Price, Qty>> out;
    if (s == Side::Buy)
        for (auto it = bids_.rbegin(); it != bids_.rend() && out.size() < n; ++it) out.emplace_back(it->first, it->second.total);
    else
        for (auto it = asks_.begin(); it != asks_.end() && out.size() < n; ++it) out.emplace_back(it->first, it->second.total);
    return out;
}

Qty L3Book::ahead_of(Side s, Price px, std::uint64_t key) const {
    auto* l = level(s, px);
    if (!l) return 0;
    Qty a = 0;
    for (const auto& x : l->q) {
        if (x.key >= key) break;   // the queue is in key order
        a += std::max<Qty>(0, x.visible());
    }
    return a;
}

Qty L3Book::behind_of(Side s, Price px, std::uint64_t key) const {
    auto* l = level(s, px);
    if (!l) return 0;
    Qty b = 0;
    for (auto it = l->q.rbegin(); it != l->q.rend() && it->key > key; ++it) b += std::max<Qty>(0, it->visible());
    return b;
}

std::size_t L3Book::orders_ahead(Side s, Price px, std::uint64_t key) const {
    auto* l = level(s, px);
    if (!l) return 0;
    std::size_t n = 0;
    for (const auto& x : l->q) {
        if (x.key >= key) break;
        n += x.visible() > 0;
    }
    return n;
}

std::vector<std::tuple<Price, Qty, std::size_t>> L3Book::depth(Side s, std::size_t n) const {
    std::vector<std::tuple<Price, Qty, std::size_t>> out;
    if (s == Side::Buy)
        for (auto it = bids_.rbegin(); it != bids_.rend() && out.size() < n; ++it) out.emplace_back(it->first, it->second.total, it->second.q.size());
    else
        for (auto it = asks_.begin(); it != asks_.end() && out.size() < n; ++it) out.emplace_back(it->first, it->second.total, it->second.q.size());
    return out;
}

const L3Order* L3Book::find(std::uint64_t oid) const {
    auto it = index_.find(oid);
    return it == index_.end() ? nullptr : &*it->second;
}

} // namespace lmm
