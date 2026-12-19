# 6E and 6J market making in two regimes: pre-registration

Written on 17 November 2026, before any 6E or 6J replay has been run and before the July and
August 2024 order book has been downloaded. Changes after the first run go in the
"Amendments" section at the end, with the date and the reason.

## Question

How does the same market maker, with the same settings as the ES study, do on euro (6E) and yen
(6J) futures in a calm quarter and in the August 2024 yen carry unwind? Which days does it lose
on: scheduled events, high-volatility days, or ordinary days?

## Data

- **Baseline regime:** CME order-by-order data (MBO) for all 6E and 6J futures, every trading
  day from 2 January to 28 March 2024 (`~/datasets/databento/cme_fx_futures/`, already held).
- **Stress regime:** the same data for the window bought for this study, 22 July to 16 August
  2024 or a shorter window centred on Monday 5 August 2024 if the budget requires it. The
  window is fixed by the purchase, not by results.
- Raw DBN files are saved under `~/datasets/databento/cme_fx_futures/` before any processing.
  Derived top-of-book and trade files go, compressed, to
  `~/datasets/databento/cme_fx_futures/mm_feeds/`. Nothing derived from the data is committed
  except daily aggregates.

## Sessions and contract

- A day is a UTC calendar day from Monday to Friday. Every such day in both windows is run and
  reported. Days with an exchange holiday or an early close are labelled `thin` and reported
  with the others, in their own row of the summary.
- Contract: for each product and day, the outright future with the most traded contracts on the
  previous day. Spreads are ignored.
- Windows, each starting flat with no position carried in or out:
  - main window, 12:00 to 20:00 UTC, for 6E and 6J on every day;
  - Tokyo window, 00:00 to 06:00 UTC, for 6J on the Bank of Japan decision days only
    (23 January, 19 March and 31 July 2024).

## Day labels

Each day gets two independent flags, fixed by the rules below before any replay.

1. **Event day** (calendar). A US employment report, US CPI release, FOMC decision, ECB
   decision or Bank of Japan decision falls on that UTC day. The dates, from the official
   calendars, are:
   - January to March 2024: 5 Jan, 2 Feb, 8 Mar (employment); 11 Jan, 13 Feb, 12 Mar (CPI);
     31 Jan, 20 Mar (FOMC); 25 Jan, 7 Mar (ECB); 23 Jan, 19 Mar (BoJ).
   - July and August 2024: 5 Jul, 2 Aug (employment); 11 Jul, 14 Aug (CPI); 31 Jul (FOMC);
     18 Jul (ECB); 31 Jul (BoJ).
   Checked on 17 November 2026, before any run, against each publisher's own pages: all 18 dates
   are correct and none is missing from either window (BLS 2024 release schedule;
   federalreserve.gov FOMC calendar; boj.or.jp 2024 meeting table; ECB statements and decisions
   of 25 January, 7 March and 18 July 2024). Euro-area flash HICP releases are not event days
   under this rule.
2. **Stressed day** (realised volatility). Compute 6J realised volatility for the day from
   5-minute log changes of the front contract's mid price (best bid plus best offer, halved)
   over 12:00 to 20:00 UTC. A day is stressed when that figure is above twice the median of the
   same figure over the baseline days (2 January to 28 March 2024). The threshold is computed
   once, from the baseline, and used unchanged for both regimes. The same rule is applied to
   6E with its own baseline median and reported alongside.
3. **Calm day:** neither flag.

## Strategy settings

`data/default.ini` with each product's tick size: 6E one tick is 0.00005 (US$6.25 a contract),
6J one tick is 0.0000005 (US$6.25 a contract). Quote size 10, half-spread 2 ticks, inventory
skew 0.05, requote threshold 1 tick, the same latencies and risk limits as the ES study. No
parameter is tuned on this data.

Every day and window is run:

- under all four fill rules (touch, through, queue-proportional, queue-behind), in the C++
  engine;
- with the mid as the engine computes it today (rounded down to a whole tick) and with the mid
  carried in half-ticks.

## What is reported

- One row per product, day, window, fill rule and mid version: fills, contracts, P&L in US$,
  maximum drawdown, the contract's change over the window in ticks, the day's realised
  volatility and both flags. Every row, in `results/fx_mm/days.csv`.
- Per product, fill rule and mid version: mean and median daily P&L, days positive and the
  plain t-statistic of the mean, split by calm, event and stressed days and by baseline and
  stress regime; mean markouts per fill at 0 ms, 1 s, 1 min and 5 min; the regression of daily
  P&L on the contract's move, slope and intercept with t-statistics.
- No day is dropped. Thin days are shown in their own row.

## Tests counted

Per product (2), fill rule (4) and mid version (2), 16 cells, each with: mean daily P&L on calm,
event and stressed days (3), stress minus baseline regime (1), and the slope on the move (1).
That is 80 tests. Bonferroni at 5% two-sided: p < 0.05 / 80 = 0.000625. Anything that does not
clear it is described, not claimed.

## Expectations, written before the run

- With the mid rounded down, daily P&L moves against the contract's change, as on ES; with the
  mid in half-ticks that link should mostly disappear.
- Losses per day should be larger on stressed days than on calm days under every fill rule.
- The touch rule should look better than the two queue rules, as on ES.

## Amendments

**Amendment 1, 5 December 2026.** Before any 6E or 6J replay was run, four more days of 6J MBO
were bought with leftover Databento credit: 29 April and 1 May 2024 (Ministry of Finance yen
buying around Golden Week and after the FOMC decision) and 11 and 12 July 2024 (soft US CPI
followed by intervention). They are run and labelled by the rules above, with 1 May added to the
event calendar as an FOMC day, and reported as a third, supplementary period. They are in none of
the 80 tests. `tools/mbo_feed.py` now accepts a job that holds only one product. The
rounded-mid engine is HEAD with the strategy change in 8955ecf reversed in
`strategy/MarketMaker.cpp` only, so the two engines differ in the mid and nothing else.

**Amendment 2, 5 December 2026.** Written after the main-window results above were seen and
before any of the windows below was built or run. The busiest hour of trading on 29 April was
04:00 UTC and on 1 May it was 20:00 UTC, both outside the main window, so the main window missed
those two interventions. Two exploratory windows are added, fixed by the event clock and not
by results:

- Tokyo window, 00:00 to 06:00 UTC (the same hours as the Bank of Japan mornings), for 6J on
  all four supplementary days: 29 April, 1 May, 11 July and 12 July 2024.
- Post-FOMC window, 18:00 to 24:00 UTC, for 6J on 1 May 2024. The FOMC statement was released
  at 18:00 UTC.

They are run with the same settings, fill rules and both mids, each starting flat. They are
exploratory only: in none of the 80 tests, and reported in their own table
(`results/fx_mm/windows.csv`) next to the other non-main windows.
