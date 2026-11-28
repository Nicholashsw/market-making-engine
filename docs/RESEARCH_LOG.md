# Research log: market making on CME 6E and 6J, from L1 to order-level replay

Each entry keeps the belief I started with, what I did to test it, what happened, and what I
believe now. Numbers come from `results/l3/tables/` (`tools/l3_tables.py`) unless another file
is named. The plan for the quoting experiments was fixed before they ran (`results/l3/PREREG.md`).

Status labels: **validated** (tested on the full sample with the result stated), **preliminary**
(tested on part of the sample, or the test has a known weakness), **untested**, **rejected**.

| # | Belief before | Status now |
|---|---|---|
| 1 | The MBO pipeline throws away the order-level information | validated |
| 2 | CME matches 6E and 6J strictly first in, first out | validated, with one kind of exception |
| 3 | Hidden (iceberg) size shows up in 7 to 9% of fills | rejected (my own probe bug) |
| 4 | The touch rule is the optimistic one | rejected as a general statement |
| 5 | More granular data gives better fill estimates | rejected as a general statement |
| 6 | An L2 queue model calibrated on L3 data carries over | rejected |
| 7 | Joining the best bid and offer earns about half a tick | rejected |
| 8-12 | latency, strategies, costs, the old FX study, ES | see below |

---

## 1. The MBO pipeline keeps only top of book

**Belief before.** `tools/mbo_feed.py` rebuilds every order and then exports only the best bid,
best offer and trades, so the queue information is lost.

**Why it matters.** A resting order is filled when the queue ahead of it is gone. Without the
queue, a simulator has to guess where cancellations happen.

**Test.** Read the code; rebuild the book in C++ from the same records keeping every order; derive
the L1 feed from the new book and compare it with the published feed.

**Result (validated).** True. The script kept a map from order ID to (side, price, size) only to
sum sizes by price; it wrote the best level on each event boundary and the aggressor-side trades,
and dropped trades without an aggressor side (0.17% of 6E trades, 0.28% of 6J). The L1 feed
derived from the new L3 book is byte-identical to the one the old script wrote on all 170
contract-days. Both come from the same MBO data, so this checks that the two pipelines agree (and
that every L1/L2/L3 comparison below uses identical inputs), not that either matches CME's own
best prices, which include implied orders.

**Belief now.** The old study was L1 built from L3 data, not order-level execution.

---

## 2. FIFO matching

**Belief before.** CME matches outright FX futures first in, first out.

**Intuition.** Under FIFO, your place in the queue is decided by when you arrived; a cancellation
ahead of you moves you up, one behind you does not.

**Test.** (a) The instrument definitions carry the matching algorithm. (b) Rebuild each queue and
check, for every passive fill, whether the order filled is at the front of its queue.

**Numbers.** Example: three bids at 100 of 5, 3 and 2 contracts arrive in that order. A seller
hits 6 contracts. FIFO fills the 5 first and 1 of the 3. If the data instead showed the 3 filled
first, the rebuilt queue would be wrong somewhere.

**Result (validated, with an exception).** All definitions say `F` (FIFO). 92.1% of 6E and 96.0%
of 6J passive fills (8.06 and 6.68 million) hit the front of the rebuilt queue. Two rules made
this work: (i) a size-down modify keeps priority, anything else loses it (making every modify lose
priority drops the head share to 85% on a test day); (ii) about 2% of `F` records are not passive
fills at all: an order modified across the spread trades as an aggressor and Databento sends an F
for it at its new price. Every one of the remaining exceptions (176,633 in 6E, 89,164 in 6J) looks
the same: the order ahead was cancelled in the very matching event in which the aggressor arrived,
and never traded or changed later. That is the footprint of self-match prevention (the exchange
cancels a resting order rather than let the same firm trade with itself).

**Uncertainty.** MBO has no firm IDs, so self-match prevention is the explanation that fits every
case, not a proven one.

**Belief now.** FIFO with CME's modify rules describes this market. A queue model built on it is
right about which order gets filled for 92 to 96% of fills; the rest are unpredictable from data.

