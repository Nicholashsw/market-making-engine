# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "marimo>=0.26",
#     "matplotlib>=3.8",
#     "numpy>=1.26",
#     "pandas>=2",
# ]
# ///
"""Quoting, inventory and adverse selection: the engine's committed ES results, then a labelled
hypothetical inventory-skew model.

    marimo edit notebooks/interactive/03_quoting_inventory_adverse_selection.py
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

    ROOT = Path(__file__).resolve().parents[2]
    RES = ROOT / "results"
    sys.path.insert(0, str(ROOT / "tools"))
    from multiday import by_rule  # the function that wrote results/multiday_by_rule.csv

    RULES = ["touch", "through", "queue-proportional", "queue-behind"]

    def usd(x):
        """-7309.5 -> '-US$7,310' as in the README; the HTML entity keeps markdown from reading $ as maths."""
        return f"{'-' if x < 0 else ''}US&#36;{abs(x):,.0f}"

    COL = {"touch": "#257de0", "through": "#f47230", "queue-proportional": "#00b894", "queue-behind": "#6a4ce2"}
    MUTED = "#666666"
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "figure.dpi": 110})
    return COL, MUTED, RES, RULES, by_rule, mo, np, pd, plt, usd


@app.cell
def _(mo):
    mo.md(r"""
    # 03 Quoting, inventory and adverse selection

    Two parts, kept apart.

    1. **Empirical**: the engine's committed results on 21 ES sessions (18 September to 16 October
       2026), read from `results/`. Nothing here is re-run; the notebook recomputes the README's
       summary numbers from the per-day files and asserts they match.
    2. **HYPOTHETICAL**: a toy simulation of inventory-skewed quoting, to show the mechanism. It
       uses no market data and its numbers are not evidence about any market.

    The strategy (README, `strategy/MarketMaker.cpp`): quote 10 contracts two ticks either side of
    a reservation price $r = m - k\,q$, where $m$ is the mid, $q$ the position in contracts and
    $k$ = `inv_skew` = 0.05 ticks per contract. One ES tick is 0.25 index points, US&#36;12.50 a contract.
    """)
    return


@app.cell
def _(RES, by_rule, np, pd):
    summ = pd.read_csv(RES / "multiday_summary.csv")
    summ_h = pd.read_csv(RES / "multiday_summary_halftick_mid.csv")
    marks = pd.read_csv(RES / "multiday_markouts.csv")
    qs = pd.read_csv(RES / "quoting" / "test_summary.csv")

    # Reproduce README numbers from the per-day files with the repo's own function.
    br = by_rule(summ).set_index("rule")
    br_h = by_rule(summ_h).set_index("rule")
    assert round(br.loc["touch", "mean_pnl_usd"]) == -7310          # README: touch mean daily PnL -US$7,310
    assert round(br.loc["touch", "t_mean"], 2) == -1.28              # README: t (mean) -1.28
    assert round(br.loc["touch", "slope_usd_per_pt"]) == -499        # README: -US$499 per point of ES move
    assert round(br_h.loc["touch", "mean_pnl_usd"]) == -7708         # README, mid fixed: -US$7,708
    assert round(br_h.loc["touch", "t_mean"], 2) == -2.60            # README, mid fixed: t -2.60
    _d = summ[summ.day == "2026-10-16"].set_index("rule")
    assert _d.loc["touch", "pnl_usd"] == 30125 and _d.loc["touch", "fills"] == 77   # README one-day table
    # Fill-weighted markouts over the 11 test days reproduce results/quoting/README.md's baseline row.
    _t = marks[marks.day >= "2026-10-02"]
    _w = lambda g, c: (g.fills * g[c]).sum() / g.fills.sum()
    assert round(_w(_t[_t.rule == "touch"], "mo_0ms"), 2) == -1.28
    assert round(_w(_t[_t.rule == "queue-behind"], "mo_0ms"), 2) == 1.25
    checks = 8
    return br, br_h, checks, marks, qs, summ, summ_h


@app.cell
def _(br, br_h, checks, mo, usd):
    mo.callout(mo.md(f"""
    **Reproduced and asserted ({checks} checks pass).** From `results/multiday_summary.csv` through
    `tools/multiday.by_rule`: touch rule mean daily PnL **{usd(br.loc['touch', 'mean_pnl_usd'])}**
    (t {br.loc['touch', 't_mean']:.2f}, slope {usd(br.loc['touch', 'slope_usd_per_pt'])} per ES
    point), as in the README; with the mid fixed, {usd(br_h.loc['touch', 'mean_pnl_usd'])}
    (t {br_h.loc['touch', 't_mean']:.2f}). 16 October under touch: 77 fills, US&#36;30,125. Fill-weighted
    0 ms markouts on the 11 test days: -1.28 ticks (touch) and +1.25 (queue-behind), as in
    `results/quoting/README.md`.
    """), kind="success")
    return


@app.cell
def _(COL, RULES, marks, mo, np, plt):
    H = ["0ms", "1s", "1m", "5m"]

    def fw(g):
        return [(g.fills * g[f"mo_{h}"]).sum() / g.fills.sum() for h in H]

    _fig, _axs = plt.subplots(1, 2, figsize=(11, 3.8), gridspec_kw={"width_ratios": [1.3, 1]})
    for _r in RULES:
        _g = marks[marks.rule == _r]
        _axs[0].plot(range(4), fw(_g), marker="o", color=COL[_r], lw=2, label=f"{_r} ({_g.fills.sum():,} fills)")
    _axs[0].axhline(0, color="#999999", lw=0.8)
    _axs[0].set_xticks(range(4), ["0 ms", "1 s", "1 min", "5 min"])
    _axs[0].set_ylabel("mean markout per fill (ticks)")
    _axs[0].set_title("Markouts, 21 sessions, fill-weighted", loc="left", fontsize=10)
    _axs[0].legend(frameon=False, fontsize=8)
    # per-day spread of the 1-minute markout
    for _i, _r in enumerate(RULES):
        _g = marks[marks.rule == _r]
        _axs[1].scatter(np.full(len(_g), _i) + np.linspace(-0.15, 0.15, len(_g)), _g.mo_1m, s=np.clip(_g.fills, 5, 150) / 2,
                        color=COL[_r], alpha=0.7, lw=0)
    _axs[1].axhline(0, color="#999999", lw=0.8)
    _axs[1].set_xticks(range(4), ["touch", "through", "queue-\nprop.", "queue-\nbehind"])
    _axs[1].set_ylabel("1-minute markout, one dot per day (ticks)")
    _axs[1].set_title("Day-to-day spread (dot size = fills that day)", loc="left", fontsize=10)
    _fig.tight_layout()
    _tbl = marks.groupby("rule").apply(lambda g: dict(zip(H, fw(g))), include_groups=False)
    mo.vstack([mo.md(r"""
    ## Adverse selection: markouts by fill rule

    A markout at horizon $h$ is $\text{side} \times (m_{t+h} - p)$ in ticks: what the fill is worth
    $h$ later against the mid. On ES's one-tick spread a passive fill at the touch starts at +0.5
    ticks; the engine's quotes sit further out, so a fill that starts at a negative value means the
    market had already moved through the quote.
    """), _fig, mo.md(f"""
    - Under `touch` and `through`, fills start under water (0 ms: {_tbl['touch']['0ms']:+.2f} and
      {_tbl['through']['0ms']:+.2f} ticks). These rules fill when the opposite best reaches the quote,
      which is the market running over a stale quote.
    - Under the two queue rules the 0 ms markout is positive ({_tbl['queue-behind']['0ms']:+.2f}):
      fills come from trades at the quote. By 1 second the edge is gone
      ({_tbl['queue-behind']['1s']:+.2f}). That drop from 0 ms to 1 s is the adverse selection.
    - Day to day the 1-minute markout swings by several ticks either way: a 21-day mean is noisy.
    """)])
    return (H,)


@app.cell
def _(COL, RULES, mo, np, plt, summ, summ_h, usd):
    _fig, _axs = plt.subplots(1, 3, figsize=(12, 3.6))
    for _k, (_s, _lab) in enumerate([(summ, "mid rounded down (first published)"), (summ_h, "mid in half-ticks (fixed)")]):
        for _i, _r in enumerate(RULES):
            _g = _s[_s.rule == _r]
            _axs[_k].scatter(np.full(len(_g), _i) + np.linspace(-0.2, 0.2, len(_g)), _g.pnl_usd / 1e3, s=14, color=COL[_r], lw=0)
            _axs[_k].plot([_i - 0.3, _i + 0.3], [_g.pnl_usd.mean() / 1e3] * 2, color="#191919", lw=2)
        _axs[_k].axhline(0, color="#999999", lw=0.8)
        _axs[_k].set_xticks(range(4), ["touch", "through", "q-prop", "q-behind"])
        _axs[_k].set_title(_lab, loc="left", fontsize=10)
        _axs[_k].set_ylabel("daily PnL (US$ thousand)")
    for _r in RULES:
        _g = summ_h[summ_h.rule == _r]
        _axs[2].scatter(_g.fills, _g.max_dd_usd / 1e3, s=14, color=COL[_r], label=_r, lw=0)
    _axs[2].set_xlabel("fills that day")
    _axs[2].set_ylabel("max drawdown (US$ thousand)")
    _axs[2].set_title("Drawdown vs fills (mid fixed)", loc="left", fontsize=10)
    _axs[2].legend(frameon=False, fontsize=8)
    _fig.tight_layout()
    mo.vstack([mo.md("## Fill rules: daily PnL and drawdown\n\nOne dot per session; black bar = mean."), _fig,
               mo.md(f"""
    The fill rule moves the mean by thousands of dollars a day with the quotes unchanged. Within a
    rule, the day-to-day spread (standard deviation {usd(summ_h[summ_h.rule == 'touch'].pnl_usd.std())}
    under touch with the mid fixed) is larger than the gap between rules, which is why none of the
    first-published means is significant and, with the mid fixed, only touch and through clear
    |t| > 2 (README).
    """)])
    return


@app.cell
def _(mo):
    fee = mo.ui.slider(0.0, 2.0, value=0.0, step=0.05, label="HYPOTHETICAL fee per contract (US dollars)", show_value=True)
    mo.vstack([mo.md(r"""
    ## P&L attribution: spread capture, adverse selection, the rest

    For each session and rule, with $n$ contracts filled and fill-weighted mean markouts:

    - spread capture $\approx n \times \text{markout}_{0\,ms} \times 12.5$;
    - adverse selection to 5 minutes $\approx n \times (\text{markout}_{5\,m} - \text{markout}_{0\,ms}) \times 12.5$;
    - the rest = PnL - $n \times \text{markout}_{5\,m} \times 12.5$: inventory held beyond 5 minutes.

    Markouts are per fill, not per contract, so with partial fills under the queue rules this split
    is approximate. Markouts exist only for the first-published (mid rounded down) runs.

    The engine charges **no fees** (Limitations 6). The slider subtracts a fee per contract from
    every fill: arithmetic on the committed contract counts, not a fee schedule.
    """), fee])
    return (fee,)


@app.cell
def _(COL, RULES, fee, marks, mo, pd, plt, summ, usd):
    _m = summ.merge(marks, on=["day", "rule"], suffixes=("", "_m"))
    _m["spread"] = _m.contracts * _m.mo_0ms * 12.5
    _m["adverse"] = _m.contracts * (_m.mo_5m - _m.mo_0ms) * 12.5
    _m["rest"] = _m.pnl_usd - _m.contracts * _m.mo_5m * 12.5
    _m["fees"] = -_m.contracts * fee.value
    att = _m.groupby("rule")[["spread", "adverse", "rest", "fees", "pnl_usd", "contracts"]].mean().loc[RULES]
    att["pnl_after_fees"] = att.pnl_usd + att.fees
    _fig, _ax = plt.subplots(figsize=(10, 3.4))
    _parts = [("spread", "spread capture (0 ms)", "#257de0"), ("adverse", "adverse selection (0 ms to 5 min)", "#ec4647"),
              ("rest", "inventory beyond 5 min", "#f2a600"), ("fees", "fees (hypothetical)", "#666666")]
    for _i, _r in enumerate(RULES):
        _pos = _neg = 0.0
        for _c, _lab, _col in _parts:
            _v = att.loc[_r, _c] / 1e3
            _base = _pos if _v >= 0 else _neg
            _ax.bar(_i, _v, bottom=_base, color=_col, width=0.55, edgecolor="white", lw=1, label=_lab if _i == 0 else None)
            if _v >= 0:
                _pos += _v
            else:
                _neg += _v
        _ax.plot([_i - 0.32, _i + 0.32], [att.loc[_r, "pnl_after_fees"] / 1e3] * 2, color="#191919", lw=2.5,
                 label="mean daily PnL after fees" if _i == 0 else None)
    _ax.axhline(0, color="#999999", lw=0.8)
    _ax.set_xticks(range(4), RULES)
    _ax.set_ylabel("mean per session (US$ thousand)")
    _ax.legend(frameon=False, fontsize=8, ncol=3, loc="lower left")
    _fig.tight_layout()
    _show = (att[["spread", "adverse", "rest", "fees", "pnl_after_fees", "contracts"]] ).round(0).reset_index()
    mo.vstack([_fig, mo.ui.table(_show, selection=None, pagination=False, show_column_summaries=False),
               mo.md(f"Queue-behind: spread capture of {usd(att.loc['queue-behind', 'spread'])} a day, of which adverse "
                     f"selection to 5 minutes takes back {usd(-att.loc['queue-behind', 'adverse'])} and inventory held beyond "
                     f"5 minutes another {usd(-att.loc['queue-behind', 'rest'])}. Touch and through lose at the moment of "
                     "the fill. In these first-published runs the inventory term carries the rounding bias the README "
                     "describes (the strategy sat short one quote).")])
    return


@app.cell
def _(mo, qs, usd):
    _q = qs[qs.rule == "queue-behind"].set_index("quoting")
    mo.md(f"""
    ## Quoting closer to the touch (results/quoting)

    The pre-registered second rule joins the touch with microprice fair value. On the 11 test
    sessions under `queue-behind` it filled {_q.loc['micro', 'contracts']:,.0f} contracts against
    {_q.loc['baseline', 'contracts']:,.0f} for the baseline, and its fills were worth
    {_q.loc['micro', 'mo_1s']:+.2f} ticks after 1 second and {_q.loc['micro', 'mo_5m']:+.2f} after 5 minutes
    (baseline {_q.loc['baseline', 'mo_1s']:+.2f} and {_q.loc['baseline', 'mo_5m']:+.2f}). Mean daily PnL
    {usd(_q.loc['micro', 'mean_pnl_usd'])} against {usd(_q.loc['baseline', 'mean_pnl_usd'])}.
    Quoting at the touch bought about {_q.loc['micro', 'contracts'] / _q.loc['baseline', 'contracts']:.0f} times
    the volume, and every fill carried adverse selection. In the toy below that is a small δ with a
    large α.
    """)
    return


@app.cell
def _(mo):
    mo.callout(mo.md(r"""
    ## HYPOTHETICAL: inventory-skewed quoting in a toy market

    Everything below is simulated. No market data. The parameters are chosen to make the mechanism
    visible, not to match ES.

    - Mid: random walk, $\sigma = 0.3$ ticks per $\sqrt{\text{s}}$, one hour in 1-second steps, 300 paths, fixed seed.
    - Quotes at $r \pm \delta$ with $r = m - k\,q$. In Avellaneda-Stoikov, $r = m - q\,\gamma\sigma^2(T-t)$,
      so the engine's constant $k$ is $\gamma\sigma^2(T-t)$ frozen at one value.
    - A quote at distance $d$ from the mid fills with probability $A e^{-\kappa d}$ per second
      ($A = 0.9$, $\kappa = 1$ per tick), 1 contract per fill.
    - Adverse selection: after each fill the mid jumps $\alpha$ ticks against the filled side.
      $\alpha = 0$ is a market with no informed flow; the engine's real fills (above) lost their
      0 ms edge within a second, which in this toy is $\alpha$ near the half-spread.
    """), kind="warn")
    return


@app.cell
def _(mo):
    delta = mo.ui.slider(0.5, 4.0, value=2.0, step=0.5, label="half-spread δ (ticks)", show_value=True)
    skew = mo.ui.slider(0.0, 0.3, value=0.05, step=0.01, label="skew k (ticks per contract)", show_value=True)
    alpha = mo.ui.slider(0.0, 2.0, value=0.0, step=0.25, label="adverse selection α (ticks)", show_value=True)
    mo.hstack([delta, skew, alpha])
    return alpha, delta, skew


@app.cell
def _(np):
    def simulate(delta, k, alpha, sigma=0.3, A=0.9, kappa=1.0, T=3600, paths=300, seed=7):
        """Toy market maker. Returns (inventory paths, final PnL per path, fills per path,
        mean distance from the mid at the fill in ticks)."""
        rng = np.random.default_rng(seed)
        m = np.zeros(paths)
        q = np.zeros(paths)
        cash = np.zeros(paths)
        fills = np.zeros(paths)
        edge = 0.0
        inv = np.empty((T, paths))
        for t in range(T):
            r = m - k * q
            db, da = m - (r - delta), (r + delta) - m          # distance of each quote from the mid
            hb = rng.random(paths) < A * np.exp(-kappa * np.clip(db, 0, None))
            ha = rng.random(paths) < A * np.exp(-kappa * np.clip(da, 0, None))
            cash += np.where(hb, -(r - delta), 0) + np.where(ha, r + delta, 0)
            q += hb.astype(float) - ha
            fills += hb + ha
            edge += (hb * db).sum() + (ha * da).sum()
            m += sigma * rng.standard_normal(paths) - alpha * hb + alpha * ha
            inv[t] = q
        return inv, cash + q * m, fills, edge / fills.sum()

    return (simulate,)


@app.cell
def _(alpha, delta, mo, np, plt, simulate, skew):
    _inv0, _pnl0, _f0, _e0 = simulate(delta.value, 0.0, alpha.value)
    _inv1, _pnl1, _f1, _e1 = simulate(delta.value, skew.value, alpha.value)
    _fig, _axs = plt.subplots(1, 2, figsize=(11, 3.6))
    _t = np.arange(len(_inv0)) / 60
    for _j in range(6):
        _axs[0].plot(_t, _inv0[:, _j], color="#bbbbbb", lw=0.8, label="k = 0 (no skew)" if _j == 0 else None)
        _axs[0].plot(_t, _inv1[:, _j], color="#257de0", lw=1.0, label=f"k = {skew.value:.2f}" if _j == 0 else None)
    _axs[0].set_xlabel("minutes")
    _axs[0].set_ylabel("inventory (contracts)")
    _axs[0].set_title("Six sample paths, same random numbers", loc="left", fontsize=10)
    _axs[0].legend(frameon=False, fontsize=8)
    _b = np.linspace(min(_inv0[-1].min(), _inv1[-1].min()), max(_inv0[-1].max(), _inv1[-1].max()), 30)
    _axs[1].hist(_inv0[-1], bins=_b, color="#bbbbbb", label="k = 0")
    _axs[1].hist(_inv1[-1], bins=_b, color="#257de0", alpha=0.75, label=f"k = {skew.value:.2f}")
    _axs[1].set_xlabel("inventory after 1 hour (contracts)")
    _axs[1].set_ylabel("paths")
    _axs[1].legend(frameon=False, fontsize=8)
    _fig.tight_layout()
    _row = lambda inv, pnl, f, e: (inv.std(), f.mean(), e, pnl.mean(), pnl.std())
    _a, _c = _row(_inv0, _pnl0, _f0, _e0), _row(_inv1, _pnl1, _f1, _e1)
    mo.vstack([_fig, mo.md(f"""
    | HYPOTHETICAL, δ = {delta.value} ticks, α = {alpha.value}, 300 paths of 1 hour | inventory sd (contracts) | fills per hour | ticks from mid at fill | mean PnL per hour (ticks) | PnL sd (ticks) |
    |---|---|---|---|---|---|
    | k = 0 | {_a[0]:.1f} | {_a[1]:.0f} | {_a[2]:.2f} | {_a[3]:+.0f} | {_a[4]:.0f} |
    | k = {skew.value:.2f} | {_c[0]:.1f} | {_c[1]:.0f} | {_c[2]:.2f} | {_c[3]:+.0f} | {_c[4]:.0f} |
    """)])
    return


@app.cell
def _(alpha, mo, pd, plt, simulate):
    # The whole trade-off at once: a grid over skew for the current alpha, with fills shown next to
    # every risk number so a thin sample is visible.
    _ks = [0, 0.005, 0.01, 0.02, 0.03, 0.05, 0.1, 0.2, 0.3]
    _ds = [1.0, 2.0, 3.0]
    _rows = []
    for _d in _ds:
        for _k in _ks:
            _inv, _pnl, _f, _e = simulate(_d, _k, alpha.value, paths=150)
            _rows.append({"delta": _d, "k": _k, "inv_sd": _inv.std(), "fills": _f.mean(), "edge": _e,
                          "pnl": _pnl.mean(), "pnl_sd": _pnl.std()})
    grid = pd.DataFrame(_rows)
    _fig, _axs = plt.subplots(1, 4, figsize=(13, 3.3))
    _cols = [("inv_sd", "inventory sd (contracts)"), ("fills", "fills per hour"),
             ("edge", "ticks from mid at fill"), ("pnl", "mean PnL per hour (ticks)")]
    for _d, _c in zip(_ds, ["#00b894", "#257de0", "#6a4ce2"]):
        _g = grid[grid.delta == _d]
        for _a, (_col, _lab) in zip(_axs, _cols):
            _a.plot(_g.k, _g[_col], marker="o", ms=3, color=_c, label=f"δ = {_d:g}")
            _a.set_ylabel(_lab)
    for _a in _axs:
        _a.set_xscale("symlog", linthresh=0.01)
        _a.set_xticks([0, 0.01, 0.03, 0.1, 0.3], ["0", "0.01", "0.03", "0.1", "0.3"])
        _a.set_xlabel("skew k (ticks per contract)")
    _axs[0].legend(frameon=False, fontsize=8)
    _fig.suptitle(f"HYPOTHETICAL toy, α = {alpha.value}, 150 paths per point (half the table above, so values differ from it by noise)", x=0.01, ha="left", fontsize=10)
    _fig.tight_layout()
    _g2 = grid[grid.delta == 2.0].set_index("k")
    mo.vstack([_fig, mo.md(rf"""
    What the toy shows (δ = 2, α = {alpha.value}): going from k = 0 to k = 0.03 cuts inventory sd from
    {_g2.loc[0, 'inv_sd']:.1f} to {_g2.loc[0.03, 'inv_sd']:.1f} contracts. It does **not** cost fills here:
    fills per hour go from {_g2.loc[0, 'fills']:.0f} to {_g2.loc[0.03, 'fills']:.0f}, because the fill rate
    $Ae^{{-\kappa d}}$ is convex, so what one side loses the other more than gains. The cost is edge:
    the side that unwinds the position sits closer to the mid, so the average fill is
    {_g2.loc[0, 'edge']:.2f} ticks from the mid at k = 0 and {_g2.loc[0.3, 'edge']:.2f} at k = 0.3. Mean PnL per hour is {_g2.loc[0, 'pnl']:+.0f} ticks at
    k = 0 against {_g2.loc[0.03, 'pnl']:+.0f} at k = 0.03 (standard error about
    {_g2.loc[0, 'pnl_sd'] / 150 ** 0.5:.0f} at k = 0); raise α and unskewed inventory costs more,
    because the adverse moves land on the inventory you are already carrying.
    """)])
    return (grid,)


@app.cell
def _(br_h, mo, usd):
    mo.md(rf"""
    ## The eight questions

    **1. Mechanism.** A market maker sells immediacy. It earns the half-spread on each fill and pays
    when the fill was informed (adverse selection) and when the inventory it carries moves
    against it. Skewing quotes away from the inventory side trades fills for lower inventory risk.

    **2. Prior.** The repo's own expectation before the FX study (`results/PREREG.md`): "the touch rule
    should look better than the two queue rules, as on ES". A textbook prior: a symmetric quoter
    earns roughly the half-spread per fill minus adverse selection; skew lowers variance at little
    cost to the mean.

    **3. Changing assumptions.** The fee slider shows how much of each rule's result a per-contract
    cost would remove. In the toy, δ, k and α move the fill rate, inventory and edge.

    **4. Why.** Expected PnL per fill is about $\delta - \alpha$ ticks; the number of fills falls as
    $e^{{-\kappa\delta}}$; inventory variance grows with the imbalance of fills. Skew $k$ adds
    $k q$ to one side's distance and removes it from the other, so a long position makes the bid
    fill less and the offer more: $q$ mean-reverts at a rate of roughly $2A\kappa e^{{-\kappa\delta}} k$
    per second. The price is edge, not fill count: the unwinding side quotes closer to the mid.

    **5. Evidence.** From `results/`: every fill rule loses on average over 21 sessions; with the
    mid fixed the touch rule's mean is {usd(br_h.loc['touch', 'mean_pnl_usd'])} a day (t
    {br_h.loc['touch', 't_mean']:.2f}). Queue-rule fills are worth about +1.3 ticks at 0 ms and close
    to zero by 1 s. The join-the-touch rule's fills lost about 0.2 ticks and kept losing them, on about
    29 times the baseline's contracts. No latency sensitivity results exist in the repo: no empirical evidence yet.
    The toy is not evidence.

    **6. Limitations.** One instrument, 21 sessions, 10 contracts a quote, no fees, fixed latency.
    The attribution uses per-fill markouts on per-contract quantities, so it is approximate. The
    queue rules estimate queue position (notebook 02 measures how well on one 6E slice).

    **7. Update.** The edge per fill is real but short-lived and small next to adverse selection
    and inventory moves. A quoting rule that fills more does not help unless its fills are less
    informed. The fill rule assumption changes the answer by about as much as the strategy does.

    **8. Next.** Run the fixed-mid engine with a latency grid and a fee, and report the same
    attribution; run the pre-registered 6E and 6J study; once an order-level fill rule exists,
    compare its markouts with the two queue estimates.
    """)
    return


@app.cell
def _(mo):
    mo.callout(mo.md(r"""
    **Interview defence**

    - *Where does a market maker's money come from, and where does it go?* Spread capture at the
      fill, minus adverse selection after it, minus inventory moves. In these ES results the queue
      rules capture about +1.3 ticks per fill at 0 ms, and almost all of it is gone within a second.
    - *Why do touch fills start negative?* The touch rule fills a resting order when the opposite
      best reaches it, which on a stale quote means the market has already moved through it.
    - *What does inventory skew buy you?* Lower inventory variance. In the hypothetical toy a small
      skew cuts inventory sd several-fold, costs a little edge per fill on the unwinding side and
      no fills (the fill-rate curve is convex). It does not fix adverse selection, which is about
      which fills you get, not how many contracts you hold.
    - *How is the engine's skew related to Avellaneda-Stoikov?* Same reservation-price form,
      $r = m - kq$, with $k$ fixed rather than $\gamma\sigma^2(T-t)$ shrinking to the close.
    - *Is the loss significant?* With the mid fixed, touch and through clear |t| > 2; the queue rules
      do not (README). Twenty-one days is a small sample.
    """), kind="info")
    return


if __name__ == "__main__":
    app.run()
