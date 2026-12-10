# Order-level (L3) replay: what was checked and what it shows

Data: CME Globex MBO from Databento for the front 6E and 6J futures, 85 UTC weekdays each
(2 Jan to 29 Mar 2024 and 22 Jul to 16 Aug 2024), 12:00 to 20:00 UTC unless stated. Every
number here is in `results/l3/tables/` (written by `tools/l3_tables.py` from the per-day files
of `tools/l3_study.py`). Raw and order-level data stay in `~/datasets`, never in the repo.

## In plain words

- The old pipeline (`tools/mbo_feed.py`) already rebuilt every order, but then threw the orders
  away and kept the best bid and offer and the trades. The new pipeline keeps every order and its
  place in the queue.
- The rebuilt book agrees with how the exchange actually matched: in 92% (6E) and 96% (6J) of
  fills the order filled is the one at the front of its rebuilt queue, no order is ever unknown,
  and every exception has the same signature (the order ahead was cancelled in the same matching
  event), which is what CME's self-match prevention does. Its top of book is also byte-identical
  to the L1 feed the earlier study built from the same MBO data (`tools/mbo_feed.py`): a
  consistency check between two pipelines, not a comparison with CME's own best prices, which
  include implied orders.
- Because the queue is known, a hypothetical order can be placed in it and its fills simulated
  without guessing where cancellations came from. The evidence that this is right is the
  head-of-queue test above. The shadow test below cannot add to it for L3: a copy placed directly
  in front of a real order fills whenever the real order does, so L3 cannot miss a real fill there
  by construction; its false fills only count the self-match exceptions again.
- The simple fill rules used before are badly wrong for orders that join the best price: the
  touch rule misses 99% of real fills; queue-proportional misses 17% and invents 1%; rules using
  L2 depth, when their cancel model is wrong, overfill by up to 22%.
- None of this says a strategy makes money. It says which fills to believe.

## 1. Matching rules, checked in the data

| Check | Result | Source |
|---|---|---|
| Matching algorithm | `F` (FIFO) for every 6E and 6J outright in every Jan to Mar 2024 definition file, including the Sep 2024 contracts used in July and August. No definitions were bought for Jul and Aug; the last Mar file is used | `reconstruction.csv`, `match_algorithm`; `tools/mbo_export.py` |
| Implied liquidity | front months have `market_depth_implied = 2`: implied prices from spreads exist and are not in MBO | definition files |
| How a fill appears | `T` (aggressor) and one `F` per resting order (flags 0), then, in a later packet, a `C` (full fill) or a size-down `M` (partial fill) for each filled order | probe of 10 Jan 2024; 99.8% of passive fills are followed by that C or M |
| Priority on modify | size down at the same price keeps priority; a new price or a larger size loses it. The opposite rule (every modify loses priority) drops the share of fills at the head from 92 to 85% (6E, 10 Jan, Python probe before the aggressor-fill correction) | `L3Book.cpp`; probe |
| Aggressor fills of modified orders | 2.4% (6E) and 1.8% (6J) of `F` records are at a price other than the order's resting price: an order modified across the spread trades as the aggressor, Databento sends an F for it at the new price, and the C at the old price follows. These are not passive fills and are kept out of every queue test | `fill_aggressor_modify` |
| Hidden size | no fill is larger than the displayed size of the order (0 of 15.1 million after the previous row). Order IDs are never reused, so a refilled iceberg tranche arrives as a new order with new priority. Hidden reserve is invisible in MBO, but it cannot jump the queue | `fill_exceeds_visible` |

My first probe (Phase 1) reported "7 to 9% of fills larger than the displayed size". That was a
bug in the probe: it did not clear the pending fill when a partial fill is followed by a
size-down modify. With the C++ book the share is zero.

## 2. Reconstruction checks, all 170 contract-days

| | 6E | 6J |
|---|---|---|
| Records replayed | 191.4 million | 112.0 million |
| Passive fills tested | 8.06 million | 6.68 million |
| L1 feed rebuilt from the L3 book identical to the published feed (quotes and trades, every day and window) | yes | yes |
| Order IDs not found on C / M / F | 0 / 0 / 6 | 0 / 0 / 21 |
| Fills at the head of the reconstructed FIFO queue | 92.1% | 96.0% |
|   train / validation / test | 94.1 / 91.6 / 90.7% | 97.8 / 93.5 / 97.6% |
| First order ahead of a non-head fill: cancelled in the same matching event | all 176,633 | all 89,164 |
|   later filled / modified / cancelled | 0 / 0 / 0 | 0 / 0 / 0 |
| Book crossed at an event boundary | 0.007% | 0.008% |
| Trades without an aggressor side (`N`, spread legs) | 0.17% | 0.28% |
| Replay speed (one core, in memory, M-series Mac) | 1.6 million records/s | 1.9 million records/s |

