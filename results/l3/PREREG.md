# L3 execution and strategy study: plan fixed before the runs

Written on 28 Nov 2026, after the reconstruction checks (`reconstruction.csv`), the January
cancel-position calibration and a one-day open-loop test of the code (6EH4, 10 Jan 2024), and
before any multi-day quoting or strategy result.

## Data and split

6E and 6J front contracts as in the L1 study (`mm_feeds` feed checks), 12:00 to 20:00 UTC
(`main` window), 85 days per product: 23 January days, 42 February and March days, 20 July and
August days.

| Split | Dates | Use |
|---|---|---|
| train | 1 to 31 Jan 2024 | calibrate the L2 models (cancel position, rho), choose strategy settings |
| validation | 1 Feb to 31 Mar 2024 | check the chosen settings; no new choices except to drop a family that fails here |
| test | 22 Jul to 16 Aug 2024 | report once; includes the 5 Aug yen-carry unwind; nothing is tuned on it |

## Experiment A: execution models on identical orders (open loop)

One quote rule whose orders do not depend on fills (join the best bid and offer, 1 contract,
requote when the best moves; also one tick behind the best). Every model receives the same orders
and cancels at the same times: touch, through, queue-behind, queue-proportional (the original
four, unchanged code), l2-uniform, l2-prob (cancel-position CDF from January), l2-age (rho fitted
on January against L3 queue positions), l3. Latency: 100 us order entry and cancel, 100 us fill
notification, no feed delay beyond Databento's capture time.

Reference: the L3 model. Measures per model and day: orders filled, false fills and missed fills
against L3, first-fill time difference, queue-ahead error at prints at the order's price, fill
markouts at 100 ms, 1 s, 5 s, 30 s. The L3 model itself is scored against reality in the shadow
test (`shadow_summary.csv`).

## Experiment B: latency (open loop, L3)

Order entry and cancel latency 10 us, 100 us, 1 ms, 10 ms; extra feed delay 0 and 1 ms. Measures:
fill count, markouts, adverse selection.

## Experiment C: strategy families (closed loop)

1 contract per quote, position limit 10, fills feed back into inventory and quotes. Run under the
touch, queue-proportional, l2-age and l3 models. Fixed configuration list (12):

| Family | Settings |
|---|---|
| fixed | h 0.5; h 1.5 |
| inventory | h 0.5 and 1.5 x skew 0.1 and 0.3 |
| micro | microprice fair value, h 0.5 and 1.5 x skew 0.1 and 0.3 |
| queue | microprice, h 0.5, skew 0.3, toxic 0.2 and 0.33, sticky 2 |

That is 2 + 4 + 4 + 2 = 12 configurations per product.

Selection: within each family, the configuration with the highest mean daily net P&L on train
under the L3 model and the member fee scenario. Validation and test report the chosen
configuration only (the full grid is also written out, so the selection can be audited).

Costs, per contract per side (`FEES.md`; Oct 2024 CME schedule used as a proxy for 2024):
gross (0), exchange member US$0.34 + NFA 0.011, exchange non-member US$1.60 + 0.011, retail all-in
US$2.46. Break-even cost = gross P&L / contracts. Positions are closed at the touch at 20:00 UTC.

Tests: mean daily net P&L of each chosen configuration on the test set, t-test on days (each day
one observation), 4 families x 2 products = 8 tests, Bonferroni at 5% (p < 0.00625). Validation
results are reported the same way. A strategy "survives" only if it is positive on validation and
test after member fees under L3 with p below the Bonferroni line on test.

## Predictions written before the runs

1. The touch and through rules miss most fills of orders that join the best (in the one-day test
   they missed 33% and 92%); queue rules lie between; L3 differs from reality only on orders
   cancelled in the same matching event as a fill (self-match prevention).
2. Joining the best earns about half a tick against the mid at the fill, and most of it is lost
   within one second (the one-day test showed about -0.05 ticks at 1 s for L3 fills).
3. No family survives member fees on the test set. Gross P&L, if positive, comes from the spread;
   net P&L is negative once realistic costs are applied.
4. Higher latency lowers fills at the best and worsens markouts (orders arrive later in the queue
   and cancels arrive late).

## Amendments

1. 28 Nov 2026, before the closed-loop runs started: one configuration added to experiment C,
   `replication` (h 2, skew 0.05, 10 contracts per quote, position limit 200): the quoting of
   the published 6E/6J study (`data/6e.ini` on branch `fx-study`) re-run under every execution
   model. It answers how much the original fill rules misstated that strategy. It is not a
   candidate and is not part of the selection or the 8 tests.
2. 28 Nov 2026, before any quoting result: the rho grid of the l2-age calibration was extended
   from 1-256 to 1-4096 because the first January fit for 6E chose 256, the edge of the grid.
   The fit is on train days only and scores queue positions, not P&L.
