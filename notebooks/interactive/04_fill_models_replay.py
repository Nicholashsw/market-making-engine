# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "marimo>=0.26",
#     "databento>=0.60",
#     "matplotlib>=3.8",
#     "numpy>=1.26",
#     "pandas>=2",
#     "pyarrow>=16",
# ]
# ///
"""The same exchange events under six fill models: touch, through, queue-behind,
queue-proportional, l2-age and l3, from the order-level replay exports (branch l3-research).

    marimo edit notebooks/interactive/04_fill_models_replay.py
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import sys
    from pathlib import Path

    import marimo as mo
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    import pandas as pd

    HERE = Path(__file__).resolve().parent
    sys.path.insert(0, str(HERE))
    import l3

    MODELS = ["touch", "through", "queue-behind", "queue-proportional", "l2-age", "l3"]
    COL = {"touch": "#257de0", "through": "#f47230", "queue-behind": "#00b894", "queue-proportional": "#f2a600",
           "l2-age": "#ee7fac", "l3": "#191919"}
    MUTED = "#666666"
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "figure.dpi": 110})
    LAB = "replay_lab"
    return COL, HERE, LAB, MODELS, MUTED, l3, mo, np, pd, plt


@app.cell
def _(mo):
    mo.md(r"""
    # 04 Fill models on the same events

    A fill model decides when a simulated resting order fills. Here one quoting strategy is run once
    over a slice of CME order-by-order data and scored under six fill models at the same time:

    | model | fills a resting order when |
    |---|---|
    | `touch` | the opposite best reaches its price |
    | `through` | the market trades through its price |
    | `queue-behind` | prints at its price exceed the displayed size ahead at joining; cancels assumed behind |
    | `queue-proportional` | same, cancels spread evenly over the queue |
    | `l2-age` | same, cancels placed by a calibrated function of order age (L2 only) |
    | `l3` | the orders actually ahead of it by order id have traded or cancelled |

    **Source.** Event exports written by `tools/replay_export.py` on the separate `l3-research`
    branch (one row per exchange event and model: top five levels, our quotes as each model sees
    them, inventory and P&L), plus a fill file and a run summary. They are derived from licensed
    data and live outside the repo under `$MM_DATA/cme_fx_futures/l3_derived/replay_lab/`.
    """)
    return


@app.cell
def _(mo):
    mo.callout(mo.md(
        "**L3 results are counterfactual** (no market impact; implied and hidden liquidity absent from "
        "MBO); reconstruction checked, simulator not fully validated. The order-level engine is on the "
        "unmerged `l3-research` branch; nothing on this page is part of the engine on `main`."), kind="warn")
    return


@app.cell
def _(HERE, LAB, l3, mo):
    lab = l3.data_root() / "cme_fx_futures" / "l3_derived" / LAB
    tags = sorted({p.name.rsplit("_", 1)[0] for p in lab.glob("*_summary.csv")}) if lab.exists() else []
    _fallback = HERE.parent.parent / "docs" / "interactive" / "04_fill_models_replay.png"
    mo.stop(
        not tags,
        mo.vstack([
            mo.callout(mo.md(
                f"**No data.** This notebook reads the replay exports in `{lab}` (set `MM_DATA`). They are "
                "derived from licensed Databento MBO data and are not in the repo. Below is a screenshot of the "
                "notebook run with the data."), kind="warn"),
            mo.image(str(_fallback)) if _fallback.exists() else mo.md("(screenshot missing)"),
        ]),
    )
    _default = "6EH4_20240110_open" if "6EH4_20240110_open" in tags else tags[0]
    tag = mo.ui.dropdown(tags, value=_default, label="slice (contract_date_loop)")
    tag
    return lab, tag


@app.cell
def _(MODELS, lab, np, pd, tag):
    summary = pd.read_csv(lab / f"{tag.value}_summary.csv")
    summary["model"] = summary.model.str.split(":").str[0]
    ev = {}
    for _p in sorted(lab.glob(f"{tag.value}_*.parquet")):
        _m = _p.stem[len(tag.value) + 1:]
        if _m == "fills":
            continue
        _m = "l2-age" if _m.startswith("l2-age") else _m
        ev[_m] = pd.read_parquet(_p)
    fills = pd.read_parquet(lab / f"{tag.value}_fills.parquet")
    fills["model"] = fills.model.str.split(":").str[0]
    contract, day, loop = tag.value.split("_")
    TICK = 50_000 if contract.startswith("6E") else 500
    w0, w1 = int(ev["l3"].ts_ns.min()), int(ev["l3"].ts_ns.max())
    models = [m for m in MODELS if m in ev]
    return TICK, contract, day, ev, fills, loop, models, summary, w0, w1


@app.cell
def _(COL, MUTED, contract, day, loop, mo, models, np, plt, summary):
    _s = summary.set_index("model").loc[models]
    _fig, _axs = plt.subplots(1, 3, figsize=(12, 3.4))
    _x = np.arange(len(models))
    _axs[0].bar(_x, _s.fills, color=[COL[m] for m in models])
    _axs[0].set_ylabel("fills, 12:00 to 20:00 UTC")
    for _h, _mk in zip(["100ms", "1s", "5s", "30s"], ["o", "s", "^", "D"]):
        _axs[1].scatter(_x, _s[f"markout_{_h}_ticks"], marker=_mk, color=[COL[m] for m in models], label=_h, s=28)
    _axs[1].axhline(0, color="#999999", lw=0.8)
    _axs[1].set_ylabel("mean markout per fill (ticks)")
    _axs[1].legend(frameon=False, fontsize=8, title="horizon", title_fontsize=8)
    _axs[2].bar(_x, _s.pnl_gross_ticks * 6.25 / 1e3, color=[COL[m] for m in models])
    _axs[2].axhline(0, color="#999999", lw=0.8)
    _axs[2].set_ylabel("gross P&L, US$ thousand (no fees)")
    for _a in _axs:
        _a.set_xticks(_x, [m.replace("queue-", "q-") for m in models], rotation=30, fontsize=8)
    _fig.suptitle(f"{contract} {day[:4]}-{day[4:6]}-{day[6:]}, {loop} loop, whole run (12:00 to 20:00 UTC)",
                  x=0.01, ha="left", fontsize=10)
    _fig.tight_layout()
    _t = _s[["fills", "contracts", "markout_1s_ticks", "markout_30s_ticks", "pnl_gross_ticks", "vs_l3_false",
             "vs_l3_missed", "ahead_mae", "ahead_bias"]].round(3).reset_index()
    _p = summary.iloc[0]
    mo.vstack([
        mo.md(f"""
    ## Whole-run summary

    Strategy settings from the run: h = {_p['h']} ticks (half-spread from the mid), skew {_p['skew']}, quote size
    {_p['size']}, position limit {_p['maxpos']}, family `{_p['family']}`; latencies: order entry
    {_p['entry_ns'] / 1e3:.0f} µs, cancel {_p['cancel_ns'] / 1e3:.0f} µs. `vs_l3_false` = fills this model gave
    that the order-level model did not; `vs_l3_missed` = order-level fills this model did not give;
    `ahead_mae` / `ahead_bias` = error of the model's queue-ahead estimate against the order-level
    count at prints at the order's price, in contracts (open loop only).
    """),
        _fig,
        mo.ui.table(_t, selection=None, pagination=False, show_column_summaries=False),
    ])
    return


@app.cell
def _(COL, contract, fills, mo, np, plt):
    _names = {"q": "queue reached us", "c": "opposite order crossed our price", "m": "taker: quote stale on arrival",
              "t": "traded through our price", "p": "print used up the estimated queue"}
    _f = fills[fills.reason.isin(list(_names)) & fills.model.isin(["l3", "l2-age"])].copy()
    _sg = np.where(_f.side.str.upper().str[0] == "B", 1, -1)
    _f["mk1s"] = _sg * (_f.mid2_1s - _f.mid2) / 2          # mid at fill -> mid 1 s later
    _f["edge0"] = _sg * (_f.mid2 / 2 - _f.px)               # half spread earned (+) or paid (-) at the fill
    _f["allin1s"] = _sg * (_f.mid2_1s / 2 - _f.px)          # fill price -> mid 1 s later = edge0 + mk1s
    _g = (_f.groupby(["model", "reason"])
            .agg(fills=("mk1s", "size"), edge_at_fill_ticks=("edge0", "mean"),
                 mid_markout_1s_ticks=("mk1s", "mean"), all_in_1s_ticks=("allin1s", "mean"))
            .round(3).reset_index())
    _g["why"] = _g.reason.map(_names)
    _r = _g[_g.model == "l3"].reset_index(drop=True)
    _fig, _ax = plt.subplots(figsize=(8.5, 3))
    _y = np.arange(len(_r))
    for _k, (_c, _lab, _col) in enumerate([("edge_at_fill_ticks", "half spread earned at the fill", "#9bbbe0"),
                                           ("mid_markout_1s_ticks", "mid move over the next 1 s", "#f2a37a"),
                                           ("all_in_1s_ticks", "all in: fill price to mid 1 s later", "#191919")]):
        _ax.barh(_y + (_k - 1) * 0.27, _r[_c], height=0.26, color=_col, label=_lab)
    _ax.set_yticks(_y, _r.why)
    _ax.axvline(0, color="#999999", lw=0.8)
    _ax.set_xlabel("ticks per fill, order-level model (l3)")
    _ax.legend(frameon=False, fontsize=8, loc="lower right")
    _ax.set_title(f"{contract}: why each fill happened, and what it was worth", loc="left", fontsize=10)
    _fig.tight_layout()
    mo.vstack([
        mo.md("""
    ## Why each fill happened

    The L3 simulator records a reason for every fill. Each fill's value splits into two parts:
    the half spread earned or paid at the fill (fill price against the mid), and how far the mid
    moves over the next second. Their sum is the all-in markout.

    In all three exported runs (three 10-minute slices):

    - **Queue fills** (the queue ahead of us cleared) earn about half a tick at the fill and lose
      about as much within a second. The all-in result is close to zero. The queue only clears
      when aggressive orders keep hitting our price, and that one-way flow moves the price next,
      so adverse selection takes back the spread.
    - **Crossing and stale-quote (taker) fills** pay the spread at the fill. The mid then moves
      their way or stays put, never by as much as they paid, so they lose all in. Measured
      against the mid alone they look profitable, which is why a mid-only markout misleads for
      taker fills.
    - **Traded-through fills** earn the half spread, but the price keeps going through our level,
      so they lose all in as well.

    The same split holds over the full sample. Across all 85 days, open loop, join the best, the
    1 s all-in markout is −0.019 ticks for 6E queue fills (550 thousand of 794 thousand
    contracts), −0.147 for crossing, −0.172 for stale-quote and −0.769 for traded-through fills.
    6J gives −0.031, −0.168, −0.219 and −0.319 (`results/l3/tables/open_loop_by_model.csv` in
    PR #2). True queue fills are close to fair. The loss sits in stale quotes, and even queue
    fills earn less than a member fee.

    Over a whole day, these are the fills the L3 study (market-making-engine PR #2,
    `docs/RESEARCH_LOG.md` entry 9) finds unprofitable when quoting at the best. No strategy
    family survives member fees on its test set there.

    These are counterfactual: no market impact, and implied and hidden liquidity are not in MBO.
    The touch, through and queue rules report no reason.
    """),
        _fig,
        mo.ui.table(_g[["model", "why", "fills", "edge_at_fill_ticks", "mid_markout_1s_ticks", "all_in_1s_ticks"]], selection=None, pagination=False,
                    show_column_summaries=False),
    ])
    return


@app.cell
def _(mo):
    mo.md(r"""
    ## Synchronised replay: the same ten minutes under every model

    Top: best bid and offer and our bid quote. Bottom: cumulative fills in the window, per model.
    Below, pick one event to see the queue estimates up close. In an open-loop run every model has the same
    quotes at the same times, so any difference is the fill model alone.
    """)
    return


@app.cell
def _(COL, ev, fills, mo, models, np, plt, w0, w1):
    _l3 = ev["l3"]
    _t = (_l3.ts_ns - w0) / 1e9
    _fig, _axs = plt.subplots(2, 1, figsize=(11, 5), sharex=True)
    _axs[0].step(_t, _l3.bid1_px, where="post", color="#0b3d91", lw=1, label="best bid")
    _axs[0].step(_t, _l3.ask1_px, where="post", color="#8a2c00", lw=1, label="best offer")
    _axs[0].step(_t, _l3.qbid_px, where="post", color="#191919", lw=1.5, ls="--", label="our bid")
    _axs[0].set_ylabel("price (ticks)")
    _axs[0].legend(frameon=False, fontsize=8, ncol=3)
    _f = fills[(fills.ts_ns >= w0) & (fills.ts_ns <= w1)]
    for _m in models:
        _g = _f[_f.model == _m].sort_values("ts_ns")
        _axs[1].step(np.r_[0, (_g.ts_ns - w0) / 1e9, (w1 - w0) / 1e9], np.r_[0, np.arange(1, len(_g) + 1), len(_g)],
                     where="post", color=COL[_m], lw=2 if _m == "l3" else 1.2, label=f"{_m} ({len(_g)})")
    _axs[1].set_ylabel("fills in window")
    _axs[1].set_xlabel("seconds into the window")
    _axs[1].legend(frameon=False, fontsize=8, ncol=3)
    _fig.tight_layout()
    _fig
    return


@app.cell
def _(ev, mo, w0):
    _n = len(ev["l3"])
    _l3 = ev["l3"]
    # default: the event where the queue models disagree most about our bid
    _gap = (ev["queue-behind"].qbid_ahead - _l3.qbid_ahead).abs().fillna(0)
    k = mo.ui.slider(0, _n - 1, value=int(_gap.idxmax()), step=1, full_width=True, show_value=True,
                     label="event number in the window")
    k
    return (k,)


@app.cell
def _(COL, MUTED, ev, k, mo, models, np, plt, w0):
    _i = k.value
    _r = ev["l3"].iloc[_i]
    _fig0, _a0 = plt.subplots(figsize=(11, 3.2))
    _tc = ev["l3"].ts_ns.iloc[_i]
    for _m in models:
        if _m in ("touch", "through"):
            continue  # these two models keep no queue
        _e = ev[_m][(ev[_m].ts_ns >= _tc - 15 * 10**9) & (ev[_m].ts_ns <= _tc + 15 * 10**9)]
        _a0.step((_e.ts_ns - _tc) / 1e9, _e.qbid_ahead, where="post", color=COL[_m], lw=2.2 if _m == "l3" else 1.3,
                 label=_m, zorder=3 if _m == "l3" else 2)
    _a0.axvline(0, color="#999999", lw=0.8, ls="--")
    _a0.set_xlabel("seconds from the selected event")
    _a0.set_ylabel("contracts ahead of our bid")
    _a0.set_title("Queue ahead of our bid, 15 s either side (gaps: no live bid)", loc="left", fontsize=10)
    _a0.legend(frameon=False, fontsize=8, ncol=4)
    _fig0.tight_layout()
    _fig, (_a1, _a2) = plt.subplots(1, 2, figsize=(11, 3.6), gridspec_kw={"width_ratios": [1.2, 1]})
    _lv = [("ask", j) for j in range(5, 0, -1)] + [("bid", j) for j in range(1, 6)]
    for _y, (_s, _j) in enumerate(_lv):
        _a1.barh(_y, _r[f"{_s}{_j}_sz"], color="#257de0" if _s == "bid" else "#f47230", height=0.75)
        _a1.text(_r[f"{_s}{_j}_sz"] + 1, _y, f"{int(_r[f'{_s}{_j}_n'])} orders", va="center", fontsize=8, color=MUTED)
    _a1.set_yticks(range(10), [f"{int(_r[f'{s}{j}_px'])} {s}" for s, j in _lv], fontsize=8)
    _a1.invert_yaxis()
    _a1.set_xlabel("contracts at the level")
    _a1.set_title(f"Book at event {_i} ({(_r.ts_ns - w0) / 1e9:.3f} s); our bid at {_r.qbid_px:.0f}", loc="left", fontsize=10)
    _q = [m for m in models if m not in ("touch", "through")]
    _vals = [ev[m].iloc[_i].qbid_ahead for m in _q]
    _a2.barh(range(len(_q)), _vals, color=[COL[m] for m in _q])
    for _y, _v in enumerate(_vals):
        _a2.text((0 if np.isnan(_v) else _v) + 0.5, _y, "n/a" if np.isnan(_v) else f"{_v:.0f}", va="center", fontsize=9)
    _a2.set_yticks(range(len(_q)), _q)
    _a2.invert_yaxis()
    _a2.set_xlabel("contracts ahead of our bid")
    _a2.set_title("Same moment, four queue models", loc="left", fontsize=10)
    _fig.tight_layout()
    _inv = {m: int(ev[m].iloc[_i].inventory) for m in models}
    mo.vstack([_fig0, _fig, mo.md("Inventory at this event by model (contracts): " +
                           ", ".join(f"{m} {v:+d}" for m, v in _inv.items()) +
                           ". Default event: where `queue-behind` and `l3` disagree most about our bid.")])
    return


@app.cell
def _(TICK, contract, day, ev, l3, mo, np, pd, w0, w1):
    # Cross-check: rebuild the same window with this notebook's own reconstruction (l3.py) and
    # compare the top five levels (price, size, order count) on every event of the export.
    def top5(b):
        out = []
        for s, rev in (("B", True), ("A", False)):
            ps = sorted(b.queues[s], reverse=rev)[:5]
            out += [(p // TICK, b.depth(s, p), len(b.queues[s][p])) for p in ps]
        return out

    def crosscheck():
        _t0 = pd.Timestamp(w0, tz="UTC").floor("min").strftime("%H:%M:%S")
        _t1 = (pd.Timestamp(w1, tz="UTC").floor("min") + pd.Timedelta(minutes=1)).strftime("%H:%M:%S")
        got = l3.load_slice(day, contract, _t0, _t1)
        if got is None:
            return None
        snap, mine, _ = got
        r = ev["l3"]
        want = {(int(a), int(o)): i for i, (a, o) in enumerate(zip(r.ts_recv, r.mbo_order_id))}
        cols = [f"{s}{j}_{c}" for s in ("bid", "ask") for j in range(1, 6) for c in ("px", "sz", "n")]
        theirs = r[cols].to_numpy()
        b = l3.Book.from_snapshot(snap)
        hit = match = 0
        for ts, act, sd, px, sz, oid, fl in zip(mine.ts_recv, mine.action, mine.side, mine.price, mine["size"],
                                                mine.order_id, mine["flags"]):
            b.apply(act, sd, int(px), int(sz), int(oid))
            if fl & l3.F_LAST:
                i = want.get((int(ts), int(oid)))
                if i is not None:
                    hit += 1
                    match += np.array_equal(np.array(top5(b)).ravel(), theirs[i])
        return len(r), hit, match

    xc = crosscheck()
    if xc is None:
        _msg = "Raw MBO file not found, so the independent reconstruction check was skipped."
    else:
        _msg = (f"Of {xc[0]:,} exported events, {xc[1]:,} were matched to an end-of-event record in this "
                f"notebook's own reconstruction (`l3.py`, separate code), and on **{xc[2] / max(xc[1], 1):.2%}** "
                "of those the top five levels on both sides (price, size, number of orders) are identical.")
    mo.md(f"## Cross-check against an independent reconstruction\n\n{_msg}")
    return (xc,)


@app.cell
def _(mo, summary, xc):
    _s = summary.set_index("model")
    _f = _s.fills
    mo.md(rf"""
    ## The eight questions

    **1. Mechanism.** A simulated passive order has no counterparty; the fill model invents one.
    Each model is a different guess at the queue ahead. The models then differ in how many fills
    they give and, more importantly, which ones: a fill that only happens when the price runs over
    the quote carries adverse selection.

    **2. Prior.** The repo's FX pre-registration (`results/PREREG.md`): "The touch rule should look
    better than the two queue rules, as on ES." A common belief: touch is optimistic because it
    puts us first in the queue.

    **3. Changing assumptions.** Pick a slice (calm 6E in January, the 5 August 2024 yen unwind;
    open or closed loop) and an event. Compare the queue estimates at that moment.

    **4. Why.** With quotes at the touch, `touch` fills only when the opposite best comes to our
    price, which means the level we were in has been consumed or pulled: it misses fills from
    the queue ahead clearing while the price stays put, and the fills it keeps are the ones where
    the price moved. The queue models fill when trades at our price exceed their estimate of the
    queue ahead, so their fill count depends on how fast that estimate falls (cancels ahead).

    **5. Evidence (this slice).** Whole-run fills: {', '.join(f'{m} {int(v):,}' for m, v in _f.items())}.
    Touch gave {_f['touch'] / _f['l3']:.0%} of the order-level model's fills, with a 1-second markout of
    {_s.loc['touch', 'markout_1s_ticks']:+.3f} ticks against {_s.loc['l3', 'markout_1s_ticks']:+.3f} for l3. Reconstruction cross-check:
    {'skipped' if xc is None else f'{xc[2] / max(xc[1], 1):.2%} of matched events identical on the top five levels'}.

    **6. Limitations.** Counterfactual: our orders never change anyone's behaviour; implied and
    hidden liquidity are absent from MBO. One strategy configuration per slice. The replay
    simulator is not fully validated. Three slices, not a sample.

    **7. Update.** "Touch is optimistic" is too simple. For quotes at the touch it under-counted
    fills and kept the worse ones (lower markouts) on all three exported runs; for quotes behind
    the touch, as in the ES study, it can be the reverse. A fill model has to be checked for the
    way the strategy actually quotes.

    **8. Next.** The pre-registered 6E and 6J study on the `l3-research` branch; more slices from
    `tools/replay_export.py`; a check of the l3 model's queue-ahead against notebook 02's tracker on
    a shared hypothetical order.
    """)
    return


@app.cell
def _(mo):
    mo.callout(mo.md(r"""
    **Interview defence**

    - *What is your fill model, and how do you know it is right?* Six candidates are run on the
      same events. The order-level one tracks the orders ahead by id; its book matches a second,
      independent reconstruction on the top five levels. The simulator around it is not fully
      validated, and every L3 result is counterfactual (no market impact).
    - *Is touch optimistic?* Not uniformly. With quotes at the touch it gave fewer fills than the
      order-level model here, and its fills had worse markouts.
    - *Why not just use L3 everywhere?* It needs MBO data and still cannot see implied or hidden
      liquidity, or how others would react to our order.
    - *Open versus closed loop?* Open loop: the same quotes for every model, so differences are the
      fill model alone. Closed loop: each model's inventory drives its own quotes, closer to a real
      backtest but harder to compare.
    """), kind="info")
    return


if __name__ == "__main__":
    app.run()
