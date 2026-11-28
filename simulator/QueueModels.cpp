#include "QueueModels.hpp"
#include <algorithm>
#include <cmath>
#include <fstream>
#include <limits>
#include <sstream>
#include <stdexcept>

namespace lmm {

namespace {

// x is a better price than y for an order on `side`.
bool better(Side side, Price x, Price y) { return side == Side::Buy ? x > y : x < y; }

bool is_trade(const MboRec& r) {
    return r.action == 'T' && (r.side == 'A' || r.side == 'B') && r.price != kUndefPrice;
}

Side passive_side(const MboRec& trade) { return trade.side == 'B' ? Side::Sell : Side::Buy; }

Side rec_side(const MboRec& r) { return r.side == 'B' ? Side::Buy : Side::Sell; }

template <class V>
void erase_done(V& v) {
    v.erase(std::remove_if(v.begin(), v.end(), [](const auto& r) { return r.leaves <= 0; }), v.end());
}

} // namespace

Qty take_liquidity(const SimOrder& o, Timestamp ts, const L3Book& book, std::vector<SimFill>& out) {
    Side opp = o.side == Side::Buy ? Side::Sell : Side::Buy;
    Qty left = o.qty;
    for (auto [px, sz] : book.top(opp, 50)) {
        bool crosses = o.side == Side::Buy ? px <= o.px : px >= o.px;
        if (!crosses || left == 0) break;
        Qty q = std::min(left, sz);
        if (q > 0) out.push_back({o.id, ts, px, q, 'm'});
        left -= q;
    }
    return o.qty - left;
}

Qty opposite_size_at_or_through(Side s, Price px, const L3Book& book) {
    Side opp = s == Side::Buy ? Side::Sell : Side::Buy;
    Qty n = 0;
    for (auto [p, sz] : book.top(opp, 50)) {
        bool crosses = s == Side::Buy ? p <= px : p >= px;
        if (!crosses) break;
        n += sz;
    }
    return n;
}

// --- L1Model: the original rules, unchanged --------------------------------------------------

L1Model::L1Model(L1Rule rule) : rule_(rule) {
    SimulatorConfig cfg;
    cfg.ack_latency_ns = 0;     // latency is applied by the caller
    cfg.fill_latency_ns = 0;
    cfg.fill_on_touch = rule == L1Rule::Touch;
    cfg.queue = rule == L1Rule::QueueBehind ? QueueRule::Behind
              : rule == L1Rule::QueueProportional ? QueueRule::Proportional : QueueRule::None;
    sim_ = std::make_unique<ExchangeSimulator>(cfg, [this](Timestamp, Event e) {
        if (auto* f = std::get_if<FillEvent>(&e)) fills.push_back({f->id, f->ts, f->px, f->qty});
    });
}

const char* L1Model::name() const {
    switch (rule_) {
    case L1Rule::Touch: return "touch";
    case L1Rule::Through: return "through";
    case L1Rule::QueueBehind: return "queue-behind";
    case L1Rule::QueueProportional: return "queue-proportional";
    }
    return "?";
}

void L1Model::submit(const SimOrder& o, Timestamp ts, L3Book&) {
    now_ = ts;
    sim_->on_new_order(NewOrderEvent{o.id, ts, 0, o.side, o.px, o.qty});
}

bool L1Model::cancel(OrderId id) {
    bool was = sim_->is_live(id);
    sim_->on_cancel_order(CancelOrderEvent{id, now_});
    return was;
}

void L1Model::on_record(const MboRec& r, const L3Book& book, const L3Order*) {
    now_ = static_cast<Timestamp>(r.ts_event);
    if (is_trade(r))
        sim_->on_trade(TradeEvent{now_, 0, book.to_ticks(r.price), static_cast<Qty>(r.size),
                                  r.side == 'B' ? Side::Buy : Side::Sell});
    if (!(r.flags & kFlagLast) || !book.has_bid() || !book.has_ask()) return;
    Price bb = book.best_bid(), ba = book.best_ask();
    if (bb >= ba) return;   // the published feed skips crossed books
    TopOfBookEvent t{now_, 0, bb, book.level_total(Side::Buy, bb), ba, book.level_total(Side::Sell, ba)};
    if (t.bid_px == last_.bid_px && t.bid_sz == last_.bid_sz && t.ask_px == last_.ask_px && t.ask_sz == last_.ask_sz) return;
    last_ = t;
    sim_->on_market_data(t);
}

std::optional<Qty> L1Model::ahead(OrderId id, const L3Book&) const {
    if (rule_ == L1Rule::Touch || rule_ == L1Rule::Through) return std::nullopt;
    auto a = sim_->queue_ahead(id);
    // ExchangeSimulator keeps a very large placeholder while the position is unknown (an order
    // behind the best that has seen a print at its price); that is "unknown", not an estimate.
    if (a && *a > std::numeric_limits<Qty>::max() / 4) return std::nullopt;
    return a;
}

bool L1Model::live(OrderId id) const { return sim_->is_live(id); }

// --- Cancel-position distribution ---------------------------------------------------------

double CancelCdf::at(double z) const {
    z = std::clamp(z, 0.0, 1.0);
    if (cdf.empty()) return z;
    double x = z * static_cast<double>(cdf.size());
    auto i = static_cast<std::size_t>(x);
    if (i >= cdf.size()) return 1.0;
    double lo = i == 0 ? 0.0 : cdf[i - 1];
    return lo + (cdf[i] - lo) * (x - static_cast<double>(i));
}

CancelCdf CancelCdf::load(const std::string& path) {
    std::ifstream in(path);
    if (!in) throw std::runtime_error("cannot open " + path);
    CancelCdf c;
    std::string line;
    std::getline(in, line);   // header
    while (std::getline(in, line)) {
        auto comma = line.find(',');
        if (comma == std::string::npos) continue;
        c.cdf.push_back(std::stod(line.substr(comma + 1)));
    }
    return c;
}

// --- L2ProbModel --------------------------------------------------------------------------

void L2ProbModel::submit(const SimOrder& o, Timestamp ts, L3Book& book) {
    Qty taken = take_liquidity(o, ts, book, fills);
    if (taken == o.qty) return;
    Qty lv = book.level_total(o.side, o.px);
    rest_.push_back(R{o, o.qty - taken, static_cast<double>(lv), lv, 0, ts});
}

bool L2ProbModel::cancel(OrderId id) {
    for (auto it = rest_.begin(); it != rest_.end(); ++it)
        if (it->o.id == id) { rest_.erase(it); return true; }
    return false;
}

void L2ProbModel::fill(R& r, Qty q, Timestamp ts, char why) {
    q = std::min(q, r.leaves);
    if (q <= 0) return;
    r.leaves -= q;
    fills.push_back({r.o.id, ts, r.o.px, q, why});
}

void L2ProbModel::on_record(const MboRec& m, const L3Book& book, const L3Order*) {
    if (rest_.empty()) return;
    const auto ts = static_cast<Timestamp>(m.ts_event);
    const bool trade = is_trade(m);
    for (auto& r : rest_) {
        const Side s = r.o.side;
        if (trade) {
            if (passive_side(m) != s) continue;
            Price tp = book.to_ticks(m.price);
            Qty sz = m.size;
            if (better(s, r.o.px, tp)) fill(r, sz, ts, 't');             // printed through our price: up to the print
            else if (tp == r.o.px) {
                if (static_cast<double>(sz) > r.ahead) fill(r, static_cast<Qty>(std::ceil(sz - r.ahead)), ts, 'p');
                r.ahead = std::max(0.0, r.ahead - static_cast<double>(sz));
                r.printed += sz;
            }
            continue;
        }
        if (m.action != 'A' && m.action != 'C' && m.action != 'M') continue;
        if (rec_side(m) == s) {
            Qty lv = book.level_total(s, r.o.px);
            if (lv < r.level) {
                Qty d = r.level - lv;
                Qty explained = std::min(d, r.printed);   // size removed after prints at our price
                r.printed -= explained;
                Qty c = d - explained;
                double queue = static_cast<double>(r.level - explained);
                if (c > 0 && queue > 0) {
                    double share = cdf_.at(r.ahead / queue);
                    if (rho_ > 0) {
                        double b = std::max(0.0, queue - r.ahead);
                        share = r.ahead + rho_ * b > 0 ? r.ahead / (r.ahead + rho_ * b) : 1.0;
                    }
                    r.ahead -= static_cast<double>(c) * share;
                }
            }
            r.level = lv;
            r.ahead = std::clamp(r.ahead, 0.0, static_cast<double>(lv));
        } else {
            // Opposite best through our price, or at it with nothing ahead.
            bool has = s == Side::Buy ? book.has_ask() : book.has_bid();
            if (!has) continue;
            Price opx = s == Side::Buy ? book.best_ask() : book.best_bid();
            if (better(s, r.o.px, opx) || (opx == r.o.px && r.ahead <= 0)) {
                // Up to the opposite size resting at or through our price not already matched.
                Qty avail = opposite_size_at_or_through(s, r.o.px, book) - r.cross_used;
                Qty q = std::min(r.leaves, std::max<Qty>(0, avail));
                r.cross_used += q;
                fill(r, q, ts, 'c');
            }
        }
    }
    erase_done(rest_);
}

std::optional<Qty> L2ProbModel::ahead(OrderId id, const L3Book&) const {
    for (const auto& r : rest_)
        if (r.o.id == id) return static_cast<Qty>(std::llround(r.ahead));
    return std::nullopt;
}

bool L2ProbModel::live(OrderId id) const {
    return std::any_of(rest_.begin(), rest_.end(), [id](const R& r) { return r.o.id == id; });
}

// --- L3Model ------------------------------------------------------------------------------

void L3Model::submit(const SimOrder& o, Timestamp ts, L3Book& book) {
    Qty taken = take_liquidity(o, ts, book, fills);
    if (taken == o.qty) return;
    rest_.push_back(R{o, o.qty - taken, book.reserve_key()});
}

void L3Model::submit_with_key(const SimOrder& o, std::uint64_t key) { rest_.push_back(R{o, o.qty, key}); }

bool L3Model::cancel(OrderId id) {
    for (auto it = rest_.begin(); it != rest_.end(); ++it)
        if (it->o.id == id) { rest_.erase(it); return true; }
    return false;
}

void L3Model::fill(R& r, Qty q, Timestamp ts, char why) {
    q = std::min(q, r.leaves);
    if (q <= 0) return;
    r.leaves -= q;
    fills.push_back({r.o.id, ts, r.o.px, q, why});
}

void L3Model::on_record(const MboRec& m, const L3Book& book, const L3Order* filled) {
    if (rest_.empty()) return;
    const auto ts = static_cast<Timestamp>(m.ts_event);
    if (m.action == 'F' && filled) {
        for (auto& r : rest_) {
            if (r.o.side != filled->side) continue;
            // A fill behind us at our price, or at a worse price: the aggressor would have hit us.
            if (filled->px == r.o.px && filled->key > r.key) fill(r, m.size, ts, 'q');
            else if (better(r.o.side, r.o.px, filled->px)) fill(r, m.size, ts, 't');
        }
    } else if ((m.action == 'A' || m.action == 'M') && m.price != kUndefPrice) {
        Price px = book.to_ticks(m.price);
        Side s = rec_side(m);
        for (auto& r : rest_) {
            if (r.o.side == s) continue;
            // An opposite order resting at a price that crosses ours would have traded with us,
            // up to its size: a later modify of the same order does not trade with us again.
            bool crosses = r.o.side == Side::Buy ? px <= r.o.px : px >= r.o.px;
            if (!crosses) continue;
            Qty& used = r.cross_used[m.order_id];
            Qty q = std::min<Qty>(r.leaves, std::max<Qty>(0, static_cast<Qty>(m.size) - used));
            used += q;
            fill(r, q, ts, 'c');
        }
    }
    erase_done(rest_);
}

std::optional<Qty> L3Model::ahead(OrderId id, const L3Book& book) const {
    for (const auto& r : rest_)
        if (r.o.id == id) return book.ahead_of(r.o.side, r.o.px, r.key);
    return std::nullopt;
}

std::uint64_t L3Model::key(OrderId id) const {
    for (const auto& r : rest_)
        if (r.o.id == id) return r.key;
    return 0;
}

bool L3Model::live(OrderId id) const {
    return std::any_of(rest_.begin(), rest_.end(), [id](const R& r) { return r.o.id == id; });
}

} // namespace lmm
