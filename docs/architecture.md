# Architecture notes

This document captures the *why* behind the structure. The README covers
*what* and *how*; this is for when you're reading the code and wondering
"why like this".

## Event flow in detail

A backtest run is a single thread pumping a priority queue of events
ordered by `(timestamp, sequence)`:

1. Driver loads all market data events into the bus, each at its own
   timestamp.
2. Driver pops the next event. If it's a `TopOfBookEvent`:
   - update internal `OrderBook`,
   - call `ExchangeSimulator::on_market_data` (which may schedule fills
     for resting orders),
   - call `Strategy::on_market_data` (which may submit/cancel orders).
3. If it's a `NewOrderEvent` or `CancelOrderEvent`, dispatch to the
   simulator. The simulator schedules an ack at `ts + ack_latency_ns`
   and, for marketable orders, a fill at `ts + fill_latency_ns`.
4. If it's an `AckEvent` / `FillEvent` / `CancelAckEvent`, dispatch to
   the OMS and then notify the strategy.

The driver inserts latency at two points:
- **`accept_oms_event`**: when the OMS submits/cancels, the driver
  re-stamps the event with `ts + strategy_to_exchange_latency_ns` and
  pushes it onto the bus.
- **`accept_sim_event`**: when the simulator emits an ack/fill/cancel-ack,
  the driver re-stamps with `ts + exchange_to_strategy_latency_ns` and
  pushes it onto the bus.

This is what gives the engine its "the strategy and the exchange are at
opposite ends of a wire" feel without any threading.

## Why a `std::variant` for events

Three reasons:

1. **Closed set.** The event types are known at compile time. New event
   types are rare, and each addition deserves a review of every site that
   handles events. `std::visit` makes those sites easy to find. The dispatch is
   an `if constexpr` chain that ends in a `static_assert`, so a new variant
   member that no branch handles is a compile error. `TradeEvent` is the example: the trade-print
   reader produces it, the simulator's queue rules consume it, and the OMS never emits it.

2. **No allocation per event.** A `unique_ptr<Event>` hierarchy would
   heap-allocate every event; a variant of small structs is stored by value.
   The hot path still allocates elsewhere: the bus is a `std::priority_queue`
   over a vector, the simulator builds a vector of order ids on every
   market-data event, and each log statement builds a string stream.

3. **Type-driven dispatch reads better than virtual.** With
   `if constexpr` inside the visitor, the per-type handling code is
   right there, in one function, not scattered across overrides.

The cost is that every consumer must `std::visit`. That's a fair price
for a hot path; for cold paths (e.g., serialising events for replay) it
is negligible.

## Why integer-tick prices

Two related reasons:

1. **Equality.** Order book lookups by price are equality comparisons.
   Using `double` would either require fuzzy comparison or hidden
   rounding. Integers are exact.
2. **Cache.** Prices appear in `std::map<Price, Qty>` keys, in event
   structs, and in fill records. Keeping them as 8-byte ints rather
   than 8-byte doubles costs nothing and avoids any ambiguity at the
   API boundary.

Conversion to `double` happens only at the edges (logging, summary,
optional CSV output) where readability matters more than precision.

## Why the OMS uses a callback rather than a queue handle

The OMS doesn't know whether it's running in a backtest, a simulator-only
unit test, or against a real exchange connector. Its sole job is to
maintain order state. The mechanism for "send this event somewhere" is
a `std::function<void(const Event&)>` set at construction (or rebound
via `set_send`).

In the backtest the callback is `BacktestDriver::accept_oms_event`
which adds latency and pushes onto the bus. In a unit test the callback
is `events.push_back(e)`. In a hypothetical live mode it would be a
network connector. None of those changes touch the OMS itself.

## Why the simulator holds its own copy of the order book

Two distinct books exist:

- The driver's `OrderBook` is the strategy's view: "what does the
  market look like *to my strategy*?".
- The simulator's `books_[sym]` is the exchange's view: "what does
  the market look like for the purposes of deciding whether resting
  orders fill?".

In the current simulator they happen to receive identical input, but
keeping them separate is the right boundary. A future change — for
example, to model that the strategy sees data with extra wire latency
relative to the simulator's own state — slots in cleanly.

## Queue fill rules

