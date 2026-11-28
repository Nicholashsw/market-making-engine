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
"""Queue position of a hypothetical resting order: order by order (L3) against the engine's two
estimates from top of book and trade prints.

    marimo edit notebooks/interactive/02_queue_position_and_fills.py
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

    INK, MUTED = "#191919", "#666666"
    COL = {"order-level (notebook)": "#191919", "queue-behind": "#257de0", "queue-proportional": "#f47230"}
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED, "figure.dpi": 110})
    return COL, HERE, INK, MUTED, l3, mo, np, pd, plt


@app.cell
def _(mo):
    mo.md(r"""
    # 02 Queue position and fills: what the engine assumes, what the order book shows

    **Question.** A market maker posts a limit order at the best bid. How many contracts are ahead
    of it, and when does it fill? The engine cannot see individual orders. Its two queue rules
    (`simulator/ExchangeSimulator.cpp`, `docs/architecture.md`) start with the displayed size at
    the price as the queue ahead, subtract trade prints at the price, and treat any other drop in
    displayed size as cancels:

    - `queue-behind`: every cancel came from behind us, so cancels never move us forward;
    - `queue-proportional`: cancels come evenly from the queue, so a cancel of $c$ contracts from a
      queue of $Q$ with $A$ ahead of us moves us forward by $c \cdot A / Q$.

    Here both rules are run, ported line for line to Python (`l3.EngineQueue`), next to an
    order-by-order tracker (`l3.track_order`) on the same 6EH4 slice as notebook 01 (17 January
    2024, 14:30 to 14:40 UTC). The order-level tracker is a **notebook reconstruction**: it is not the
    engine, and the engine's own order-level fill model is not built or validated yet.
    """)
    return


@app.cell
def _(HERE, l3, mo):
    DAY, SYMBOL, TICK = "20240117", "6EH4", 50_000
    got = l3.load_slice(DAY, SYMBOL, "14:30:00", "14:40:00")
    _fallback = HERE.parent.parent / "docs" / "interactive" / "02_queue_position_and_fills.png"
    mo.stop(
        got is None,
        mo.vstack([
            mo.callout(mo.md(
                f"**No data.** This notebook needs the licensed Databento MBO file `glbx-mdp3-{DAY}.mbo.dbn.zst` "
                f"under `$MM_DATA/cme_fx_futures/` (now `{l3.data_root()}`), or a cached slice in "
                "`notebooks/interactive/.cache/`. Below is a screenshot of the notebook run with the data."),
                kind="warn"),
            mo.image(str(_fallback)) if _fallback.exists() else mo.md("(screenshot missing)"),
        ]),
    )
    snap, ev, _ = got
    ev = ev.reset_index(drop=True)
    t0_ns = int(ev.ts_recv.iloc[0])
    tob = l3.tob_series(snap, ev)
    tob["mid"] = (tob.bid_px + tob.ask_px) / 2
    return TICK, ev, snap, t0_ns, tob


@app.cell
def _(TICK, ev, l3, np, pd, snap, t0_ns, tob):
    # The study: a 1-contract order joins the best bid and, separately, the best offer every 5 seconds
    # from 14:30:30 to 14:38:45 (200 placements), zero latency, followed for 60 seconds.
    MODELS = ["queue-behind", "queue-proportional"]
    H = 60

    def mid_at(ts):
        i = np.searchsorted(tob.ts_ns.to_numpy(), ts, side="right") - 1
        return tob.mid.to_numpy()[max(i, 0)]

    def summarise(tr, info, side):
        tr = tr.assign(dt=(tr.ts_ns.astype("int64") - int(info["arrive_ns"])) / 1e9)
        r = {"side": side, "ahead_at_join": info["ahead_at_join"], "how": info["how"]}

        def first_fill(col):
            x = tr[tr[col] > 0]
            return x.dt.iloc[0] if len(x) else np.nan

        r["t_fill"] = first_fill("fill_qty")
        for m in MODELS:
            r[f"t_fill_{m}"] = first_fill(f"fill_{m}")
        # time-weighted queue ahead while the order-level order is unfilled
        live = tr[tr.dt < (r["t_fill"] if r["t_fill"] == r["t_fill"] else H)]
        w = np.diff(np.r_[live.dt.to_numpy(), r["t_fill"] if r["t_fill"] == r["t_fill"] else H])
        r["secs_unfilled"] = w.sum()
        r["ahead_x_secs"] = (live.qty_ahead.to_numpy() * w).sum()
        r["behind_x_secs"] = (live.qty_behind.to_numpy() * w).sum()
        for m in MODELS:
            r[f"err_x_secs_{m}"] = ((live[f"ahead_{m}"].to_numpy() - live.qty_ahead.to_numpy()) * w).sum()
            r[f"abserr_x_secs_{m}"] = (np.abs(live[f"ahead_{m}"].to_numpy() - live.qty_ahead.to_numpy()) * w).sum()
            _off = ~live.at_best.to_numpy(dtype=bool)
            r[f"abserr_x_secs_off_{m}"] = (np.abs(live[f"ahead_{m}"].to_numpy() - live.qty_ahead.to_numpy()) * w)[_off].sum()
        r["secs_off_best"] = w[~live.at_best.to_numpy(dtype=bool)].sum()
        if r["t_fill"] == r["t_fill"]:
            tf = int(info["arrive_ns"]) + int(r["t_fill"] * 1e9)
            sgn = 1 if side == "B" else -1
            r["markout_10s_ticks"] = sgn * (mid_at(tf + 10 * 10**9) - info["px"]) / TICK
        r.update({k: v for k, v in info["flows"].items()})
        return r

    rows = []
    for k in range(100):
        for _side in "BA":
            _tr, _info = l3.track_order(snap, ev, t0_ns + (30 + 5 * k) * 10**9, _side, 0, 1, TICK, 0, H * 10**9)
            rows.append({"join_s": 30 + 5 * k, **summarise(_tr, _info, _side)})
    study = pd.DataFrame(rows)
    return H, MODELS, study, summarise


@app.cell
def _(mo):
    mo.md(r"""
    ## One order, step by step

    Choose when and where the hypothetical order goes. The chart follows contracts ahead of it
    under the three models; the bars below show where the queue ahead went. Default: the one of
    the 200 placements studied below that filled within 60 s, the one where `queue-behind` was
    furthest from the order-level count (an illustration of the gap, not a typical case; the table
    further down is the typical case).

    **Order-level rule.** Orders resting at our price when we arrive are ahead; later arrivals are
    behind. An order ahead that modifies up or changes price moves behind us. A fill message on an
    order behind us is volume that would have reached us first, so it fills us. A trade through our
    price, or an opposite order arriving at our price, fills us too. No market impact: our order
    never changes anyone else's behaviour. Notebook 01 replays this rule message by message.
    """)
    return


@app.cell
def _(MODELS, mo, study):
    _w = study[study.t_fill.notna()].assign(e=lambda d: d[f"abserr_x_secs_{MODELS[0]}"]).sort_values("e").iloc[-1]
    join_s = mo.ui.slider(0, 540, value=int(_w.join_s), step=1, label="order decided at (s after 14:30:00)", show_value=True)
    side = mo.ui.radio({"bid (buy)": "B", "offer (sell)": "A"}, value="bid (buy)" if _w.side == "B" else "offer (sell)", label="side", inline=True)
    behind = mo.ui.slider(0, 3, value=0, label="ticks behind the best", show_value=True)
    qty = mo.ui.slider(1, 50, value=1, label="order size (contracts)", show_value=True)
    latency = mo.ui.dropdown({"0": 0, "0.1 ms": 100_000, "1 ms": 1_000_000, "10 ms": 10_000_000,
                              "100 ms": 100_000_000, "1 s": 1_000_000_000}, value="0", label="latency to the exchange")
    mo.vstack([mo.hstack([join_s, side], justify="start", gap=2), mo.hstack([behind, qty, latency], justify="start", gap=2)])
    return behind, join_s, latency, qty, side


@app.cell
def _(COL, H, MODELS, TICK, behind, ev, join_s, l3, latency, mo, np, plt, qty, side, snap, t0_ns):
    tr, info = l3.track_order(snap, ev, t0_ns + join_s.value * 10**9, side.value, behind.value, qty.value,
                              TICK, latency.value, 120 * 10**9)
    tr["dt"] = (tr.ts_ns.astype("int64") - int(info["arrive_ns"])) / 1e9
    _fig, (_a1, _a2) = plt.subplots(2, 1, figsize=(10, 5.2), sharex=True, gridspec_kw={"height_ratios": [3, 1.3]})
    _a1.step(tr.dt, tr.qty_ahead, where="post", color=COL["order-level (notebook)"], lw=2, label="order-level (notebook)")
    for _m, _ls in zip(MODELS, ["--", ":"]):
        _a1.step(tr.dt, tr[f"ahead_{_m}"], where="post", color=COL[_m], lw=1.6, ls=_ls, label=f"engine rule: {_m}")
    _off = ~tr.at_best.to_numpy(dtype=bool)
    _x = np.r_[tr.dt.to_numpy(), tr.dt.iloc[-1]]
    for _j in np.flatnonzero(_off):
        _a1.axvspan(_x[_j], _x[_j + 1], color="#e6e6e6", lw=0, zorder=0)
    _a1.set_ylabel("contracts ahead of us")
    _a1.legend(frameon=False, fontsize=9, loc="upper right")
    _a1.set_title(f"{'Buy' if side.value == 'B' else 'Sell'} {qty.value} @ {info['px'] * 1e-9:.5f}, "
                  f"arrives {join_s.value + latency.value / 1e9:.4f} s after 14:30:00 with {info['ahead_at_join']} contracts "
                  f"({info['orders_ahead_at_join']} orders) ahead. Grey: our price is not the best", fontsize=10, loc="left")
    _a2.step(tr.dt, tr.fill_qty, where="post", color=COL["order-level (notebook)"], lw=2)
    for _m, _ls in zip(MODELS, ["--", ":"]):
        _a2.step(tr.dt, tr[f"fill_{_m}"], where="post", color=COL[_m], lw=1.6, ls=_ls)
    _a2.set_ylabel("filled")
    _a2.set_xlabel("seconds after our order arrives")
    _a2.set_ylim(-0.05 * qty.value, qty.value * 1.1)
    _fig.tight_layout()

    _f = info["flows"]
    _steps = [("ahead at arrival", info["ahead_at_join"], "#191919"),
              ("traded ahead", _f["traded ahead of us"], "#00b894"),
              ("cancelled ahead", _f["cancelled ahead of us"], "#6a4ce2"),
              ("moved behind us", _f["ahead lost priority (moved behind us)"], "#f2a600")]
    _fig2, _ax = plt.subplots(figsize=(10, 2.4))
    _left = info["ahead_at_join"]
    for _i, (_lab, _v, _c) in enumerate(_steps):
        if _i == 0:
            _ax.barh(0, _v, color=_c, height=0.6)
            _ax.text(_v + 0.3, 0, f"{_v}", va="center", fontsize=9)
        else:
            _ax.barh(_i, _v, left=_left - _v, color=_c, height=0.6)
            _ax.text(_left + 0.3, _i, f"-{_v}" if _v else "0", va="center", fontsize=9)
            _left -= _v
    _ax.set_yticks(range(len(_steps)), [x[0] for x in _steps])
    _ax.invert_yaxis()
    _ax.set_xlabel("contracts (order-level), until our first fill or 120 s")
    _ax.set_title(f"Where the queue ahead went. Meanwhile {_f['joined behind us']} contracts joined behind us and "
                  f"{_f['cancelled behind us']} were cancelled behind us", fontsize=10, loc="left")
    _fig2.tight_layout()
    _how = info["how"] or "not filled within 120 s"
    _w = np.diff(np.r_[tr.dt.to_numpy(), 120.0])
    _pre = (tr.fill_qty < qty.value).to_numpy()
    _offs = _w[_off & _pre].sum() / max(_w[_pre].sum(), 1e-9)
    _note = (f"Before the order-level fill, our price was not the best (grey) for {_offs:.0%} of the time. "
             "In the grey the engine's two rules cannot see our level and their estimates freeze, while the "
             "order-level count keeps moving.")
    mo.vstack([_fig, mo.md(f"**How it filled (order-level):** {_how}. {_note}"), _fig2])
    return info, tr


@app.cell
def _(H, MODELS, mo, np, pd, study):
    _s = study
    _tot = _s.ahead_x_secs.sum()
    tbl = pd.DataFrame({
        "model": ["order-level (notebook)", *MODELS],
        "ahead while waiting": [_tot / _s.secs_unfilled.sum()] + [
            (_tot + _s[f"err_x_secs_{m}"].sum()) / _s.secs_unfilled.sum() for m in MODELS],
        "bias": [0.0] + [_s[f"err_x_secs_{m}"].sum() / _s.secs_unfilled.sum() for m in MODELS],
        "mean abs error": [0.0] + [_s[f"abserr_x_secs_{m}"].sum() / _s.secs_unfilled.sum() for m in MODELS],
        f"filled in {H} s": [_s.t_fill.notna().mean()] + [_s[f"t_fill_{m}"].notna().mean() for m in MODELS],
        "median s to fill": [_s.t_fill.median()] + [_s[f"t_fill_{m}"].median() for m in MODELS],
        "fill >1 s off": [0] + [int((np.abs(_s[f"t_fill_{m}"] - _s.t_fill) > 1).sum()) for m in MODELS],
    }).round(2)
    _fl = _s[["traded ahead of us", "cancelled ahead of us", "ahead lost priority (moved behind us)",
              "joined behind us", "cancelled behind us"]].sum()
    _canc = _fl["cancelled ahead of us"] + _fl["cancelled behind us"]
    share_cancel_ahead = _fl["cancelled ahead of us"] / _canc
    share_queue_ahead = _tot / (_tot + _s.behind_x_secs.sum())
    how = _s.how.fillna(f"not filled in {H} s").value_counts()
    off_share = _s.secs_off_best.sum() / _s.secs_unfilled.sum()
    off_err = {m: _s[f"abserr_x_secs_off_{m}"].sum() / _s[f"abserr_x_secs_{m}"].sum() for m in MODELS}
    mk = _s.dropna(subset=["how"]).groupby("how")["markout_10s_ticks"].agg(["count", "mean"]).round(2)
    bias_b = tbl.iloc[1, 2]
    bias_p = tbl.iloc[2, 2]
    mean_true = tbl.iloc[0, 1]
    mo.vstack([
        mo.md(f"""
    ## Result on 200 placements (1 contract, at the best, zero latency, {H} s each)

    One placement every 5 seconds from 14:30:30 to 14:38:45, on the bid and on the offer. Queue
    figures are in contracts, time-weighted over the seconds each order waited. Bias = rule minus
    order-level; last column = placements whose first fill differs by more than 1 s.
    """),
        mo.ui.table(tbl, selection=None, pagination=False, show_column_summaries=False),
        mo.md(f"""
    **Bias.** While waiting, the order had on average **{mean_true:.1f} contracts** ahead of it.
    `queue-behind` put it at {mean_true + bias_b:.1f} ({bias_b:+.1f}); `queue-proportional` at
    {mean_true + bias_p:.1f} ({bias_p:+.1f}). The truth sits between the two rules here.

    **Where the error comes from.** The engine updates its estimate only from the top of book. When
    the price moves away and our price is no longer the best, it cannot see our level and freezes
    the estimate; the order book keeps changing underneath. Our price was not the best for
    {off_share:.0%} of the waiting time, and that time carries {off_err['queue-behind']:.0%} of
    `queue-behind`'s absolute error and {off_err['queue-proportional']:.0%} of `queue-proportional`'s.

    **Where the cancels came from.** Of {_canc:,.0f} contracts cancelled at our price while these
    orders waited, {share_cancel_ahead:.0%} were ahead of us, while on average {share_queue_ahead:.0%}
    of the resting size at our price was ahead of us. `queue-proportional` assumes those two shares
    are equal; `queue-behind` assumes the first is zero. Over the same orders, the volume
    traded ahead was {_fl['traded ahead of us']:,.0f} contracts and orders ahead that lost priority
    moved {_fl['ahead lost priority (moved behind us)']:,.0f} contracts behind us.

    **Fills.** Whether and when a 1-contract order filled barely depends on the rule here: the
    columns for fill share and median time agree closely. How these orders filled
    (order-level): {', '.join(f'{k}: {v}' for k, v in how.items())}.
    """),
        mo.md("**Mid move 10 s after the fill, in ticks, signed so positive is good for us** "
              "(order-level fills, by how they filled; overlapping placements, so not independent):"),
        mo.ui.table(mk.reset_index().rename(columns={"how": "how it filled", "count": "fills",
                                                     "mean": "mean markout 10 s (ticks)"}),
                    selection=None, pagination=False, show_column_summaries=False),
    ])
    return bias_b, bias_p, how, mean_true, mk, off_err, off_share, share_cancel_ahead, share_queue_ahead, tbl


@app.cell
def _(TICK, ev, l3, np, pd, snap, t0_ns):
    # Latency: an order decided at time t reaches the book t + L later. One pass over the slice:
    # at each decision record the best price; at each arrival, the contracts at that price.
    LATS = [0, 100_000, 1_000_000, 10_000_000, 100_000_000, 1_000_000_000]
    _dec = [(t0_ns + (30 + 5 * k) * 10**9, s) for k in range(100) for s in "BA"]
    _todo = sorted([(t, 0, j, 0) for j, (t, s) in enumerate(_dec)] +   # 0 = decide, sorts before 1 = arrive
                   [(t + L, 1, j, L) for j, (t, s) in enumerate(_dec) for L in LATS])
    _b = l3.Book.from_snapshot(snap)
    _px, _res, _p = {}, [], 0
    for _ts, _act, _sd, _pr, _sz, _oid in zip(ev.ts_recv, ev.action, ev.side, ev.price, ev["size"], ev.order_id):
        while _p < len(_todo) and _todo[_p][0] <= _ts:
            _t, _kind, _j, _L = _todo[_p]
            _s = _dec[_j][1]
            if _kind == 0:
                _px[_j] = _b.best(_s)
            else:
                _res.append({"latency_ms": _L / 1e6, "ahead": _b.depth(_s, _px[_j]),
                             "still_best": _b.best(_s) == _px[_j]})
            _p += 1
        _b.apply(_act, _sd, int(_pr), int(_sz), int(_oid))
    lat = pd.DataFrame(_res).groupby("latency_ms").agg(
        mean_contracts_ahead=("ahead", "mean"), share_price_still_best=("still_best", "mean")).round(2)
    msg_rate = len(ev) / ((int(ev.ts_recv.iloc[-1]) - t0_ns) / 1e9)
    return lat, msg_rate


@app.cell
def _(lat, mo, msg_rate):
    _l = lat["mean_contracts_ahead"]
    _sb = lat["share_price_still_best"]
    mo.vstack([mo.md(r"""
    ## Latency: arriving later

    Same 200 decisions. The order is priced at the best when decided and reaches the book L later.
    Column 1 is the size resting at that price when it arrives, all of it ahead of us; column 2 is
    how often that price is still the best by then.
    """), mo.ui.table(lat.reset_index().rename(columns={"latency_ms": "latency (ms)",
        "mean_contracts_ahead": "contracts at our price on arrival", "share_price_still_best": "price still the best"}), selection=None, pagination=False, show_column_summaries=False),
    mo.md(f"""
    The slice carries {msg_rate:.0f} messages a second across all prices of this contract. From 0 to
    10 ms the queue ahead at arrival goes from {_l.iloc[0]:.1f} to {_l.loc[10.0]:.1f} contracts and the
    price is still the best {_sb.loc[10.0]:.0%} of the time; at 1 s it is {_l.loc[1000.0]:.1f} contracts and
    {_sb.loc[1000.0]:.0%}.
    """)])
    return


@app.cell
def _(bias_b, bias_p, how, mean_true, mo, share_cancel_ahead, share_queue_ahead, tbl):
    _fb, _fp, _fo = tbl.iloc[1, 4], tbl.iloc[2, 4], tbl.iloc[0, 4]
    mo.md(rf"""
    ## The eight questions

    **1. Mechanism.** A passive order earns the spread only when it fills, and it fills only after
    the queue ahead of it is gone: traded away or cancelled. Contracts ahead, $A_t$, fall by every
    trade at our price and by every cancel ahead of us: $A_{{t+1}} = A_t - V^{{trade}}_t - C^{{ahead}}_t$.
    Fill when $A_t$ reaches 0 and another trade arrives, or when the price trades through.

    **2. Prior.** The engine's docs (Limitations 7) bracket the truth with two rules and say queue
    position is estimated. A plausible prior: `queue-behind` is conservative and
    `queue-proportional` is close to right, because cancels have no reason to prefer one end of the
    queue.

    **3. Changing assumptions.** Move the time, side, ticks behind the best, size and latency.
    Larger orders and orders behind the best wait longer and show bigger gaps between the rules.

    **4. Why.** Between two top-of-book updates the engine sees only $\Delta Q = -V^{{trade}} -
    C^{{ahead}} - C^{{behind}} + N^{{new}}$. Trades come from prints, but the split of $C$ into ahead
    and behind is unobserved. `queue-behind` sets $C^{{ahead}} = 0$; `queue-proportional` sets
    $C^{{ahead}} = C \cdot A / Q$. New orders $N$ join behind and also hide cancels in the net change.

    **5. Evidence (this slice only).** Mean queue ahead while waiting {mean_true:.1f} contracts;
    `queue-behind` bias {bias_b:+.1f}, `queue-proportional` bias {bias_p:+.1f}.
    {share_cancel_ahead:.0%} of cancelled volume at our price was ahead of us, against {share_queue_ahead:.0%}
    of resting volume. Filled within 60 s:
    {_fo:.0%} order-level, {_fb:.0%} queue-behind, {_fp:.0%} queue-proportional. For a 1-contract
    order at the best of 6E the fill outcome hardly depends on the queue rule, because most of the
    fills come when the level is swept or the price trades through it, not from waiting in line.

    **6. Limitations.** One ten-minute slice of one contract on one calm day; 200 placements that
    overlap in time, so not 200 independent observations. A 1-contract order. No market impact: our
    order never changes anyone else's behaviour. The order-level reconstruction itself is checked
    against the exchange's fills (notebook 01), not against a second implementation.

    **7. Update.** The two rules bracket the truth here, so the published queue-rule results in the
    README are a sensible range for fills from queue position. The sign is informative:
    `queue-proportional` is optimistic on this slice because cancels come more from behind than
    an even split assumes.

    **8. Next.** Repeat on many days and on 6J, with 10-contract orders like the engine's quotes,
    and with orders resting a tick behind the best (the engine's default quotes two ticks from the
    mid). Notebook 04 reads the order-level replay exports from the `l3-research` branch (not
    validated) and compares six fill models on the same events; its own book agrees with this
    notebook's reconstruction. This notebook's trace uses the same column names (`ts_ns`, `event`,
    `px`, `qty`, `qty_ahead`, `qty_behind`, `fill_qty`) so the two can be put side by side.
    """)
    return


@app.cell
def _(bias_b, bias_p, mean_true, mo, share_cancel_ahead):
    mo.callout(mo.md(rf"""
    **Interview defence**

    - *How does your backtest know your queue position?* It estimates it from top of book and
      trade prints with two rules that differ only in where cancels come from. On a 10-minute
      6E slice I checked both against an order-by-order reconstruction: mean ahead {mean_true:.1f}
      contracts, biases {bias_b:+.1f} (behind) and {bias_p:+.1f} (proportional).
    - *Which is right?* Neither; the truth is between them. {share_cancel_ahead:.0%} of cancels at
      our price came from ahead of us on this slice.
    - *Does it matter for P&L?* For a 1-lot at the best on this slice, barely for whether it fills:
      most fills come from the level being swept. It matters more for big orders and deep queues,
      which I have not yet measured.
    - *What about latency?* Up to 10 ms it hardly changed the queue on this calm slice; at 100 ms
      and 1 s the best price had often moved. Measured, not modelled: same slice, same decisions.
    - *Is the engine's order-level fill model validated?* No. This is a notebook reconstruction
      used as a measuring stick.
    """), kind="info")
    return


if __name__ == "__main__":
    app.run()
