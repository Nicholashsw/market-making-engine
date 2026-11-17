#include "catch.hpp"
#include "../simulator/ExchangeSimulator.hpp"
#include <vector>

using namespace lmm;

namespace {

struct Capture {
    std::vector<std::pair<Timestamp, Event>> out;
    ExchangeSimulator::EmitFn fn() {
        return [this](Timestamp t, Event e) { out.emplace_back(t, std::move(e)); };
    }

    template <typename T>
    const T* find() const {
        for (auto& [t, e] : out) {
            if (auto* p = std::get_if<T>(&e)) return p;
        }
        return nullptr;
    }
};

} // namespace

TEST_CASE("new order emits ack after ack_latency", "[sim]") {
    SimulatorConfig cfg; cfg.ack_latency_ns = 100;
    Capture cap;
    ExchangeSimulator sim(cfg, cap.fn());

    NewOrderEvent n{1, 1000, 0, Side::Buy, 10000, 10};
    sim.on_new_order(n);
    REQUIRE(cap.out.size() == 1);
    auto* ack = cap.find<AckEvent>();
    REQUIRE(ack != nullptr);
    REQUIRE(ack->id == 1);
    REQUIRE(ack->accepted);
    REQUIRE(ack->ts == 1100);
}

TEST_CASE("marketable buy fills immediately at best_ask", "[sim]") {
    SimulatorConfig cfg; cfg.ack_latency_ns = 10; cfg.fill_latency_ns = 20;
    Capture cap;
    ExchangeSimulator sim(cfg, cap.fn());

    // Seed book: bid 9998, ask 10000.
    sim.on_market_data(TopOfBookEvent{500, 0, 9998, 100, 10000, 100});

    // Buy @ 10001 -> marketable, should fill at 10000.
    NewOrderEvent n{7, 1000, 0, Side::Buy, 10001, 5};
    sim.on_new_order(n);

    auto* fill = cap.find<FillEvent>();
    REQUIRE(fill != nullptr);
    REQUIRE(fill->id == 7);
    REQUIRE(fill->px == 10000);
    REQUIRE(fill->qty == 5);
    REQUIRE(fill->is_final);
}

TEST_CASE("strict trade-through rule (fill_on_touch=false)", "[sim]") {
    SimulatorConfig cfg;
    cfg.ack_latency_ns = 10; cfg.fill_latency_ns = 20;
    cfg.fill_on_touch = false;
    Capture cap;
    ExchangeSimulator sim(cfg, cap.fn());

    sim.on_market_data(TopOfBookEvent{500, 0, 9998, 100, 10000, 100});

    NewOrderEvent n{1, 1000, 0, Side::Buy, 9999, 5};
    sim.on_new_order(n);

    // Ask drops TO our bid: under strict rule, no fill.
    sim.on_market_data(TopOfBookEvent{2000, 0, 9997, 100, 9999, 100});
    REQUIRE(cap.find<FillEvent>() == nullptr);

    // Ask drops BELOW our bid: market traded through, fill.
    sim.on_market_data(TopOfBookEvent{3000, 0, 9996, 100, 9998, 100});
    auto* fill = cap.find<FillEvent>();
    REQUIRE(fill != nullptr);
    REQUIRE(fill->id == 1);
    REQUIRE(fill->px == 9999);
    REQUIRE(fill->qty == 5);
}

TEST_CASE("fill-on-touch rule (default) fills when market reaches our price",
          "[sim]") {
    SimulatorConfig cfg;
    cfg.ack_latency_ns = 10; cfg.fill_latency_ns = 20;
    // fill_on_touch defaults to true.
    Capture cap;
    ExchangeSimulator sim(cfg, cap.fn());

    sim.on_market_data(TopOfBookEvent{500, 0, 9998, 100, 10000, 100});

    NewOrderEvent n{1, 1000, 0, Side::Buy, 9999, 5};
    sim.on_new_order(n);

    // Ask drops to our bid: fills under fill-on-touch.
    sim.on_market_data(TopOfBookEvent{2000, 0, 9997, 100, 9999, 100});
    auto* fill = cap.find<FillEvent>();
    REQUIRE(fill != nullptr);
    REQUIRE(fill->id == 1);
    REQUIRE(fill->px == 9999);
}

