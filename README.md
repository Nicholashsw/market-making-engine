# market-making-engine

A market maker earns the gap between the price it buys at and the price it sells at, if it can
avoid being run over by the market. This is a small C++20 engine that simulates one: it replays
real exchange data, quotes on both sides, and measures how much of the result depends on
assumptions about when orders get filled.

It is an educational implementation, small enough to read in a sitting, not a production
high-frequency system. Design notes, the module map, configuration, limitations and future work
are in [docs/architecture.md](docs/architecture.md).

## What I built

- An event-driven backtest in C++20: order book, order management system (OMS), pre-trade risk
  gate with a kill switch, exchange simulator with fixed latencies, and a replay driver. Every
  event goes through one timestamp-ordered queue, so a run is deterministic for a given input.
- An inventory-aware market maker: it quotes around the mid price and leans its quotes away from
  the side that would add to its position.
- Python tools that pull CME data from Databento, run many sessions, and measure markouts.
- A second implementation of the replay, used to cross-check the C++ engine fill for fill and to
  add two fill rules based on queue position.

## Data

CME E-mini S&P 500 futures (ES) top of book and trade prints from
[Databento](https://databento.com) (GLBX.MDP3 `mbp-1`), regular hours 13:30 to 20:00 UTC. Market
data is licensed and is not in the repo. The feed files behind the results below were not kept,
so the single-day run cannot be regenerated without pulling the data again; the multi-day tables
are saved in `results/`.

## Method

- The strategy quotes two ticks either side of an inventory-skewed mid and requotes when its
  target moves by a tick. A tick is the smallest price step; one ES tick is 0.25 index points,
  US$12.50 per contract. Each day starts flat.
- The fill rule decides when a resting order counts as filled. Under `touch` (the C++ default) a
  resting buy fills when the best offer reaches its price, as if it were first in the queue.
  Under `through` the market has to trade past the price. The two queue rules fill an order only
  once the volume ahead of it has traded, using the exchange's trade prints: `queue-behind`
  assumes every cancel came from behind the order, `queue-proportional` spreads cancels evenly.
- A markout is the profit on a fill a short time later, in ticks. A negative markout means the
  market kept moving against the fill, which is adverse selection.
- Daily P&L is regressed on ES's open-to-close move to separate direction from spread capture.

## Main result

One day, ESZ6 on Friday 16 October 2026 (8,907,105 `mbp-1` records, of which 8,406,677 change the
top of book, and 500,392 trade prints; pull cost US$1.19). Markouts are mean ticks per fill (`analytics/markouts.py`).

| Fill rule | Fills | Contracts | Total PnL | Max drawdown | 0 ms | 1 s | 1 m | 5 m |
|---|---|---|---|---|---|---|---|---|
| `touch` (the C++ default) | 77 | 770 | US$30,125 | US$27,625 | -0.94 | -0.33 | -1.53 | +1.16 |
| `through` | 31 | 310 | -US$13,375 | US$37,250 | -1.84 | -1.08 | -1.82 | -4.66 |
| `queue-proportional` | 117 | 1,112 | -US$4,663 | US$29,325 | +1.33 | -0.64 | -1.33 | -0.56 |
| `queue-behind` | 118 | 1,112 | -US$4,663 | US$29,325 | +1.31 | -0.62 | -1.71 | -0.53 |

![PnL on ESZ6, 16 Oct 2026](docs/pnl_es.png)

Twenty-one sessions, 18 September to 16 October 2026, same config, each day flat
(`results/multiday_summary.csv`; `tools/multiday.py` reproduces it from the feeds through the
second engine, which has all four rules; Databento's estimate for the 21 pulls was US$15.69):

| Fill rule | Mean daily PnL | Median | Days positive | t (mean) | Per point of ES move (t) | Flat-day PnL (t) | R² |
|---|---|---|---|---|---|---|---|
| `touch` | -US$7,310 | -US$6,375 | 7 of 21 | -1.28 | -US$499 (-5.11) | -US$8,074 (-2.12) | 0.58 |
| `through` | -US$9,780 | -US$5,125 | 8 of 21 | -1.63 | -US$253 (-1.72) | -US$10,166 (-1.78) | 0.13 |
| `queue-proportional` | -US$4,451 | -US$4,662 | 9 of 21 | -0.84 | -US$369 (-3.33) | -US$5,016 (-1.16) | 0.37 |
| `queue-behind` | -US$5,055 | -US$4,375 | 9 of 21 | -1.00 | -US$334 (-3.06) | -US$5,565 (-1.31) | 0.33 |

The t (mean) column is the average daily PnL over its standard error; the last three columns are
the regression on ES's move (US$ per index point, PnL on a flat day, share of variation
explained). Every rule loses money on average, and none significantly.

## What didn't work

- Most of the day-to-day swing is direction, from a rounding bias. `OrderBook::mid()` divides in
  whole ticks, so on ES's one-tick spread the mid rounds down onto the bid and the strategy sits
  short one quote (10 contracts), which earns -US$500 per index point: the touch-rule slope is
  -US$499, and the move explains 58% of the variance. Both engines carry the same rounding.
- 16 October was the sample's largest fall (ES -99.75), so its gain was the luckiest case.
- The touch rule's gain does not survive queue position: the same quotes lose about US$4,700, and
  touch fills start under water (0 ms markout -0.94 ticks).
- It requotes far too often: 556,508 orders for 77 fills on 16 October.
- A second quoting rule (microprice, join the touch), tuned on 10 sessions and tested once on 11,
  lost far more: -US$70,928 a day under queue-behind against -US$5,003 for the baseline, clearing
  a Bonferroni bar of |t| > 4.55 over 47 tests. Details in
  [results/quoting/README.md](results/quoting/README.md).

## What I learned

<!-- TODO Nick: three bullets in your own words. -->

- 
- 
- 

## How to run

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
./build/unit_tests           # 32 cases, 131 assertions
```

To run on real data, pull a day with your own Databento key (about US$1.20 a day):

```bash
pip install databento numpy pandas matplotlib
python3 tools/databento_feed.py --date 2026-10-16 --symbol ESZ6
./build/run_backtest data/es.ini data/es_feed.csv
python3 tools/plot_pnl.py pnl.csv --out docs/pnl_es.png --tick-size 0.25 --tick-value 12.5
```

Requirements: a C++20 compiler, CMake 3.16+, macOS or Linux. `third_party/catch.hpp` is the
vendored Catch2 v2.13.10 test framework (Boost Software License 1.0); everything else is MIT
([`LICENSE`](LICENSE)).
