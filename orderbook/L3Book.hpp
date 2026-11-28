#pragma once

// Order-level (L3) book rebuilt from CME market-by-order records.
//
// Every resting order is kept in a FIFO queue at its price. Each order carries a priority key
// that grows with time; a lower key is ahead. The rules, checked against real fills in
// docs/L3_VALIDATION.md:
//   - A (add) joins the back of its price level with a new key.
//   - C (cancel) removes `size` from the order; the order leaves the book at zero.
//   - M (modify) at the same price with size down or equal keeps the key (CME keeps priority);
//     any other modify (new price or larger size) moves the order to the back with a new key.
//   - F (fill) does not change the book. Databento sends a C for the same order right after,
//     which removes the size. Between the two the filled size is "pending": it still counts in
//     the displayed level size (what the published L1 feed shows) but not in the queue a later
//     order would wait behind. The C that follows a fill is matched to it, so fills and true
//     cancellations are counted apart.
//   - T (trade) prints the aggressor; the book is unchanged.
//   - R (clear) empties the book (start of the day's snapshot).
//
// The book also counts how often a fill hit the order at the head of the reconstructed queue.
// A fill that is not at the head means the reconstruction or the priority rule disagrees with
// the exchange; such fills are classified by what the first order ahead does next.

#include "../core/Types.hpp"
#include "../market_data/MboFile.hpp"
#include <cstdint>
#include <list>
#include <map>
#include <tuple>
#include <unordered_map>
#include <vector>

namespace lmm {

struct L3Order {
    std::uint64_t oid;
    Side          side;
    Price         px;        // ticks
    Qty           size;      // displayed size still on the book
    Qty           pending;   // filled but not yet removed by its C
    std::uint64_t key;       // priority: lower is ahead
    Timestamp     ts_prio;   // ts_event when the order got its current priority
    Qty visible() const { return size - pending; }
};

struct L3Level {
    std::list<L3Order> q;    // front = first in priority
    Qty total = 0;           // sum of displayed sizes (equals the L1 feed's size at this price)
};

struct L3Stats {
    std::uint64_t records = 0, adds = 0, cancels = 0, modifies = 0, fills = 0, trades = 0, clears = 0;
    std::uint64_t cancel_after_fill = 0, cancel_voluntary = 0;
    std::uint64_t modify_keep = 0, modify_lose = 0;
    std::uint64_t modify_after_fill = 0;           // size-down modify that consumes a pending fill (CME partial fill)
    std::uint64_t unknown_cancel = 0, unknown_modify = 0, unknown_fill = 0;
    // An F whose price is not the order's resting price: the order was modified across the
    // spread and traded as the aggressor; it is not a passive fill and is left out of the head test.
    std::uint64_t fill_aggressor_modify = 0;
    std::uint64_t fill_head = 0, fill_not_head = 0, fill_exceeds_visible = 0;
    Qty           fill_not_head_qty_ahead = 0;   // sum of contracts ahead over non-head fills
    // What the first order ahead of a non-head fill did next.
    std::uint64_t blocker_cancel_same_ts = 0;    // cancelled in the same matching event (self-match prevention fits)
    std::uint64_t blocker_cancel_later = 0, blocker_fill_later = 0, blocker_modify_later = 0;
    std::uint64_t trade_side_none = 0;
    std::uint64_t boundaries = 0, crossed_boundaries = 0;
};

class L3Book {
public:
    explicit L3Book(std::int64_t tick_1e9) : tick_(tick_1e9) {}

    // Apply one record. Returns the resting order a passive fill refers to (valid until the
    // next apply), or nullptr for other records, including the aggressor-side F of an order
    // modified across the spread.
    const L3Order* apply(const MboRec& r);

    bool  has_bid() const { return !bids_.empty(); }
    bool  has_ask() const { return !asks_.empty(); }
    Price best_bid() const { return bids_.rbegin()->first; }
    Price best_ask() const { return asks_.begin()->first; }
    Qty   level_total(Side s, Price px) const;
    std::size_t level_orders(Side s, Price px) const;
    const L3Level* level(Side s, Price px) const;
    // Displayed size of the n best levels on a side, best first (0 when fewer levels exist).
    std::vector<std::pair<Price, Qty>> top(Side s, std::size_t n) const;
    // Same, with the number of orders at each level.
    std::vector<std::tuple<Price, Qty, std::size_t>> depth(Side s, std::size_t n) const;
    // Queue a new order at (s, px) with priority `key` would wait behind (visible size).
    Qty  ahead_of(Side s, Price px, std::uint64_t key) const;
    // Size behind such an order.
    Qty  behind_of(Side s, Price px, std::uint64_t key) const;
    // Number of orders ahead of such an order (its rank in the queue, 0 = first).
    std::size_t orders_ahead(Side s, Price px, std::uint64_t key) const;

    // A key for a hypothetical order arriving now: behind everything already resting and
    // ahead of everything added later.
    std::uint64_t reserve_key() { return next_key_++; }
    const L3Order* find(std::uint64_t oid) const;

    Price to_ticks(std::int64_t px_1e9) const { return px_1e9 / tick_; }
    const L3Stats& stats() const { return st_; }
    std::size_t live_orders() const { return index_.size(); }

private:
    using Levels = std::map<Price, L3Level>;
    Levels& side_levels(Side s) { return s == Side::Buy ? bids_ : asks_; }
    const Levels& side_levels(Side s) const { return s == Side::Buy ? bids_ : asks_; }
    void add(std::uint64_t oid, Side s, Price px, Qty sz, Timestamp ts);
    void remove(std::uint64_t oid);
    void note_blocker_event(std::uint64_t oid, char action, Timestamp ts);

    std::int64_t tick_;
    Levels bids_, asks_;
    std::unordered_map<std::uint64_t, std::list<L3Order>::iterator> index_;
    std::unordered_map<std::uint64_t, Timestamp> watch_;   // blocker oid -> ts_event of the fill
    std::uint64_t next_key_ = 1;
    L3Stats st_;
};

} // namespace lmm