Read the non-head line carefully: it does not prove that the exceptions are self-match
prevention. It shows that every one of them has the footprint self-match prevention leaves (a
resting order at the front cancelled at the very time the aggressor arrives, with no later life)
and that no other kind of exception remains. MBO carries no firm identifiers, so the cause cannot
be confirmed from this data. For a simulated order the effect is small and conservative: an
order ahead of us that a real aggressor skips is still counted ahead.

Memory: about 100 MB per contract-day for the records (48 bytes each) plus the book; peak
resident size 104 MB on 6EH4 10 Jan 2024 (2.1 million records).

## 3. Shadow test: each fill model against what really happened

Every tenth real order that joined the best bid or offer (3.44 million for 6E, 1.48 million
for 6J) is copied into each fill model at the moment it arrives, as a hypothetical order of the
same size and price. The copy is withdrawn when the real order is cancelled, modified (other
than the size-down after a partial fill), loses priority, or the window ends. Since the real
order's outcome is in the data, each model's prediction can be scored.

| Model (6E, all days) | Real fills missed | False fills (share of unfilled orders) | Filled size vs real | Queue-ahead error, mean abs / bias (contracts) |
|---|---|---|---|---|
| touch | 99.1% | 0.01% | 0.01x | not tracked |
| through | 99.99% | 0% | 0.00x | not tracked |
| queue-behind | 40.9% | 0.22% | 0.62x | 3.7 / +3.7 |
| queue-proportional | 17.5% | 0.97% | 0.93x | 5.8 / -4.6 |
| l2-uniform | 2.4% | 2.7% | 1.22x | 8.0 / -7.7 |
| l2-prob (January cancel positions) | 5.3% | 1.9% | 1.10x | 5.9 / -5.3 |
| l2-age (rho fitted on January) | 31.2% | 0.39% | 0.71x | 3.7 / +3.7 |
| l3 | 0% | 0.38% | 1.04x | 0 / 0 |

6J (all days): touch 99.0% missed; queue-behind 37.8% missed, 0.15% false; queue-proportional
17.4% and 0.65%; l2-uniform 1.8% and 2.5%; l2-prob 4.4% and 1.9%; l2-age 25.4% and 0.38%;
l3 0% and 0.23%. The test set (July and August) gives the same ordering
(`shadow_by_model.csv`, `split = test`). The all-days rows include the January days on which l2-prob
and l2-age were calibrated, so for those two models the test-set rows are the out-of-sample ones.

Why the models fail the way they do:

- **Touch and through** fill a resting bid only when the best offer comes down to (or through)
  its price. For an order that joins the best bid that happens only after the whole bid queue
  has traded away, so nearly every real fill, which happens while the queue is being eaten, is
  missed. The published ES study found the touch rule optimistic because its quotes sat behind
  the best (2 ticks from the mid): whether touch is optimistic or pessimistic depends on where
  the order sits.
- **Queue-behind** never lets a cancellation help you, so it waits too long (bias +3.7
  contracts ahead).
- **Proportional and uniform rules** spread cancellations evenly over the queue. Measured in L3
  on January days, only 26% of cancelled size at the best was in the front half of the queue
  (`cancel_position_6e.csv`, `_6j.csv`): orders at the back cancel most. Even spreading
  therefore moves you forward too fast.
- **More detail can make an estimate worse.** The L2 models see every single cancellation; the
  L1 rules see only the net change of the best size between updates, where many add-then-cancel
  pairs offset each other. With a wrong cancellation model, the extra detail is extra error
  (l2-uniform overfills by 22% against 7% underfill for the L1 proportional rule).
- **Calibrating L2 does not carry over between populations.** rho (how much more likely a
  younger order is to cancel) was fitted on January by matching L3 queue positions of
  hypothetical join quotes (6E: 4096, the error curve flat above about 256, which means
  "cancellations come from behind first"; 6J: 32). On real orders the same model is
  conservative (misses 25 to 31% of fills). The cancellation that matters for a given order
  depends on who is behind it and how long they have been there, which L2 does not show.
- **L3** knows which orders are ahead, so cancellations ahead are seen exactly. Its only false
  fills are real orders that were cancelled at the instant an aggressor would have reached them
  (the self-match pattern of section 2). Its zero miss rate is true by construction, not
  evidence: an independent audit replayed a synthetic market matched last-in first-out, where
  only 31% of fills were at the head, and the L3 shadow still missed none. What the shadow test
  shows for L3 is how often FIFO is broken; whether L3 is right comes from section 2. The
  synthetic FIFO test (`tests/test_l3_replay.py`) checks the code, not the market.

