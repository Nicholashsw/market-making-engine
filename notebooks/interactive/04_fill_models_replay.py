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
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    import numpy as np
    import pandas as pd

    HERE = Path(__file__).resolve().parent
    sys.path.insert(0, str(HERE))
    import l3

    MODELS = ["touch", "through", "queue-behind", "queue-proportional", "l2-age", "l3"]
    COL = {"touch": "#257de0", "through": "#f47230", "queue-behind": "#00b894", "queue-proportional": "#f2a600",
           "l2-age": "#ee7fac", "l3": "#191919"}
    MUTED, INK = "#666666", "#191919"
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "figure.dpi": 110})
    LAB = "replay_lab"
    return COL, HERE, INK, LAB, Line2D, MODELS, MUTED, Patch, l3, mo, np, pd, plt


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
        "unmerged `l3-research` branch; nothing on this page is part of the engine on `main`.\n\n"
        "The replay files read here were regenerated after the audit fixes on `l3-research` "
        "(commit 65b3092: fills capped by the opposite order's size, marketable orders walk the book, "
        "fill notices delayed by the fill latency, one decision per packet)."), kind="warn")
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
def _(fills, models, np, pd, w0, w1):
    # Fills in the event window, grouped into episodes: fills on the same side less than 5 ms apart
    # are one market event seen by different models (touch fills a few hundred microseconds after
    # the order-level model, when the opposite best reaches our price).
    _f = fills[(fills.ts_ns >= w0) & (fills.ts_ns <= w1) & fills.model.isin(models)].sort_values("ts_ns").copy()
    _f["side1"] = _f.side.str.upper().str[0]
    _ep = np.zeros(len(_f), dtype=int)
    _last = {}
    _n = 0
    for _k, (_t, _s) in enumerate(zip(_f.ts_ns, _f.side1)):
        if _s in _last and _t - _last[_s][0] <= 5_000_000:
            _ep[_k] = _last[_s][1]
        else:
            _n += 1
            _ep[_k] = _n
        _last[_s] = (_t, _ep[_k])
    _f["episode"] = _ep
    _f["t"] = (_f.ts_ns - w0) / 1e9
    wfills = _f
    episodes = (_f.groupby("episode").agg(t=("t", "min"), side=("side1", "first"))
                .join(_f.pivot_table(index="episode", columns="model", values="reason", aggfunc="first")))
    episodes = episodes.reindex(columns=["t", "side", *models])
    _l3, _touch = episodes["l3"].notna(), episodes["touch"].notna()
    disagree = pd.Series(np.where(_l3 & ~_touch, "l3 only", np.where(_touch & ~_l3, "touch only", "")), index=episodes.index)
    return disagree, episodes, wfills


@app.cell
def _(disagree, episodes, mo, np, w0, w1):
    # Default window: the 20 s with the most episodes where l3 and touch disagree.
    _t = episodes.t.to_numpy()
    _d = (disagree != "").to_numpy()
    _best = max(range(10, int((w1 - w0) / 1e9) - 10), key=lambda c: int(_d[(_t >= c - 10) & (_t < c + 10)].sum()))
    centre = mo.ui.slider(10, int((w1 - w0) / 1e9) - 10, value=_best, step=1, show_value=True,
                          label="window centre (s into the 10-minute slice)", full_width=True)
    mo.vstack([mo.md(r"""
    ## Same events, six models: who fills, and why

    One quoting strategy, one stream of exchange events, six fill models. Each row below is a
    model; each mark is a fill. A grey vertical band marks one market event (fills on the same
    side within 5 ms); one row of the table below per band.
    Marks are coloured by the reason the order-level models (`l3`, `l2-age`) give; the other four
    models give no reason (grey). Triangles up: our bid was filled (we bought); down: our offer
    was filled (we sold). In an open-loop run every model has the same quotes at the same times,
    so any difference is the fill model alone. Default window: the 20 seconds where `touch` and
    `l3` disagree most often.
    """), centre])
    return (centre,)


