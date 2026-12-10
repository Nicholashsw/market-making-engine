# market-making-engine

A market maker earns the gap between the price it buys at and the price it sells at, if it can
avoid being run over by the market. This is a small C++20 engine that simulates one: it replays
real exchange data, quotes on both sides, and measures how much of the result depends on
assumptions about when orders get filled.

New here: [START_HERE.md](START_HERE.md) gives the result, a reading order and a learning
curriculum with exercises.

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
- Four fill rules in the C++ engine, two of them based on queue position. A second implementation
  of the replay cross-checks the C++ engine fill for fill under all four.
- An order-level (L3) replay of CME market-by-order data: the full FIFO queue at every price,
  checked against every real fill, and fill models for hypothetical orders at L1, L2 and L3
  (section "Order-level study" below).

## Data

CME E-mini S&P 500 futures (ES) top of book and trade prints from
[Databento](https://databento.com) (GLBX.MDP3 `mbp-1`), regular hours 13:30 to 20:00 UTC. Market
data is licensed and is not in the repo. The 21 sessions were pulled again on 17 November 2026 and
the raw files kept; rebuilt from them, the published 21-session table reproduces exactly, all 84
rows.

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

The tables in this section come from the engine as first published, where the mid was rounded down
to a whole tick. The engine now carries the mid in half-ticks; the results for that version follow
under "With the mid fixed".

One day, ESZ6 on Friday 16 October 2026 (8,907,105 `mbp-1` records, of which 8,406,677 change the
top of book, and 500,392 trade prints). Markouts are mean ticks per fill (`analytics/markouts.py`).

| Fill rule | Fills | Contracts | Total PnL | Max drawdown | 0 ms | 1 s | 1 m | 5 m |
|---|---|---|---|---|---|---|---|---|
| `touch` (the C++ default) | 77 | 770 | US$30,125 | US$27,625 | -0.94 | -0.33 | -1.53 | +1.16 |
| `through` | 31 | 310 | -US$13,375 | US$37,250 | -1.84 | -1.08 | -1.82 | -4.66 |
| `queue-proportional` | 117 | 1,112 | -US$4,663 | US$29,325 | +1.32 | -0.64 | -1.33 | -0.56 |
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

### With the mid fixed

The same 21 sessions with the mid carried in half-ticks, so quotes sit symmetrically around it
(`results/multiday_summary_halftick_mid.csv`, `results/multiday_by_rule_halftick_mid.csv`):

| Fill rule | Mean daily PnL | Median | Days positive | t (mean) | Per point of ES move (t) | Flat-day PnL (t) | R² |
|---|---|---|---|---|---|---|---|
| `touch` | -US$7,708 | -US$6,125 | 5 of 21 | -2.60 | -US$9 (-0.12) | -US$7,722 (-2.54) | 0.00 |
| `through` | -US$11,327 | -US$7,500 | 6 of 21 | -2.26 | US$144 (1.13) | -US$11,107 (-2.23) | 0.06 |
| `queue-proportional` | -US$8,848 | -US$9,500 | 9 of 21 | -1.79 | US$160 (1.28) | -US$8,603 (-1.77) | 0.08 |
| `queue-behind` | -US$7,489 | -US$12,000 | 9 of 21 | -1.59 | US$139 (1.17) | -US$7,276 (-1.56) | 0.07 |

The link to the market's direction disappears and the losses remain: under touch and through they
are now significant at the usual 5% level. 16 October under touch goes from US$30,125 to
-US$24,125 (77 fills either way).

## What didn't work

- Most of the day-to-day swing is direction, from a rounding bias. `OrderBook::mid()` divides in
  whole ticks, so on ES's one-tick spread the mid rounds down onto the bid and the strategy sits
  short one quote (10 contracts), which earns -US$500 per index point: the touch-rule slope is
  -US$499, and the move explains 58% of the variance. Carrying the mid in half-ticks removes this
  (slope -US$9, R² 0.00) and leaves a loss on every rule.
- 16 October was the sample's largest fall (ES -99.75), so its gain was the luckiest case.
- The touch rule's gain does not survive queue position: the same quotes lose about US$4,700, and
  touch fills start under water (0 ms markout -0.94 ticks).
- It requotes far too often: 556,508 orders for 77 fills on 16 October.
- A second quoting rule (microprice, join the touch), tuned on 10 sessions and tested once on 11,
  lost far more: -US$70,928 a day under queue-behind against -US$5,003 for the baseline, clearing
  a Bonferroni bar of |t| > 4.55 over 47 tests. Details in
  [results/quoting/README.md](results/quoting/README.md).

## Interactive notebooks

Four marimo notebooks in [`notebooks/interactive/`](notebooks/interactive/README.md) on what the
engine abstracts away. Two of them rebuild the order-by-order (L3) book from Databento MBO for
short windows of CME euro and yen futures. The data is licensed and not in this repository, so without it
they show screenshots.

- `01_order_book_replay.py`: depth heatmap, the queue at each price as individual orders, the
  message log, and worked cases of a partial fill and of a modify that loses its place.
- `02_queue_position_and_fills.py`: place a hypothetical order and follow the contracts ahead
  of it, order by order, beside the engine's two queue rules on the same events. The two rules
  bracket the order-level count. Most of their error comes from time when our price is not the
  best, where the engine's estimate stops updating.
- `03_quoting_inventory_adverse_selection.py`: markouts, daily PnL, drawdowns and a PnL
  attribution from the committed results, with the headline numbers asserted. A labelled
  hypothetical toy shows inventory-skewed quoting.
- `04_fill_models_replay.py`: the same events replayed under touch, through, both queue rules
  and an order-level model, using exports from the order-level study (below). The fills are
  counterfactual: no market impact, and implied and hidden liquidity are not in MBO.

![A modify that increases size loses queue priority](docs/interactive/01_l3_priority_loss.png)

![Contracts ahead of a hypothetical order: order level against the engine's rules](docs/interactive/02_queue_position_and_fills.png)

The static, fully reproducible result notebooks for the order-level study are in
[`notebooks/l3/`](notebooks/l3/); the ones here are for stepping through events by hand.

## How to run

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
./build/unit_tests           # 70 cases, 327 assertions
python3 -m pytest tests -q   # no licensed data needed
```

The replay tests run `build/l3_replay` on a seeded synthetic MBO stream; the other pytest checks
compare every number quoted in this README, `docs/` and `results/` with the result files. They
check the code and the write-up against each other; they do not rerun the studies, which need the
licensed Databento files. The engine and both apps build on macOS and on Linux (GCC), where the full test suite passes.

To run on real data, pull a day with your own Databento key (about US$0.75 a session on average):

```bash
pip install databento numpy pandas matplotlib
python3 tools/databento_feed.py --date 2026-10-16 --symbol ESZ6
./build/run_backtest data/es.ini data/es_feed.csv
python3 tools/plot_pnl.py pnl.csv --out docs/pnl_es.png --tick-size 0.25 --tick-value 12.5
```

`fill_rule = touch | through | queue-behind | queue-proportional` in the `.ini` selects the fill
rule. The two queue rules also need the trade prints as a third argument:
`./build/run_backtest data/es.ini data/es_feed.csv data/es_trades.csv`
(`tools/databento_feed.py --trades-out data/es_trades.csv` writes them).

Requirements: a C++20 compiler, CMake 3.16+, macOS or Linux. `third_party/catch.hpp` is the
vendored Catch2 v2.13.10 test framework (Boost Software License 1.0); everything else is MIT
([`LICENSE`](LICENSE)).

<!-- L3 -->
## Order-level study: CME euro and yen futures (6E, 6J)

The ES results above rest on a guess: with top-of-book data the simulator cannot know where a
resting order sits in the queue. For 6E and 6J the order-by-order (MBO) data was already held, so
the full queue can be rebuilt and the guess tested.

| Level | What the engine sees | Queue position |
|---|---|---|
| L1 | best bid and offer, trade prints | estimated: `touch`, `through`, `queue-behind`, `queue-proportional` |
| L2 | size at every price level, prints | estimated: cancellations split by queue position or order age, calibrated on January |
| L3 | every order, its size and priority | known: a hypothetical order gets its place in the rebuilt FIFO queue |

- **Rebuild checked.** 170 contract-days (85 per product, Jan to Mar and Jul to Aug 2024). 92.1%
  (6E) and 96.0% (6J) of real fills hit the front of the rebuilt queue, and every exception has
  the footprint of self-match prevention. (Its top of book also equals, byte for byte, the L1 feed
  the earlier study built from the same data: a consistency check, not a comparison with CME's
  own best prices, which include implied orders.)
- **Fill models scored against real orders.** Copying 4.9 million real orders that joined the best
  into each model: `touch` misses 99.1% of their fills, `queue-proportional` misses 17.5% (6E),
  an L2 model with evenly spread cancellations overfills by 22%. (The L3 model cannot be scored
  this way: placed right in front of the real order, it cannot miss; its evidence is the
  head-of-queue test.)
- **Adverse selection.** A quote that joins the best is half a tick ahead at the fill and
  -0.076 ticks (6E) after 100 ms under L3; it gets worse with latency.
- **Strategies.** Four families, chosen on January, tested once on July and August under L3 with
  CME member fees: none is significantly profitable; the only significant result is a loss.

Details: [docs/L3_VALIDATION.md](docs/L3_VALIDATION.md) (what was checked),
[docs/RESEARCH_LOG.md](docs/RESEARCH_LOG.md) (beliefs before and after each experiment),
[results/l3/PREREG.md](results/l3/PREREG.md) (the plan fixed before the runs), notebooks in
`notebooks/l3/`. The L3 fills are counterfactual: no market impact, and implied and hidden
liquidity are not in the data. The rebuild is checked against every fill; the simulator is not
validated for strategy P&L, which cannot be observed.

```bash
python3 tools/l3_study.py validate      # rebuild and check every contract-day
python3 tools/l3_study.py shadow        # score the fill models against real orders
python3 tools/l3_study.py quote calib   # then: quote open | quote latency | quote closed
python3 tools/l3_tables.py              # summary tables in results/l3/tables/
```

These need the MBO files under `~/datasets/databento/cme_fx_futures/` (licensed, not in the repo).
<!-- /L3 -->
