"""Order-by-order (L3) book reconstruction for the interactive notebooks.

This is a notebook reconstruction for teaching, not the engine. The C++ engine estimates queue
position from top-of-book sizes and trade prints (simulator/ExchangeSimulator.cpp); its order-level
fill model is not built or validated yet. Nothing here feeds the engine.

Data: Databento GLBX.MDP3 MBO files under $MM_DATA (default ~/datasets/databento). They are
licensed and never committed. `load_slice` streams one day file, keeps one instrument, rebuilds the
book from the start of the day to t0 and caches a resting-order snapshot at t0 plus the raw events
in [t0, t1) as two small parquet files in notebooks/interactive/.cache/ (gitignored).

Priority rule (CME FIFO): an order keeps its place on a modify that only lowers its size; a modify
that changes the price or raises the size sends it to the back of the queue at its (new) price.
`fifo_check` tests that rule against the exchange's own fill messages.
"""
import os
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
CACHE = HERE / ".cache"
F_LAST = 128
PX = 1e-9  # Databento fixed-point price unit
COLS = ["ts_recv", "ts_event", "sequence", "action", "side", "price", "size", "order_id", "flags"]


def data_root():
    return Path(os.environ.get("MM_DATA", Path.home() / "datasets" / "databento"))


def mbo_file(day):
    """The MBO day file for YYYYMMDD in either 6E/6J job, or None."""
    for p in sorted((data_root() / "cme_fx_futures").glob(f"databento_cme_6e6j_mbo_*/glbx-mdp3-{day}.mbo.dbn.zst")):
        return p
    return None


class Book:
    """Resting orders by id plus a FIFO list of ids per (side, price)."""

    def __init__(self, keep_priority_on_size_down=True):
        self.orders = {}            # oid -> [side, px, sz]
        self.queues = {"B": {}, "A": {}}
        self.keep = keep_priority_on_size_down

    def _drop(self, oid):
        side, px, _ = self.orders.pop(oid)
        q = self.queues[side][px]
        q.remove(oid)
        if not q:
            del self.queues[side][px]

    def _add(self, oid, side, px, sz):
        self.orders[oid] = [side, px, sz]
        self.queues[side].setdefault(px, []).append(oid)

    def apply(self, act, side, px, sz, oid):
        """Apply one MBO message. Returns True if the order lost its queue place (modify)."""
        if act == "A":
            if oid in self.orders:
                self._drop(oid)
            self._add(oid, side, px, sz)
        elif act == "C":
            o = self.orders.get(oid)
            if o is not None:
                o[2] -= sz
                if o[2] <= 0:
                    self._drop(oid)
        elif act == "M":
            o = self.orders.get(oid)
            if o is None:
                self._add(oid, side, px, sz)
                return True
            if o[1] == px and o[0] == side and (sz <= o[2] and self.keep):
                o[2] = sz
                return False
            self._drop(oid)
            self._add(oid, side, px, sz)
            return True
        elif act == "R":
            self.orders.clear()
            self.queues = {"B": {}, "A": {}}
        # T (trade) and F (fill) leave the book alone: Databento sends a C for each fill.
        return False

    def best(self, side):
        q = self.queues[side]
        if not q:
            return None
        return max(q) if side == "B" else min(q)

    def level(self, side, px):
        """[(oid, size), ...] in queue order."""
        return [(o, self.orders[o][2]) for o in self.queues[side].get(px, [])]

    def depth(self, side, px):
        return sum(self.orders[o][2] for o in self.queues[side].get(px, []))

    def tob(self):
        bb, ba = self.best("B"), self.best("A")
        return (bb, self.depth("B", bb) if bb else 0, ba, self.depth("A", ba) if ba else 0)

    def snapshot(self):
        rows = [(oid, s, px, self.orders[oid][2], k)
                for s in "BA" for px, q in self.queues[s].items() for k, oid in enumerate(q)]
        return pd.DataFrame(rows, columns=["order_id", "side", "price", "size", "rank"])

    @classmethod
    def from_snapshot(cls, snap, **kw):
        b = cls(**kw)
        for r in snap.sort_values(["side", "price", "rank"]).itertuples(index=False):
            b._add(int(r.order_id), r.side, int(r.price), int(r.size))
        return b


