# 6E and 6J market making: results

The same market maker as the ES study, with the same settings, run on CME euro (6E) and yen
(6J) futures. The question, the day labels and the 80 tests were fixed in
[PREREG.md](../PREREG.md) before the first replay. Every window was run under all four fill
rules, once with the mid rounded down to a whole tick (the engine as first published) and once
with the mid in half-ticks (the engine today).

## Data

CME order-by-order data (MBO) from Databento, rebuilt into top of book and trade prints by
`tools/mbo_feed.py`. The main window is 12:00 to 20:00 UTC on every weekday.

- Baseline: 1 January to 29 March 2024, 65 weekdays including the holidays.
- Stress: 22 July to 16 August 2024, 20 days, the yen carry unwind. The Bank of Japan hiked on
  31 July, US payrolls missed on 2 August, and the Nikkei fell 12.4% on 5 August.
- Supplementary (Amendment 1, not in any test): 6J on 29 April, 1 May, 11 July and 12 July 2024,
  four days with Japanese intervention.

One tick is US$6.25 a contract on both products. Quote size 10, half-spread 2 ticks.

## Main result

Mean daily P&L over the pre-registered days that are not thin, mid in half-ticks
(`by_cell.csv`):

| Product | Fill rule | Days | Mean daily PnL | t | Markout 0 ms | Markout 5 m |
|---|---|---|---|---|---|---|
| 6J | `touch` | 80 | -US$327 | -1.19 | -1.98 | -0.30 |
| 6J | `through` | 80 | -US$337 | -0.99 | -3.18 | -1.51 |
| 6J | `queue-proportional` | 80 | -US$160 | -0.51 | +0.37 | +0.85 |
| 6J | `queue-behind` | 80 | -US$175 | -0.55 | +0.38 | +0.88 |
| 6E | `touch` | 79 | -US$605 | -1.02 | -3.20 | -1.24 |
| 6E | `through` | 79 | -US$892 | -1.53 | -4.60 | -1.71 |
| 6E | `queue-proportional` | 79 | -US$1,180 | -1.26 | +0.16 | -0.72 |
| 6E | `queue-behind` | 79 | -US$1,199 | -1.27 | +0.14 | -0.76 |

Markouts are mean ticks per fill. Every cell loses money on average and none of the losses is
significant. Only 4 of the 80 tests clear the Bonferroni bar of p < 0.000625, and all four are
the same effect: with the mid rounded down, 6J daily P&L falls about US$26 for every tick the
contract rises (t between -4.5 and -5.0 across the four fill rules). The strategy sits short one
quote, as it did on ES. With the mid in half-ticks the slope is between -US$8 and +US$7 a tick
and not significant.

## By day type

Mid in half-ticks, mean daily P&L, pre-registered days (`summary.csv`). Calm days have neither
flag; an event day can also be stressed. Stressed means 6J realised volatility above twice its
baseline median, for both products.

| Product | Fill rule | Calm (58 or 59 days) | Event (15) | Stressed (11) |
|---|---|---|---|---|
| 6J | `touch` | +US$106 | -US$1,479 | -US$3,369 |
| 6J | `through` | +US$260 | -US$2,408 | -US$2,324 |
| 6J | `queue-proportional` | +US$128 | -US$1,535 | +US$929 |
| 6J | `queue-behind` | +US$101 | -US$1,515 | +US$1,000 |
| 6E | `touch` | -US$176 | -US$2,117 | -US$1,869 |
| 6E | `through` | -US$256 | -US$2,621 | -US$4,114 |
| 6E | `queue-proportional` | +US$29 | -US$6,045 | -US$3,874 |
| 6E | `queue-behind` | +US$3 | -US$6,045 | -US$3,294 |

Scheduled releases cost the most: every product and fill rule loses on event days, and roughly
breaks even on calm days. The closest any group comes to significance is 6J under `touch` on
stressed days (t -3.41, p 0.0066), well short of the bar.

The stress window as a whole was not worse than the baseline. None of the 16 stress-minus-baseline
tests has p below 0.19. On 6E with the mid in half-ticks the stress window lost less per day
than the baseline under every rule.

## Against the expectations

- Rounded mid tracks the contract's move against the strategy, half-tick mid removes it: holds
  on 6J and clears the bar. On 6E the rounded slope under `touch` is -US$30 a tick (t -3.28),
  which does not clear it.
- Bigger losses on stressed days than calm days under every rule: holds on 6E. On 6J it holds
  under `touch` and `through` and fails under both queue rules, where stressed days made money.
- `touch` looks better than the queue rules: holds on 6E, fails on 6J. On 6J the queue rules
  fill at a positive 0 ms markout and keep it at 5 minutes, while `touch` fills start about two
  ticks under water.

## Bank of Japan mornings and the intervention days

The Tokyo window (00:00 to 06:00 UTC) on 31 July, the day of the hike, lost money under all
eight combinations, between US$4,563 and US$9,606. On 23 January and 19 March the result
depends on the fill rule.

The four supplementary 6J days under `queue-behind` with the mid in half-ticks made +US$7,306
(11 July), -US$1,956 (12 July), -US$4,813 (29 April) and +US$1,694 (1 May). Only the 11 July
move falls inside the main window. The largest hour of trading on 29 April was 04:00 UTC
(356 ticks high to low) and on 1 May it was 20:00 UTC (383 ticks), so the main window caught
the aftermath of those two interventions and not the intervention itself.

## Files

- `labels.csv`, `thresholds.csv`: day labels and the baseline thresholds (`tools/fx_day_labels.py`).
- `days.csv`: one row per product, day, window, fill rule and mid (`tools/fx_mm.py`).
- `summary.csv`, `by_cell.csv`, `tests.csv`: the tables above and the 80 tests
  (`tools/fx_mm_report.py`).

## How to run

```bash
python3 tools/mbo_feed.py ~/datasets/databento/cme_fx_futures/databento_cme_6e6j_mbo_*  ~/datasets/databento/cme_fx_futures/databento_cme_6j_mbo_*
python3 tools/fx_day_labels.py
git show 8955ecf -- strategy/MarketMaker.cpp | patch -R -p1 -d <copy of the repo>   # rounded-mid engine
python3 tools/fx_mm.py --round <copy>/build/run_backtest --half build/run_backtest
python3 tools/fx_mm_report.py
```

The replay of 177 windows, eight runs each, takes about five minutes on four cores.