@app.cell
def _(INK, Line2D, MUTED, centre, episodes, ev, mo, models, np, plt, w0, wfills):
    RC = {"q": ("#00b894", "queue reached us"), "c": ("#e0245e", "opposite order crossed our price"),
          "m": ("#8e44ad", "stale quote: taker on arrival"), "t": ("#f2a600", "traded through our price"),
          "p": ("#4fa3a5", "print used up estimated queue (L2)"), "l": ("#9a9a9a", "L1 rule, no reason")}
    _a, _b = centre.value - 10, centre.value + 10
    _l3 = ev["l3"]
    _tt = (_l3.ts_ns - w0) / 1e9
    _sel = (_tt >= _a - 1) & (_tt <= _b + 1)
    _fig, (_p, _r) = plt.subplots(2, 1, figsize=(11, 5.6), sharex=True, gridspec_kw={"height_ratios": [1.3, 2]})
    _p.step(_tt[_sel], _l3.bid1_px[_sel], where="post", color="#0b3d91", lw=1, label="best bid")
    _p.step(_tt[_sel], _l3.ask1_px[_sel], where="post", color="#8a2c00", lw=1, label="best offer")
    _p.step(_tt[_sel], _l3.qbid_px[_sel], where="post", color=INK, lw=1.6, ls="--", label="our bid")
    _p.step(_tt[_sel], _l3.qask_px[_sel], where="post", color=INK, lw=1.6, ls=":", label="our offer")
    _p.set_ylabel("price (ticks)")
    _p.ticklabel_format(axis="y", useOffset=False, style="plain")
    _p.legend(frameon=False, fontsize=8, ncol=4, loc="upper left", bbox_to_anchor=(0, 1.25))
    _w = wfills[(wfills.t >= _a) & (wfills.t <= _b)]
    _ep = episodes[(episodes.t >= _a) & (episodes.t <= _b)]
    for _t in _ep.t:
        _r.axvline(_t, color="#eeeeee", lw=5, zorder=0)
    for _y, _m in enumerate(models):
        _g = _w[_w.model == _m]
        for _code, (_c, _lab) in RC.items():
            _h = _g[_g.reason == _code]
            for _sd, _mk in (("B", "^"), ("S", "v")):
                _x = _h[_h.side1 == _sd]
                _r.scatter(_x.t, np.full(len(_x), _y), marker=_mk, s=70, color=_c, edgecolor="white", lw=0.5, zorder=3)
        _r.text(_b + 0.3, _y, f"{len(_g)}", va="center", fontsize=8, color=MUTED)
    _r.set_yticks(range(len(models)), models)
    _r.set_ylim(len(models) - 0.4, -0.6)
    _r.set_xlim(_a, _b + 1)
    _r.set_xlabel("seconds into the 10-minute slice  (number on the right: fills in this window)")
    _r.legend(handles=[Line2D([], [], marker="s", ls="", color=c, label=l) for c, l in RC.values()],
              ncol=3, fontsize=7.5, frameon=False, loc="upper left", bbox_to_anchor=(0, -0.2))
    _fig.tight_layout()
    _short = {"q": "queue", "c": "cross", "m": "stale", "t": "through", "p": "est. queue", "l": "fill"}
    _tab = _ep.copy()
    _tab["t"] = _tab.t.round(3)
    _tab["side"] = _tab.side.map({"B": "we buy", "S": "we sell"})
    for _m in models:
        _tab[_m] = _tab[_m].map(_short).fillna("-")
    _n_l3 = int(_ep["l3"].notna().sum())
    _n_t = int(_ep["touch"].notna().sum())
    _both = int((_ep["l3"].notna() & _ep["touch"].notna()).sum())
    _l3only = _ep[_ep["l3"].notna() & _ep["touch"].isna()]["l3"].value_counts()
    mo.vstack([
        _fig,
        mo.md(f"""
    In this window: {len(_ep)} market events filled at least one model. `l3` filled on {_n_l3},
    `touch` on {_n_t}, both on {_both}. Where `l3` filled and `touch` did not, the `l3` reason was:
    {', '.join(f'{RC[k][1]} {v}' for k, v in _l3only.items()) or 'none'}. Those are the fills
    `touch` cannot see: with our quote at the best, `touch` waits for the opposite best to reach
    our price, so a queue that clears by trading while the price stays put never fills it.
    """),
        mo.ui.table(_tab.rename(columns={"t": "seconds"}).reset_index(drop=True), selection=None,
                    pagination=False, show_column_summaries=False),
    ])
    return