TEST_CASE("cancel before fill acks accepted; cancel after fill acks rejected",
          "[sim]") {
    SimulatorConfig cfg; cfg.ack_latency_ns = 10; cfg.fill_latency_ns = 10;
    Capture cap;
    ExchangeSimulator sim(cfg, cap.fn());

    sim.on_market_data(TopOfBookEvent{500, 0, 9998, 10, 10000, 10});
    NewOrderEvent n{42, 1000, 0, Side::Buy, 9999, 5};
    sim.on_new_order(n);

    // Cancel while resting -> accepted.
    sim.on_cancel_order(CancelOrderEvent{42, 1500});
    bool saw_accepted_cancel = false;
    for (auto& [t, e] : cap.out) {
        if (auto* c = std::get_if<CancelAckEvent>(&e)) {
            if (c->id == 42 && c->accepted) saw_accepted_cancel = true;
        }
    }
    REQUIRE(saw_accepted_cancel);

    // Second cancel for same id -> not resting anymore, accepted=false.
    sim.on_cancel_order(CancelOrderEvent{42, 2000});
    int reject_count = 0;
    for (auto& [t, e] : cap.out) {
        if (auto* c = std::get_if<CancelAckEvent>(&e)) {
            if (c->id == 42 && !c->accepted) ++reject_count;
        }
    }
    REQUIRE(reject_count == 1);
}

// --- Queue fill rules --------------------------------------------------------
//
// Zero latencies, so every fill carries the timestamp of the event that caused
// it. The position in the queue is not exposed; it shows up in which prints and
// quotes fill the order.

namespace {

struct Fill {
    OrderId id; Price px; Qty qty; bool is_final;
    bool operator==(const Fill&) const = default;
};

struct QueueRig {
    Capture cap;
    ExchangeSimulator sim;

    explicit QueueRig(QueueRule rule)
        : sim(config(rule), cap.fn()) {}

    static SimulatorConfig config(QueueRule rule) {
        SimulatorConfig c;
        c.ack_latency_ns = 0; c.fill_latency_ns = 0; c.queue = rule;
        return c;
    }

    void quote(Timestamp ts, Price bp, Qty bs, Price ap, Qty as) {
        sim.on_market_data(TopOfBookEvent{ts, 0, bp, bs, ap, as});
    }
    void order(Timestamp ts, OrderId id, Side s, Price px, Qty qty) {
        sim.on_new_order(NewOrderEvent{id, ts, 0, s, px, qty});
    }
    void print(Timestamp ts, Side aggressor, Price px, Qty sz) {
        sim.on_trade(TradeEvent{ts, 0, px, sz, aggressor});
    }
    // Fills since the last call.
    std::vector<Fill> fills() {
        std::vector<Fill> out;
        for (auto& [t, e] : cap.out)
            if (auto* f = std::get_if<FillEvent>(&e))
                out.push_back({f->id, f->px, f->qty, f->is_final});
        cap.out.clear();
        return out;
    }
};

using Fills = std::vector<Fill>;

} // namespace

TEST_CASE("queue: a bid joining the touch queues behind the displayed size",
          "[sim][queue]") {
    QueueRig r(QueueRule::Behind);
    r.quote(1, 100, 30, 101, 30);
    r.order(2, 1, Side::Buy, 100, 10);
    r.fills();

    // 30 ahead: a print of 20 leaves 10 ahead and fills nothing.
    r.print(3, Side::Sell, 100, 20);
    REQUIRE(r.fills().empty());
    // 15 more: 10 clear the queue, 5 reach the order (partial fill).
    r.print(4, Side::Sell, 100, 15);
    REQUIRE(r.fills() == Fills{{1, 100, 5, false}});
    // The remaining 5.
    r.print(5, Side::Sell, 100, 10);
    REQUIRE(r.fills() == Fills{{1, 100, 5, true}});
    REQUIRE(r.sim.live_orders() == 0);
}

TEST_CASE("queue: a bid inside the spread is alone at its price",
          "[sim][queue]") {
    QueueRig r(QueueRule::Behind);
    r.quote(1, 100, 30, 103, 30);
    r.order(2, 1, Side::Buy, 101, 10);
    r.quote(3, 100, 30, 102, 30);
    REQUIRE(r.fills().empty());
    r.quote(4, 100, 30, 101, 30);
    REQUIRE(r.fills() == Fills{{1, 101, 10, true}});
}