def _decode(a):
    return pd.DataFrame({c: a[c] for c in COLS}).assign(
        action=lambda d: d.action.str.decode("ascii"), side=lambda d: d.side.str.decode("ascii"))


def load_slice(day, symbol, t0, t1):
    """(snapshot at t0, events in [t0, t1), cache stem). t0/t1 are 'HH:MM:SS' UTC on day YYYYMMDD.
    Returns None if neither the cache nor the raw data is present."""
    stem = CACHE / f"{symbol}_{day}_{t0.replace(':', '')}_{t1.replace(':', '')}"
    snap_p, ev_p = stem.with_suffix(".snap.parquet"), stem.with_suffix(".events.parquet")
    if snap_p.exists() and ev_p.exists():
        return pd.read_parquet(snap_p), pd.read_parquet(ev_p), stem
    path = mbo_file(day)
    if path is None:
        return None
    import databento as db
    d = pd.Timestamp(day, tz="UTC")
    ns0, ns1 = (pd.Timestamp(f"{d:%Y-%m-%d} {t}", tz="UTC").value for t in (t0, t1))
    store = db.DBNStore.from_file(path)
    iid = next(int(m["symbol"]) for s, ms in store.mappings.items() if s == symbol for m in ms[-1:])
    book, snap, keep = Book(), None, []
    for a in store.to_ndarray(count=2_000_000):
        a = a[a["instrument_id"] == iid]
        if not len(a):
            continue
        pre = a[a["ts_recv"] < ns0]
        for act, side, px, sz, oid in zip(pre["action"].tolist(), pre["side"].tolist(), pre["price"].tolist(),
                                          pre["size"].tolist(), pre["order_id"].tolist()):
            book.apply(act.decode(), side.decode(), px, sz, oid)
        if snap is None and len(pre) < len(a):
            snap = book.snapshot()
        keep.append(a[(a["ts_recv"] >= ns0) & (a["ts_recv"] < ns1)])
        if a["ts_recv"][-1] >= ns1:
            break
    ev = _decode(np.concatenate(keep)).reset_index(drop=True)
    CACHE.mkdir(exist_ok=True)
    snap.to_parquet(snap_p)
    ev.to_parquet(ev_p)
    return snap, ev, stem


def replay(snap, ev, upto=None, **kw):
    """Book after events[:upto]."""
    b = Book.from_snapshot(snap, **kw)
    sub = ev if upto is None else ev.iloc[:upto]
    for act, side, px, sz, oid in zip(sub.action, sub.side, sub.price, sub["size"], sub.order_id):
        b.apply(act, side, int(px), int(sz), int(oid))
    return b


def tob_series(snap, ev):
    """Top of book after each F_LAST message, as the engine's feed builder (tools/mbo_feed.py) writes it."""
    b = Book.from_snapshot(snap)
    rows = []
    for ts, act, side, px, sz, oid, fl in zip(ev.ts_recv, ev.action, ev.side, ev.price, ev["size"], ev.order_id, ev["flags"]):
        b.apply(act, side, int(px), int(sz), int(oid))
        if fl & F_LAST:
            rows.append((ts, *b.tob()))
    return pd.DataFrame(rows, columns=["ts_ns", "bid_px", "bid_sz", "ask_px", "ask_sz"])