@app.cell
def _(INK, Line2D, MUTED, Patch, contract, fills, mo, np, plt):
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
    _r = _g[_g.model == "l3"].sort_values("fills", ascending=False).reset_index(drop=True)
    # Waterfall per reason: start at 0, add the spread at the fill, add the mid move; the dot is all in.
    _fig, _ax = plt.subplots(figsize=(9, 0.75 * len(_r) + 1.2))
    for _y, _row in _r.iterrows():
        _e, _m = _row.edge_at_fill_ticks, _row.mid_markout_1s_ticks
        _ax.barh(_y - 0.17, _e, height=0.3, color="#9bbbe0")
        _ax.barh(_y + 0.17, _m, left=_e, height=0.3, color="#f2a37a")
        _ax.plot([_e, _e], [_y - 0.32, _y + 0.32], color=MUTED, lw=0.8)
        _ax.plot(_e + _m, _y + 0.17, "o", color=INK, ms=7, zorder=3)
        _ax.text(_e + _m + (0.03 if _e + _m >= 0 else -0.03), _y + 0.17, f"all in {_e + _m:+.2f}",
                 va="center", ha="left" if _e + _m >= 0 else "right", fontsize=8.5, weight="bold")
    _ax.set_yticks(range(len(_r)), [f"{w}\n({n:,} fills)" for w, n in zip(_r.why, _r.fills)], fontsize=8.5)
    _ax.invert_yaxis()
    _ax.axvline(0, color="#999999", lw=0.8)
    _ax.set_xlabel("ticks per fill, order-level model (l3)")
    _ax.legend(handles=[Patch(color="#9bbbe0", label="1. spread earned (+) or paid (-) at the fill"),
                        Patch(color="#f2a37a", label="2. then the mid moves over 1 s"),
                        Line2D([], [], marker="o", color=INK, ls="", label="= all in")],
               frameon=False, fontsize=8, loc="upper left", bbox_to_anchor=(1.0, 1.0))
    _ax.set_title(f"{contract}, whole run 12:00 to 20:00 UTC: why each fill happened, and what it was worth",
                  loc="left", fontsize=10)
    _fig.tight_layout()
    mo.vstack([
        mo.md("""
    ## Why each fill happened, and what it was worth

    The L3 simulator records a reason for every fill. A fill's value splits into two parts: the
    spread earned or paid at the fill (fill price against the mid at that moment), plus how far
    the mid moves over the next second. Their sum is the all-in markout. Read each row left to
    right: the blue bar is step 1, the orange bar starts where blue ends and is step 2, the dot
    is where you end up.
    """),
        _fig,
        mo.md("""
    In all three exported runs (each 12:00 to 20:00 UTC):

    - **Queue fills** (the queue ahead of us cleared) earn the half spread at the fill (0.50 to
      0.77 ticks across the three runs) and lose almost all of it within a second, so they end
      near zero. The queue only clears when aggressive
      orders keep hitting our price, and that one-way flow moves the price next: adverse
      selection takes back the spread.
    - **Crossing and stale-quote (taker) fills** pay the spread at the fill. The mid then moves
      their way, but not by as much as they paid, so they lose all in. Against the mid alone
      they look profitable, which is why a mid-only markout misleads for taker fills.
    - **Traded-through fills** earn the half spread, but the price keeps going through our level.

    The touch, through and queue rules report no reason (their fills are labelled `l`, L1 rules).

    **Full sample.** The same split over all 85 days, open loop, quoting at the best (h = 0.5),
    order-level model, 1 s all-in markout per contract (`results/l3/tables/open_loop_by_model.csv`,
    after the audit rerun): 6E queue fills −0.019 ticks (550,211 of 790,482 contracts), crossing
    −0.147 (163,253), stale quote −0.178 (60,794), traded through −0.766 (6,520). 6J: −0.031,
    −0.168, −0.221 and −0.317. Queue fills are close to fair; the loss sits in taker-like fills,
    and even queue fills earn less than a member fee. More in
    `notebooks/l3/04_adverse_selection_and_latency.ipynb`.
    """),
        mo.ui.table(_g[["model", "why", "fills", "edge_at_fill_ticks", "mid_markout_1s_ticks", "all_in_1s_ticks"]],
                    selection=None, pagination=False, show_column_summaries=False),
    ])
    return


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
    ## Whole-run summary: fills, markouts and P&L per model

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
def _(mo):
    mo.md(r"""
    ### One event up close: the queue estimates

    Pick an event to compare what each queue model thinks is ahead of our bid. Default: the event
    where `queue-behind` and `l3` disagree most.
    """)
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