## 4. What the simulator cannot know

The L3 model is the best available estimate of what a hypothetical order would have done, not
an observation. Its fills are counterfactual.

- **No market impact.** The aggressor that fills our hypothetical order also fills the
  historical orders behind it; in reality one of them would not have traded, and other traders
  might have reacted to our quote. With 1-contract quotes against queues of tens of contracts the
  first effect is small; the second cannot be measured from historical data.
- **Implied liquidity** (from calendar spreads) is part of the real best bid and offer but not
  of MBO. An implied order at our price can absorb aggressor volume before it reaches the
  outright queue (its priority rules are CME's and were not verified here). Not quantified; a
  few days of MBP-1, which includes implied prices, would measure how often the outright and
  consolidated best prices differ.
- **Hidden reserve** of iceberg orders cannot be seen until it shows up as a new order. It does
  not change our priority (refills queue behind us) but it means the displayed size understates
  the liquidity a large aggressor will meet.
- **Self-match prevention** cannot be predicted: it depends on who is trading with whom.
- **Latency** is modelled as fixed delays added to Databento's capture time (`ts_recv`), which
  is itself close to a colocated feed. There is no queueing at the gateway, no jitter, no
  throttling and no cancel-reject races beyond the order of events.
- **Fees** are applied per contract from the October 2024 CME schedule (the 2024 schedules in
  force on the trade dates could not be retrieved; `results/l3/FEES.md`).

Status: the book reconstruction is checked against every fill in the sample (section 2). The
L1 and L2 fill models are scored against real orders (section 3); the L3 fill rule is checked only
indirectly, through the reconstruction and on synthetic data, because the shadow test cannot fail
for it. The simulator is not "validated" for strategy P&L, because no fill of a strategy that did
not trade can be observed.

## 5. Independent audit (29 November 2026) and what changed

A separate reviewer read the code without this document's conclusions, ran the unit tests, built
synthetic markets and spot-checked one licensed day. Findings and what was done:

| Finding | Severity | Action |
|---|---|---|
| The L3 shadow test cannot miss a real fill: the copy sits right in front of the real order. A synthetic last-in first-out market still gave zero misses | important | claims reworded everywhere: the evidence for L3 is the head-of-queue test (section 2); the shadow test scores L1 and L2 only |
| Orders larger than one contract could be overfilled: in L3 the same crossing opposite order could fill us again on each modify; in L2 the crossing and trade-through rules filled the whole order whatever the opposite size | important | fills capped by the opposite order's size (L3, per opposite order ID) and by the print or the resting opposite size (L2); regression tests in `tests/test_l3.cpp` |
| A marketable order on arrival and the window-end close filled any size at the touch | minor | both walk the displayed book level by level |
| Fill notices used exchange time plus a delay while market data used capture time | minor | fill notices now reach the strategy at the capture time of the fill's record plus `fill_ns` |
| The strategy decided after each event even when several events arrived in one packet | minor | one decision per packet (records sharing `ts_recv`) |
| A book clear (R) in the middle of a file would not clear the models' resting orders | minor | not changed: no file in the sample has one (`clears` is 1 per day, the opening snapshot) |
| Days on which the strategy placed no orders (1 Jan, 29 Mar) enter the day-level t-tests as zero | minor | kept, as pre-registered ("every day reported"); it pulls means toward zero slightly |
| One regression-test assertion was always true | minor | replaced by the identity P&L after the close = P&L at the mid - cost of closing |
| Several sentences overstated results: the L1 "byte for byte" match presented as a check against the exchange; "none is profitable"; retail costs and the microprice family described as negative on every split | documentation | reworded; the numbers in sections 9 and 10 of the research log are rechecked after the rerun |

Checked by the reviewer and found correct: the A/C/M/F/T/R handling and priority rules, the
pending-fill accounting, the opening snapshot's order, event ordering and same-time ties, that the
original four rules run unchanged, P&L and markout signs and units, fee application, the
break-even definition, the t-tests and the pre-registered selection, and an exact reproduction of
one closed-loop day.

All experiments were rerun with the fixed code. The numbers in this document, the research log
and the README are from the rerun. What changed: the shadow test and the rho calibration not at all
(to four decimals for L1 and L3); the open loop by under 1% (one decision per packet leaves 780,778
filled 6E orders); the January selection of the 6E microprice setting (skew 0.1 instead of
0.3); and the 10-lot replication of the old study, where the L3 loss grew because crossing fills are
no longer counted twice (research log, entry 11). No conclusion changed.
