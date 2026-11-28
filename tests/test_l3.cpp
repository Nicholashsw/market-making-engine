#include "catch.hpp"
#include "../orderbook/L3Book.hpp"
#include "../simulator/QueueModels.hpp"
#include "../strategy/Quoter.hpp"
#include <cstring>

using namespace lmm;

namespace {

constexpr std::int64_t T = 1000;   // tick in 1e-9 units for these tests

MboRec rec(char action, char side, std::uint64_t oid, std::int64_t px_ticks, std::uint32_t size,
           std::uint64_t ts = 1, std::uint8_t flags = kFlagLast) {
    MboRec r;
    std::memset(&r, 0, sizeof r);
    r.ts_recv = ts; r.ts_event = ts; r.order_id = oid;
    r.price = px_ticks == kUndefPrice ? kUndefPrice : px_ticks * T;
    r.size = size; r.action = action; r.side = side; r.flags = flags;
    return r;
}

// Three bids at 100 (5, 3, 2 contracts, in that order) and one offer at 101.
L3Book three_bids() {
    L3Book b(T);
    b.apply(rec('R', 'N', 0, 0, 0));
    b.apply(rec('A', 'B', 1, 100, 5));
    b.apply(rec('A', 'B', 2, 100, 3));
    b.apply(rec('A', 'B', 3, 100, 2));
    b.apply(rec('A', 'A', 9, 101, 4));
    return b;
}

} // namespace

TEST_CASE("L3 book keeps FIFO queues and level totals", "[l3]") {
    auto b = three_bids();
    REQUIRE(b.best_bid() == 100);
    REQUIRE(b.best_ask() == 101);
    REQUIRE(b.level_total(Side::Buy, 100) == 10);
    REQUIRE(b.level_orders(Side::Buy, 100) == 3);
    auto k = b.reserve_key();
    REQUIRE(b.ahead_of(Side::Buy, 100, k) == 10);
    REQUIRE(b.ahead_of(Side::Buy, 100, b.find(2)->key) == 5);
    REQUIRE(b.behind_of(Side::Buy, 100, b.find(2)->key) == 2);
}

TEST_CASE("a fill is pending until its cancel and counts as a fill, not a cancellation", "[l3]") {
    auto b = three_bids();
    const L3Order* f = b.apply(rec('F', 'B', 1, 100, 5, 2, 0));
    REQUIRE(f != nullptr);
    REQUIRE(f->oid == 1);
    REQUIRE(b.level_total(Side::Buy, 100) == 10);                   // still displayed
    REQUIRE(b.ahead_of(Side::Buy, 100, b.find(2)->key) == 0);       // but nobody waits behind it
    b.apply(rec('C', 'B', 1, 100, 5, 3));
    REQUIRE(b.level_total(Side::Buy, 100) == 5);
    REQUIRE(b.stats().fill_head == 1);
    REQUIRE(b.stats().cancel_after_fill == 1);
    REQUIRE(b.stats().cancel_voluntary == 0);
}

TEST_CASE("a partial fill followed by a size-down modify clears the pending size", "[l3]") {
    auto b = three_bids();
    b.apply(rec('F', 'B', 1, 100, 2, 2, 0));
    b.apply(rec('M', 'B', 1, 100, 3, 3));
    REQUIRE(b.find(1)->pending == 0);
    REQUIRE(b.find(1)->size == 3);
    REQUIRE(b.stats().modify_after_fill == 1);
    b.apply(rec('F', 'B', 1, 100, 3, 4, 0));
    REQUIRE(b.stats().fill_exceeds_visible == 0);
    REQUIRE(b.stats().fill_head == 2);
}

TEST_CASE("modify priority: size down keeps the place, size up or a new price goes to the back", "[l3]") {
    auto b = three_bids();
    auto k1 = b.find(1)->key;
    b.apply(rec('M', 'B', 1, 100, 4));
    REQUIRE(b.find(1)->key == k1);
    b.apply(rec('M', 'B', 1, 100, 6));
    REQUIRE(b.find(1)->key > b.find(3)->key);
    REQUIRE(b.ahead_of(Side::Buy, 100, b.find(1)->key) == 5);
    REQUIRE(b.stats().modify_keep == 1);
    REQUIRE(b.stats().modify_lose == 1);
}