With `fill_rule = queue-behind` or `queue-proportional` the simulator also
reads trade prints (`run_backtest`'s optional third argument). The driver
queues the prints before the quotes, so a print with the same timestamp as a
quote is handled first. Each resting order keeps `ahead` (displayed size in
front of it), `level_size` (displayed size at its price at the last quote) and
`traded` (printed at its price since then). A print at the order's price
reduces `ahead` and fills only what is left over, so fills can be partial. A
shrink in the displayed size that prints do not explain is a cancel: the
behind rule assumes it came from behind the order, the proportional rule
removes the order's share of it from `ahead`. `touch` and `through` keep the
`fill_on_touch` behaviour and ignore prints.

## Order-level replay (L3)

A second replay path, beside the event-bus driver, reads CME market-by-order (MBO) records and
keeps every resting order. It exists because queue position, which decides passive fills, cannot
be known from top of book.

```
Databento MBO (.dbn.zst, per UTC day)
  -> tools/mbo_export.py        one contract-day, every record, flat binary + definition sidecar
  -> market_data/MboFile        load records
  -> orderbook/L3Book           FIFO queue per price, priority keys, F -> C/M pairing, checks
  -> simulator/QueueModels      fill models for hypothetical orders:
       L1Model (the original four rules, run unchanged through ExchangeSimulator on L1 derived
       from the L3 book), L2ProbModel (depth + prints; cancel share by position or by age), L3Model
  -> apps/l3_replay             validate | cancelpos | shadow | quote (apps/l3_quote.cpp)
  -> tools/l3_study.py          all contract-days, one export at a time, results/l3/*.csv
  -> tools/l3_tables.py         results/l3/tables/*.csv for the docs and notebooks
```

- **Two clocks.** The exchange orders events by `ts_event`. The strategy sees an event at
  Databento's capture time `ts_recv` plus an optional feed delay, and its orders and cancels reach
  the exchange after an entry or cancel latency, inserted before the first record whose
  `ts_event` is later. Fill notices reach the strategy after a fill latency. The event-bus driver
  has one clock, which is why the L3 path has its own loop instead of new event types.
- **Identical inputs.** Every model sees the same records in the same order. In open-loop runs one
  strategy sends the same orders to every model; in closed-loop runs each model has its own
  strategy and inventory. The L1 feed the old rules see is checked byte for byte against the
  one `tools/mbo_feed.py` wrote from the same data (`tools/l3_study.py validate`).
- **Counterfactual fills.** A hypothetical order gets a priority key between the orders already at
  its price and those that arrive later. It fills when a historical fill hits an order behind it,
  when a fill happens at a worse price on its side, or when an opposite order rests at a price
  that crosses it. History is not changed (no market impact).
- **What is not modelled** is listed in `docs/L3_VALIDATION.md` under "What the simulator cannot know": implied liquidity,
  hidden reserve, self-match prevention, latency jitter, market impact.
- **Data handling.** Exports and order-level outputs go to `~/datasets/.../l3_work` and
  `l3_derived` and are deleted or kept outside the repo; only daily aggregates are committed.

## Why no threading

For a single-machine backtest, threading buys nothing and costs
determinism. Every interesting concurrency phenomenon in real trading
(out-of-order acks, races between cancel and fill, message reordering)
can be modelled inside the latency parameters of the deterministic
single-threaded design.

A live mode would obviously need threads (a network thread feeding the
bus, a timer thread for housekeeping). The bus interface is thread-safe
in spirit — it's a queue with stable ordering — but the current
implementation is not lock-protected. Adding that is a one-day task if
ever needed.

## Inventory-aware market making — derivation

The strategy uses a simple inventory-skew quote:

```
reservation_px = mid - inv_skew * position
target_bid     = floor(reservation_px - half_spread)
target_ask     = ceil (reservation_px + half_spread)
```

This is the simplest cousin of the Avellaneda-Stoikov formulation. The
intuition: when long, lower both quotes so the ask gets hit more easily
(reducing inventory) and the bid is unlikely to fill (avoiding adding
to inventory). When short, raise both. With `inv_skew = 0` it quotes
symmetrically around the mid when the spread is an even number of ticks.
The mid is carried in half-ticks (`OrderBook::mid2()`), so an odd spread does
not round it down; each quote is rounded outward to a whole tick at the end.

`requote_thresh` is the tick distance the target must move before we
cancel-and-replace; it dampens churn from noise that doesn't matter.

`max_position` clamps both sides: if a fill would push us past the
limit on a side, that side is suppressed for this tick. The risk
manager enforces this independently as a defence in depth.

## Risk: belt and braces

The strategy does its own clamp on `max_position`. The risk manager
also enforces the same limit. Both checks should agree, but if they
ever disagree the risk manager wins — a bug in the strategy can't
breach the limit, only cause it to refuse to quote.

The kill switch is one-directional (trip → block) by design. Reset is
an explicit operator action, not an automatic recovery. The drawdown
trigger uses peak equity as the watermark, computed as
`realized_pnl + unrealized_pnl_at_last_mark`.

## What's deliberately not here

- **Order types beyond limit.** Stop, IOC, FOK, peg are not modelled.
- **Self-trade prevention.** Single strategy means we never quote
  against ourselves; with multiple strategies this would matter.
- **Position-level PnL across symbols.** Current PnL is per-symbol; a
  portfolio aggregator could be added in the driver.
- **Persistent state.** Every backtest starts flat. There's no
  serialization of state across runs.

These are all reasonable next steps; none of them require restructuring
what's already here.

## Components and how events flow

```
                    ┌──────────────────┐
                    │  CSV feed reader │
                    └────────┬─────────┘
                             │ TopOfBookEvent
                             ▼
┌────────────┐   md   ┌────────────────┐   new/cancel    ┌──────────┐
│  Strategy  │◀──────│  BacktestDriver │────────────────▶│   OMS    │
│ (MarketMkr)│       │   (event loop)  │                 └────┬─────┘
└─────┬──────┘       │  + EventBus     │                      │
      │ submit/cancel│                 │◀─── ack/fill ────────┤
      ▼              │                 │                      ▼
   ┌──────┐          │                 │              ┌───────────────┐
   │ Risk │◀─────────┤                 │              │   Exchange    │
   └──────┘          └────────┬────────┘              │   Simulator   │
                              │ apply_top             └───────────────┘
                              ▼
                       ┌─────────────┐
                       │  OrderBook  │
                       └─────────────┘
```

The driver pumps the queue and hands each event to the right component. The OMS emits
`NewOrderEvent` and `CancelOrderEvent`, which the driver reschedules with the strategy-to-exchange
latency; the simulator emits `AckEvent` and `FillEvent`, which the driver reschedules with the
exchange-to-strategy latency. Events are a `std::variant` rather than a class hierarchy: the set
of event types is closed and known at compile time, so `std::visit` gives better cache locality
and explicit handling at every call site.

| Folder        | Responsibility                                                   |
|---------------|------------------------------------------------------------------|
| `core/`       | Numeric types (tick-int prices), event variant, bus, logger      |
| `market_data/`| CSV feed reader and symbol interning                             |
| `orderbook/`  | Top-of-book + depth book (std::map for clarity)                  |
| `execution/`  | OMS: order state machine, fill handling, position tracking       |
| `risk/`       | Pre-trade checks (max position/order/open qty), kill switch, drawdown |
| `simulator/`  | Exchange simulator: ack latency, marketable fills, passive fills |
| `strategy/`   | Base interface + inventory-aware market maker                    |
| `backtest/`   | Driver, PnL/inventory time series, trade blotter                 |
| `apps/`       | `run_backtest` CLI                                               |
| `tests/`      | Catch2 unit tests for the order book, OMS, risk, simulator and strategy |

## Single-day console output (ESZ6, 16 October 2026)

From the engine as first published, with the mid rounded down to a whole tick
(`results/es_20261016_touch_console.txt`); with the mid in half-ticks the same day under touch
loses US$24,125 (README).

```
# loaded 8406677 md events for symbol ESZ6

=== Backtest summary ===
symbol              : ESZ6
md events           : 8406677
orders submitted    : 556508
fills               : 77
ending position     : 10
last mid (ticks)    : 30812
realized PnL        : 622.5000  (2490.0000 ticks)
unrealized PnL      : -20.0000  (-80.0000 ticks)
total PnL           : 602.5000  (2410.0000 ticks)
max drawdown        : 552.5000  (2210.0000 ticks)
kill switch tripped : no
```

PnL is in ticks times contracts (the first figure is ticks times `tick_size`, that is index
points times contracts). At US$12.50 a tick, total PnL is about US$30,100 and the max drawdown
about US$27,600. The run took about 14 seconds on a Mac (Release build). The second engine with the
touch rule gives the same summary and a byte-identical fill blotter.


## Configuration

`data/default.ini` is a flat key=value file. Notable knobs:

```ini
# Latency model (nanoseconds)
strategy_to_exchange_latency_ns = 100000
exchange_to_strategy_latency_ns = 100000
ack_latency_ns                  = 50000
fill_latency_ns                 = 50000

# Passive fill rule (see Limitations)
fill_on_touch = true

# Risk
max_position       = 200
max_order_size     = 100
max_open_qty       = 500
max_drawdown_ticks = 1e12

# Strategy
half_spread_ticks = 2
min_spread_ticks  = 1
quote_size        = 10
inv_skew          = 0.05
requote_thresh    = 1
```

## Test coverage

Test coverage includes order book updates, OMS state transitions and PnL attribution, risk gate
rejections (max position/order/open qty/drawdown, kill switch), simulator fill rules under both
passive-fill modes, and strategy behaviour (no quotes on crossed or one-sided books, symmetric
quoting, inventory skew direction, max-position side suppression, and cancel-timestamp
propagation on both `cancel_all()` routes). Also covered: the event bus (timestamp order,
insertion order on ties), the config reader, the CSV feed and trade-print readers, the backtest
driver (two runs of one feed give identical results, and the ending position equals the sum of
signed fills), the two queue fill rules (one test per scenario of the second engine's tests), and
quotes that sit the same number of ticks from the touch on a one-tick spread.

## Limitations and assumptions

This is an educational prototype. Its limits:

1. Top of book only in the event-bus driver (the L3 replay above keeps the whole book). The feed format is `(bid_px, bid_sz, ask_px, ask_sz)`. Depth and hidden
   liquidity are not modelled; queue position is estimated (see 7). The `OrderBook` class supports `apply_level()` for L2
   updates, so plugging in a real L2 feed is mechanical, but the simulator uses only the top of
   book.
2. Trade prints are used only by the two queue fill rules. `tools/databento_feed.py --trades-out`
   writes them and `run_backtest` takes them as a third argument.
3. Passive fill model. Two settings. `fill_on_touch = true` (default): a resting buy at p fills
   when `best_ask ≤ p`, realistic for an order improving the visible book and optimistic for an
   order at the touch. `fill_on_touch = false`: strict trade-through (`best_ask < p`),
   conservative. On a top-of-book feed without prints, both rules under-fill a market maker that
   quotes inside the visible market, because the strategy will typically cancel and requote as
   the mid moves before the market catches up to the old quote. This is why so few quotes fill on
   the ES run (77 from 556,508 orders): the only way the simulated market maker gets filled is
   when the market trades to or through an old quote it hasn't yet cancelled, which is adverse
   selection by definition.
4. Latency is fixed. Real latency has jitter, queueing, and outliers. The model here adds a
   constant offset on each leg.
5. Single-threaded, single-symbol. The OMS, risk and book are already keyed by `SymbolId`, so
   multi-symbol is a small change; the strategy and runner assume one.
6. No fees in the event-bus driver, no rebates, no borrow or funding. The L3 study applies fees
   per contract afterwards (`tools/l3_tables.py`, `results/l3/FEES.md`).
7. Queue position is estimated from top-of-book sizes and trade prints in the event-bus driver,
   not tracked from the full order book (the L3 replay tracks it): an order joining the best price queues behind the size displayed there, and cancels
   are assigned either all behind it (`queue-behind`) or spread evenly (`queue-proportional`).
8. This is not a low-latency system. The hot path uses `std::map`, `std::unordered_map`, and
   `std::variant`, which is fine for a backtest but not for a real trading loop. The data
   structures would need replacing for production.
9. One instrument, 10 contracts a quote, no fees.

## Future work

Roughly in order of value for effort:

1. Multiple strategies and symbols. The driver already keys everything by `SymbolId`; mostly a
   matter of registering N strategies.
2. Latency jitter. Replace constant latency with a `std::function<Timestamp()>` distribution.
3. Real feed plug-in. Replace `CsvFeedReader` with a Databento or LOBSTER reader; the rest of the
   pipeline doesn't change.
4. Better data structures on the hot path. Replace `std::map` with tick-indexed arrays; replace
   `std::variant` dispatch with a function table if profiling shows it matters.
5. More strategies. Stoikov-style optimal market making, simple stat-arb, momentum execution.

## Repository layout

```
.
├── .gitignore
├── CMakeLists.txt
├── LICENSE
├── README.md
├── analytics/
│   └── markouts.py                 # fill markouts
├── apps/
│   ├── l3_quote.cpp                # MBO replay: quoting experiments (two clocks, fees, markouts)
│   ├── l3_replay.cpp               # MBO replay: validate, cancel positions, shadow test
│   └── run_backtest.cpp            # CLI entry point
├── backtest/
│   ├── BacktestDriver.cpp          # event loop, PnL series, blotter
│   └── BacktestDriver.hpp
├── core/
│   ├── Config.hpp                  # flat key=value .ini reader
│   ├── EventBus.hpp                # timestamp-ordered priority queue
│   ├── Events.cpp
│   ├── Events.hpp                  # std::variant event set
│   ├── Logger.hpp
│   └── Types.hpp                   # tick-int prices, ids, timestamps
├── data/
│   ├── default.ini                 # baseline config
│   ├── aggressive.ini              # quoting variants: wider, tighter, more or less patient
│   ├── patient.ini
│   ├── short_patient.ini
│   ├── v_patient.ini
│   ├── tight.ini
│   ├── wide.ini
│   ├── debug.ini                   # trace-level logging
│   └── es.ini                      # CME ES (0.25 tick)
├── docs/
│   ├── architecture.md             # extended design notes
│   ├── L3_VALIDATION.md            # what the order-level replay was checked against
│   ├── RESEARCH_LOG.md             # beliefs before and after each experiment
│   └── pnl_es.png                  # PnL chart from the ES run
├── execution/
│   ├── OMS.cpp                     # order state machine, position, PnL
│   └── OMS.hpp
├── market_data/
│   ├── CsvFeedReader.cpp           # CSV reader, symbol interning
│   ├── CsvFeedReader.hpp
│   ├── MboFile.cpp                 # market-by-order records exported by tools/mbo_export.py
│   └── MboFile.hpp
├── notebooks/
│   └── site_figures.ipynb          # charts for the project page
├── ocaml/                          # second engine: matching engine, queue-aware replay
├── orderbook/
│   ├── L3Book.cpp                  # order-level FIFO book rebuilt from MBO
│   ├── L3Book.hpp
│   ├── OrderBook.cpp               # top of book + depth
│   └── OrderBook.hpp
├── results/                        # 21-session and quoting-rule tables (csv), quoting/PREREG.md, l3/ (L3 study)
├── risk/
│   ├── RiskManager.cpp             # pre-trade gate, kill switch
│   └── RiskManager.hpp
├── simulator/
│   ├── ExchangeSimulator.cpp       # ack latency, fill rules
│   ├── ExchangeSimulator.hpp
│   ├── QueueModels.cpp             # L1, L2 and L3 fill models for the MBO replay
│   └── QueueModels.hpp
├── strategy/
│   ├── MarketMaker.cpp             # inventory-aware market maker
│   ├── MarketMaker.hpp
│   ├── Quoter.hpp                  # quote rule of the L3 study (four families)
│   └── Strategy.hpp                # base interface
├── tests/
│   ├── temp_file.hpp               # temporary file helper for the tests
│   ├── test_backtest.cpp
│   ├── test_config.cpp
│   ├── test_event_bus.cpp
│   ├── test_feed_reader.cpp
│   ├── test_l3.cpp                 # L3 book, fill models, quote rule
│   ├── test_l3_claims.py           # every number in the L3 docs has a source
│   ├── test_l3_replay.py           # deterministic replay on a synthetic MBO stream
│   ├── test_main.cpp               # Catch2 main
│   ├── test_oms.cpp
│   ├── test_orderbook.cpp
│   ├── test_risk.cpp
│   ├── test_simulator.cpp
│   └── test_strategy.cpp
├── third_party/
│   └── catch.hpp                   # vendored single-header Catch2 v2.13.10
└── tools/
    ├── bench_replay.sh             # replay timing on seeded feeds of increasing size
    ├── databento_feed.py           # Databento ES pull -> data/es_feed.csv (+ trade prints)
    ├── fx_day_labels.py            # 6E/6J day labels: event, stressed, thin
    ├── generate_feed.py            # seeded random-walk feed
    ├── generate_oscillating_feed.py  # seeded sine-wave feed
    ├── generate_stable_feed.py     # seeded feed with a stable mid and wide spread
    ├── es_mbo_cost.py              # price (not buy) ES MBO for the 21 sessions
    ├── l3_study.py                 # L3 experiments over all 6E/6J contract-days
    ├── l3_tables.py                # summary tables of the L3 study
    ├── mbo_export.py               # one contract-day of MBO -> flat binary for the replay
    ├── mbo_feed.py                 # 6E/6J order-book (MBO) data -> top-of-book and trade feeds
    ├── multiday.py                 # the four fill rules over a range of sessions
    ├── plot_pnl.py                 # pnl.csv -> chart
    ├── quoting_study.py            # grid and test of the microprice quoting rule
    └── replay_export.py            # event-by-event slices for the interactive notebooks
```
