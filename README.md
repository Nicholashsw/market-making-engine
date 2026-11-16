# market-making-engine

A market maker earns the gap between the price it buys at and the price it sells at, if it can
avoid being run over by the market. This is a small C++20 engine that simulates one: it replays
real exchange data, quotes on both sides, and measures how much of the result depends on
assumptions about when orders get filled.

It is an educational implementation of the parts a trading system has (order book, order
management, risk checks, exchange simulator, replay backtest), with realistic boundaries between
modules. It is not a production high-frequency system. It is small enough to read in a sitting
and can be extended (more strategies, deeper book, real feed plug-ins) without rewriting the core.

## What I built

- An event-driven backtest in C++20: every event goes through one timestamp-ordered queue
  (`EventBus`), so a run is fully deterministic for a given input.
- An order management system (OMS) with an order state machine, fill handling and position
  tracking; a pre-trade risk gate with a kill switch; an exchange simulator with fixed latencies.
- An inventory-aware market-making strategy: it quotes around the mid price and leans its quotes
  away from the side that would add to its position.
- Python tools that pull CME data from Databento, run many sessions, and measure markouts.
- A second implementation of the replay, used to cross-check the C++ engine fill for fill and to
  add two fill rules based on queue position (see "Second engine" below).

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

## Data

CME E-mini S&P 500 futures (ES) top of book and trade prints from
[Databento](https://databento.com) (GLBX.MDP3 `mbp-1`), regular hours 13:30 to 20:00 UTC. Market
data is licensed, so the feed is not in the repo. The feed files behind the results below were
not kept, so the single-day section cannot be regenerated without pulling the data again; the
multi-day tables are saved in `results/`.

## Method

- Top of book means the best bid and best offer and their sizes. The strategy quotes two ticks
  either side of an inventory-skewed mid and requotes when its target moves by a tick. A tick is
  the smallest price step; one ES tick is 0.25 index points, US$12.50 per contract.
- The fill rule decides when a resting order counts as filled. Under `touch` (the C++ default) a
  resting buy fills when the best offer reaches its price, as if it were first in the queue.
  Under `through` the market has to trade past the price. The two queue rules fill an order only
  once the volume ahead of it has traded, using the exchange's trade prints: `queue-behind`
  assumes every cancel came from behind the order, `queue-proportional` spreads cancels evenly.
- A markout is the profit on a fill measured a short time later: side times (mid at fill time
  plus the horizon, minus the fill price), in ticks. A negative markout means the market kept
  moving against the fill, which is adverse selection.
- Each day starts flat. Daily P&L is regressed on ES's open-to-close move to separate direction
  from spread capture.

## Main result

One day: ESZ6 (the front month) on Friday 16 October 2026. The pull cost US$1.19 and gave
8,907,105 `mbp-1` records, of which 8,406,677 change the top of book, and 500,392 trade prints.
These counts, the order count and the run times below were read off the console at the time.
With `data/es.ini`:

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
about US$27,600. The run took about 18 minutes on an 8 GB laptop. The second engine with the
touch rule gives the same summary and a byte-identical fill blotter in 11 seconds.

![PnL on ESZ6, 16 Oct 2026](docs/pnl_es.png)

The same day and config under each fill rule, with the trade prints. Markouts are mean ticks per
fill (`analytics/markouts.py`).

| Fill rule | Fills | Contracts | Total PnL | Max drawdown | 0 ms | 1 s | 1 m | 5 m |
|---|---|---|---|---|---|---|---|---|
| `touch` (the C++ default) | 77 | 770 | US$30,125 | US$27,625 | -0.94 | -0.33 | -1.53 | +1.16 |
| `through` | 31 | 310 | -US$13,375 | US$37,250 | -1.84 | -1.08 | -1.82 | -4.66 |
| `queue-proportional` | 117 | 1,112 | -US$4,663 | US$29,325 | +1.33 | -0.64 | -1.33 | -0.56 |
| `queue-behind` | 118 | 1,112 | -US$4,663 | US$29,325 | +1.31 | -0.62 | -1.71 | -0.53 |

The queue rules count partial fills separately, so they show more fills than the touch rule.

Twenty-one sessions. The same config and the four rules on every regular session from 18
September to 16 October 2026 (21 sessions: Columbus Day traded normally), each day starting flat.
Databento's estimate for the 21 pulls was US$15.69. `tools/multiday.py` reproduces this from the
feeds. It runs the four rules through the second engine, because the C++ engine implements only
touch and through. The per-day figures are in `results/multiday_summary.csv`, with ES's
open-to-close change in points.

| Fill rule | Mean daily PnL | Median | Days positive | t (mean) | Per point of ES move (t) | Flat-day PnL (t) | R² |
|---|---|---|---|---|---|---|---|
| `touch` | -US$7,310 | -US$6,375 | 7 of 21 | -1.28 | -US$499 (-5.11) | -US$8,074 (-2.12) | 0.58 |
| `through` | -US$9,780 | -US$5,125 | 8 of 21 | -1.63 | -US$253 (-1.72) | -US$10,166 (-1.78) | 0.13 |
| `queue-proportional` | -US$4,451 | -US$4,662 | 9 of 21 | -0.84 | -US$369 (-3.33) | -US$5,016 (-1.16) | 0.37 |
| `queue-behind` | -US$5,055 | -US$4,375 | 9 of 21 | -1.00 | -US$334 (-3.06) | -US$5,565 (-1.31) | 0.33 |

The t (mean) column is the average daily PnL divided by its standard error; values beyond about
2 are unlikely from chance alone. The last three columns are the OLS of daily PnL on ES's
open-to-close change: the slope is US$ per index point, the intercept the PnL on a flat day, and
R² the share of the day-to-day variation the move explains. Every rule loses money on average,
and none significantly.

## What didn't work

- Most of the day-to-day swing is direction, and the cause is a rounding bias in the strategy.
  `OrderBook::mid()` divides in whole ticks, so with ES's one-tick spread the mid rounds down onto
  the best bid. With no position the offer then rests one tick behind the best offer and the bid
  two ticks behind the best bid, and the two sides balance only once the strategy is short one
  quote (10 contracts). A standing short of 10 contracts earns -US$500 per index point, which is
  the touch-rule slope (-US$499); the move explains 58% of the variance. The second engine copies
  the same rounding, so every table here carries it.
- 16 October, the single day above, was the sample's largest fall (ES -99.75), so its gain was the
  luckiest case, not a typical one. ES fell about 100 points that day and the strategy was net
  short for most of it (see the position panel); on a day that rallied the same way, the result
  would likely flip.
- The touch rule's gain does not survive queue position. With orders filled only once the volume
  ahead of them has traded, the same quotes lose about US$4,700. The touch fills start out under
  water (a 0 ms markout of -0.94 ticks): the order fills only after the market has already reached
  its price.
- It requotes far too often: 556,508 orders for 77 fills, because it requotes on nearly every
  top-of-book change. A real exchange's messaging limits would not allow that.
- A better quoting rule was worse. The second engine has a second quoting rule next to the
  baseline (`--micro K,LIMIT,THETA`, or `quoting = micro` in an ini): fair value is the
  microprice (the mid weighted by the sizes on each side), quotes join the touch and move only
  when fair value has moved a tick, both quotes step k ticks away from the side that adds exposure
  per 10 contracts held with a hard limit of L contracts, and the side the book leans against is
  pulled when imbalance passes θ. The test plan was written in `results/quoting/PREREG.md` before
  the rule was first run (the public history holds the plan and the results in one commit, so it
  cannot show that order): 27 combinations of k, L and θ tuned on the first 10 sessions (18
  September to 1 October) by mean daily PnL under queue-behind, then run once on the last 11 (2 to
  16 October). `tools/quoting_study.py` reproduces it from the cached feeds. Every one of the 27
  combinations lost money in training; the least bad was the most restrictive, k 0, L 10, θ 0.3
  (`results/quoting/grid.csv`). On the 11 test sessions:

| Quoting | Fill rule | Mean daily PnL | Median | t | Days positive | Markout 0 ms / 1 s / 1 m / 5 m | Per point of ES move (t) | Flat-day PnL (t) | R² |
|---|---|---|---|---|---|---|---|---|---|
| Baseline | `touch` | -US$5,239 | -US$6,375 | -0.59 | 4 of 11 | -1.28 / -0.66 / -1.05 / +0.04 | -US$462 (-2.86) | -US$5,927 (-0.87) | 0.48 |
| Baseline | `through` | -US$7,295 | US$1,875 | -0.70 | 6 of 11 | -2.26 / -1.18 / -1.63 / -1.68 | -US$177 (-0.70) | -US$7,558 (-0.71) | 0.05 |
| Baseline | `queue-proportional` | -US$4,132 | -US$6,200 | -0.69 | 4 of 11 | +1.25 / -0.15 / +0.14 / +0.20 | -US$211 (-1.60) | -US$4,446 (-0.80) | 0.22 |
| Baseline | `queue-behind` | -US$5,003 | -US$4,662 | -0.95 | 4 of 11 | +1.25 / -0.13 / +0.20 / +0.37 | -US$165 (-1.38) | -US$5,249 (-1.04) | 0.18 |
| New (k 0, L 10, θ 0.3) | `touch` | -US$92,227 | -US$80,000 | -4.87 | 1 of 11 | -0.52 / -0.23 / -0.23 / -0.25 | US$480 (1.08) | -US$91,513 (-4.87) | 0.11 |
| New (k 0, L 10, θ 0.3) | `through` | -US$19,352 | -US$11,875 | -3.23 | 2 of 11 | -1.57 / -1.22 / -1.37 / -0.74 | US$195 (1.45) | -US$19,062 (-3.35) | 0.19 |
| New (k 0, L 10, θ 0.3) | `queue-proportional` | -US$68,488 | -US$55,800 | -5.17 | 0 of 11 | -0.33 / -0.18 / -0.17 / -0.21 | US$436 (1.47) | -US$67,838 (-5.40) | 0.19 |
| New (k 0, L 10, θ 0.3) | `queue-behind` | -US$70,928 | -US$56,550 | -4.87 | 0 of 11 | -0.36 / -0.20 / -0.20 / -0.22 | US$514 (1.60) | -US$70,164 (-5.18) | 0.22 |

  Markouts are mean ticks per fill. Joining the touch with 10 contracts trades about 26,000
  contracts a day under queue-behind against about 900 for the baseline, and its fills lose about
  0.2 ticks within a second and keep it: when an order at the touch fills from the queue, the
  price is usually about to move through it. That loss times the volume is the whole result
  (about -US$69,000 a day implied by the 5-minute markout and -US$64,000 by the 1-second one,
  against -US$70,900 measured). The baseline quotes behind the touch, fills rarely, and its fills
  keep their edge at 1 minute and 5 minutes. With 47 tests counted the Bonferroni bar is |t| >
  4.55; the new rule's losses against the baseline clear it under the two queue rules (t of the
  daily difference -4.77 and -4.87), so the result is not noise. The new rule does not beat the
  baseline's markouts, so it was not ported to C++, and `crosscheck.sh` is unchanged.