**Confounders.** Implied orders from spreads are not in MBO; if an implied order at our price took
volume first, the rebuilt queue would not show it.

---

## 3. Hidden size

**Belief before (Phase 1 probe).** 7.1% (6E) and 9.5% (6J) of fills were larger than the order's
displayed size, which I read as iceberg orders.

**Result (rejected).** That was a bug in my probe. After a partial fill CME sends a size-down
modify, not a cancel; the probe did not clear the "filled but not yet removed" size on that
modify, so later fills looked too big. With the C++ book the share is 0 of 15.1 million fills.
Order IDs are never reused, so a refilled iceberg tranche arrives as a new order with new
priority.

**Belief now.** Hidden reserve exists in the market but is invisible in MBO until it is shown, and
it cannot jump ahead of a resting order. The lesson I keep: check a surprising number against a
second implementation before explaining it.

---

## 4. Which fill rule is optimistic

**Belief before.** From the ES study: the touch rule (fill as soon as the opposite best reaches my
price) is optimistic; queue rules are more realistic.

**Test (shadow test).** Copy every tenth real order that joined the best bid or offer into each
fill model, as a hypothetical order of the same size and price, and score each model's prediction
against what happened to the real order: 3.44 million orders in 6E and 1.48 million in 6J.

**Numbers.** A bid joins the best at 100 behind 30 contracts. It can only fill while sellers are
working through those 30. The touch rule waits until the best offer is at 100, which can only
happen after the whole bid queue at 100 has gone, by which time the real order is usually filled
or cancelled.

**Result (validated).** For orders at the best, touch misses 99% of real fills and through misses
nearly all. Queue-behind misses 41% (6E) and 38% (6J); queue-proportional misses 17% and adds
false fills for 1.0% (6E) and 0.7% (6J) of unfilled orders. The L3 model cannot be scored this
way: its copy sits directly in front of the real order, so it fills whenever the real order does
and cannot miss (an independent audit showed it still misses none in a market that is not FIFO).
Its false fills are the self-match cases of entry 2; the evidence for L3 is entry 2. In the ES study the quotes sat 2 ticks from the mid, behind
the best; there the touch rule fills when the market merely reaches the quote, which is why it
looked optimistic.

**Belief now.** No fill rule is optimistic or pessimistic in general; it depends on where the order
rests relative to the queue. At the best, price-based rules are useless and queue rules are
needed.

---

## 5. More granular data, better estimates

**Belief before.** L2 (size at every level) should beat L1 (best level only), and L3 should beat
both.

**Test.** Same shadow test and the open-loop test (one quote rule, identical orders to every model,
L3 as the reference). Measured in L3 on January days: where in the queue are the cancelled
contracts?

**Result (rejected as a general statement).** Only 26% of the size cancelled at the best was in the
front half of the queue: orders at the back cancel most. An L2 model that spreads each cancellation
evenly over the queue (l2-uniform) overfills real orders by 22% (6E) and 12% (6J), worse than the L1
proportional rule (7% and 13% under). The L1 rule sees only net changes of the best size, so many
add-then-cancel pairs at the back cancel out before it sees them; the L2 model sees every single
one and credits part of each to the queue ahead. More detail with the wrong model of where
cancellations happen is more error. L3 removes the guess and is the only model close to reality
on both missed and false fills.

**Belief now.** Granularity helps only together with a correct model of what the extra data means.
L3 helps because it removes a model (where cancellations happen), not because it is more data.

---

## 6. Calibrating the L2 model

**Belief before.** Fit the L2 model's cancellation rule to L3 on training days and it is fixed.

**Test.** Two calibrations on January only: (a) the measured cancel-position curve (l2-prob);
(b) one parameter rho, how much more likely a contract behind the order is to be the one cancelled
than a contract ahead (l2-age, share ahead = a / (a + rho b)), chosen to minimise the queue-ahead
error of hypothetical join quotes against L3.