def fifo_check(snap, ev, **kw):
    """For every F (a resting order filled), how many orders were ahead of it in the reconstructed
    queue, not counting orders already filled by the same match. 0 everywhere means the
    reconstruction's priority matches the exchange's. `share_at_front_excl_skipped` also ignores
    orders ahead that were cancelled in the same exchange event (same ts_event) instead of filled,
    which is what self-match prevention does to a resting order. Also: is every trade print at the
    reconstructed best price on the passive side?"""
    b = Book.from_snapshot(snap, **kw)
    cx = ev[ev.action == "C"].groupby("ts_event").order_id.agg(set).to_dict()
    pos, pos2, at_best, seq, done = [], [], [], None, set()
    for act, side, px, sz, oid, sq, te in zip(ev.action, ev.side, ev.price, ev["size"], ev.order_id,
                                              ev.sequence, ev.ts_event):
        px, oid = int(px), int(oid)
        if act == "T" and side in "AB":
            passive = "B" if side == "A" else "A"
            at_best.append(b.best(passive) == px)
        if act == "F":
            if sq != seq:
                seq, done = sq, set()
            o = b.orders.get(oid)
            if o is not None:
                q = b.queues[o[0]][o[1]]
                ahead = [x for x in q[:q.index(oid)] if x not in done]
                pos.append(len(ahead))
                pos2.append(sum(1 for x in ahead if x not in cx.get(te, ())))
            done.add(oid)
            continue
        b.apply(act, side, px, int(sz), oid)
    pos, pos2 = np.array(pos), np.array(pos2)
    return {"fills_checked": len(pos), "share_at_front": float((pos == 0).mean()),
            "share_at_front_excl_skipped": float((pos2 == 0).mean()),
            "trades_checked": len(at_best), "share_trades_at_best": float(np.mean(at_best))}


# ------------------------------------------------------------------ hypothetical resting order

class EngineQueue:
    """The C++ engine's queue estimate for one resting order, ported line for line from
    simulator/ExchangeSimulator.cpp (on_new_order, on_trade, queue_rule). It sees only the top of
    book (after each F_LAST) and trade prints. `ahead` None means unknown (order behind the best)."""

    def __init__(self, rule, side, px, qty, tob):
        self.rule, self.side, self.px, self.leaves, self.filled = rule, side, px, qty, 0
        self.ahead, self.level_size, self.traded = 0, None, 0
        bpx, bsz = (tob[0], tob[1]) if side == "B" else (tob[2], tob[3])
        if bpx is not None:
            if bpx == px:
                self.ahead, self.level_size = bsz, bsz
            elif self._better(bpx, px):
                self.ahead = None

    def _better(self, x, y):
        return x > y if self.side == "B" else x < y

    def _fill(self, q):
        q = min(q, self.leaves)
        self.leaves -= q
        self.filled += q

    def on_trade(self, aggressor, px, sz):
        if self.leaves <= 0 or aggressor == self.side:
            return
        if self._better(self.px, px):
            self._fill(self.leaves)
        elif px == self.px:
            a = self.ahead if self.ahead is not None else 10**12
            self.ahead = max(0, a - sz)
            self.traded += sz
            if sz > a:
                self._fill(sz - a)

    def on_quote(self, tob):
        if self.leaves <= 0:
            return
        opx = tob[2] if self.side == "B" else tob[0]
        if opx is not None and (self._better(self.px, opx) or (opx == self.px and self.ahead == 0)):
            self._fill(self.leaves)
            return
        bpx, bsz = (tob[0], tob[1]) if self.side == "B" else (tob[2], tob[3])
        if bpx is not None:
            if bpx == self.px:
                ahead = bsz
                if self.ahead is not None:
                    ahead = self.ahead
                    if self.rule == "queue-proportional" and self.level_size:
                        queue = self.level_size - self.traded
                        cancelled = queue - bsz
                        if cancelled > 0 and queue > 0:
                            ahead -= cancelled * ahead // queue
                self.ahead = max(0, min(ahead, bsz))
                self.level_size, self.traded = bsz, 0
                return
            if self._better(self.px, bpx):
                self.ahead = 0
        else:
            self.ahead = 0
        self.level_size, self.traded = None, 0