## What I learned

<!-- TODO Nick: three bullets in your own words. -->

- 
- 
- 

## How to run

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
./build/unit_tests           # 32 cases, 131 assertions; (cd build && ctest) does the same
```

Requirements: a C++20 compiler (g++ 11+ or clang++ 13+), CMake 3.16+, a POSIX shell (macOS or
Linux). The build produces `build/run_backtest` (the CLI), `build/unit_tests` (the Catch2 test
binary) and `build/libmm_engine_core.a` (the engine library).

To run on real data, pull a day with your own Databento key (one day costs about US$1.20):

```bash
pip install databento numpy pandas matplotlib
export DATABENTO_API_KEY=...
python3 tools/databento_feed.py --date 2026-10-16 --symbol ESZ6
./build/run_backtest data/es.ini data/es_feed.csv
python3 tools/plot_pnl.py pnl.csv --out docs/pnl_es.png \
    --title "ESZ6, 16 Oct 2026, regular hours" --tick-size 0.25 --tick-value 12.5
```

`tools/databento_feed.py` pulls GLBX.MDP3 `mbp-1` for one contract over regular hours (13:30 to
20:00 UTC), prints the Databento cost first and stops if it is over US$10. It writes
`data/es_feed.csv` in the engine's format (`ts_ns,symbol,bid_px,bid_sz,ask_px,ask_sz`, prices in
0.25 ticks), one row per top-of-book change, skipping rows with a missing or crossed side. Without
`--date` it takes the last weekday before today. `data/es.ini` is `data/default.ini` with
`tick_size = 0.25`. Optional outputs (configured in the `.ini`): a PnL/inventory time series
(`pnl.csv`) and a trade blotter (`trades.csv`).

Test coverage includes order book updates, OMS state transitions and PnL attribution, risk gate
rejections (max position/order/open qty/drawdown, kill switch), simulator fill rules under both
passive-fill modes, and strategy behaviour (no quotes on crossed or one-sided books, symmetric
quoting, inventory skew direction, max-position side suppression, and cancel-timestamp
propagation on both `cancel_all()` routes).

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

## Second engine

`ocaml/` is a second implementation of the backtest. With the C++ fill rules it reproduces
`run_backtest`'s fill blotter byte for byte (`ocaml/crosscheck.sh`: every config in `data/` except
`debug.ini`, three feeds each), and it adds the two queue fill rules. It also contains a
price-time matching engine tested against a naive reference book. See
[ocaml/README.md](ocaml/README.md). `analytics/markouts.py` measures each fill's markout from 0 ms
to 5 minutes; run it on blotters from different fill rules to see how much of the touch rule's
PnL is adverse selection:

```bash
python3 analytics/markouts.py --feed data/es_feed.csv --fills trades.csv
```

## Limitations and assumptions

This is an educational prototype. Its limits:

1. Top of book only. The feed format is `(bid_px, bid_sz, ask_px, ask_sz)`. Depth, queue position,
   and hidden liquidity are not modelled. The `OrderBook` class supports `apply_level()` for L2
   updates, so plugging in a real L2 feed is mechanical, but the simulator uses only the top of
   book.
2. No trade prints in the C++ engine. A real exchange feed includes prints showing incoming
   aggressors. The C++ simulator infers fills from quote movement. `tools/databento_feed.py
   --trades-out` writes the prints, and the second engine uses them.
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
6. No fees, no rebates, no borrow or funding. PnL is purely price difference on filled quantity.
   A fee model would go in `OMS::on_fill`.
7. No queue-position model in the C++ engine. A real market maker's edge depends heavily on how
   far back in the queue it is at each price level. The C++ simulator assumes infinite liquidity
   at the limit price (full fill on touch, no partials). The second engine replays the same
   strategy with queue position tracked from trade prints and partial fills.
8. This is not a low-latency system. The hot path uses `std::map`, `std::unordered_map`, and
   `std::variant`, which is fine for a backtest but not for a real trading loop. The data
   structures would need replacing for production.
9. One instrument, 10 contracts a quote, no fees.

## Future work

Roughly in order of value for effort:

1. Queue-aware fills in C++. Port the two queue rules from `ocaml/lib/exchange.ml` into
   `ExchangeSimulator`, fed by `TradeEvent`s.
2. Multiple strategies and symbols. The driver already keys everything by `SymbolId`; mostly a
   matter of registering N strategies.
3. Latency jitter. Replace constant latency with a `std::function<Timestamp()>` distribution.
4. Linear-time risk checks. `RiskManager::check_new_order` scans every order the OMS has ever
   seen, which makes a full session quadratic; the second engine's OMS keeps live orders in their
   own table and runs about a hundred times faster on the same feed.
5. Real feed plug-in. Replace `CsvFeedReader` with a Databento or LOBSTER reader; the rest of the
   pipeline doesn't change.
6. Better data structures on the hot path. Replace `std::map` with tick-indexed arrays; replace
   `std::variant` dispatch with a function table if profiling shows it matters.
7. More strategies. Stoikov-style optimal market making, simple stat-arb, momentum execution.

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
│   └── pnl_es.png                  # PnL chart from the ES run
├── execution/
│   ├── OMS.cpp                     # order state machine, position, PnL
│   └── OMS.hpp
├── market_data/
│   ├── CsvFeedReader.cpp           # CSV reader, symbol interning
│   └── CsvFeedReader.hpp
├── notebooks/
│   └── site_figures.ipynb          # charts for the project page
├── ocaml/                          # second engine: matching engine, queue-aware replay
├── orderbook/
│   ├── OrderBook.cpp               # top of book + depth
│   └── OrderBook.hpp
├── results/                        # 21-session and quoting-rule tables (csv), quoting/PREREG.md
├── risk/
│   ├── RiskManager.cpp             # pre-trade gate, kill switch
│   └── RiskManager.hpp
├── simulator/
│   ├── ExchangeSimulator.cpp       # ack latency, fill rules
│   └── ExchangeSimulator.hpp
├── strategy/
│   ├── MarketMaker.cpp             # inventory-aware market maker
│   ├── MarketMaker.hpp
│   └── Strategy.hpp                # base interface
├── tests/
│   ├── test_main.cpp               # Catch2 main
│   ├── test_oms.cpp
│   ├── test_orderbook.cpp
│   ├── test_risk.cpp
│   ├── test_simulator.cpp
│   └── test_strategy.cpp
├── third_party/
│   └── catch.hpp                   # vendored single-header Catch2 v2.13.10
└── tools/
    ├── databento_feed.py           # Databento ES pull -> data/es_feed.csv (+ trade prints)
    ├── multiday.py                 # the four fill rules over a range of sessions
    ├── plot_pnl.py                 # pnl.csv -> chart
    └── quoting_study.py            # grid and test of the microprice quoting rule
```

## Third-party

`third_party/catch.hpp` is the vendored single-header
[Catch2](https://github.com/catchorg/Catch2) v2.13.10 test framework, used unmodified under the
Boost Software License 1.0. Everything else in this repository is covered by
[`LICENSE`](LICENSE) (MIT).