**Result (rejected).** (a) still overfills (10% in 6E). (b) chose rho = 4096 for 6E (the error
curve is flat above about 256, which means "take cancellations from behind first", the old
queue-behind rule with depth) and 32 for 6J. On hypothetical join quotes in later months it is
close to L3 (97 to 98% of L3's fills). On real orders (shadow test) it is conservative: it misses
31% (6E) and 25% (6J) of real fills. The right cancellation share depends on how long the order has
waited and who joined behind it, and real orders and our quotes differ in both.

**Belief now.** An L2 queue model is calibrated to a population of orders, not to a market. If L3
data exists, use it; if only L2 exists, report results under both queue-behind and proportional as
bounds.

---

## 7. Joining the best earns half a tick

**Belief before (pre-registered prediction 2).** Joining the best earns half a tick against the mid
at the fill, and most of it is lost within a second.

**Test.** Open loop: join the best bid and offer with 1 contract, requote when the best moves, same
orders for every model, 100 us order entry and cancel latency. Markout = mid later minus fill price
(for a buy), in ticks.

**Result (rejected: worse than predicted).** Under L3 the markout is -0.076 ticks after 100 ms and
-0.055 after 30 s in 6E (-0.085 and -0.053 in 6J), over 780,778 (6E) and 593,795 (6J) filled
orders. At the fill the mid is half a tick away in our favour; 100 ms later it has moved more than
half a tick against us. The fills of a join-the-best quote are adversely selected: we are filled
most often when the queue is being eaten by someone who knows the price is about to move. Models
that overfill also flatter fill quality: l2-uniform's markouts are a third as bad as L3's because
its extra fills are the ones where the price did not move through.

**Refinement (split by how each fill happened, `open_loop_by_model.csv`, columns by reason).**
The average hides two kinds of fill. Fills where the queue ahead was used up (`q`, 550,211 of
790,482 contracts in 6E) are close to break-even after one second: -0.019 ticks (6J -0.031),
spread included. The loss sits in stale quotes: an order left alone at a price everyone else had
abandoned, until an opposite order arrived at it (`c`, -0.147 in 6E, -0.168 in 6J), and an order
that reached the exchange already crossed after the 100 us entry latency and traded as a taker
(`m`, -0.178 and -0.221). The first reading of this entry ("filled when an informed aggressor eats
the queue") was mostly wrong: the queue fills themselves are nearly fair; staleness is the cost.
This split was first seen by the interactive notebooks (PR #1) on three 10-minute slices and then
confirmed here on all days.

**Belief now.** Passive fills at the best of a liquid FX future lose money before fees for a slow
quoter, and the loss comes from quotes that are stale: not moved in time when the price leaves
them, or arriving after the price has passed. Even the true queue fills earn less than a member's
fee (-0.019 ticks is about US$0.12 against US$0.351 per side). Any edge must come from speed and
from choosing when to be in the queue, not from being in it.

---

## 8. Latency

**Belief before (pre-registered prediction 4).** Slower order entry lowers fills at the best and
worsens markouts.

**Intuition.** When the best price moves, the quoter that arrives first at the new price is first
in its queue. Arriving later puts you behind more volume, and a slow cancel leaves a stale quote
out to be hit by someone who has already seen the price move.

**Test.** Open loop, join the best, 1 contract, L3 model plus queue-proportional and l2-age; order
entry and cancel latency 10 us, 100 us, 1 ms, 10 ms; extra feed delay 0 or 1 ms (`latency.csv`).

**Result (validated, direction as predicted).** Under L3 in 6E the share of orders filled falls
from 26.8% (10 us) to 25.6% (100 us), 24.1% (1 ms) and 23.3% (10 ms), and the 100 ms markout
worsens from -0.062 to -0.076, -0.102 and -0.135 ticks (6J: -0.063, -0.085, -0.119, -0.158). One
millisecond of extra feed delay costs about as much as one millisecond of entry latency. At every
latency the markout is negative.

**Belief now.** Speed is worth something measurable (the 6E markout goes from -0.062 to -0.135 ticks
per fill between 10 us and 10 ms), but it does not turn join-the-best into a profitable rule on its own. The model
differences are small next to the latency effect, because all models see the same delayed orders.

**Limitation.** Latency is a fixed delay; real latency has jitter and queueing at the gateway,
and the fastest firms also see the exchange feed earlier than Databento's capture point.

---

## 9. Strategy families under realistic execution (closed loop)

**Belief before (pre-registered prediction 3).** No family survives member fees on the test set;
gross P&L, if positive, comes from the spread.

**Economic intuition per family.**
- *Fixed spread:* earn half the spread on each fill; the risk is being filled just before the price
  moves (adverse selection).
- *Inventory-adjusted:* the same, but lean the quotes against the position, so the position mean
  reverts and less inventory risk is carried: fair = mid - k * position.
- *Microprice:* the queue sizes predict the next move; fair = (bid * ask_size + ask * bid_size) /
  (bid_size + ask_size). Example: bid 100 with 90 lots, offer 101 with 10 lots gives 100.9, so the
  rule stops offering at 101, the quote most likely to be lifted just before the price goes up.
- *Queue-aware with an adverse-selection filter:* microprice plus two controls, pull a quote whose
  own side is outweighed (level-one share below a threshold) and keep an order near the front of its
  queue rather than move it one tick, because priority is worth something.

**Design.** 1 contract per quote, position limit 10, 100 us latencies, fills fed back into the
quotes, every position closed at the touch at 20:00 UTC. Twelve configurations per product, chosen
before the runs; one per family chosen on January by mean daily P&L after member fees under L3;
February and March validate; July and August test once. Eight tests, Bonferroni line p < 0.00625.
Files: `closed_by_config.csv` (every configuration, model and split), `closed_selected.csv`.

**Result (validated: nothing survives).** Under L3 and member fees, test set:

| Family (configuration chosen on January) | 6E mean per day (t) | 6J mean per day (t) |
|---|---|---|
| fixed, one tick behind the best | -US$711.40 (-1.456) | +US$757.60 (0.837) |
| inventory, one tick behind, skew 0.1 | -US$320.78 (-2.135) | -US$225.21 (-1.045) |
| microprice, one tick behind (6E skew 0.1, 6J skew 0.3) | -US$401.46 (-2.003) | -US$328.08 (-2.518) |
| queue-aware, join, skew 0.3, toxic 0.2 | -US$1,157.90 (-3.627) | -US$6,547.15 (-2.982) |

(After the audit fixes the January selection for 6E microprice moved from skew 0.3 to skew 0.1;
both settings lose on the test set.)

Only the 6E queue-aware result clears the Bonferroni line, and it is a loss. Every configuration
that joins the best loses before any fee: the fixed join quote loses US$4,672.01 a day gross on
January 6E days over 11,504.43 contracts a day (t -5.985), and its break-even cost is negative
(-US$0.406 per contract per side): no fee level makes it pay. The microprice and toxic filters
trade far less and lose less per day; their gross P&L is negative on train and test, with one
exception on validation (6E microprice one tick behind, +US$118.90 a day gross).

The one pattern that stays positive on every split is 6J quoted one tick behind the best: after
member fees +US$247.87 (train), +US$241.37 (validation), +US$757.60 (test) a day, at 47.91 to
176.00 contracts a day. The t-statistics are 0.848, 1.176 and 0.837: indistinguishable from zero.
In 6E the same rule is +US$135.12, +US$246.52 and -US$711.40.

**Why.** A quote at the best is filled when an aggressor clears the queue, which is the moment the
price is about to move (entry 7). Waiting one tick behind means being filled only when the price
has already come to you and often bounces, which is closer to a mean-reversion bet than market
making, and it trades too rarely to measure.

**Belief now.** A slow, small, fee-paying quoter cannot make markets profitably in 6E or 6J by any
of these rules. The microprice signal is real (it cuts adverse selection) but too weak to pay for
being at the best.

**Confounders.** Fixed latency; no market impact; fees from the October 2024 schedule; the test
period is the August 2024 yen carry unwind, a stressed regime, so test results mix a regime change
with out-of-sample error.

---

## 10. Costs and break-even

Member exchange fees (US$0.351 per contract per side including NFA) are small next to the
adverse-selection loss of join-the-best quoting, so they do not decide the answer: gross P&L is
already negative. Fees decide it only for the rules that are near zero gross: 6E one tick behind
breaks even at US$2.296 per side on January but is negative on test (-US$14.317), so no fee
level helps there. Retail all-in costs (US$2.461 per side) turn every family negative on every
split except the fixed one-tick-behind rule, which stays positive in 6J (+US$122.37, +US$140.29,
+US$386.24 a day on train, validation and test) and on 6E validation (+US$139.71), never
significantly (`closed_by_config.csv`, columns `mean_all_in_retail_usd`). Exchange fees and all-in costs are
kept apart in `FEES.md`; the all-in rows include estimated brokerage, not exchange data.

---

## 11. Why the original 6E/6J study failed

**What it was.** The ES engine's settings (quotes 2 ticks from the mid, 10 lots, skew 0.05,
position limit 200) run on 6E and 6J under the four L1 fill rules, mid rounded down and in
half-ticks, January to March and July to August 2024, pre-registered (`results/PREREG.md`), results
on the local branch `fx-study`, now copied to `results/fx_mm/`.

**What it found.** No mean P&L test cleared Bonferroni. The only tests that did (4 of 80) were the
6J slope of daily P&L on the day's price move with the rounded mid, for example -US$26.63 per tick
(t -5.101) under touch (`tests.csv`). With the half-tick mid that slope is +US$6.59 (t 1.449) and
nothing clears (`summary.csv`, `ols_on_move_main`).

**Why it failed, now measured.**
1. *Rounding the mid down* skewed every quote, so the book drifted into a position and P&L tracked
   the day's move. That was the "significant" result, and it was an artefact.
2. *Quotes behind the best are filled when the market comes to them.* Re-running the same quoting
   under every fill model (configuration `replication`, never a selection candidate), the 1 s
   markout is -1.44 ticks per contract under L3 in 6E and -0.58 in 6J (all days).
3. *The fill rule changed the size of the loss but not its sign.* All days, member fees: 6E
   -US$1,592.41 a day under L3, -US$1,190.71 under queue-proportional, -US$1,110.21 under touch;
   6J -US$870.30, -US$518.84 and -US$1,059.78. Queue-proportional overstated the volume (6E 293.01
   contracts a day against 176.96 under L3) and understated the loss. (Before the audit fix, the
   L3 model double-counted fills from crossing orders for these 10-lot quotes and showed the
   opposite, a smaller loss under L3; see `docs/L3_VALIDATION.md`, section 5.)
4. *There were no fees*; they make every number above worse.

**Belief now.** The old study's conclusion (no reliable profit) stands, but for better reasons:
it was not the regime or the events, it was quoting behind the best into adverse selection, plus a
rounding artefact that made a directional effect look like a finding.

---

## 12. ES and the next experiment

**ES order-level data.** Not bought. `tools/es_mbo_cost.py` prices (does not download) ESZ6 MBO
for the 21 sessions of the ES study, as full UTC days (an order book needs the snapshot at 00:00
UTC) and as the 13:30 to 20:00 window for comparison, plus a 1-session and a 3-session pilot. It
needs the Databento API key (how to run it without exposing the key: `START_HERE.md`). Offline
estimate (`--estimate`, `results/l3/es_mbo_estimate.csv`): both earlier Databento bills work out at
US$1.676 per GB; scaling the ES mbp-1 record counts by the ratio of order-level to top-of-book
records seen in 6E/6J gives US$26.24 to US$66.11 for the 21 full days (US$109.81 if the ES book is
far busier than any FX day, an assumption), US$2.0 to US$8.36 for 16 Oct 2026 alone and US$2.58 to
US$10.8 for the first three sessions. A pilot day costs little and shows the true ratio first.
Value: ES has queues of hundreds of contracts at the best and pro-rata-free FIFO, so it would show
whether the fill-model errors measured here grow with queue length, on exactly the sessions where
the touch rule produced the large published gain on 16 October.

**Next highest-value experiment.** A pre-registered test of the one pattern that stayed positive
(6J, one tick behind the best) on new 6J data, with the rule fixed now, because three positive
splits with t below 1.3 are a hypothesis, not a result. Second: a few days of MBP-1 (which carries
implied prices) to measure how often implied liquidity changes the best price the outright queue
model assumes.
