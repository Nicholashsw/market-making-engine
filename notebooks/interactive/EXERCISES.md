# Exercises: predict, then check

Each exercise names a notebook, a control setting and a step. Write your prediction down before
you look. Every answer is a number the notebook prints or draws, so you can check it yourself;
numbers from the full 85-day L3 study cite the table they come from.

Run a notebook with `marimo edit notebooks/interactive/<name>.py` (licensed data needed for
01, 02 and 04; see `README.md`). In notebook 01 the player under the controls shows "k / N"; step k
in these exercises is that k.

## Notebook 01: one order in the queue

Defaults: bid, joining at 350 s. The replay has 23 steps.

**1. How the queue empties.** Before pressing play: our order joins with 34 contracts in 18 orders
ahead of it. Over the replay, how many of those 34 contracts will leave by trading, and how many
by cancelling?

<details><summary>Answer</summary>

21 are cancelled or cut, 12 trade, 1 leaves because its order moves price (the line under the
player: "Where the queue ahead went"). Most of the queue ahead disappears by cancels, not trades.
This is why the engine's assumption about where cancels come from (notebook 02) matters so much.
</details>

**2. One cancel.** Step to 9: 20 contracts ahead. Step 10 is order ..395, which is ahead of us,
cancelling 5. How many are ahead after step 10?

<details><summary>Answer</summary>

15. A cancel ahead of us moves us forward one for one. L1 sees the same 5-contract drop in the bid
size, but cannot tell whether those 5 were ahead of us or behind us.
</details>

**3. A trade that stops just short.** At step 17 a seller trades 10 contracts at our price. Step 16
shows 10 ahead. Are we filled at step 17?

<details><summary>Answer</summary>

No. FIFO gives all 10 contracts to the orders ahead of us; steps 18 to 22 show five fill messages
taking the queue ahead from 10 to 0. We are filled at step 23, 272.8 ms after joining, when an
offer moves to our price and trades with us. A touch rule (fill when the opposite best reaches our
price) and the order-level rule agree here only because the queue ahead was already empty.
</details>

**4. Orders that join behind us.** Set the join time to 285 s (bid). At step 14 order ..797 joins
at our price for 1 contract, with 11 ahead of us. How many are ahead after step 14? At step 17 the
same order cancels: how many then?

<details><summary>Answer</summary>

11, then still 6 (steps 15 and 16 were cancels ahead). An order that joins after us is behind us;
its arrival and its cancel never change our place. The order fills at step 22, 315.4 ms after
joining.
</details>

**5. A queue that does not move.** Set the side to offer and the join time to 420 s. 34 contracts
are ahead. Will the order fill within the 80 steps shown?

<details><summary>Answer</summary>

No. After 80 steps (41.0 s) only 2 of the 34 contracts ahead have left (one cancelled, one moved
its price); almost every step is an order joining or leaving behind us. Joining at the best does not guarantee a fill: if the
orders ahead are patient, we wait, and the price can move away first.
</details>

## Notebook 02: the engine's queue rules against the order-level count

**6. Which way is each rule wrong?** In the table "Result on 200 placements", the order-level count
gives the mean contracts ahead while waiting. Before you look: will `queue-behind` be above or
below it, and `queue-proportional`?

<details><summary>Answer</summary>

Order-level 22.3, `queue-behind` 25.0 (+2.7), `queue-proportional` 18.6 (-3.7). `queue-behind`
assumes no cancel is ahead of us, so it is too high. `queue-proportional` assumes cancels come
from ahead in proportion to the queue ahead (21% of resting size here), but only 18% of cancelled
volume was ahead of us, so it moves us forward too fast. The truth sits between the two rules on
this slice.
</details>

**7. Latency.** In "Latency: arriving later", the order is priced at the best when decided and
arrives L later. Predict the contracts at our price on arrival and how often the price is still
the best, at 10 ms and at 1 s.

<details><summary>Answer</summary>

0 ms: 37.8 contracts, still best 100%. 10 ms: 37.5 and 98%. 1 s: 41.4 and 68%. On this calm
slice (107 messages a second) 10 ms barely changes the queue; what latency costs is the price
moving away. One slice, so this says nothing about busy markets.
</details>

## Notebook 03: inventory skew (HYPOTHETICAL toy)

**8. What skew buys.** Defaults δ = 2 ticks, α = 0. Compare k = 0 with k = 0.05 in the table under
the sample paths. Predict inventory sd and fills per hour for each.

<details><summary>Answer</summary>

HYPOTHETICAL toy, not market evidence. k = 0: inventory sd 19.9 contracts, 825 fills per hour.
k = 0.05: 2.9 contracts and 834 fills per hour. Skew cuts inventory risk several-fold without
costing fills, because the fill-rate curve is convex: the side moved closer gains more fills than
the other side loses. The cost is edge per fill (2.13 against 2.10 ticks from the mid).
</details>

## Notebook 04: fill models on the same events

**9. Who fills.** Default slice 6EH4, 10 January 2024, open loop; default window centred at 561 s.
Before looking at the raster: in this window, will `touch` fill more or less often than `l3`?

<details><summary>Answer</summary>

