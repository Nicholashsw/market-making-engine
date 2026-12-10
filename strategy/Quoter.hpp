#pragma once

// Quote rule for the MBO replay (apps/l3_quote.cpp). One rule covers the four strategy families
// of the L3 study; each family switches on one more idea:
//
//   fixed      fair value = mid; bid = floor(fair - h), ask = ceil(fair + h). With h = 0.5 and a
//              one-tick market this joins the best bid and offer.
//   inventory  fair value moves against the position: fair = mid - inv_skew * position.
//   micro      fair value starts from the microprice instead of the mid:
//              micro = (bid * ask_size + ask * bid_size) / (bid_size + ask_size),
//              so when the bid queue is much larger than the offer the fair value sits near the
//              offer, and the rule stops offering there (the offer is likely to be lifted).
//   queue      micro plus two queue-aware controls: an order at the best whose side is
//              outweighed (level-one imbalance below `toxic`, i.e. the opposite queue is much
//              larger) is pulled, and an order near the front of its queue (ahead <= sticky)
//              is kept instead of being moved one tick, because priority is worth something.
//
// All prices are in ticks. A quote never crosses the opposite best.

#include "../core/Types.hpp"
#include <cmath>
#include <string>

namespace lmm {

struct QuoteParams {
    std::string family = "fixed";
    double half_spread = 0.5;   // h, ticks
    double inv_skew    = 0.0;   // ticks of fair value per contract of position
    double micro_weight = 0.0;  // 0: mid, 1: microprice
    double toxic       = 0.0;   // pull a best quote when its side's level-one share is below this
    Qty    sticky      = -1;    // keep an order one tick off target while ahead <= sticky (-1: off)
    Qty    size        = 1;
    Qty    max_pos     = 10;
};

struct BookView {
    Price bid, ask;
    Qty   bid_sz, ask_sz;
    double mid() const { return 0.5 * static_cast<double>(bid + ask); }
    double micro() const {
        double b = static_cast<double>(bid_sz), a = static_cast<double>(ask_sz);
        return (static_cast<double>(bid) * a + static_cast<double>(ask) * b) / (a + b);
    }
    double bid_share() const { return static_cast<double>(bid_sz) / static_cast<double>(bid_sz + ask_sz); }
};

struct Target {
    bool bid_on = false, ask_on = false;
    Price bid = 0, ask = 0;
};

inline Target quote_target(const QuoteParams& p, const BookView& v, Qty pos) {
    Target t;
    double fair = v.mid() + p.micro_weight * (v.micro() - v.mid()) - p.inv_skew * static_cast<double>(pos);
    t.bid = static_cast<Price>(std::floor(fair - p.half_spread + 1e-9));
    t.ask = static_cast<Price>(std::ceil(fair + p.half_spread - 1e-9));
    if (t.bid > v.ask - 1) t.bid = v.ask - 1;   // never cross
    if (t.ask < v.bid + 1) t.ask = v.bid + 1;
    t.bid_on = pos + p.size <= p.max_pos;
    t.ask_on = pos - p.size >= -p.max_pos;
    if (p.toxic > 0) {
        if (t.bid == v.bid && v.bid_share() < p.toxic) t.bid_on = false;
        if (t.ask == v.ask && 1.0 - v.bid_share() < p.toxic) t.ask_on = false;
    }
    return t;
}

} // namespace lmm
