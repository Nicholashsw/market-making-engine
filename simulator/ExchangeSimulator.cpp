#include "ExchangeSimulator.hpp"
#include "../core/Logger.hpp"
#include <algorithm>
#include <limits>

namespace lmm {

namespace {

// x is a better price than y for an order on `side`.
bool better(Side side, Price x, Price y) {
    return side == Side::Buy ? x > y : x < y;
}

} // namespace

void ExchangeSimulator::on_new_order(const NewOrderEvent& e) {
    // Always schedule an ack (accepted). The risk gate has already approved.
    AckEvent ack{e.id, e.ts + cfg_.ack_latency_ns, true, ""};
    emit_(ack.ts, Event{ack});

    Resting r{e, e.qty};

    // Marketable check against current book snapshot.
    auto it = books_.find(e.sym);
    if (cfg_.allow_marketable && it != books_.end()) {
        const auto& book = it->second;
        if (e.side == Side::Buy && book.has_ask() && e.px >= book.best_ask()) {
            emit_fill(r, book.best_ask(), r.leaves,
                      e.ts + cfg_.fill_latency_ns, true);
            return;
        }
        if (e.side == Side::Sell && book.has_bid() && e.px <= book.best_bid()) {
            emit_fill(r, book.best_bid(), r.leaves,
                      e.ts + cfg_.fill_latency_ns, true);
            return;
        }
    }

    if (cfg_.queue != QueueRule::None) {
        r.ahead = 0;
        if (it != books_.end()) {
            const auto& book = it->second;
            bool buy = e.side == Side::Buy;
            if (buy ? book.has_bid() : book.has_ask()) {
                Price bpx = buy ? book.best_bid() : book.best_ask();
                Qty   bsz = buy ? book.best_bid_size() : book.best_ask_size();
                if (bpx == e.px) {
                    r.ahead = bsz;
                    r.level_size = bsz;
                } else if (better(e.side, bpx, e.px)) {
                    r.ahead.reset();
                }
            }
        }
    }

    resting_[e.id] = r;
}

void ExchangeSimulator::on_cancel_order(const CancelOrderEvent& e) {
    auto it = resting_.find(e.id);
    bool accepted = (it != resting_.end());
    if (accepted) resting_.erase(it);
    CancelAckEvent ack{e.id, e.ts + cfg_.ack_latency_ns, accepted};
    emit_(ack.ts, Event{ack});
}

void ExchangeSimulator::on_market_data(const TopOfBookEvent& md) {
    auto& book = books_[md.sym];
    book.apply_top(md.bid_px, md.bid_sz, md.ask_px, md.ask_sz);

    // Walk resting orders and fill any that are through the market. We
    // must iterate over a copy of the keys because emit_fill may erase from
    // resting_.
    std::vector<OrderId> ids;
    ids.reserve(resting_.size());
    for (auto& [id, r] : resting_) {
        if (r.ev.sym == md.sym) ids.push_back(id);
    }
    for (OrderId id : ids) {
        auto it = resting_.find(id);
        if (it == resting_.end()) continue;
        auto& r = it->second;
        if (cfg_.queue == QueueRule::None) maybe_fill_against_book(r, md.ts);
        else queue_rule(r, md.ts);
    }
}

void ExchangeSimulator::on_trade(const TradeEvent& tr) {
    if (cfg_.queue == QueueRule::None) return;

    std::vector<OrderId> ids;
    for (auto& [id, r] : resting_) {
        if (r.ev.sym == tr.sym) ids.push_back(id);
    }
    // The resting side is the one the aggressor traded against.
    Side passive = tr.aggressor == Side::Buy ? Side::Sell : Side::Buy;
    for (OrderId id : ids) {
        auto it = resting_.find(id);
        if (it == resting_.end()) continue;
        auto& r = it->second;
        if (r.ev.side != passive) continue;
        if (better(r.ev.side, r.ev.px, tr.px)) {
            fill(r, r.leaves, tr.ts);
        } else if (r.ev.px == tr.px) {
            Qty a = r.ahead ? *r.ahead : std::numeric_limits<Qty>::max() / 2;
            r.ahead = std::max<Qty>(0, a - tr.sz);
            r.traded += tr.sz;
            if (tr.sz > a) fill(r, tr.sz - a, tr.ts);
        }
    }
}

void ExchangeSimulator::queue_rule(Resting& r, Timestamp ts) {
    auto& book = books_[r.ev.sym];
    bool buy = r.ev.side == Side::Buy;
    Price px = r.ev.px;

    // Opposite best: through our price, or at it with nothing ahead.
    if (buy ? book.has_ask() : book.has_bid()) {
        Price opx = buy ? book.best_ask() : book.best_bid();
        if (better(r.ev.side, px, opx) ||
            (opx == px && r.ahead && *r.ahead == 0)) {
            fill(r, r.leaves, ts);
            return;
        }
    }

    if (buy ? book.has_bid() : book.has_ask()) {
        Price bpx = buy ? book.best_bid() : book.best_ask();
        Qty   bsz = buy ? book.best_bid_size() : book.best_ask_size();
        if (bpx == px) {
            Qty ahead = bsz;
            if (r.ahead) {
                ahead = *r.ahead;
                if (cfg_.queue == QueueRule::Proportional && r.level_size) {
                    // Cancels are spread evenly over the queue we were in.
                    Qty queue = *r.level_size - r.traded;
                    Qty cancelled = queue - bsz;
                    if (cancelled > 0 && queue > 0)
                        ahead -= cancelled * ahead / queue;
                }
            }
            r.ahead = std::max<Qty>(0, std::min(ahead, bsz));
            r.level_size = bsz;
            r.traded = 0;
            return;
        }
        if (better(r.ev.side, px, bpx)) r.ahead = 0;
    } else {
        r.ahead = 0;
    }
    r.level_size.reset();
    r.traded = 0;
}

void ExchangeSimulator::fill(Resting& r, Qty qty, Timestamp ts) {
    qty = std::min(qty, r.leaves);
    if (qty <= 0) return;
    r.leaves -= qty;
    bool is_final = r.leaves == 0;
    emit_fill(r, r.ev.px, qty, ts + cfg_.fill_latency_ns, is_final);
    if (is_final) resting_.erase(r.ev.id);
}

void ExchangeSimulator::maybe_fill_against_book(Resting& r, Timestamp ts) {
    auto& book = books_[r.ev.sym];
    // Passive fill rule. See SimulatorConfig::fill_on_touch for the choice
    // between "fill on touch" (<=) and "trade through only" (<).
    auto cmp_buy  = [&](Price ask){
        return cfg_.fill_on_touch ? (ask <= r.ev.px) : (ask <  r.ev.px);
    };
    auto cmp_sell = [&](Price bid){
        return cfg_.fill_on_touch ? (bid >= r.ev.px) : (bid >  r.ev.px);
    };

    if (r.ev.side == Side::Buy && book.has_ask() && cmp_buy(book.best_ask())) {
        Qty fill = r.leaves;
        emit_fill(r, r.ev.px, fill, ts + cfg_.fill_latency_ns, true);
        resting_.erase(r.ev.id);
        return;
    }
    if (r.ev.side == Side::Sell && book.has_bid() && cmp_sell(book.best_bid())) {
        Qty fill = r.leaves;
        emit_fill(r, r.ev.px, fill, ts + cfg_.fill_latency_ns, true);
        resting_.erase(r.ev.id);
        return;
    }
}

void ExchangeSimulator::emit_fill(const Resting& r, Price px, Qty qty,
                                  Timestamp ts, bool is_final) {
    FillEvent f{r.ev.id, ts, px, qty, is_final};
    emit_(ts, Event{f});
    LMM_LOG(Trace, "sim") << "fill id=" << r.ev.id << " px=" << px
                          << " qty=" << qty;
}

} // namespace lmm
