# Solutions

Try each exercise in [CURRICULUM.md](CURRICULUM.md) before reading these.

## Module 1

**1.1** (a) #2 with 2 contracts, then #3 with 2: four contracts at 100, in that order. #1 is gone.
(b) The adds, `C #1 x5` and `M #2 100 x2`. The T and the two F records change nothing on the book;
they report the trade. (c) It would count 5 contracts cancelled. The C follows `F #1 x5` in the
same trade: it removes an order that was filled, not one that was withdrawn. The book pairs each F
with the C (full fill) or size-down M (partial fill) that follows, which is why `cancel_after_fill`
and `modify_after_fill` are counted apart from `cancel_voluntary`.

**1.2** #9 was modified from 101 down to 100, which crossed the best bid of 100, so it traded as a
sell aggressor against #2. Databento reports the aggressor's own fill as an F at 100, while the
book still holds #9 at 101 until the closing C removes the stale entry. If that F were treated as a
passive fill of the 101 queue, #9 would usually not be at its front, and it would look like the
exchange had skipped the orders ahead of it. On 10 January 2024 these records made FIFO look
broken in about 2 more fills in every 100 than it really was (`L3Book.cpp`, `fill_aggressor_modify`).

## Module 2

**2.1** (a) Truth: 30 ahead, 8 cancelled ahead leaves 22, the 10 traded leaves 12, the 15 traded
eat the 12 and fill 3 of yours. **3 contracts.**
(b) Queue-behind: after the joins the price shows 42 (30 ahead, 12 behind, yours not shown). The
cancel of 8 leaves 34, still more than the 30 it thinks are ahead, so it assumes the cancel came
from behind: 30 ahead, then 20, then 5. **No fill.**
(c) Proportional: it removes 8 x 30/42 = 5.7 from ahead: 24.3, then 14.3; the 15 traded fill 0.7.
The engine uses whole contracts (8 x 30 / 42 rounds down to 5), so 25, then 15, and 15 traded is
not more than 15 ahead: **no fill.**
(d) Age rule, rho 32: share ahead = 30 / (30 + 32 x 12) = 0.072, so 0.6 of the 8 is taken from
ahead: 29.4, then 19.4, then 4.4 left. **No fill.**
Here every cancel was ahead, so every estimate misses a fill that the L3 model sees.

**2.2** The proportional rule takes half of any cancellation from the front half; the data says a
quarter. So it removes too much from ahead of you. The orders cancelling at the back are mostly
recent arrivals: automated quotes that join and pull within milliseconds when the price looks like
moving.

**2.3** An order joins behind you and cancels 200 microseconds later. An L2 model sees the cancel,
does not know it was the order that just joined behind, and credits part of it to the queue ahead,
so you move forward although nothing ahead changed. The L1 rule compares the best size between two
updates; a join and a cancel between them cancel out, so it sees nothing. More detail with a wrong
model of where cancels happen adds error.

## Module 3

**3.1** Touch: fills all 5 when the offer at 100 appears, the moment the price has moved through
you. Through: needs an offer below 100, so no fill. Queue rule: the first trade leaves 4 ahead, the
second (7) fills 3 on that message, and the remaining 2 fill when the offer at 100 appears with
nothing left ahead. The L3 model does the same as the queue rule here, because the queue it assumed
was the real one.

**3.2** The ES quotes sat two ticks from the mid, behind the best. Touch fills such a quote as soon
as the price reaches it, as if it were first at that price, although others queued there earlier:
optimistic. An order that joins the best can only be "touched" after its whole price level has
traded away, which is when the real order has long been filled or cancelled: pessimistic. Which way
the touch rule errs depends on where the order rests relative to the queue.

**3.3** Market impact: the aggressor that hit us would not have filled the order behind us, and
others might react to our quote; likely too favourable. Implied liquidity: an implied order at our
price could trade first; too many fills. Latency jitter and gateway queueing: our orders would
sometimes arrive later; too many and too good fills. Self-match prevention: an aggressor may skip
or cancel orders; the L3 model fills a few orders that reality would have cancelled (the 0.2 to
0.4% false fills). Hidden iceberg reserve: refills queue behind us, so it does not change our fills.

## Module 4

**4.1** (a) +0.5, -0.5, -0.5 and 0.0 ticks: average -0.125. (b) -0.125 x 6.25 = -US$0.78 per
contract. (c) The member fee adds US$0.351 per side, so about -US$1.13 per contract. The fee is
smaller than the adverse selection but makes a small loss bigger.

**4.2** (a) 0.5 (1 - p) - 0.5 p = 0.5 - p. (b) p = 0.5: you break even if the adverse move is no
more likely than not. (c) 0.5 - p = -0.076 gives p = 0.576: after a fill at the best, the price is
more likely to move against you than not.

