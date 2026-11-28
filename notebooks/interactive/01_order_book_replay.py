# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "marimo>=0.26",
#     "wigglystuff==0.6.2",
#     "databento>=0.60",
#     "matplotlib>=3.8",
#     "numpy>=1.26",
#     "pandas>=2",
#     "pyarrow>=16",
# ]
# ///
"""One ten-minute slice of 6E (euro FX futures) order-by-order data, seen at L1, L2 and L3.

    marimo edit notebooks/interactive/01_order_book_replay.py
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

    BID, ASK, INK, MUTED = "#257de0", "#f47230", "#191919", "#666666"
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": MUTED, "axes.labelcolor": INK, "xtick.color": MUTED,
                         "ytick.color": MUTED, "figure.dpi": 110})
    return ASK, BID, HERE, INK, MUTED, l3, mo, np, pd, plt


@app.cell
def _(mo):
    mo.md(r"""
    # 01 Order book replay: L1, L2 and L3 views of the same ten minutes

    **Slice:** CME euro FX future 6EH4 (March 2024), Wednesday 17 January 2024, 14:30:00 to
    14:40:00 UTC (09:30 to 09:40 New York), Databento GLBX.MDP3 MBO. A calm day under the
    repo's labels (`results/fx_mm/labels.csv`). One tick is 0.00005 USD per EUR, US$6.25 per
    contract.

    **What each view keeps.**
    L1 is the best bid and best offer with their total sizes: what the engine's feed holds.
    L2 is total size at each price. L3 is every resting order, by id, in its place in the queue.
    A market maker's fill depends on its place in the queue, which only L3 shows directly.

    The order-by-order book on this page is a **notebook reconstruction** (`l3.py`, pure Python,
    rebuilt from the start of the day's file). It is not the engine. The engine works from L1
    plus trade prints and estimates queue position (notebook 02); its order-level fill model is
    not built or validated yet.
    """)
    return


@app.cell
def _(HERE, l3, mo):
    DAY, SYMBOL, T0, T1, TICK = "20240117", "6EH4", "14:30:00", "14:40:00", 50_000
    got = l3.load_slice(DAY, SYMBOL, T0, T1)
    _fallback = HERE.parent.parent / "docs" / "interactive" / "01_order_book_replay.png"
    mo.stop(
        got is None,
        mo.vstack([
            mo.callout(mo.md(
                f"**No data.** This notebook needs the licensed Databento MBO file "
                f"`glbx-mdp3-{DAY}.mbo.dbn.zst` under `$MM_DATA/cme_fx_futures/` "
                f"(now `{l3.data_root()}`), or a cached slice in `notebooks/interactive/.cache/`. "
                "Neither is in the repo. Below is a screenshot of the notebook run with the data."),
                kind="warn"),
            mo.image(str(_fallback)) if _fallback.exists() else mo.md("(screenshot missing)"),
        ]),
    )
    snap, ev, _stem = got
    ev = ev.reset_index(drop=True)
    t0_ns = int(ev.ts_recv.iloc[0])
    ev["t"] = (ev.ts_recv.astype("int64") - t0_ns) / 1e9
    return DAY, SYMBOL, TICK, ev, snap, t0_ns


@app.cell
def _(DAY, HERE, l3, mo, pd, snap, ev, TICK):
    # Cross-checks: does the reconstruction agree with the exchange's own messages?
    fifo = l3.fifo_check(snap, ev)
    fifo_lose = l3.fifo_check(snap, ev, keep_priority_on_size_down=False)
    _tob = l3.tob_series(snap, ev)
    _tob[["bid_px", "ask_px"]] //= TICK
    _tob = _tob[_tob.bid_px < _tob.ask_px]
    _k = ["bid_px", "bid_sz", "ask_px", "ask_sz"]
    _tob = _tob[(_tob[_k].shift() != _tob[_k]).any(axis=1)].reset_index(drop=True)
    _feed = l3.data_root() / "cme_fx_futures" / "mm_feeds" / f"databento_cme_6e_tob_main_{DAY}.csv.gz"
    if _feed.exists():
        _m = pd.read_csv(_feed)
        _m = _m[(_m.ts_ns >= _tob.ts_ns.iloc[0]) & (_m.ts_ns <= _tob.ts_ns.iloc[-1])].reset_index(drop=True)
        same = len(_m) == len(_tob) and bool((_m[["ts_ns", *_k]].values == _tob[["ts_ns", *_k]].values).all())
        tob_msg = (f"{len(_tob):,} top-of-book rows from this reconstruction; {len(_m):,} rows from the engine's "
                   f"feed builder `tools/mbo_feed.py` for the same ten minutes; identical row for row: **{same}**.")
    else:
        same, tob_msg = None, f"Engine feed file `{_feed.name}` not found; top-of-book check skipped."
    _out = mo.md(f"""
    ## Cross-checks on this slice

    | Check | Result |
    |---|---|
    | Fill messages (F) checked | {fifo['fills_checked']:,} |
    | ...where the filled order was at the front of the reconstructed queue | {fifo['share_at_front']:.1%} |
    | ...same, ignoring orders ahead that the exchange cancelled in the same event (self-match prevention) | **{fifo['share_at_front_excl_skipped']:.1%}** |
    | Same two figures if every modify lost priority | {fifo_lose['share_at_front']:.1%}, {fifo_lose['share_at_front_excl_skipped']:.1%} |
    | Trade prints at the reconstructed best price on the passive side | {fifo['share_trades_at_best']:.1%} of {fifo['trades_checked']:,} |
    | Top of book vs the engine's feed | {tob_msg} |

    Reading it. CME matches 6E first in, first out. If the reconstructed queue order is right,
    each order the exchange fills should be at the front. It is for {fifo['share_at_front_excl_skipped']:.1%}
    of fills once orders that the exchange skipped and cancelled in the same matching event are
    set aside. Those skipped orders are most likely CME self-match prevention (a resting order is
    cancelled instead of filled when the aggressor belongs to the same firm); the data has no flag
    for it, so this is inferred from timing. The rule "a modify keeps its place only if it
    just lowers the size" fits better than "every modify loses its place"
    ({fifo['share_at_front_excl_skipped']:.1%} against {fifo_lose['share_at_front_excl_skipped']:.1%}).
    Trades not at the best are the second and later price levels of one sweep: the cancels that
    empty the first level arrive after the prints.
    """)
    assert same in (True, None)
    n_tob = len(_tob)
    _out
    return fifo, fifo_lose, n_tob


@app.cell
def _(TICK, ev, l3, snap):
    grid, tops = l3.depth_grid(snap, ev, step_ns=1_000_000_000, n_ticks=10, tick=TICK)
    trades = ev[(ev.action == "T") & ev.side.isin(["A", "B"])]
    return grid, tops, trades


@app.cell
def _(ASK, BID, MUTED, TICK, grid, mo, np, plt, t0_ns, tops, trades):
    import matplotlib.colors as mcolors

    def heatmap(mark_t=None):
        g = grid.assign(t=(grid.ts_ns - t0_ns) / 1e9, p=grid.price * 1e-9)
        ts = np.sort(g.t.unique())
        ps = np.arange(g.price.min(), g.price.max() + TICK, TICK)
        fig, ax = plt.subplots(figsize=(10, 4.2))
        norm = mcolors.Normalize(vmin=0, vmax=np.percentile(g["size"], 95))
        for side, cmap in (("B", "Blues"), ("A", "Oranges")):
            z = np.full((len(ps), len(ts)), np.nan)
            s = g[g.side == side]
            z[np.searchsorted(ps, s.price), np.searchsorted(ts, s.t)] = s["size"]
            ax.pcolormesh(ts, ps * 1e-9, np.ma.masked_invalid(z), cmap=cmap, norm=norm, shading="nearest")
        tt = (tops.ts_ns - t0_ns) / 1e9
        ax.step(tt, tops.bid_px * 1e-9, color="#0b3d91", lw=1.2, where="post", label="best bid")
        ax.step(tt, tops.ask_px * 1e-9, color="#8a2c00", lw=1.2, where="post", label="best offer")
        tr = trades.assign(t=(trades.ts_recv.astype("int64") - t0_ns) / 1e9)
        for side, c, lab in (("B", "#00b894", "buyer-initiated trade"), ("A", "#ec4647", "seller-initiated trade")):
            x = tr[tr.side == side]
            ax.scatter(x.t, x.price * 1e-9, s=np.clip(x["size"], 1, 30) * 4, color=c, edgecolor="white", lw=0.6, label=lab, zorder=3)
        if mark_t is not None:
            ax.axvline(mark_t, color="#191919", lw=1, ls="--")
        ax.set_xlabel("seconds after 14:30:00 UTC")
        ax.set_ylabel("price (USD per EUR)")
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.5f}")
        ax.legend(loc="upper left", fontsize=8, ncol=4, frameon=False)
        ax.set_title("Resting size by price over time (darker = more contracts; blue bids, orange offers), "
                     "sampled every second", fontsize=10, color=MUTED, loc="left")
        fig.tight_layout()
        return fig

    def _by_level():
        g = grid.merge(tops, on="ts_ns")
        g["lvl"] = np.where(g.side == "B", (g.bid_px - g.price) // TICK, (g.price - g.ask_px) // TICK) + 1
        return g[(g.lvl >= 1) & (g.lvl <= 5)].groupby("lvl")["size"].mean()

    _lv = _by_level()
    _mid = (tops.bid_px + tops.ask_px) / 2
    _move = (_mid.iloc[-1] - _mid.iloc[0]) / TICK
    _sp = ((tops.ask_px - tops.bid_px) // TICK).value_counts(normalize=True).sort_index()
    mo.vstack([mo.md("## L2 over time: depth heatmap"), heatmap(),
               mo.md(f"Over the ten minutes the mid moved {_move:+.1f} ticks. The spread was one tick "
                     f"{_sp.get(1, 0):.0%} of the seconds sampled. Mean resting size, both sides, at levels 1 to 5 "
                     f"from the touch: {', '.join(f'{v:.0f}' for v in _lv)} contracts. The touch is thinner "
                     "than the levels behind it because it is where orders get filled and where quotes are "
                     "pulled first.")])
    return (heatmap,)


@app.cell
def _(ev, l3, snap):
    # Teaching examples in the slice: the first partial fill at the best price, and the first
    # modify that raises an order's size at the best price while orders sit behind it.
    def find_examples():
        b = l3.Book.from_snapshot(snap)
        partial = lost = None
        for i, (act, side, px, sz, oid) in enumerate(zip(ev.action, ev.side, ev.price, ev["size"], ev.order_id)):
            px, sz, oid = int(px), int(sz), int(oid)
            o = b.orders.get(oid)
            if partial is None and act == "F" and o is not None and sz < o[2] and b.best(o[0]) == o[1]:
                partial = i
            if (lost is None and act == "M" and o is not None and o[1] == px and sz > o[2]
                    and b.best(side) == px and b.queues[side][px][-1] != oid):
                lost = i
            b.apply(act, side, px, sz, oid)
            if partial is not None and lost is not None:
                break
        return partial, lost

    ex_partial, ex_lost = find_examples()
    return ex_lost, ex_partial


@app.cell
def _(ASK, BID, INK, MUTED, TICK, np, plt):
    def draw_l3(book, n=5, mark=None, title="", ax=None, max_x=None):
        """Stacked bars: each segment is one resting order, front of the queue on the left."""
        if ax is None:
            fig, ax = plt.subplots(figsize=(7.5, 4.2))
        else:
            fig = ax.figure
        bb, ba = book.best("B"), book.best("A")
        rows = [("A", ba + k * TICK) for k in reversed(range(n))] + [("B", bb - k * TICK) for k in range(n)]
        for y, (side, px) in enumerate(rows):
            x = 0
            for oid, sz in book.level(side, px):
                hit = mark is not None and oid in (mark if isinstance(mark, set) else {mark})
                ax.barh(y, sz, left=x, height=0.8, color=INK if hit else (BID if side == "B" else ASK),
                        edgecolor="white", linewidth=1.0)
                x += sz
            ax.text(x + 0.5, y, f"{x}", va="center", fontsize=8, color=MUTED)
        ax.set_yticks(range(len(rows)), [f"{px * 1e-9:.5f} {'offer' if s == 'A' else 'bid'}" for s, px in rows], fontsize=8)
        ax.invert_yaxis()
        ax.axhline(n - 0.5, color=MUTED, lw=0.6)
        ax.set_xlabel("contracts, front of queue on the left (one segment = one order)")
        if max_x:
            ax.set_xlim(0, max_x)
        ax.set_title(title, fontsize=10, loc="left", color=INK)
        fig.tight_layout()
        return fig

    return (draw_l3,)


@app.cell
def _(mo):
    mo.md(r"""
    ## Replay: step through the messages

    Pick a message number. The panels show the book just after it. Default: the first partial fill
    in the slice. In the static HTML the slider does not re-run the notebook; use the animation
    further down, which is pre-rendered.
    """)
    return


@app.cell
def _(ev, ex_partial, mo):
    idx = mo.ui.slider(0, len(ev) - 1, value=int(ex_partial), step=1, full_width=True,
                       label="message number", show_value=True)
    idx
    return (idx,)


@app.cell
def _(draw_l3, ev, idx, l3, mo, np, snap, t0_ns, TICK):
    NAMES = {"A": "add", "C": "cancel", "M": "modify", "T": "trade", "F": "fill", "R": "clear book"}
    _k = idx.value
    book = l3.replay(snap, ev, _k + 1)
    _e = ev.iloc[_k]
    bb, bsz, ba, asz = book.tob()
    _l1 = mo.hstack([
        mo.stat(f"{bb * 1e-9:.5f}", label="best bid", caption=f"{bsz} contracts"),
        mo.stat(f"{ba * 1e-9:.5f}", label="best offer", caption=f"{asz} contracts"),
        mo.stat(f"{(ba - bb) // TICK}", label="spread (ticks)"),
        mo.stat(f"{_e.t:.3f} s", label="time after 14:30:00"),
    ], justify="start")
    _lo, _hi = max(0, _k - 12), min(len(ev), _k + 4)
    _log = ev.iloc[_lo:_hi].assign(
        msg=lambda d: d.index, what=lambda d: d.action.map(NAMES),
        side_=lambda d: np.where(d.action == "T", d.side.map({"B": "buyer hits offer", "A": "seller hits bid", "N": "-"}),
                                 d.side.map({"B": "bid", "A": "offer", "N": "-"})),
        price_=lambda d: (d.price * 1e-9).map("{:.5f}".format), order=lambda d: d.order_id % 100000,
        now=lambda d: np.where(d.index == _k, "<- here", ""))[
        ["msg", "t", "what", "side_", "price_", "size", "order", "now"]].rename(
        columns={"t": "seconds", "side_": "side", "price_": "price", "order": "order id (last 5)"}).round({"t": 3, "seconds": 3})
    _mark = int(_e.order_id) if _e.action in "AMFC" else None
    _fig = draw_l3(book, mark=_mark, title=f"L3 after message {_k}: {NAMES[_e.action]} "
                   f"{'' if _mark is None else f'order ..{_mark % 100000} (black)'}")
    mo.vstack([mo.md("**L1** (what the engine sees)"), _l1,
               mo.hstack([_fig, mo.vstack([mo.md("**Message log**"), mo.ui.table(_log, pagination=False, selection=None, show_column_summaries=False)])],
                         widths=[3, 2])])
    return (NAMES,)


@app.cell
def _(NAMES, draw_l3, ev, ex_lost, ex_partial, l3, mo, plt, snap):
    def before_after(i, what):
        e = ev.iloc[i]
        b0, b1 = l3.replay(snap, ev, i), l3.replay(snap, ev, i + 1)
        if e.action == "F":  # the C or M that applies the fill follows the F; show the book after it
            j = ev.index[(ev.index > i) & (ev.order_id == e.order_id) & ev.action.isin(["C", "M"])][0]
            b1 = l3.replay(snap, ev, j + 1)
        fig, axs = plt.subplots(1, 2, figsize=(12, 3.8), sharex=True)
        oid = int(e.order_id)
        draw_l3(b0, n=3, mark=oid, ax=axs[0], title=f"before message {i}")
        draw_l3(b1, n=3, mark=oid, ax=axs[1], title=f"after: {NAMES[e.action]} {int(e['size'])} @ {e.price * 1e-9:.5f}")
        o0 = b0.orders[oid]
        lv0 = [o for o, _ in b0.level(o0[0], o0[1])]
        lv1 = [o for o, _ in b1.level(o0[0], o0[1])] if oid in b1.orders else []
        pos0 = lv0.index(oid) + 1
        pos1 = (lv1.index(oid) + 1) if oid in lv1 else None
        return fig, o0[2], pos0, len(lv0), pos1, len(lv1)

    _f1, _s1, _p0, _n0, _p1, _n1 = before_after(ex_partial, "partial")
    _f2, _s2, _q0, _m0, _q1, _m1 = before_after(ex_lost, "lost")
    _e1, _e2 = ev.iloc[ex_partial], ev.iloc[ex_lost]
    mo.vstack([
        mo.md(f"""
    ## Two things only L3 shows

    **A partial fill (message {ex_partial}).** Order ..{int(_e1.order_id) % 100000} (black) rested
    {_s1} contracts at {_e1.price * 1e-9:.5f}, position {_p0} of {_n0} in its queue. A trade filled
    {int(_e1['size'])} of them. The exchange then reduced the order's size (a modify down) and it keeps
    its place: position {_p1} of {_n1} after the filled order ahead of it left. L1 just shows
    the bid size fall by {int(_e1['size'])}; L2 shows the same; neither says whose contracts traded.
    """),
        _f1,
        mo.md(f"""
    **A modify that loses priority (message {ex_lost}).** Order ..{int(_e2.order_id) % 100000} was
    position {_q0} of {_m0} at the best price. It raised its size from {_s2} to {int(_e2['size'])}.
    Under CME first-in-first-out rules a size increase (or a price change) is treated as a new order,
    so it goes to the back: position {_q1} of {_m1}. A size decrease keeps its place. L1 and L2 see
    only the level total go up by {int(_e2['size']) - _s2}; to them nothing moved.
    """),
        _f2,
    ])
    return


@app.cell
def _(ASK, BID, draw_l3, ev, ex_partial, l3, mo, plt, snap):
    import io

    from wigglystuff import FramePlayer

    # Pre-render the L3 queue at each of the 40 trades after the default message, so the
    # animation also plays in the static HTML export.
    _trade_idx = ev.index[(ev.action == "T") & (ev.index >= ex_partial)][:40]
    _frames = []
    _b = l3.replay(snap, ev, 0)
    _done = 0
    for _i in _trade_idx:
        for _a, _s, _p, _z, _o in zip(ev.action.iloc[_done:_i + 1], ev.side.iloc[_done:_i + 1], ev.price.iloc[_done:_i + 1],
                                      ev["size"].iloc[_done:_i + 1], ev.order_id.iloc[_done:_i + 1]):
            _b.apply(_a, _s, int(_p), int(_z), int(_o))
        _done = _i + 1
        _e = ev.iloc[_i]
        _hit = set(ev.order_id[(ev.sequence == _e.sequence) & (ev.action == "F")].astype("int64"))
        _fig = draw_l3(_b, n=4, mark=_hit, title=f"{_e.t:.2f} s: trade {int(_e['size'])} @ {_e.price * 1e-9:.5f} "
                       f"({'buyer' if _e.side == 'B' else 'seller'} initiated); black = orders it fills", max_x=160)
        _buf = io.BytesIO()
        _fig.savefig(_buf, format="png", dpi=60)
        plt.close(_fig)
        _frames.append(_buf.getvalue())
    player = mo.ui.anywidget(FramePlayer(_frames, interval_ms=700, loop=True, width=640))
    mo.vstack([mo.md("## Animation: the queue at each of 40 consecutive trades\n\nPress play. Each frame is the "
                     "book at a trade print, before the exchange removes the filled orders. The orders the trade "
                     "fills are black: they sit at the front of their queue."), player])
    return


@app.cell
def _(fifo, fifo_lose, mo, n_tob):
    _a, _b = f"{fifo['share_at_front_excl_skipped']:.1%}", f"{fifo_lose['share_at_front_excl_skipped']:.1%}"
    _n = f"{fifo['fills_checked']:,}"
    mo.md(rf"""
    ## The eight questions

    **1. Mechanism.** A limit order book is a set of FIFO queues, one per price. A resting order
    fills only after everything ahead of it at its price has traded or been cancelled, or when the
    market trades through its price. Queue position is the state variable that decides fills.

    **2. Prior.** Before looking: "L1 plus trade prints is enough to infer queue position; L3 adds
    detail but not much information." The engine is built on that prior (its queue rules read L1
    and prints, `docs/architecture.md`, Limitations 7).

    **3. Changing assumptions.** Move the message slider and watch a single order's position.
    Switching the priority rule (every modify loses priority) lowers the front-of-queue match from
    {_a} to {_b} (cross-check table), so the rule matters to about 3% of fills.

    **4. Why.** An order's place changes for five reasons: orders ahead trade (moves it forward),
    orders ahead cancel (forward), orders ahead modify up and go to the back (forward), new orders
    arrive (behind it, no effect), and its own size-up or price change (to the back). L1 sees only
    the net change in the level total, so it cannot tell a cancel ahead from a cancel behind. That
    is exactly the information the engine's two queue rules have to assume.

    **5. Evidence (this slice only).** {_n} fills, {_a} at the front of the reconstructed queue
    after setting aside self-match-prevention cancels; top of book identical row for row to the
    engine's own feed builder ({n_tob:,} rows). So the reconstruction is consistent with the exchange's
    messages here. It is one ten-minute slice of one contract on one calm day.

    **6. Limitations.** One slice. Priority before the start of the day file comes from the order
    of Databento's start-of-day snapshot. Self-match cancels are identified by timing, not by a flag.
    No implied (spread-leg) liquidity is shown. The engine does not use any of this yet.

    **7. Update.** L3 is not a detail: L1 hides who leaves the queue, and that decides fills. The
    reconstruction is good enough to measure the engine's queue estimates against (notebook 02).

    **8. Next.** Run `fifo_check` over every day in the sample, not one slice; replace the
    timing-based self-match test with CME's own flags if a richer schema is bought; feed the
    order-level queue into the engine as a fifth fill rule and test it against the two estimates.
    """)
    return


@app.cell
def _(fifo, fifo_lose, mo, n_tob):
    _a, _b = f"{fifo['share_at_front_excl_skipped']:.1%}", f"{fifo_lose['share_at_front_excl_skipped']:.1%}"
    mo.callout(mo.md(rf"""
    **Interview defence**

    - *How do you know your L3 reconstruction is right?* The exchange tells me which orders it
      filled. In FIFO the filled order must be at the front; it is for {_a} of {fifo['fills_checked']:,} fills on this
      slice once same-event self-match cancels are set aside. Top of book matches the engine's
      independent feed builder on all {n_tob:,} rows.
    - *Why does a modify lose priority?* CME treats a price change or a size increase as a new order
      for priority; a size decrease keeps the place. The data prefers that rule to "every modify
      loses place" ({_a} against {_b}).
    - *What does L1 lose?* Which orders left the queue. A drop of 5 in the bid size could be 5
      contracts ahead of you cancelling (good for you) or behind you (irrelevant).
    - *Is the engine order-level?* No. It estimates queue position from L1 and prints. This
      notebook's reconstruction is a measuring stick, not the engine.
    """), kind="info")
    return


if __name__ == "__main__":
    app.run()
