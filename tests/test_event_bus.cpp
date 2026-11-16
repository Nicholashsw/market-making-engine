#include "catch.hpp"
#include "../core/EventBus.hpp"

using namespace lmm;

namespace {
Event fill_with_id(OrderId id) { return FillEvent{id, 0, 100, 1, true}; }
OrderId id_of(const Event& e) { return std::get<FillEvent>(e).id; }
}

TEST_CASE("event bus pops in timestamp order", "[bus]") {
    EventBus bus;
    bus.push(300, fill_with_id(3));
    bus.push(100, fill_with_id(1));
    bus.push(200, fill_with_id(2));
    REQUIRE(bus.size() == 3);
    REQUIRE(bus.peek_ts() == 100);

    auto [t1, e1] = bus.pop();
    auto [t2, e2] = bus.pop();
    auto [t3, e3] = bus.pop();
    REQUIRE(t1 == 100); REQUIRE(id_of(e1) == 1);
    REQUIRE(t2 == 200); REQUIRE(id_of(e2) == 2);
    REQUIRE(t3 == 300); REQUIRE(id_of(e3) == 3);
    REQUIRE(bus.empty());
}

TEST_CASE("event bus keeps insertion order for equal timestamps", "[bus]") {
    EventBus bus;
    for (OrderId id = 1; id <= 5; ++id) bus.push(500, fill_with_id(id));
    bus.push(400, fill_with_id(99));

    REQUIRE(id_of(bus.pop().second) == 99);
    for (OrderId id = 1; id <= 5; ++id) REQUIRE(id_of(bus.pop().second) == id);
    REQUIRE(bus.empty());
}
