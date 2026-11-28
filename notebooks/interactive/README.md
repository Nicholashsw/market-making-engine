# Interactive research notebooks

Four [marimo](https://marimo.io) notebooks that explain, with real data where the repo has it, how
a resting order gets filled and what that does to a market maker's P&L. The Jupyter notebook in
`notebooks/` is unchanged.

| Notebook | Question | Data |
|---|---|---|
| `01_order_book_replay.py` | What do L1, L2 and L3 show of the same ten minutes, and what does only L3 show (queue order, partial fills, priority lost on a modify)? | 6EH4 MBO, 17 Jan 2024, 14:30 to 14:40 UTC |
| `02_queue_position_and_fills.py` | How far are the engine's two queue rules from an order-by-order count of the queue ahead of a hypothetical order? What does latency change? | same slice |
| `03_quoting_inventory_adverse_selection.py` | Markouts, fill rules, P&L attribution and drawdown from the committed ES results; a labelled HYPOTHETICAL toy of inventory-skewed quoting | `results/` only |
| `04_fill_models_replay.py` | The same exchange events under six fill models (touch, through, queue-behind, queue-proportional, l2-age, l3) | order-level replay exports from the `l3-research` branch |

Each notebook ends with the same eight questions (mechanism, prior, assumptions, why, evidence,
limitations, update, next) and an interview-defence box.

Screenshots: `docs/interactive/*.png`.

## Run

```bash
pip install marimo wigglystuff==0.6.2 databento matplotlib numpy pandas pyarrow
marimo edit notebooks/interactive/02_queue_position_and_fills.py      # interactive
marimo export html --no-include-code notebooks/interactive/03_quoting_inventory_adverse_selection.py -o out.html
```

The dependencies are also in each notebook's PEP 723 header (`uvx marimo edit --sandbox ...`).
`wigglystuff` is used only by notebook 01 and never by the engine or tools.

**Data.** Notebooks 01, 02 and 04 read licensed Databento data that is not in the repo. They
look under `$MM_DATA` (default `~/datasets/databento`):

- 01 and 02: `cme_fx_futures/databento_cme_6e6j_mbo_*/glbx-mdp3-YYYYMMDD.mbo.dbn.zst`. `l3.py`
  streams the day file, keeps one contract, rebuilds the book from the start of the day and
  caches a resting-order snapshot plus the raw messages for the window as two small parquet files
  in `notebooks/interactive/.cache/` (gitignored; about 2 MB for ten minutes of 6E). Building the
  cache takes a few seconds; later runs read it.
- 04: `cme_fx_futures/l3_derived/replay_lab/`, written by `tools/replay_export.py` on the
  `l3-research` branch. 04 also rebuilds the same window with `l3.py` to cross-check the export.

Without the data each of these notebooks shows a message and its screenshot instead of failing
(checked with `MM_DATA=/nonexistent` and the cache moved away: all three export with exit code 0;
marimo marks the skipped cells "ancestor-stopped"). Notebook 03 needs only `results/` and
`tools/multiday.py`.

**Exports.** `html/` holds static exports of 02, 03 and 04 (0.25, 1.05 and 0.58 MB). They
contain plots and aggregate tables only. Notebook 01 shows individual exchange messages (order
ids, prices, sizes) in its message log, which is licensed data, so its export is gitignored; use
the screenshots. In a static export sliders and dropdowns do not re-run cells; every control has
a default chosen so the static page shows a meaningful state.

## What the order-level reconstruction is, and is not

`l3.py` is a notebook reconstruction in pure Python for teaching and measurement. It is not the
engine. The C++ engine on `main` works from top of book plus trade prints and estimates queue
position (`docs/architecture.md`, Limitations 7); it has no order-level fill model. The
order-level engine work is on the unmerged `l3-research` branch and is not validated; notebook 04
reads its exports and labels them: L3 results are counterfactual (no market impact; implied and
hidden liquidity absent from MBO); reconstruction checked, simulator not fully validated.

Checks of `l3.py`, all computed in the notebooks:

- 6EH4, 17 Jan 2024, 14:30 to 14:40: of 1,945 exchange fill messages, 89.2% hit the order at
  the front of the reconstructed queue; 98.9% once orders the exchange skipped and cancelled in
  the same matching event are set aside (most likely self-match prevention, inferred from timing).
  The rule "a modify keeps its place only if it lowers the size" fits better than "every modify
  loses its place" (98.9% against 96.1%). 98.9% of 918 trade prints are at the reconstructed best.
  Top of book is identical, row for row, to `tools/mbo_feed.py`'s output (48,455 rows).
- 6JU4, 5 Aug 2024, 13:25 to 13:35: 98.9% of 1,866 fills at the front, 99.6% excluding skipped
  orders.
- Against the `l3-research` exports (separate C++ code): the top five levels on both sides
  (price, size, order count) agree on 99.99% of 20,452 events (6EH4, 10 Jan 2024, 14:00 to 14:10)
  and of 19,556 events (6JU4, 5 Aug 2024, 13:25 to 13:35).

## Findings

All from one slice or one run each; none is a sample-wide result.

- **Queue rules bracket the truth (02).** 200 one-contract orders placed at the best every 5 s on
  the 6EH4 slice, followed for 60 s: on average 22.3 contracts were ahead while waiting;
  `queue-behind` estimated 25.0 (+2.7), `queue-proportional` 18.6 (-3.7). 18% of the cancelled
  volume at our price was ahead of us, while 21% of the resting volume was.
- **Most of the error is when the engine cannot see our level (02).** Our price was not the best
  for 76% of the waiting time; that time carries 89% of `queue-behind`'s absolute error and 78% of
  `queue-proportional`'s. The engine's estimate freezes while the order-level queue keeps moving.
- **For a 1-lot at the best, fills barely depend on the queue rule (02).** 88% filled within 60 s
  under all three; most fills came from the level being swept, not from waiting in line.
- **Latency (02).** Arriving 10 ms late barely changed the queue (37.8 to 37.5 contracts at the
  price); the price was still the best 98% of the time at 10 ms, 95% at 100 ms and 68% at 1 s.
- **Touch is not simply optimistic (04).** With quotes at the touch, the touch rule gave 67% of the
  order-level model's fills on 6EH4 (4,901 against 7,347, 12:00 to 20:00 UTC) and 35% on the 6JU4
  closed-loop run, and its fills had worse 1-second markouts (-0.136 against -0.048 ticks;
  -0.554 against -0.358). The FX pre-registration (`results/PREREG.md`) expected touch to look better
  than the queue rules for the engine's quotes, which sit two ticks from the mid; these runs quote
  at the touch, so they do not test that expectation, but they show the fill rule has to be
  checked for the way the strategy quotes.
- **ES results (03), reproduced and asserted in the notebook:** touch mean daily PnL -US$7,310
  (t -1.28), -US$7,708 with the mid fixed (t -2.60); fill-weighted 0 ms markouts -1.28 (touch) and
  +1.25 (queue-behind) on the 11 test days. Queue-rule fills keep +1.25 ticks at 0 ms and lose it
  within 1 s.
- **Inventory skew, HYPOTHETICAL toy (03).** A small skew cuts inventory variance several-fold at
  almost no cost in fills, because the fill-rate curve is convex; the cost is edge per fill on the
  unwinding side. Not evidence about any market.

Not validated: the hypothetical order in 02 has no market impact; one slice per notebook; the
`l3-research` simulator. No latency or fee results exist in the repo for the ES engine, so 03
says so and only offers a fee slider (arithmetic on committed contract counts).

- Fill reasons (04, from the `reason` column of the order-level exports). In all three runs,
  fills where the queue ahead cleared lose 0.5 to 0.8 ticks of mid within a second, and fills
  from a crossing order or a stale quote are flat or positive. Being filled at the back of a
  queue that is being eaten is the adversely selected case. Markouts are against the mid at the
  fill, so the half spread is left out; the runs are counterfactual.

## Visualisation choices

| Element | Tried | Kept | Why |
|---|---|---|---|
| Replay control (01) | `mo.ui.slider`, wigglystuff `PlaySlider`, wigglystuff `FramePlayer` | slider for live use, `FramePlayer` for the animation | In a static export neither the slider nor `PlaySlider` re-runs cells: `PlaySlider` advanced to 10 in a test export while the cell reading it still showed 0. `FramePlayer` embeds pre-rendered frames, so the 40-trade animation plays in the static HTML too (frames at 60 dpi keep it under 1.6 MB). |
| L3 queue (01) | per-order stacked bars in matplotlib; Altair considered | matplotlib | Same drawing serves the live view, the before/after pairs and the animation frames; one segment per order with a white gap reads as a queue. |
| Depth heatmap (01) | power-law and linear colour scales | linear, capped at the 95th percentile | Power scale made every level look full; linear shows the thinner touch (mean 37 contracts at level 1 against 112 to 129 at levels 2 to 5). |
| Queue estimate (02) | step lines for three models; grey bands where our price is not the best | kept | The bands show where the engine is blind, which is where the gap opens. |
| Where the queue went (02) | table; waterfall | waterfall | Ahead at arrival minus traded, cancelled and requeued ahead equals ahead now (checked on every unfilled one of 80 test placements). |
| Parameter explorer (03) | the earlier prototype: wigglystuff `Slider2D` over a 144-run sweep of one ES session, colour = Sharpe | replaced by sliders plus a grid of four panels (inventory sd, fills, edge per fill, mean PnL) | The prototype's Sharpe for wide spreads rested on 2 to 5 fills and hid that; the pad had no units. The new grid puts fills next to every risk number, and runs on a labelled toy rather than one ES day. The prototype and its parquet were not kept. |
| Fill models (04) | all models' queue-ahead over the full 10 minutes; a ±15 s window around a chosen event | ±15 s window | Over ten minutes the lines were unreadable; the zoom shows the disagreement. |

## For the order-level engine

Notebook 02's per-event trace (`l3.track_order`) uses the column names of the `l3-research`
export where they overlap (`ts_ns`, `event`, `px`, `qty`, `qty_ahead`, `qty_behind`, `fill_qty`)
so the two can be compared on a shared hypothetical order. That comparison is not done yet.