def track_order(snap, ev, join_ns, side, ticks_behind, qty, tick, latency_ns=0, horizon_ns=None):
    """Place a hypothetical order of `qty` on `side` ('B' or 'A'), `ticks_behind` ticks from the best
    on that side, decided at join_ns and reaching the book latency_ns later. Follow it order by order
    and with the engine's two queue rules. Returns (trace DataFrame, info dict).

    Order-level rule: the orders at our price when we arrive are ahead of us, anything later is
    behind. An order ahead that loses priority (modify) moves behind us. A fill message on an order
    that is behind us is volume that would have filled us first. A trade through our price fills us."""
    b = Book.from_snapshot(snap)
    arrive = join_ns + latency_ns
    end = None if horizon_ns is None else arrive + horizon_ns
    rows, info = [], {}
    st = tob = mypx = None
    it = zip(ev.ts_recv, ev.action, ev.side, ev.price, ev["size"], ev.order_id, ev["flags"])
    for i, (ts, act, sd, px, sz, oid, fl) in enumerate(it):
        px, sz, oid = int(px), int(sz), int(oid)
        if mypx is None and ts >= join_ns:
            best = b.best(side)
            mypx = best - ticks_behind * tick if side == "B" else best + ticks_behind * tick
        if st is None and ts >= arrive:
            q = b.level(side, mypx)
            st = {"ahead": {o for o, _ in q}, "filled": 0, "pend": {},
                  "flows": dict.fromkeys(FLOWS, 0)}
            tob = b.tob()
            eng = {r: EngineQueue(r, side, mypx, qty, tob) for r in ("queue-behind", "queue-proportional")}
            info = {"px": mypx, "arrive_ns": arrive, "ahead_at_join": sum(s for _, s in q),
                    "orders_ahead_at_join": len(q), "event_index": i}
            rows.append(_row(ts, "join", b, side, mypx, st, eng, qty))
        if st is None:
            b.apply(act, sd, px, sz, oid)
            continue
        if end is not None and ts > end:
            break
        leaves = qty - st["filled"]
        changed = False
        if act == "T" and sd in "AB":
            for e in eng.values():
                e.on_trade(sd, px, sz)
            if leaves > 0 and sd != side and (px < mypx if side == "B" else px > mypx):
                st["filled"] = qty  # traded through our price
                st["how"] = st.get("how") or "traded through our price"
            changed = True
        elif act == "F":
            if sd == side and px == mypx:
                st["pend"][oid] = st["pend"].get(oid, 0) + sz
                if leaves > 0 and oid in st["ahead"]:
                    st["flows"]["traded ahead of us"] += sz
            if leaves > 0 and sd == side and px == mypx and oid not in st["ahead"]:
                st["filled"] += min(leaves, sz)
                st["how"] = st.get("how") or "queue reached us (fill behind us)"
            changed = True
        else:
            if leaves > 0 and act in "AM" and sd != side and (px <= mypx if side == "B" else px >= mypx):
                # An opposite order arrives at or through our price: the real level there was empty,
                # so nothing was ahead of us and it would have traded with us.
                st["filled"] += min(leaves, sz)
                st["how"] = st.get("how") or "opposite order arrived at our price"
            if leaves > 0:
                _flows(st, b, act, sd, px, sz, oid, side, mypx)
            lost = b.apply(act, sd, px, sz, oid)
            if oid in st["ahead"] and (lost or oid not in b.orders):
                st["ahead"].discard(oid)
            changed = act in "CM" and px == mypx and sd == side
            if fl & F_LAST:
                t = b.tob()
                if t != tob:
                    tob = t
                    for e in eng.values():
                        e.on_quote(t)
                    changed = True
        if changed:
            rows.append(_row(ts, act, b, side, mypx, st, eng, qty))
    tr = pd.DataFrame(rows)
    if st:
        info["how"] = st.get("how")
        info["flows"] = st["flows"]
    return tr, info


FLOWS = ["traded ahead of us", "cancelled ahead of us", "ahead lost priority (moved behind us)",
         "joined behind us", "cancelled behind us"]


def _flows(st, b, act, sd, px, sz, oid, side, mypx):
    """Account for the volume entering and leaving our queue, split ahead / behind."""
    f = st["flows"]
    o = b.orders.get(oid)
    if act == "A" and sd == side and px == mypx:
        f["joined behind us"] += sz
        return
    if o is None or o[0] != side or o[1] != mypx:
        if act == "M" and sd == side and px == mypx:
            f["joined behind us"] += sz  # an order moving in from another price joins at the back
        return
    ahead = oid in st["ahead"]
    if act == "C":
        out = min(sz, o[2])
    elif act == "M":
        if px != o[1] or sz > o[2]:  # loses priority
            if ahead:
                f["ahead lost priority (moved behind us)"] += o[2]
                if px == mypx:
                    f["joined behind us"] += sz
            return
        out = o[2] - sz
    else:
        return
    filled = min(st["pend"].get(oid, 0), out)  # the C or M that applies a fill is not a cancel
    st["pend"][oid] = st["pend"].get(oid, 0) - filled
    f["cancelled ahead of us" if ahead else "cancelled behind us"] += out - filled


