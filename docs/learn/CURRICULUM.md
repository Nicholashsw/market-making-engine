# Learning the project from first principles

Eight modules, about two evenings each. Every module has the idea in plain words, the one formula
that matters, exercises to do on paper first, and a task in the repo. Answers are in
[SOLUTIONS.md](SOLUTIONS.md). Exercises on the interactive notebooks (predict, then replay and
check) are in [`notebooks/interactive/EXERCISES.md`](../../notebooks/interactive/EXERCISES.md).

How to work: **predict before you compute, compute before you look, explain the answer aloud in
two sentences as if to an interviewer.** If you cannot explain it, redo the module.

Toy numbers in the exercises are invented to be easy to follow. Numbers marked *data* come from
`results/l3/tables/`.

---

## Module 1. What an exchange sends: market-by-order messages

**Idea.** The exchange publishes every change to every order: add (A), cancel (C), modify (M),
fill (F, the resting order that traded), trade (T, the aggressor's print) and clear (R). The book
is whatever those messages add up to. Top-of-book data (L1) keeps only the best price on each
side; market-by-price (L2) keeps the total size at each price; market-by-order (L3) keeps every
order.

**What CME and Databento actually do** (checked in this data, `docs/L3_VALIDATION.md`): a trade
arrives as one T plus one F per resting order filled, and the book changes only when a C (full
fill) or a size-down M (partial fill) follows. An order modified across the spread trades as an
aggressor and gets an F at its new price while the book still shows it at the old one.

**Exercise 1.1.** Rebuild the bid side after these messages (price in ticks, size in contracts):
`A #1 bid 100 x5`, `A #2 bid 100 x3`, `A #3 bid 100 x2`, `A #9 ask 101 x4`,
`T sell-aggressor 100 x6`, `F #1 100 x5`, `F #2 100 x1`, `C #1 x5`, `M #2 100 x2`.
(a) What is the bid queue at 100 at the end, in order? (b) Which messages changed the displayed
size? (c) A script that counts every C as a cancellation would report how many contracts
cancelled, and why is that wrong?

**Exercise 1.2.** Continue from 1.1: order #9 (offer, 101, 4 contracts) is still resting. The
next messages are `T sell-aggressor 100 x1`, `F #9 100 x1`, `F #2 100 x1`, `C #2 100 x1`,
`C #9 101 x4`. Explain what #9 did, why its F is at 100 although the book shows it at 101, and
why counting this F as a passive fill would make the 101 queue look as if FIFO had been broken.

**Repo task.** Read `orderbook/L3Book.cpp`, function `apply`. Find the lines that implement each
answer above. Then read the first four cases in `tests/test_l3.cpp`.

---

## Module 2. Queue position

**Idea.** At one price, orders trade first in, first out. Your fill depends on the size ahead of
you and how fast it disappears: trades at your price eat it from the front; cancellations ahead of
you move you up; cancellations behind you do nothing. With L1 or L2 data you see the size fall but
not where.

**Formula.** Fill = max(0, traded at your price - size ahead), capped by your size.
The L2 "age" rule assumes a share a / (a + rho b) of each cancellation was ahead (a ahead,
b behind). rho = 1 spreads it evenly (the proportional rule); a very large rho takes it all from
behind first (the queue-behind rule).

**Exercise 2.1.** You join the bid at 100 with 5 contracts behind 30. Then, in order: 12 contracts
join behind you; 8 contracts ahead of you are cancelled; a seller trades 10 at 100; a seller trades
15 at 100. (a) How many of your 5 contracts fill? (b) What does a queue-behind rule (every cancel
from behind, as long as the size at the price allows it) estimate? (c) The proportional rule?
(d) The age rule with rho = 32?

**Exercise 2.2.** *Data:* only about a quarter of the size cancelled at the best is in the front
half of the queue (`results/l3/cancel_position_6e.csv`, the value at z = 0.50). Explain in one
sentence why the proportional rule therefore moves you forward too fast, and who the orders
cancelling at the back probably are.

**Exercise 2.3.** Why did an L2 model that sees every cancellation do *worse* than the L1
proportional rule that sees only net size changes? (Hint: think about an order that joins behind
you and cancels 200 microseconds later.)

**Repo task.** Write a Catch test in `tests/test_l3.cpp`: three orders rest at 100, a hypothetical
`L3Model` order joins, one order *behind* it is cancelled, then one *ahead* of it. Assert the size
ahead after each step. Build and run `./build/unit_tests "[l3]"`.

---

## Module 3. Execution models

**Idea.** A backtest needs a rule for when a resting order is filled. Price rules (touch: the
opposite best reaches your price; through: it passes it) ignore the queue. Queue rules count size
ahead. The L3 model knows the queue. The shadow test scores them against real orders whose fate is
known.

**Exercise 3.1.** You join the bid at 100 with 5 contracts behind 10; the offer is 101. A seller trades 6
at 100, then 7 at 100, emptying the bid at 100; the best bid becomes 99 and someone offers at 100.
For touch, through and a queue rule: does your order fill, how much, and on which message?

**Exercise 3.2.** *Data:* in the shadow test the touch rule misses 99.1% of the real fills of 6E
orders that joined the best (`tables/shadow_by_model.csv`). In the ES study the touch rule looked
*optimistic*. Reconcile the two in three sentences (hint: where were the ES quotes?).

**Exercise 3.3.** The L3 model is counterfactual: list three things it cannot know, and for each
say whether it makes simulated fills too many or too few.

**Repo task.** Run the shadow test on the synthetic stream:
`python3 -m pytest -q tests/test_l3_replay.py -k shadow` and read the test. Then change the
synthetic generator so that 5% of trades skip the first order in the queue (cancel it in the same
event, like self-match prevention) and predict what happens to the L3 false-fill count before you
run it.

---

## Module 4. Adverse selection and markouts

**Idea.** You are filled most often when you would rather not be. A passive buy at the bid is
filled when a seller crosses the spread, and sellers who cross are more often right than wrong over
the next seconds. A markout measures it: for a buy at price p, markout(h) = mid(t + h) - p, in
ticks; for a sell, p - mid(t + h).

**Exercise 4.1.** Four buys at the bid of 100 (mid 100.5 at each fill). One second later the mid is
100.5, 99.5, 99.5 and 100.0. (a) Markout of each, and the average? (b) In dollars per contract
for 6E (one tick is US$6.25)? (c) Compare with the member fee of US$0.351 per side.

**Exercise 4.2.** A one-tick market. After a fill at the bid the price either stays (mid half a
tick above you) or moves one tick against you (mid half a tick below). (a) Write the expected
markout as a function of p, the probability of the adverse move. (b) At what p do you break even
before fees? (c) *Data:* the 100 ms markout of join-the-best quotes under L3 in 6E is -0.076
ticks. What p does that imply?

**Exercise 4.3.** *Data:* split by how the fill happened (6E, 1 s, `tables/open_loop_by_model.csv`):
queue fills -0.019 ticks on 549,924 contracts, fills at a price the market abandoned -0.147 on
163,959, fills of quotes that arrived already crossed -0.172 on 64,180, trade-throughs -0.769 on
6,535. Compute the contract-weighted average and compare it with the overall 1 s markout in the
same table. What does the split tell you that the average hides?

**Repo task.** In `notebooks/l3/04_adverse_selection_and_latency.ipynb`, find the cell that plots
markout curves and add a curve for one model you choose. Re-execute the notebook.

---

## Module 5. Latency

**Idea.** Three delays matter: seeing the market (feed), getting an order in (entry), getting it
out (cancel). A slow quote is stale: it sits at a price the market has left, or arrives after the
price has passed it and trades as a taker.

**Formula.** If the best price changes as a Poisson process with rate lambda per second, the chance
that it changes during a delay L is 1 - exp(-lambda L).

**Exercise 5.1.** Take lambda = 20 changes per second. Probability that the price moves while
your order or cancel is in flight for 10 us, 100 us, 1 ms, 10 ms?

**Exercise 5.2.** *Data:* under L3 in 6E the 100 ms markout is -0.062 ticks at 10 us entry
latency and -0.137 at 10 ms; the share of orders filled falls from 26.5% to 23.1%
(`tables/latency.csv`). Use 5.1 and Module 4 to explain both directions in four sentences.

**Exercise 5.3.** Why does one millisecond of extra *feed* delay cost about as much as one
millisecond of *entry* latency in these results?

**Repo task.** On the synthetic stream, run `build/l3_replay quote` twice with `entry_ns=10000` and
`entry_ns=10000000` and count fills by reason in `fills_out` (reason `m`: marketable on arrival).
Predict the direction first.

---

## Module 6. Inventory and quoting rules

**Idea.** Every fill changes your position, and a position moves with the price. Market makers lean
their quotes against inventory so it mean-reverts, and use signals (microprice, order flow) to
avoid quoting where they are about to be run over.

**Formulas.** Inventory skew: fair = mid - k q. Avellaneda-Stoikov reservation price:
r = s - q gamma sigma^2 (T - t). Microprice = (bid x ask_size + ask x bid_size) /
(bid_size + ask_size). Quotes: bid = floor(fair - h), ask = ceil(fair + h), never crossing.

**Exercise 6.1.** Mid 100.5 (bid 100, offer 101), h = 0.5, k = 0.3, position +5. Fair value,
bid and offer? Which quote did the skew move, and why is the offer not at 100?

**Exercise 6.2.** Bid 100 with 90 contracts, offer 101 with 10. Microprice? With h = 0.5 and no
skew, where does a microprice quoter bid and offer, and why is that sensible?

**Exercise 6.3.** You are long 10 contracts of 6E. The mid moves with a standard deviation of
1.5 ticks per square root of a minute. One-standard-deviation P&L over 1 minute and over 16
minutes, in dollars?

**Exercise 6.4.** Avellaneda-Stoikov with gamma = 0.1 per tick, sigma^2 = 0.5 ticks squared per
second, 10 seconds to the horizon, q = 4. How far is r below the mid?

**Repo task.** Read `strategy/Quoter.hpp` and the last test case in `tests/test_l3.cpp`. Add one
assertion for exercise 6.2.

---

## Module 7. Costs and statistics

**Idea.** Edge per fill is a fraction of a tick, so costs decide everything, and with few days the
noise is large. A result counts only if it was planned before it was seen and survives the number
of tests tried.

**Exercise 7.1.** Express the member fee (US$0.351 per side) and the retail all-in cost
(US$2.461 per side) in ticks of 6E. What is a round trip in each?

**Exercise 7.2.** *Data:* 6E, one tick behind the best, test set: mean -US$636.72 a day after member
fees, t = -1.410, 20 days (`tables/closed_selected.csv`). Standard error of the mean? An approximate
95% confidence interval (t with 19 degrees of freedom: 2.093)?

**Exercise 7.3.** Eight pre-registered tests at 5% with a Bonferroni correction: what p-value is
needed? If instead you had tried all 13 configurations x 2 products and reported the best on the
test set, how many "significant at 5%" results would you expect by chance if nothing worked?

**Exercise 7.4.** Define break-even cost per side. Why can it be negative, and what does a negative
break-even mean for the strategy?

**Repo task.** Run `python3 tests/test_l3_claims.py` and pick three numbers from
`docs/RESEARCH_LOG.md`; find the file and column each comes from.

---

## Module 8. Research design: what you can and cannot claim

**Idea.** A backtest of a strategy that never traded is a counterfactual. What can be checked:
the data (the rebuild against every fill), the fill model (against real orders whose fate is
known), and the honesty of the process (a plan fixed before the runs, every day reported,
negative results kept).

**Exercise 8.1.** Write, in five sentences, why the shadow test is informative for the L1 and L2
models but cannot fail for L3, and what the evidence for L3 is instead.

**Exercise 8.2.** The l2-age model was calibrated on January on hypothetical quotes and then
missed a quarter of the fills of real orders. Explain why a calibration can be right for one
population of orders and wrong for another.

**Exercise 8.3.** The one rule that stayed positive (6J, one tick behind) has t-statistics below
1.3 on every split. Design the next experiment: data, rule, what is fixed in advance, what result
would change your mind.

**Exercise 8.4.** Answer aloud, two minutes each: "Your fills are simulated, how do you know they
are right?" "Why would your one-lot quote not change the market?" "What is the weakest part of
this project?"

**Repo task.** Read `results/l3/PREREG.md` and its two amendments. For each amendment, say whether
it could have been influenced by results, and why or why not.
