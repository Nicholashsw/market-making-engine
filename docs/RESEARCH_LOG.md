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
derived from the new L3 book is byte-identical to the published one on all 170 contract-days, so
the old results were computed from correct L1 data, and every L1/L2/L3 comparison below uses
identical inputs.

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
false fills for 1.0% (6E) and 0.7% (6J) of unfilled orders. The L3 model misses none and adds
0.4% and 0.2% (the self-match cases). In the ES study the quotes sat 2 ticks from the mid, behind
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
-0.055 after 30 s in 6E (-0.086 and -0.053 in 6J), over 784,598 (6E) and 596,669 (6J) filled
orders. At the fill the mid is half a tick away in our favour; 100 ms later it has moved more than
half a tick against us. The fills of a join-the-best quote are adversely selected: we are filled
most often when the queue is being eaten by someone who knows the price is about to move. Models
that overfill also flatter fill quality: l2-uniform's markouts are a third as bad as L3's because
its extra fills are the ones where the price did not move through.

**Belief now.** Passive fills at the best of a liquid FX future lose money before fees for a slow,
uninformed quoter. Any edge must come from choosing when to be in the queue, not from being in it.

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
from 26.5% (10 us) to 25.4% (100 us), 24.0% (1 ms) and 23.1% (10 ms), and the 100 ms markout
worsens from -0.062 to -0.076, -0.103 and -0.137 ticks (6J: -0.063, -0.086, -0.120, -0.159). One
millisecond of extra feed delay costs about as much as one millisecond of entry latency. At every
latency the markout is negative.

**Belief now.** Speed is worth something measurable (the 6E markout goes from -0.062 to -0.137 ticks
per fill between 10 us and 10 ms), but it does not turn join-the-best into a profitable rule on its own. The model
differences are small next to the latency effect, because all models see the same delayed orders.

**Limitation.** Latency is a fixed delay; real latency has jitter and queueing at the gateway,
and the fastest firms also see the exchange feed earlier than Databento's capture point.