def _row(ts, act, b, side, px, st, eng, qty):
    ahead = sum(b.orders[o][2] for o in st["ahead"] if o in b.orders)
    total = b.depth(side, px)
    r = {"ts_ns": ts, "event": act, "px": px, "qty": qty, "at_best": b.best(side) == px,
         "qty_ahead": ahead, "qty_behind": max(total - ahead, 0), "fill_qty": st["filled"]}
    for name, e in eng.items():
        r[f"ahead_{name}"] = np.nan if e.ahead is None else e.ahead
        r[f"fill_{name}"] = e.filled
    return r


def depth_grid(snap, ev, step_ns=1_000_000_000, n_ticks=12, tick=50_000):
    """Resting size per price, sampled every step_ns: long DataFrame ts_ns, price, side, size,
    for prices within n_ticks of the mid at each sample. Also best bid/ask per sample."""
    b = Book.from_snapshot(snap)
    t_next = int(ev.ts_recv.iloc[0]) // step_ns * step_ns + step_ns
    rows, tops = [], []
    for ts, act, side, px, sz, oid in zip(ev.ts_recv, ev.action, ev.side, ev.price, ev["size"], ev.order_id):
        while ts >= t_next:
            bb, ba = b.best("B"), b.best("A")
            mid = (bb + ba) // 2
            for sd in "BA":
                for p, q in b.queues[sd].items():
                    if abs(p - mid) <= n_ticks * tick:
                        rows.append((t_next, p, sd, sum(b.orders[o][2] for o in q)))
            tops.append((t_next, bb, ba))
            t_next += step_ns
        b.apply(act, side, int(px), int(sz), int(oid))
    return (pd.DataFrame(rows, columns=["ts_ns", "price", "side", "size"]),
            pd.DataFrame(tops, columns=["ts_ns", "bid_px", "ask_px"]))


# ------------------------------------------------------------------ one order's queue, event by event

