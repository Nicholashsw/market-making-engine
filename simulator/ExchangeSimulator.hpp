#pragma once

// Exchange simulator.
//
// Consumes NewOrderEvent / CancelOrderEvent from the strategy side and emits
// AckEvent / FillEvent / CancelAckEvent back. Fill logic is deliberately
// simple and clearly documented so assumptions are visible:
//
//   1. Orders are acked after a fixed ack_latency_ns (symmetric for new /
//      cancel).
//   2. A resting limit order fills against the top of book. With
//      fill_on_touch = true (the default), for each TopOfBookEvent:
//        - every resting BUY at px >= best_ask fills at its own limit px,
//        - every resting SELL at px <= best_bid fills at its own limit px.
//      With fill_on_touch = false the inequalities are strict, so an order
//      fills only when the market trades through its price.
//   3. Queue priority is not modelled. On a touch the order is treated as
//      first in the queue, which is optimistic for a market maker.
//   4. Fills are for the full remaining qty. There are no partial fills,
//      except under the queue rules below.
//   5. Marketable orders (crossing the book at submit time) are filled
//      immediately at the resting price of the opposite side.
//
// Queue rules (SimulatorConfig::queue). Instead of rule 2 and 3, each resting
// order tracks how much displayed size is ahead of it and trade prints are
// used as well as the top of book:
//   - An order joining the best price queues behind the size displayed there.
//     An order priced inside the spread is alone at its price. An order behind
//     the best has no known position until its price becomes the best, when
//     it is placed behind everything displayed.
//   - A print at the order's price consumes the queue ahead first; only the
//     part of the print that reaches the order fills it, so fills can be
//     partial.
//   - A print or an opposite best strictly through the order's price fills it
//     outright, and an opposite best at its price fills it once nothing is
//     ahead.
//   - When the displayed size at the order's price falls by more than was
//     printed there, the difference was cancelled. QueueBehind assumes it all
//     came from behind the order. QueueProportional spreads it evenly over
//     the queue, so the share ahead of the order falls in proportion.
//   - If the order's price is no longer on the book on its side, everything
//     ahead of it has gone and it is first.
//
// These are simplifications. A serious simulator would model queue
// position, hidden liquidity, exchange fees, latency jitter, cancel-reject
// races, and self-trade prevention.

#include "../core/Types.hpp"
#include "../core/Events.hpp"
#include "../core/EventBus.hpp"
#include "../orderbook/OrderBook.hpp"
#include <map>
#include <optional>
#include <unordered_map>
#include <vector>
#include <functional>

namespace lmm {

enum class QueueRule { None, Behind, Proportional };

struct SimulatorConfig {
    Timestamp ack_latency_ns   = 50'000;   // 50 microseconds
    Timestamp fill_latency_ns  = 50'000;
    bool      allow_marketable = true;
    // Passive-fill rule for resting orders.
    //  - true  (default): "fill on touch" — a resting BUY at p fills when
    //                     best_ask <= p; a resting SELL at p fills when
    //                     best_bid >= p. Realistic for an order that
    //                     improves the visible book (queue-priority winner).
    //                     Optimistic for an order sitting at the touch.
    //  - false: "trade through only" — strict inequality. Conservative;
    //                     resting orders only fill when the market clearly
    //                     prints through them.
    bool      fill_on_touch    = true;
    // Anything but None replaces fill_on_touch with a queue-position rule.
    QueueRule queue            = QueueRule::None;
};

class ExchangeSimulator {
public:
    using EmitFn = std::function<void(Timestamp, Event)>;

    ExchangeSimulator(SimulatorConfig cfg, EmitFn emit)
        : cfg_(cfg), emit_(std::move(emit)) {}

    // Called when the strategy / OMS has submitted a new order. Schedules
    // an ack, and if the order is marketable, also schedules an immediate
    // fill.
    void on_new_order(const NewOrderEvent& e);
    void on_cancel_order(const CancelOrderEvent& e);

    // Called on every market data update. Advances the reference book and
    // fills any resting orders that are now through the market.
    void on_market_data(const TopOfBookEvent& md);

    // Called on every trade print. Only the queue rules use it.
    void on_trade(const TradeEvent& tr);

    std::size_t live_orders() const { return resting_.size(); }
    bool is_live(OrderId id) const { return resting_.count(id) > 0; }
    // The queue rules' estimate of the size ahead of a resting order (empty when unknown or
    // when the rule does not track a queue).
    std::optional<Qty> queue_ahead(OrderId id) const {
        auto it = resting_.find(id);
        return it == resting_.end() ? std::nullopt : it->second.ahead;
    }

private:
    struct Resting {
        NewOrderEvent ev;
        Qty leaves;
        std::optional<Qty> ahead{};      // empty: behind the best, position unknown
        std::optional<Qty> level_size{}; // displayed size at our price at the last quote
        Qty traded = 0;                 // printed at our price since that quote
    };

    void maybe_fill_against_book(Resting& r, Timestamp ts);
    void queue_rule(Resting& r, Timestamp ts);
    void fill(Resting& r, Qty qty, Timestamp ts);
    void emit_fill(const Resting& r, Price px, Qty qty, Timestamp ts, bool is_final);

    SimulatorConfig cfg_;
    EmitFn emit_;
    std::unordered_map<SymbolId, OrderBook> books_;
    std::map<OrderId, Resting>              resting_;   // ordered by id
};

} // namespace lmm