TEST_CASE("queue: touch ignores prints and fills once the offer reaches the bid",
          "[sim][queue]") {
    QueueRig t(QueueRule::None);
    t.quote(1, 100, 30, 101, 30);
    t.order(2, 1, Side::Buy, 100, 10);
    t.print(3, Side::Sell, 100, 20);
    REQUIRE(t.fills().empty());
    t.quote(4, 99, 10, 100, 5);
    REQUIRE(t.fills() == Fills{{1, 100, 10, true}});

    // Under the queue rule the same path fills nothing: 10 were still ahead
    // when the level cleared.
    QueueRig q(QueueRule::Behind);
    q.quote(1, 100, 30, 101, 30);
    q.order(2, 1, Side::Buy, 100, 10);
    q.print(3, Side::Sell, 100, 20);
    q.quote(4, 99, 10, 100, 5);
    REQUIRE(q.fills().empty());
    // The bid's price left the book, so it is now first, and an offer at its
    // price fills it.
    q.quote(5, 99, 10, 100, 5);
    REQUIRE(q.fills() == Fills{{1, 100, 10, true}});
}

TEST_CASE("queue: cancels are attributed by rule", "[sim][queue]") {
    // 40 ahead, level grows to 60, then falls to 50: 10 cancelled. A print of
    // 41 then shows how much was ahead: it fills 1 if 40 were, 7 if 34 were.
    auto filled_by_print_of_41 = [](QueueRule rule) {
        QueueRig r(rule);
        r.quote(1, 100, 40, 101, 30);
        r.order(2, 1, Side::Buy, 100, 10);
        r.quote(3, 100, 60, 101, 30);
        r.quote(4, 100, 50, 101, 30);
        r.fills();
        r.print(5, Side::Sell, 100, 41);
        auto f = r.fills();
        return f.empty() ? Qty{0} : f[0].qty;
    };
    REQUIRE(filled_by_print_of_41(QueueRule::Behind) == 1);
    REQUIRE(filled_by_print_of_41(QueueRule::Proportional) == 7);

    // A shrink fully explained by prints is not read as cancels: 20 printed,
    // 20 left shown, so 20 are still ahead.
    QueueRig r(QueueRule::Proportional);
    r.quote(1, 100, 40, 101, 30);
    r.order(2, 1, Side::Buy, 100, 10);
    r.print(3, Side::Sell, 100, 20);
    r.quote(4, 100, 20, 101, 30);
    r.print(5, Side::Sell, 100, 25);
    REQUIRE(r.fills() == Fills{{1, 100, 5, false}});
}

TEST_CASE("queue: a print through the price fills outright", "[sim][queue]") {
    QueueRig r(QueueRule::Behind);
    r.quote(1, 100, 50, 101, 30);
    r.order(2, 1, Side::Buy, 100, 10);
    r.print(3, Side::Sell, 99, 5);
    REQUIRE(r.fills() == Fills{{1, 100, 10, true}});

    // A sell-side print does not touch a resting offer.
    QueueRig s(QueueRule::Behind);
    s.quote(1, 100, 50, 101, 30);
    s.order(2, 1, Side::Sell, 101, 10);
    s.print(3, Side::Sell, 100, 50);
    REQUIRE(s.fills().empty());
}

TEST_CASE("queue: an order behind the touch has no position until it is the best",
          "[sim][queue]") {
    QueueRig r(QueueRule::Behind);
    r.quote(1, 100, 30, 101, 30);
    r.order(2, 1, Side::Buy, 99, 10);
    // A print at its price does not fill it.
    r.print(3, Side::Sell, 99, 5);
    REQUIRE(r.fills().empty());
    // Its price becomes the best with 25 shown: it queues behind all 25.
    r.quote(4, 99, 25, 100, 30);
    r.print(5, Side::Sell, 99, 25);
    REQUIRE(r.fills().empty());
    r.print(6, Side::Sell, 99, 4);
    REQUIRE(r.fills() == Fills{{1, 99, 4, false}});
}

TEST_CASE("queue: a marketable order fills at the best offer and never rests",
          "[sim][queue]") {
    QueueRig r(QueueRule::Behind);
    r.quote(1, 100, 30, 101, 30);
    r.order(2, 1, Side::Buy, 102, 10);
    REQUIRE(r.fills() == Fills{{1, 101, 10, true}});
    REQUIRE(r.sim.live_orders() == 0);
}