**4.3** (550,211 x -0.019 + 163,253 x -0.147 + 6,520 x -0.766 + 60,794 x -0.178) / 780,778 =
-0.0644 ticks, the same as the overall 1 s markout of the L3 model in the table (-0.064). The
average hides that the fills from waiting in the queue are close to fair; the loss is in quotes that
were stale (left at a price the market abandoned, or arriving after the price had passed).

## Module 5

**5.1** 1 - exp(-20 L): 10 us 0.02%, 100 us 0.2%, 1 ms 2.0%, 10 ms 18.1%.

**5.2** The slower the quote, the more often the price has moved while an order or cancel is in
flight. A cancel that arrives late leaves a stale quote to be hit at a price the market has left,
and a new quote that arrives late trades as a taker or joins the new best behind everyone who got
there first. So markouts get worse (more stale fills) and the share filled at the best falls
(worse queue positions). The effect is large between 1 ms and 10 ms, small between 10 us and
100 us, because the chance of a move in flight grows with the delay.

**5.3** What matters is the time from the market changing to our order or cancel reaching the
exchange: feed delay plus entry latency. A millisecond lost on either side of that round trip
leaves the quote stale for the same extra millisecond.

## Module 6

**6.1** Fair = 100.5 - 0.3 x 5 = 99. Bid = floor(98.5) = 98, offer = ceil(99.5) = 100. An offer at
100 would sit on the best bid, so it is moved to 101. The skew lowered the bid by two ticks (buy
less while long); the offer cannot go lower without crossing the market.

**6.2** (100 x 10 + 101 x 90) / 100 = 100.9. Bid floor(100.4) = 100, offer ceil(101.4) = 102. The
large bid queue means buyers outnumber sellers at the touch, so the offer at 101 is the quote most
likely to be lifted just before the price ticks up; the rule steps away from it.

**6.3** 10 contracts x 1.5 ticks x US$6.25 = US$93.75 over one minute; over 16 minutes the standard
deviation is four times larger (square root of 16): US$375.

**6.4** q gamma sigma^2 (T - t) = 4 x 0.1 x 0.5 x 10 = 2 ticks below the mid.

## Module 7

**7.1** Member: 0.351 / 6.25 = 0.056 ticks per side, 0.112 per round trip. Retail: 2.461 / 6.25 =
0.394 ticks per side, 0.788 per round trip, most of a tick.

**7.2** Standard error = 711.40 / 1.456 = US$488.6. Interval -711.40 +- 2.093 x 488.6, about
-US$1,734 to +US$311: the data cannot tell a small profit from a large loss.

**7.3** p < 0.05 / 8 = 0.00625. Testing 26 configuration-product pairs at 5% with nothing working,
about 1.3 would look significant by chance (more if you also pick the best split).

**7.4** Break-even cost per side = gross P&L / contracts traded: the fee per contract at which net
P&L is zero. It is negative when gross P&L is already negative: the strategy loses before any cost,
and only a rebate larger than that amount would rescue it.

## Module 8

**8.1** The L1 and L2 models get each real order as a hypothetical one and are scored against what
happened to it, so their errors are measured against reality. The L3 copy sits directly in front
of the real order, so the real order's own fill always fills it: L3 cannot miss here, whatever the
market's matching rule (an audit showed it still misses nothing in a last-in first-out market).
Its false fills only count the FIFO exceptions again. The evidence for L3 is the head-of-queue test
of the reconstruction, and evidence for orders that never existed can only be indirect.

**8.2** rho describes how likely a cancelled contract is to have been behind rather than ahead of
the order, which depends on who is behind it and how long it has waited. Hypothetical join quotes
are re-placed every time the best moves, so they are always young and at the back of fresh queues;
real orders have every age and position. A parameter fitted on one mix is wrong for the other.

**8.3** One answer: buy new 6J MBO for a later period (a purchase decision for Nick), fix the rule
now (one tick behind, 1 contract, position limit 10, member fees, L3, 100 us), and pre-register a
one-sided test of mean daily net P&L. Power matters: with the day-to-day standard deviation of the
validation period (about US$1,330, from mean 241.37 and t 1.176 over 42 days), detecting US$250 a
day at t = 2 needs about 113 days; with the test period's (about US$4,048) about 1,050. A loss, or
t below 1 after the planned days, ends the idea.

**8.4** See `docs/L3_VALIDATION.md` (what was checked, and "What the simulator cannot know") and
the research log. Short versions: the rebuild is checked against every real fill and the fill rule
against real orders, but fills of orders that never existed cannot be observed; a one-lot quote
against queues of tens of lots changes little mechanically, and reactions cannot be measured; the
weakest part is that strategy P&L rests on a counterfactual with fixed latency and proxy fees over
20 test days.
