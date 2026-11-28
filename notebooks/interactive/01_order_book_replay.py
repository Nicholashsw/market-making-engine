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
"""One hypothetical order in a real 6E (euro FX futures) queue, replayed message by message,
plus the L1, L2 and L3 views of the same ten minutes.

    marimo edit notebooks/interactive/01_order_book_replay.py
"""

import marimo

__generated_with = "0.26.0"
app = marimo.App(width="medium")


@app.cell
def _():
    import io
    import sys
    import textwrap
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
    return ASK, BID, HERE, INK, MUTED, io, l3, mo, np, pd, plt, textwrap


@app.cell
def _(mo):
    mo.md(r"""
    # 01 Order book replay: one order in the queue

    We put a hypothetical 1-contract bid at the best bid of the CME euro FX future 6EH4 and
    replay the real exchange messages around it, one at a time, until it fills. Each frame
    answers two questions: what just happened, and did it move us forward?

    Data: Databento GLBX.MDP3 order-by-order (MBO) messages, Wednesday 17 January 2024, 14:30:00
    to 14:40:00 UTC (a calm day under `results/fx_mm/labels.csv`). One tick is 0.00005 USD per
    EUR, US$6.25 per contract. The order-by-order book is a **notebook reconstruction**
    (`l3.py`). It is not the engine on `main`, which sees only the best bid and offer plus trade
    prints.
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
def _(ASK, BID, INK, MUTED, io, plt, textwrap):
    from matplotlib.patches import Patch

    ACT, GHOST, FILLED = "#e0245e", "#d9d9d9", "#00b894"

    def draw_frame(frames, k, t0_ns, side, max_x):
        """Three panels for step k: the book by price (L2), our queue before and after the
        event (L3, one block per order), and contracts ahead of us so far."""
        f = frames[k]
        col = BID if side == "B" else ASK
        fig = plt.figure(figsize=(11, 4.2))
        gs = fig.add_gridspec(2, 3, height_ratios=[0.55, 3], width_ratios=[1.05, 1.9, 0.95], hspace=0.3,
                              wspace=0.42, left=0.09, right=0.99, top=0.97, bottom=0.12)
        tx = fig.add_subplot(gs[0, :])
        tx.axis("off")
        ms = (f["ts_ns"] - frames[0]["ts_ns"]) / 1e6
        tx.text(0, 0.95, f"Step {k + 1} of {len(frames)}    {ms:,.1f} ms after we joined    "
                f"({(f['ts_ns'] - t0_ns) / 1e9:.3f} s after 14:30:00)", fontsize=9, color=MUTED, va="top")
        tx.text(0, 0.35, "\n".join(textwrap.wrap(f["what"], 125)), fontsize=11.5, color=INK, va="top",
                weight="bold" if f["kind"] == "fill" else "normal")

        ax = fig.add_subplot(gs[1, 0])
        rows = (sorted([r for r in f["ladder"] if r[0] == "A"], key=lambda r: -r[1])
                + sorted([r for r in f["ladder"] if r[0] == "B"], key=lambda r: -r[1]))
        for y, (s, p, sz, _n) in enumerate(rows):
            mine = s == side and p == f["px"]
            ax.barh(y, sz, color=BID if s == "B" else ASK, alpha=1 if mine else 0.45, height=0.8,
                    edgecolor=INK if mine else "none", lw=1.5)
            ax.text(sz + 2, y, f"{sz}", va="center", fontsize=7.5, color=MUTED)
        ax.set_yticks(range(len(rows)), [f"{p * 1e-9:.5f}{'  + us' if (s == side and p == f['px']) else ''}"
                                         for s, p, _, _ in rows], fontsize=7.5)
        ax.invert_yaxis()
        ax.set_xlabel("contracts resting at the price", fontsize=8)
        ax.set_title("Book (L2): offers on top, bids below", fontsize=9, loc="left")
        ax.tick_params(axis="x", labelsize=7)

        aq = fig.add_subplot(gs[1, 1])
        for y, (lab, lv) in enumerate((("before", f["before"]), ("after", f["after"]))):
            if lv is None:
                aq.text(0.5, y, "(we were not in the queue yet)", va="center", fontsize=8, color=MUTED)
                continue
            x = 0
            for oid, sz, role in lv:
                if role == "us" and f["kind"] == "fill" and lab == "after":
                    role = "filled"
                hit = oid == f["actor"]
                aq.barh(y, sz, left=x, height=0.62, color={"ahead": col, "us": INK, "behind": GHOST, "filled": FILLED}[role],
                        edgecolor=ACT if hit else "white", lw=2.5 if hit else 0.8, zorder=3 if hit else 2)
                if role in ("us", "filled"):
                    aq.annotate("us" if role == "us" else "us: FILLED", (x + sz / 2, y + 0.31),
                                (x + sz / 2 + max_x * 0.04, y + 0.48), fontsize=8.5, weight="bold", va="center",
                                arrowprops=dict(arrowstyle="-", color=INK, lw=0.8))
                x += sz
        aq.set_yticks([0, 1], [f"{n}\n{sum(s for _, s, r in lv if r == 'ahead')} ahead" if lv else n
                               for n, lv in (("before", f["before"]), ("after", f["after"]))])
        aq.legend(handles=[Patch(color=col, label="ahead of us"), Patch(color=INK, label="us (1 contract)"),
                           Patch(color=GHOST, label="behind us"),
                           Patch(facecolor="white", edgecolor=ACT, lw=2, label="order in this event")],
                  ncol=4, fontsize=7.5, frameon=False, loc="lower right", bbox_to_anchor=(1, 0.98),
                  handlelength=1.2, columnspacing=1)
        aq.set_ylim(1.6, -0.5)
        aq.set_xlim(0, max_x)
        aq.set_xlabel("contracts at our price, front of the queue on the left (one block = one order)", fontsize=8)
        aq.tick_params(labelsize=8)

        at = fig.add_subplot(gs[1, 2])
        a = [fr["ahead"] for fr in frames]
        x1 = list(range(1, len(a) + 1))
        at.step(x1, a, where="post", color=GHOST, lw=1.2)
        at.step(x1[:k + 1], a[:k + 1], where="post", color=INK, lw=2)
        at.plot([k + 1], [a[k]], "o", color=ACT)
        at.set_ylim(bottom=0)
        at.set_xlabel("step", fontsize=8)
        at.set_ylabel("contracts ahead of us", fontsize=8)
        at.set_title("Queue ahead, step by step", fontsize=9, loc="left")
        at.tick_params(labelsize=7)
        return fig

    def to_png(fig, dpi=80):
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi)
        plt.close(fig)
        return buf.getvalue()

    return draw_frame, to_png


@app.cell
def _(mo):
    join_s = mo.ui.slider(5, 590, value=350, step=5, show_value=True, label="our order joins at (s after 14:30:00)")
    side = mo.ui.radio({"bid (we buy)": "B", "offer (we sell)": "A"}, value="bid (we buy)", label="side", inline=True)
    mo.hstack([join_s, side], justify="start", gap=2)
    return join_s, side


@app.cell
def _(TICK, draw_frame, ev, join_s, l3, mo, snap, t0_ns, to_png, side):
    from wigglystuff import FramePlayer

    MAX_FRAMES = 80
    frames = l3.queue_story(snap, ev, t0_ns + join_s.value * 10**9, side.value, TICK, MAX_FRAMES)
    _mx = max(sum(s for _, s, _ in (fr["before"] or fr["after"])) for fr in frames) + 2
    player = mo.ui.anywidget(FramePlayer([to_png(draw_frame(frames, _k, t0_ns, side.value, _mx))
                                          for _k in range(len(frames))], interval_ms=900, loop=False, width=880))

    # Where the queue ahead went, from the frames.
    went = {"cancelled (or cut size)": 0, "traded (filled before us)": 0, "moved price or lost priority": 0}
    for _p, _f in zip(frames, frames[1:]):
        _d = _p["ahead"] - _f["ahead"]
        if _d > 0:
            _b = ("traded (filled before us)" if _f["kind"] == "fill msg" else
                  "moved price or lost priority" if _f["kind"] == "modify" and "cuts its size" not in _f["what"] else
                  "cancelled (or cut size)")
            went[_b] += _d
    filled = frames[-1]["kind"] == "fill"
    _secs = (frames[-1]["ts_ns"] - frames[0]["ts_ns"]) / 1e9
    # Same order through notebook 02's tracker: it must fill at the same message.
    _tr, _info = l3.track_order(snap, ev, t0_ns + join_s.value * 10**9, side.value, 0, 1, TICK, 0, None)
    _tf = _tr[_tr.fill_qty > 0]
    same = (len(_tf) > 0 and int(_tf.ts_ns.iloc[0]) == frames[-1]["ts_ns"]) if filled else "n/a (no fill in the replay)"
    _end = (f"filled at step {len(frames)}, {_secs * 1e3:,.1f} ms after joining" if filled else
            f"not filled within the first {MAX_FRAMES} steps ({_secs:,.1f} s); the replay stops there")
    mo.vstack([
        player,
        mo.md(f"""
    **This order:** {frames[0]['ahead']} contracts ahead at joining; {_end}. Where the queue ahead
    went, in contracts: {'; '.join(f'{k}: {v}' for k, v in went.items())}.
    Check: notebook 02's tracker (`l3.track_order`, same rules, separate code path) fills this order
    at the same message: **{same}**.

    How to read a frame. Top line: the message in words. Left: total size at each price (what L2
    shows); our price is outlined. Middle: the queue at our price before and after the message, one
    block per order, front of the queue on the left. Blue blocks are ahead of us, black is us, grey
    is behind us; the red outline is the order the message is about. Right: contracts ahead of us
    so far. Steps show only messages at our price, so time jumps between steps. In a static HTML
    export the two controls do nothing; the player still plays the default replay.
    """),
    ])
    return filled, frames, same, went


@app.cell
def _(frames, join_s, mo, side, went):
    _n = sum(went.values())
    _tk = [k for k, f in enumerate(frames) if f["kind"] == "trade"]
    _last = frames[_tk[-1]] if _tk else None
    _sz = int(_last["what"].split(" hits ")[1].split()[0]) if _last and " hits " in _last["what"] else None
    mo.md(f"""
    **What to notice in the default replay** (bid, joining at 350 s). Most of the queue ahead
    leaves by cancelling, not by trading: {went['cancelled (or cut size)']} of {_n} contracts were
    cancelled or cut, {went['traded (filled before us)']} traded, {went['moved price or lost priority']}
    moved away. Orders that join after us (grey) never matter to us, however many arrive. At step
    {_tk[-1] + 1} a seller traded {_sz} contracts at our price with {_last['ahead']} ahead of us: it
    cleared the queue in front of us and stopped just short of us. L1 shows none of this, only the
    bid size going down, with no way to tell whether the contracts that left were ahead of us or
    behind us.
    """) if (join_s.value, side.value) == (350, "B") and _sz else mo.md("")
    return


@app.cell
def _(TICK, ev, l3, snap):
    grid, tops = l3.depth_grid(snap, ev, step_ns=1_000_000_000, n_ticks=10, tick=TICK)
    trades = ev[(ev.action == "T") & ev.side.isin(["A", "B"])]
    return grid, tops, trades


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
def _(ASK, BID, INK, MUTED, TICK, plt):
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
def _(draw_l3, ev, ex_lost, ex_partial, l3, mo, plt, snap):
    NAMES = {"A": "add", "C": "cancel", "M": "modify", "T": "trade", "F": "fill", "R": "clear book"}

    def before_after(i):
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

    _f1, _s1, _p0, _n0, _p1, _n1 = before_after(ex_partial)
    _f2, _s2, _q0, _m0, _q1, _m1 = before_after(ex_lost)
    _e1, _e2 = ev.iloc[ex_partial], ev.iloc[ex_lost]
    mo.vstack([
        mo.md(f"""
    ## Two more things only L3 shows

    These two use real orders in the slice, not our hypothetical one. The order in question is black.

    **A partial fill (message {ex_partial}).** Order ..{int(_e1.order_id) % 100000} rested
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
def _(MUTED, TICK, grid, mo, np, plt, t0_ns, tops, trades):
    import matplotlib.colors as mcolors

    def heatmap():
        g = grid.assign(t=(grid.ts_ns - t0_ns) / 1e9)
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
            ax.scatter(x.t, x.price * 1e-9, s=np.clip(x["size"], 1, 30) * 4, color=c, edgecolor="white", lw=0.6,
                       label=lab, zorder=3)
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
    mo.vstack([mo.md("## The whole ten minutes at L2: depth heatmap"), heatmap(),
               mo.md(f"Over the ten minutes the mid moved {_move:+.1f} ticks. The spread was one tick "
                     f"{_sp.get(1, 0):.0%} of the seconds sampled. Mean resting size, both sides, at levels 1 to 5 "
                     f"from the touch: {', '.join(f'{v:.0f}' for v in _lv)} contracts. The touch is thinner "
                     "than the levels behind it because it is where orders get filled and where quotes are "
                     "pulled first.")])
    return


@app.cell
def _(DAY, TICK, ev, l3, mo, pd, snap):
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
        same_tob = len(_m) == len(_tob) and bool((_m[["ts_ns", *_k]].values == _tob[["ts_ns", *_k]].values).all())
        tob_msg = (f"{len(_tob):,} top-of-book rows from this reconstruction; {len(_m):,} rows from the engine's "
                   f"feed builder `tools/mbo_feed.py` for the same ten minutes; identical row for row: **{same_tob}**.")
    else:
        same_tob, tob_msg = None, "Engine feed file not found; top-of-book check skipped."
    assert same_tob in (True, None)
    n_tob = len(_tob)
    mo.md(f"""
    ## Is the reconstruction right? Cross-checks on this slice

    | Check | Result |
    |---|---|
    | Fill messages (F) checked | {fifo['fills_checked']:,} |
    | ...where the filled order was at the front of the reconstructed queue | {fifo['share_at_front']:.1%} |
    | ...same, ignoring orders ahead that the exchange cancelled in the same event (self-match prevention) | **{fifo['share_at_front_excl_skipped']:.1%}** |
    | Same two figures if every modify lost priority | {fifo_lose['share_at_front']:.1%}, {fifo_lose['share_at_front_excl_skipped']:.1%} |
    | Trade prints at the reconstructed best price on the passive side | {fifo['share_trades_at_best']:.1%} of {fifo['trades_checked']:,} |
    | Top of book vs the engine's feed builder | {tob_msg} |

    Reading it. CME matches 6E first in, first out. If the reconstructed queue order is right,
    each order the exchange fills should be at the front. That is the real test of the
    reconstruction, and it holds for {fifo['share_at_front_excl_skipped']:.1%} of fills once orders
    the exchange skipped and cancelled in the same matching event are set aside. Those are most
    likely CME self-match prevention; the data has no flag for it, so this is inferred from
    timing. The rule "a modify keeps its place only if it just lowers the size" fits better than
    "every modify loses its place" ({fifo['share_at_front_excl_skipped']:.1%} against
    {fifo_lose['share_at_front_excl_skipped']:.1%}).

    The top-of-book match is an internal consistency check: both sides are built from the same
    MBO file, by `l3.py` and by `tools/mbo_feed.py`. It is not a check against CME's own best bid
    and offer, which also includes implied prices from spread trading.
    """)
    return fifo, fifo_lose, n_tob


@app.cell
def _(fifo, fifo_lose, mo, n_tob):
    _a, _b = f"{fifo['share_at_front_excl_skipped']:.1%}", f"{fifo_lose['share_at_front_excl_skipped']:.1%}"
    _n = f"{fifo['fills_checked']:,}"
    mo.md(rf"""
    ## The eight questions

    **1. Mechanism.** A limit order book is a set of FIFO queues, one per price. A resting order
    fills only after everything ahead of it at its price has traded or been cancelled, or when the
    market trades through its price. Contracts ahead of us, $A$, fall with every trade at our price
    and every cancel ahead of us: $A_{{after}} = A_{{before}} - \text{{traded}} - \text{{cancelled ahead}}$.
    Arrivals join behind us and do not change $A$.

    **2. Prior.** Before looking: "L1 plus trade prints is enough to infer queue position; L3 adds
    detail but not much information." The engine is built on that prior (its queue rules read L1
    and prints, `docs/architecture.md`, Limitations 7).

    **3. Changing assumptions.** Move the join time or switch to the offer. Some orders fill in
    under a second; some wait for minutes; some never fill in the first 80 steps because the
    price moves away. Switching the priority rule (every modify loses priority) lowers the
    front-of-queue match from {_a} to {_b} (cross-checks), so the rule matters for about 3% of fills.

    **4. Why.** An order's place changes for five reasons: orders ahead trade (moves it forward),
    orders ahead cancel (forward), orders ahead modify up or change price and go to the back
    (forward), new orders arrive (behind it, no effect), and its own size-up or price change (to
    the back). L1 sees only the net change in the level total, so it cannot tell a cancel ahead
    from a cancel behind. That is the information the engine's two queue rules have to assume.

    **5. Evidence (this slice only).** {_n} fills, {_a} at the front of the reconstructed queue
    after setting aside same-event cancels. The replay's fill message is the same as notebook
    02's tracker. One ten-minute slice of one contract on one calm day.

    **6. Limitations.** One slice. Priority before the start of the day file comes from the order
    of Databento's start-of-day snapshot. Self-match cancels are identified by timing, not by a flag.
    No implied (spread-leg) liquidity is shown. Our order has no market impact: nobody reacts to it.
    The engine on `main` does not use any of this.

    **7. Update.** L3 is not a detail: L1 hides who leaves the queue, and that decides fills. The
    reconstruction is good enough to measure the engine's queue estimates against (notebook 02).

    **8. Next.** Run `fifo_check` over every day in the sample, not one slice; replace the
    timing-based self-match test with CME's own flags if a richer schema is bought. The
    order-level fill model on the `l3-research` branch (notebook 04, `notebooks/l3/`) does this
    at scale.
    """)
    return


@app.cell
def _(fifo, fifo_lose, mo, n_tob):
    _a, _b = f"{fifo['share_at_front_excl_skipped']:.1%}", f"{fifo_lose['share_at_front_excl_skipped']:.1%}"
    mo.callout(mo.md(rf"""
    **Interview defence**

    - *How do you know your L3 reconstruction is right?* The exchange tells me which orders it
      filled. In FIFO the filled order must be at the front; it is for {_a} of {fifo['fills_checked']:,} fills on this
      slice once same-event self-match cancels are set aside. Top of book also matches the engine's
      feed builder on all {n_tob:,} rows, but that is the same MBO data through other code, not CME's
      own BBO.
    - *Why does a modify lose priority?* CME treats a price change or a size increase as a new order
      for priority; a size decrease keeps the place. The data prefers that rule to "every modify
      loses place" ({_a} against {_b}).
    - *What does L1 lose?* Which orders left the queue. A drop of 5 in the bid size could be 5
      contracts ahead of you cancelling (good for you) or behind you (irrelevant).
    - *How did the hypothetical order fill?* Mostly because orders ahead cancelled, then a trade
      cleared the rest. It has no market impact, so it is a counterfactual, not a fill we got.
    - *Is the engine order-level?* No. It estimates queue position from L1 and prints. This
      notebook's reconstruction is a measuring stick, not the engine.
    """), kind="info")
    return


if __name__ == "__main__":
    app.run()
