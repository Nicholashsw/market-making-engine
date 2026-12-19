# 6E and 6J market making: results

This study runs the market maker from the ES study, with the same settings, on CME euro (6E)
and yen (6J) futures. The question, the day labels and the 80 tests were fixed in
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

Markouts are mean ticks per fill. Every cell loses money on average, and none of the losses is
significant. Only 4 of the 80 tests clear the Bonferroni bar of p < 0.000625, and all four are
the same effect: with the mid rounded down, 6J daily P&L falls about US$26 for every tick the
contract rises (t between -4.5 and -5.0 across the four fill rules). The strategy sits short one
quote, as it did on ES. With the mid in half-ticks the slope is between -US$8 and +US$7 a tick
and not significant.

## By day type

Mid in half-ticks, mean daily P&L, pre-registered days (`summary.csv`). Calm days have neither
flag, and an event day can also be stressed. A day is stressed when 6J realised volatility is
above twice its baseline median; the 6J flag is used for both products.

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

Scheduled releases cost the most. Every product and fill rule loses on event days and roughly
breaks even on calm days. The closest any group comes to significance is 6J under `touch` on
stressed days (t -3.41, p 0.0066), well short of the bar.

The stress window as a whole was no worse than the baseline: none of the 16 stress-minus-baseline
tests has p below 0.19. On 6E with the mid in half-ticks, the stress window lost less per day
than the baseline under every rule.

## Against the expectations

- With the mid rounded down, P&L moves against the contract; with the mid in half-ticks that
  link goes away. This holds on 6J and clears the bar. On 6E the rounded slope under `touch` is
  -US$30 a tick (t -3.28), which does not clear it.
- Losses are bigger on stressed days than on calm days under every rule. This holds on 6E. On
  6J it holds under `touch` and `through` and fails under both queue rules, where stressed days
  made money.
- `touch` looks better than the queue rules. This holds on 6E and fails on 6J. On 6J the queue
  rules fill at a positive 0 ms markout and keep it at 5 minutes, while `touch` fills start
  about two ticks under water.

## Bank of Japan mornings and the intervention days

The Tokyo window (00:00 to 06:00 UTC) on 31 July, the day of the hike, lost money under all
eight combinations, between US$4,563 and US$9,606. On 23 January and 19 March the sign depends
on the fill rule.

On the four supplementary 6J days, `queue-behind` with the mid in half-ticks made +US$7,306
(11 July), -US$1,956 (12 July), -US$4,813 (29 April) and +US$1,694 (1 May) in the main window.
Only the 11 July move falls inside that window. The busiest hour on 29 April was 04:00 UTC
(356 ticks high to low) and on 1 May it was 20:00 UTC (383 ticks), so on those two days the main
window caught the aftermath of the intervention and missed the intervention itself.

## Intervention windows

Amendment 2 added two windows, fixed by the event clock after the main results were in: the
Tokyo window on all four supplementary days, and 18:00 to 24:00 UTC on 1 May, starting at the
FOMC statement. These are exploratory. Each is one day, none is in the 80 tests, and the table
also repeats the Bank of Japan mornings for comparison. P&L per window (`windows.csv`, which also
has fills and markouts):

| Day | Window | Mid | `touch` | `through` | `queue-proportional` | `queue-behind` |
|---|---|---|---|---|---|---|
| 23 Jan | Tokyo | half | +US$2,063 | -US$125 | -US$294 | -US$75 |
| 23 Jan | Tokyo | round | -US$2,125 | +US$1,125 | +US$2,225 | +US$25 |
| 19 Mar | Tokyo | half | -US$2,188 | +US$10,688 | -US$4,288 | -US$4,138 |
| 19 Mar | Tokyo | round | -US$1,500 | +US$12,063 | -US$2,838 | -US$1,900 |
| 29 Apr | Tokyo | half | -US$32,875 | -US$16,500 | -US$10,844 | -US$6,288 |
| 29 Apr | Tokyo | round | -US$16,313 | -US$15,063 | -US$2,781 | -US$6,981 |
| 1 May | Tokyo | half | 0 | 0 | 0 | 0 |
| 1 May | Tokyo | round | +US$563 | 0 | +US$563 | +US$563 |
| 1 May | Post-FOMC | half | -US$9,875 | -US$9,250 | +US$14,006 | +US$9,113 |
| 1 May | Post-FOMC | round | -US$8,250 | -US$18,000 | +US$1,331 | +US$3,000 |
| 11 Jul | Tokyo | half | 0 | 0 | 0 | 0 |
| 11 Jul | Tokyo | round | 0 | 0 | 0 | 0 |
| 12 Jul | Tokyo | half | -US$875 | -US$3,125 | -US$2,113 | -US$1,294 |
| 12 Jul | Tokyo | round | +US$250 | -US$4,500 | +US$2,263 | +US$2,263 |
| 31 Jul | Tokyo | half | -US$6,500 | -US$4,750 | -US$8,088 | -US$7,200 |
| 31 Jul | Tokyo | round | -US$4,563 | -US$9,500 | -US$6,213 | -US$9,606 |

With the 29 April intervention inside the window this time, that Tokyo morning was the worst of
these windows: all eight runs lost, from US$2,781 to US$32,875. After the FOMC on 1 May the fill rules split the
same way as on the main days. Both queue rules made money, from US$1,331 to US$14,006, with
fills marked out at about +0.3 ticks at 0 ms; `touch` and `through` lost US$8,250 to US$18,000,
with fills starting 1.2 to 2.2 ticks under water. The Tokyo mornings of 1 May and 11 July were
too quiet to trade: at most one fill in any run. Building the post-FOMC feed skipped 425
crossed-book updates (`crossed_skipped` in the feed checks); no other window had any.

## Files

- `labels.csv`, `thresholds.csv`: day labels and the baseline thresholds (`tools/fx_day_labels.py`).
- `days.csv`: one row per product, day, window, fill rule and mid (`tools/fx_mm.py`).
- `summary.csv`, `by_cell.csv`, `tests.csv`: the tables above and the 80 tests
  (`tools/fx_mm_report.py`).
- `windows.csv`: every window other than main, with fills, P&L and markouts
  (`tools/fx_mm_report.py`).

## How to run

```bash
python3 tools/mbo_feed.py ~/datasets/databento/cme_fx_futures/databento_cme_6e6j_mbo_*  ~/datasets/databento/cme_fx_futures/databento_cme_6j_mbo_*
python3 tools/fx_day_labels.py
git show 8955ecf -- strategy/MarketMaker.cpp | patch -R -p1 -d <copy of the repo>   # rounded-mid engine
python3 tools/fx_mm.py --round <copy>/build/run_backtest --half build/run_backtest
python3 tools/fx_mm_report.py
```

The replay of 182 windows, eight runs each, takes about five minutes on four cores.