TEST_CASE("non-head fills are counted and the blocker's next event is classified", "[l3]") {
    auto b = three_bids();
    b.apply(rec('F', 'B', 2, 100, 3, 7, 0));   // order 2 filled while order 1 is ahead
    b.apply(rec('C', 'B', 1, 100, 5, 7));      // order 1 cancelled in the same matching event
    REQUIRE(b.stats().fill_not_head == 1);
    REQUIRE(b.stats().fill_not_head_qty_ahead == 5);
    REQUIRE(b.stats().blocker_cancel_same_ts == 1);
}

TEST_CASE("an F at a price other than the order's is an aggressor fill, not a passive one", "[l3]") {
    auto b = three_bids();
    const L3Order* f = b.apply(rec('F', 'A', 9, 100, 1, 2, 0));   // offer 9 modified down to 100 and traded
    REQUIRE(f == nullptr);
    REQUIRE(b.stats().fill_aggressor_modify == 1);
    REQUIRE(b.stats().fill_head == 0);
}

TEST_CASE("L3 model: hypothetical order fills only when the queue ahead is gone", "[l3][model]") {
    auto b = three_bids();
    L3Model m;
    m.submit(SimOrder{50, Side::Buy, 100, 2}, 1, b);
    b.apply(rec('A', 'B', 4, 100, 4, 2));                 // joins behind us
    REQUIRE(*m.ahead(50, b) == 10);
    auto* f = b.apply(rec('F', 'B', 1, 100, 5, 3, 0));     // ahead of us: no fill
    m.on_record(rec('F', 'B', 1, 100, 5, 3, 0), b, f);
    REQUIRE(m.fills.empty());
    REQUIRE(*m.ahead(50, b) == 5);
    b.apply(rec('C', 'B', 2, 100, 3, 4));                  // a cancel ahead of us, seen exactly
    m.on_record(rec('C', 'B', 2, 100, 3, 4), b, nullptr);
    REQUIRE(*m.ahead(50, b) == 2);
    auto* g = b.apply(rec('F', 'B', 4, 100, 1, 5, 0));     // order behind us filled: we were first
    m.on_record(rec('F', 'B', 4, 100, 1, 5, 0), b, g);
    REQUIRE(m.fills.size() == 1);
    REQUIRE(m.fills[0].qty == 1);
    REQUIRE(m.live(50));
}

TEST_CASE("L3 model: a fill at a worse price or a crossing order fills the rest", "[l3][model]") {
    auto b = three_bids();
    b.apply(rec('A', 'B', 5, 99, 2));
    L3Model m;
    m.submit(SimOrder{51, Side::Buy, 100, 3}, 1, b);
    auto* f = b.apply(rec('F', 'B', 5, 99, 2, 2, 0));      // the bid at 99 traded: sellers went through 100
    m.on_record(rec('F', 'B', 5, 99, 2, 2, 0), b, f);
    REQUIRE(m.fills.size() == 1);
    REQUIRE(m.fills[0].qty == 2);
    REQUIRE(m.fills[0].px == 100);
    m.fills.clear();
    b.apply(rec('A', 'A', 6, 100, 5, 3));                  // an offer resting at our bid would have hit us
    m.on_record(rec('A', 'A', 6, 100, 5, 3), b, nullptr);
    REQUIRE(m.fills.size() == 1);
    REQUIRE(m.fills[0].qty == 1);
    REQUIRE_FALSE(m.live(51));
}

TEST_CASE("L2 age model: no one behind means every cancel is ahead; rho moves cancels behind", "[l3][model]") {
    auto b = three_bids();
    L2ProbModel age(CancelCdf{}, 1000.0);
    age.submit(SimOrder{60, Side::Buy, 100, 1}, 1, b);
    REQUIRE(*age.ahead(60, b) == 10);
    b.apply(rec('C', 'B', 3, 100, 2, 2));                  // nobody behind us yet: all ahead
    age.on_record(rec('C', 'B', 3, 100, 2, 2), b, nullptr);
    REQUIRE(*age.ahead(60, b) == 8);
    b.apply(rec('A', 'B', 7, 100, 4, 3));                  // joins behind
    age.on_record(rec('A', 'B', 7, 100, 4, 3), b, nullptr);
    b.apply(rec('C', 'B', 7, 100, 4, 4));                  // with a large rho, taken from behind
    age.on_record(rec('C', 'B', 7, 100, 4, 4), b, nullptr);
    REQUIRE(*age.ahead(60, b) == 8);
    L2ProbModel uni(CancelCdf{});
    REQUIRE(uni.name() == std::string("l2-prob"));
}