def queue_story(snap, ev, join_ns, side, tick, max_frames=80):
    """Follow a hypothetical 1-contract order joining the best on `side` at join_ns, one frame per
    exchange event that touches our price (same side, or a trade at our price), until it fills or
    max_frames. Same order-level rules as `track_order`. Each frame: the event in words, our queue
    before and after it as [(order_id, size, role)] with role 'ahead' / 'us' / 'behind' (front
    first), contracts ahead, and the top five prices per side after the event."""
    b = Book.from_snapshot(snap)
    US = -1
    frames, ahead, mypx, filled, pend = [], set(), None, False, {}

    def level():
        q = b.level(side, mypx)
        a = [(o, s, "ahead") for o, s in q if o in ahead]
        return a + [(US, 1, "us")] + [(o, s, "behind") for o, s in q if o not in ahead]

    def ladder():
        out = []
        for s, rev in (("A", False), ("B", True)):
            out += [(s, p, b.depth(s, p), len(b.queues[s][p])) for p in sorted(b.queues[s], reverse=rev)[:5]]
        return out

    def n_ahead():
        return sum(b.orders[o][2] for o in ahead if o in b.orders)

    sname = {"B": "bid", "A": "offer"}[side]
    for i, (ts, act, sd, px, sz, oid) in enumerate(zip(ev.ts_recv, ev.action, ev.side, ev.price, ev["size"], ev.order_id)):
        px, sz, oid = int(px), int(sz), int(oid)
        if mypx is None and ts >= join_ns:
            mypx = b.best(side)
            ahead = {o for o, _ in b.level(side, mypx)}
            frames.append({"i": i, "ts_ns": int(ts), "what": f"We join the {sname} at {mypx * PX:.5f} with 1 contract: "
                           f"{n_ahead()} contracts in {len(ahead)} orders are ahead of us.",
                           "kind": "join", "actor": None, "before": None, "after": level(),
                           "ahead": n_ahead(), "ladder": ladder(), "px": mypx})

        if mypx is None:
            b.apply(act, sd, px, sz, oid)
            continue
        at_or_through = px <= mypx if side == "B" else px >= mypx
        ours = ((sd == side and px == mypx and act != "T")
                or (act == "T" and sd in "AB" and sd != side and at_or_through)    # sell into our bid, or through it
                or (act in "AM" and sd != side and at_or_through)                   # opposite order reaches our price
                or (act in "CM" and oid in b.orders and b.orders[oid][0] == side and b.orders[oid][1] == mypx))
        if not ours or (act == "F" and sd != side):
            b.apply(act, sd, px, sz, oid)
            continue
        if act in "CM" and pend.get(oid, 0) > 0:  # the exchange applying a fill we already applied
            pend[oid] = pend[oid] - sz if act == "C" else 0
            if act == "M":
                b.apply(act, sd, px, sz, oid)
            continue
        before, a0 = level(), n_ahead()
        o = b.orders.get(oid)
        where = "ahead of us" if oid in ahead else "behind us"
        tag = f"Order ..{oid % 1000:03d}"
        if act == "T":
            who = "A buyer lifts" if sd == "B" else "A seller hits"
            if px != mypx or a0 == 0:
                txt = (f"{who} {sz} through our price at {px * PX:.5f}: the level is gone, we are filled." if px != mypx else
                       f"{who} {sz} at our price with nothing left ahead of us: we are filled.")
                filled = True
            else:
                txt = f"{who} {sz} at our price. The exchange fills the front of the queue first."
        elif act == "F":
            if oid in ahead:
                txt = f"{tag} ({where}) is filled for {sz}."
            elif a0 == 0:
                txt, filled = f"{tag}, behind us, is filled for {sz}: nothing was left ahead of us, so that contract is ours. We are filled.", True
            else:
                txt, filled = (f"{tag}, behind us, is filled for {sz} while {a0} contracts are still counted ahead of us. Strict "
                               "FIFO would have filled us first, so we count it as our fill; the exchange skipped those orders "
                               "(one of the rare non-FIFO fills, see the cross-checks).", True)
        elif act == "A":
            if sd != side:
                txt, filled = f"{tag} arrives on the other side at our price for {sz}: it trades with us, we are filled.", True
            else:
                txt = f"{tag} joins at our price for {sz}: it goes to the back, behind us. Nothing changes for us."
        elif act == "C":
            txt = f"{tag} cancels {min(sz, o[2]) if o else sz} ({where})."
        else:  # M
            if sd != side:
                txt, filled = f"{tag} on the other side moves to our price for {sz}: it trades with us, we are filled.", True
            elif o is None or o[1] != mypx:
                txt = f"{tag} moves to our price with {sz}: it joins behind us."
            elif px != mypx:
                txt = f"{tag} ({where}) moves its price away: it leaves our queue."
            elif sz <= o[2]:
                txt = f"{tag} ({where}) cuts its size from {o[2]} to {sz}: it keeps its place."
            else:
                txt = f"{tag} ({where}) raises its size from {o[2]} to {sz}: it loses its place and goes to the back, behind us."
        if act == "F" or filled:
            if act == "F" and o is not None and not filled:
                b.apply("C", sd, px, sz, oid)
                pend[oid] = pend.get(oid, 0) + sz
            lost = False
        else:
            lost = b.apply(act, sd, px, sz, oid)
        if oid in ahead and (lost or oid not in b.orders):
            ahead.discard(oid)
        a1 = n_ahead()
        if a1 != a0 and not filled:
            txt += f" Ahead of us: {a0} -> {a1}."
        elif not filled and act in "ACMF":
            txt += f" Still {a1} ahead."
        kind = "fill" if filled else {"T": "trade", "F": "fill msg", "A": "add", "C": "cancel", "M": "modify"}[act]
        frames.append({"i": i, "ts_ns": int(ts), "what": txt, "kind": kind, "actor": oid, "before": before,
                       "after": level(), "ahead": a1, "ladder": ladder(), "px": mypx})
        if filled or len(frames) >= max_frames:
            break
    return frames
