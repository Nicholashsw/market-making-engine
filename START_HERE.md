# Start here

This repository asks one question: **when a market maker's backtest says it made money, how much
of that comes from the fill model rather than the market?** It answers it for CME euro and yen
futures (6E, 6J) by rebuilding the full order book, every order in every queue, and replaying
hypothetical quotes into it.

## The result in five lines

1. The rebuilt book agrees with how the exchange matched: on 170 contract-days, 92.1% (6E) and
   96.0% (6J) of real fills hit the front of the rebuilt queue; every exception looks like
   self-match prevention.
2. Simple fill rules are badly wrong for orders at the best price: `touch` misses 99.1% of real
   fills, `queue-proportional` misses 17.5%. (The order-level model cannot be scored this way;
   its evidence is the head-of-queue test in line 1.)
3. A quote that joins the best is half a tick ahead when it fills and -0.076 ticks (6E) 100 ms
   later. The fills from waiting in the queue are close to fair (-0.019 ticks after 1 s); the loss
   comes from stale quotes.
4. No strategy family is significantly profitable after exchange fees on the untouched test set;
   the only significant result is a loss.
5. For strategies near break-even, the fill model decides the sign of the result.

## Read in this order (about two hours)

| Step | File | What you get |
|---|---|---|
| 1 | `README.md` | the engine, the ES study, the L3 section at the end |
| 2 | `docs/L3_VALIDATION.md` | what was checked, and what the simulator cannot know |
| 3 | `docs/RESEARCH_LOG.md` | twelve beliefs: before, test, result, after |
| 4 | `results/l3/PREREG.md` | the plan fixed before the strategy runs |
| 5 | `notebooks/l3/01` to `06` | every figure, from the committed tables |
| 6 | `notebooks/interactive/` | event-by-event replay to build intuition (needs the licensed data) |
| 7 | `docs/learn/CURRICULUM.md` | eight modules with exercises; answers in `docs/learn/SOLUTIONS.md` |

## Where things live

- Code: `orderbook/L3Book` (the queue), `simulator/QueueModels` (fill models),
  `apps/l3_replay.cpp` and `apps/l3_quote.cpp` (experiments), `tools/l3_study.py` (runs them all),
  `tools/l3_tables.py` (the tables every document quotes).
- Results: `results/l3/*.csv` (per day), `results/l3/tables/*.csv` (summaries).
- Data: licensed, never in the repo. MBO in `~/datasets/databento/cme_fx_futures/`, temporary
  exports in `l3_work/`, order-level outputs in `l3_derived/`.

## Check it yourself

```bash
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
./build/unit_tests                       # C++ tests
python3 -m pytest -q tests/              # replay determinism and every number in the docs
python3 tools/l3_study.py validate       # needs the MBO files; about 10 minutes
```

## Pricing ES order-level data (nothing is bought)

`tools/es_mbo_cost.py` only asks Databento for a quote (`get_cost`, `get_billable_size`); it never
downloads. The offline estimate needs no key:

```bash
python3 tools/es_mbo_cost.py --estimate  # writes results/l3/es_mbo_estimate.csv
```

From the two earlier bills (US$1.676 per GB for both ES mbp-1 and 6E/6J MBO) and the ratio of
order-level to top-of-book records seen in 6E/6J, the 21 ES sessions as full UTC days come to
about US$26.24 to US$66.11, or US$109.81 if the ES book is far busier than any FX day (an
assumption). Pilots: 16 Oct 2026 alone US$2.0 to US$8.36; the first three sessions US$2.58 to
US$10.8.

To get the exact quote, keep the key out of files, shell history and this repository:

```bash
read -s DATABENTO_API_KEY && export DATABENTO_API_KEY   # paste the key; it is not echoed
python3 tools/es_mbo_cost.py                            # quote only, writes results/l3/es_mbo_cost.csv
unset DATABENTO_API_KEY
```

Rotate the key afterwards if it was ever pasted anywhere else (the 17 November pull noted it
should be rotated). Buying is a separate, deliberate step, not in this repository.