TEST_CASE("L2 model: prints at our price use up the queue and fill the remainder", "[l3][model]") {
    auto b = three_bids();
    L2ProbModel m(CancelCdf{});
    m.submit(SimOrder{61, Side::Buy, 100, 2}, 1, b);
    m.on_record(rec('T', 'A', 0, 100, 11, 2, 0), b, nullptr);   // sell aggressor, 11 at 100
    REQUIRE(m.fills.size() == 1);
    REQUIRE(m.fills[0].qty == 1);
}

TEST_CASE("cancel-position CDF interpolates and defaults to uniform", "[l3]") {
    CancelCdf u;
    REQUIRE(u.at(0.3) == Approx(0.3));
    CancelCdf c{{0.5, 1.0}};
    REQUIRE(c.at(0.25) == Approx(0.25));
    REQUIRE(c.at(0.5) == Approx(0.5));
    REQUIRE(c.at(0.75) == Approx(0.75));
    REQUIRE(c.at(2.0) == Approx(1.0));
}

TEST_CASE("quote rule: join, skew, microprice and toxic filter", "[l3][quote]") {
    BookView v{100, 101, 10, 10};
    QuoteParams p;
    auto t = quote_target(p, v, 0);
    REQUIRE(t.bid == 100);
    REQUIRE(t.ask == 101);
    p.inv_skew = 0.3;
    t = quote_target(p, v, 5);                  // long 5: fair = 100.5 - 1.5 = 99
    REQUIRE(t.bid == 98);                       // floor(99 - 0.5)
    REQUIRE(t.ask == 101);                      // ceil(99.5) = 100 is at the best bid: moved to 101
    QuoteParams mp; mp.micro_weight = 1;
    BookView heavy{100, 101, 90, 10};           // bid queue much larger: price likely to tick up
    t = quote_target(mp, heavy, 0);
    REQUIRE(t.bid == 100);
    REQUIRE(t.ask == 102);                      // stops offering at 101
    QuoteParams tp; tp.toxic = 0.2;
    BookView light{100, 101, 10, 90};           // bid share 0.1 < 0.2: the bid is pulled
    t = quote_target(tp, light, 0);
    REQUIRE_FALSE(t.bid_on);
    REQUIRE(t.ask_on);
    QuoteParams lim; lim.max_pos = 1;
    t = quote_target(lim, v, 1);
    REQUIRE_FALSE(t.bid_on);
}

TEST_CASE("multi-lot: a crossing opposite order fills us only up to its size, once", "[l3][model]") {
    auto b = three_bids();
    b.apply(rec('C', 'A', 9, 101, 4, 2));                  // empty the offer side
    L3Model l3;
    L2ProbModel l2(CancelCdf{});
    l3.submit(SimOrder{70, Side::Buy, 101, 10}, 3, b);     // a 10-lot bid alone at 101
    l2.submit(SimOrder{70, Side::Buy, 101, 10}, 3, b);
    for (auto r : {rec('A', 'A', 20, 101, 2, 4), rec('M', 'A', 20, 101, 1, 5), rec('M', 'A', 20, 101, 2, 6)}) {
        b.apply(r);
        l3.on_record(r, b, nullptr);
        l2.on_record(r, b, nullptr);
    }
    Qty q3 = 0, q2 = 0;
    for (auto& f : l3.fills) q3 += f.qty;
    for (auto& f : l2.fills) q2 += f.qty;
    REQUIRE(q3 == 2);        // the 2-lot offer, once; its modifies do not trade with us again
    REQUIRE(q2 == 2);        // L2 is capped by the size resting at our price, not our 10 lots
}

TEST_CASE("multi-lot: an order that crosses on arrival walks the book and rests the rest", "[l3][model]") {
    auto b = three_bids();
    b.apply(rec('A', 'A', 10, 102, 3, 2));
    L3Model m;
    m.submit(SimOrder{71, Side::Buy, 101, 6}, 3, b);       // offers: 4 at 101, 3 at 102 (above our limit)
    Qty taken = 0;
    for (auto& f : m.fills) { taken += f.qty; REQUIRE(f.px == 101); REQUIRE(f.reason == 'm'); }
    REQUIRE(taken == 4);
    REQUIRE(m.live(71));                                   // 2 left resting at 101
}