Less: 9 market events filled at least one model; `l3` filled on all 9, `touch` on 3, both on 3.
The 6 that only `l3` fills are all "queue reached us": the queue ahead cleared by trading while
the price stayed put, so the opposite best never reached our price. Over the whole run (12:00 to
20:00 UTC) `touch` gave 4,880 fills against 7,319 for `l3` (67%).
</details>

**10. Queue fills are earned, then given back.** In "Why each fill happened", a queue fill earns
+0.50 ticks at the fill (half the one-tick spread). Predict the sign and size of its all-in 1 s
markout.

<details><summary>Answer</summary>

About zero: -0.008 ticks on 6EH4 (5,077 fills; the mid moves -0.511 against us in the next
second). Queue fills happen when sellers keep hitting our bid, and that one-way flow moves the
price next. Taker-like fills (crossing -0.129, stale quote -0.162) lose more. Full sample, 6E, 85
days (`results/l3/tables/open_loop_by_model.csv`): queue fills -0.019 ticks per contract.
</details>

## Interview questions

**Q1. How do you know where you are in the queue with L1 data, and how wrong can it be?**

<details><summary>Model answer</summary>

With L1 you know the displayed size at your price when you join and the trade prints at your
price. You do not know whether a drop in size was a cancel ahead of you or behind you, so you
assume: all behind (`queue-behind`) or in proportion (`queue-proportional`). On a 10-minute 6E
slice (notebook 02), against an order-by-order count, the first was +2.7 contracts too high and
the second -3.7 too low, around a true mean of 22.3. Most of the error came from time when our
price was not the best and L1 could not see our level at all (76% of waiting time, 89% of
`queue-behind`'s absolute error). L3 removes the guess: the reconstruction is checked against the
exchange's own fills, which must hit the head of the FIFO queue. Over 85 days that holds for 92.1%
of 6E fills and 96.0% of 6J fills (`results/l3/tables/reconstruction_summary.csv`, `head_share`);
the exceptions are mostly orders cancelled in the same event (likely self-match prevention).
Limitation: the L1 comparison is one slice; a top-of-book match with `tools/mbo_feed.py` is a
consistency check on the same MBO data, not a check against CME's own best bid and offer, which
includes implied prices.
</details>

**Q2. Isn't a touch fill rule optimistic? Why can it under-fill?**

<details><summary>Model answer</summary>

Touch fills a resting order when the opposite best reaches its price. If you quote behind the
best, that can be optimistic: it ignores the queue. If you quote at the best, it is the reverse:
a queue that clears by trading at your price while the price stays put fills you in reality, but
the opposite best never reaches you, so touch misses it. On the 6EH4 run touch gave 67% of the
order-level fills (4,880 against 7,319). Over 85 days, open loop, quoting at the best, touch gave
64% of the order-level contracts on 6E and 62% on 6J, with worse 1 s markouts (-0.147 against
-0.064 ticks on 6E; `results/l3/tables/open_loop_by_model.csv`, `fills_vs_l3`, after the audit
rerun). The fills touch keeps are the ones where the price moved. Limitation: counterfactual
fills, no market impact; the answer depends on how the strategy quotes, so the fill rule has to
be checked for each quoting style.
</details>

**Q3. Do queue fills suffer adverse selection?**

<details><summary>Model answer</summary>

Yes, and it almost exactly cancels the spread. A queue fill earns the half spread at the fill,
but the queue only clears when aggressive orders keep hitting your price, which predicts the next
move. On 6EH4: +0.50 ticks at the fill, -0.51 over the next second, all in -0.008. Over 85 days,
6E: -0.019 ticks per contract (550,211 contracts); 6J: -0.031 (`open_loop_by_model.csv`). So
queue fills are close to fair before fees and lose after a member fee. Limitation: one-second
markout; a different horizon or a mid that includes implied prices could shift it.
</details>

**Q4. What do stale quotes and latency cost?**

<details><summary>Model answer</summary>

A quote is stale when the market moves through it before you can cancel; you then trade as a
taker at a price that is already wrong. In the order-level model these are the stale-quote and
crossing fills: over 85 days on 6E their 1 s all-in markouts were -0.178 and -0.147 ticks, against
-0.019 for queue fills. Latency makes it worse: in the latency grid (6E, order-level model, order
entry latency from 10 µs to 10 ms) the 100 ms markout goes from -0.062 to -0.135 ticks and the fill
share from 26.8% to 23.3% (`results/l3/tables/latency.csv`). On the 10-minute slice in notebook 02,
10 ms of latency barely changed the queue (37.8 to 37.5 contracts) but the price had moved away
2% of the time. Limitation: latency is simulated as a fixed delay; real latency varies and
queues for cancels behave differently.
</details>

**Q5. You show a 10-minute slice. What does it prove?**

<details><summary>Model answer</summary>

Very little on its own. It shows the mechanism and lets me check the reconstruction message by
message. But it is one contract on one calm day; the 200 placements in notebook 02 overlap in time,
so they are not 200 independent observations; and numbers move between slices (queue fills on the
6JU4 open-loop run: +0.74 at the fill and -0.075 all in, against +0.50 and -0.008 on 6EH4).
Claims about sign and size come from the 85-day tables in `results/l3/tables/`, split into
train, validation and test days, and even those are counterfactual (no market impact, no implied
or hidden liquidity). The slice is for intuition and for debugging, not for evidence.
</details>
