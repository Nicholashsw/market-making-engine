#!/usr/bin/env python3
"""
Build top-of-book and trade feeds for CME 6E and 6J from Databento MBO files.

Usage: python3 tools/mbo_feed.py JOB_DIR [JOB_DIR ...]

Each JOB_DIR holds one glbx-mdp3-YYYYMMDD.mbo.dbn.zst per UTC day plus manifest.json;
a job with a file missing from its manifest is skipped. For every UTC weekday and product
the contract is the outright with the most traded contracts on the previous weekday in the
job (the same day for the job's first weekday). A job may hold
one product only (the 6J intervention days). The book is rebuilt from the start of the
day; rows inside the window are written to
~/datasets/databento/cme_fx_futures/mm_feeds/databento_cme_<product>_{tob,trades}_<window>_<YYYYMMDD>.csv.gz
in the engine's formats (prices in ticks, ts_recv timestamps), and databento_cme_6e6j_feed_checks_d_20240101_20240816.csv is updated.
"""
import csv
import glob
import gzip
import json
import os
import re
import sys
from datetime import date, datetime, timezone

import databento as db
import numpy as np

OUT = os.path.expanduser("~/datasets/databento/cme_fx_futures/mm_feeds")
TICK = {"6E": 50_000, "6J": 500}  # min price increment in 1e-9 units
OUTRIGHT = re.compile(r"^6[EJ][FGHJKMNQUVXZ]\d$")
TOKYO_DAYS = {"2024-01-23", "2024-03-19", "2024-07-31",
              "2024-04-29", "2024-05-01", "2024-07-11", "2024-07-12"}  # last four: Amendment 2
POSTFOMC_DAYS = {"2024-05-01"}  # 18:00 to 24:00 UTC, Amendment 2
CHUNK = 2_000_000
F_LAST = 128
HOUR = 3600 * 10**9


def id_map(store):
    """instrument_id -> raw symbol for the outright 6E and 6J futures in this file."""
    return {int(m["symbol"]): sym for sym, ms in store.mappings.items() for m in ms[-1:]
            if OUTRIGHT.match(sym)}


def volumes(path):
    """Traded contracts per outright symbol in one file."""
    store = db.DBNStore.from_file(path)
    ids = id_map(store)
    vol = dict.fromkeys(ids.values(), 0)
    for a in store.to_ndarray(count=CHUNK):
        a = a[(a["action"] == b"T") & np.isin(a["instrument_id"], list(ids))]
        for i, s in zip(a["instrument_id"].tolist(), a["size"].tolist()):
            vol[ids[i]] += s
    return vol


class Window:
    def __init__(self, day, prod, name, h0, h1, sym):
        t0 = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) * 10**9
        self.name, self.start, self.end, self.last = name, t0 + h0 * HOUR, t0 + h1 * HOUR, None
        self.prod, self.sym = prod, sym
        stem = f"{OUT}/databento_cme_{prod.lower()}_%s_{name}_{day:%Y%m%d}.csv.gz"
        self.qf = gzip.open(stem % "tob", "wt", newline="")
        self.tf = gzip.open(stem % "trades", "wt", newline="")
        self.qf.write("ts_ns,symbol,bid_px,bid_sz,ask_px,ask_sz\n")
        self.tf.write("ts_ns,symbol,side,px,sz\n")
        self.rows = self.crossed = self.missing = self.trades = self.at_touch = 0
        self.first = self.final = None


def build(path, day, contracts):
    """One pass over a day file; writes the feeds for every window of every product."""
    store = db.DBNStore.from_file(path)
    ids = {i: s for i, s in id_map(store).items() if s in contracts.values()}
    wins = {}
    for prod, sym in contracts.items():
        spec = [("main", 12, 20)] + ([("tokyo", 0, 6)] if prod == "6J" and str(day) in TOKYO_DAYS else [])
        spec += [("postfomc", 18, 24)] if prod == "6J" and str(day) in POSTFOMC_DAYS else []
        wins[prod] = [Window(day, prod, n, a, b, sym) for n, a, b in spec]
    iid = {s[:2]: i for i, s in ids.items()}
    book = {p: ({}, {}, {}) for p in wins}  # orders {oid: [side, px, sz]}, bids {px: sz}, asks {px: sz}

    def levels(prod, side):
        return book[prod][1] if side == "B" else book[prod][2]

    def remove(prod, oid, sz):
        o = book[prod][0].get(oid)
        if o is None:
            return
        lv = levels(prod, o[0])
        lv[o[1]] -= min(sz, o[2])
        if lv[o[1]] <= 0:
            del lv[o[1]]
        o[2] -= sz
        if o[2] <= 0:
            del book[prod][0][oid]

    def add(prod, oid, side, px, sz):
        book[prod][0][oid] = [side, px, sz]
        lv = levels(prod, side)
        lv[px] = lv.get(px, 0) + sz

    for a in store.to_ndarray(count=CHUNK):
        for prod, i in iid.items():
            sub = a[a["instrument_id"] == i]
            if not len(sub):
                continue
            tick, orders, (_, bids, asks) = TICK[prod], book[prod][0], book[prod]
            for ts, act, side, oid, px, sz, fl in zip(
                    sub["ts_recv"].tolist(), sub["action"].tolist(), sub["side"].tolist(),
                    sub["order_id"].tolist(), sub["price"].tolist(), sub["size"].tolist(),
                    sub["flags"].tolist()):
                act, side = act.decode(), side.decode()
                if act == "A":
                    add(prod, oid, side, px, sz)
                elif act == "C":
                    remove(prod, oid, sz)
                elif act == "M":
                    o = orders.get(oid)
                    if o is not None:
                        remove(prod, oid, o[2])
                    add(prod, oid, side, px, sz)
                elif act == "R":
                    orders.clear(); bids.clear(); asks.clear()
                # F and T leave the book alone: Databento sends a C for each fill.
                bb = max(bids) if bids else None
                ba = min(asks) if asks else None
                for w in wins[prod]:
                    if not w.start <= ts < w.end:
                        continue
                    if act == "T" and side in "AB" and px != db.UNDEF_PRICE:
                        t = px // tick
                        w.tf.write(f"{ts},{w.sym},{'B' if side == 'B' else 'S'},{t},{sz}\n")
                        w.trades += 1
                        w.at_touch += px in (bb, ba)
                    if not fl & F_LAST:
                        continue
                    if bb is None or ba is None:
                        w.missing += 1
                        continue
                    if bb >= ba:
                        w.crossed += 1
                        continue
                    row = (bb // tick, bids[bb], ba // tick, asks[ba])
                    if row == w.last:
                        continue
                    w.last = row
                    w.qf.write(f"{ts},{w.sym},{row[0]},{row[1]},{row[2]},{row[3]}\n")
                    w.rows += 1
                    w.first = w.first or ts
                    w.final = ts
    out = []
    for ws in wins.values():
        for w in ws:
            w.qf.close(); w.tf.close()
            share = w.at_touch / w.trades if w.trades else float("nan")
            out.append(dict(date=day, product=w.prod, window=w.name, contract=w.sym, rows=w.rows,
                            first_ts=w.first, last_ts=w.final, trades=w.trades,
                            trade_at_touch=round(share, 4), crossed_skipped=w.crossed,
                            missing_side_skipped=w.missing))
    return out


def run_job(job):
    names = json.load(open(f"{job}/manifest.json"))["files"]
    missing = [f["filename"] for f in names if not os.path.exists(f"{job}/{f['filename']}")]
    if missing:
        print(f"{job}: skipped, {len(missing)} manifest files missing")
        return []
    files = {}
    for p in sorted(glob.glob(f"{job}/glbx-mdp3-*.mbo.dbn.zst")):
        d = datetime.strptime(os.path.basename(p).split("-")[2][:8], "%Y%m%d").date()
        if d.weekday() < 5:
            files[d] = p
    days = sorted(files)
    vols = {}
    rows = []
    for k, day in enumerate(days):
        src = days[max(k - 1, 0)]
        if src not in vols:
            vols[src] = volumes(files[src])
        contracts = {}
        for prod in ("6E", "6J"):
            v = {s: n for s, n in vols[src].items() if s[:2] == prod}
            if v and max(v.values()) > 0:
                contracts[prod] = max(v, key=v.get)
        if not contracts:
            print(f"{day}: no 6E or 6J volume on {src}, skipped")
            continue
        got = build(files[day], day, contracts)
        for r in got:
            print(r)
        rows += got
    return rows


def main():
    os.makedirs(OUT, exist_ok=True)
    path = f"{OUT}/databento_cme_6e6j_feed_checks_d_20240101_20240816.csv"
    cols = ["date", "product", "window", "contract", "rows", "first_ts", "last_ts", "trades",
            "trade_at_touch", "crossed_skipped", "missing_side_skipped"]
    old = {}
    if os.path.exists(path):
        for r in csv.DictReader(open(path)):
            old[(r["date"], r["product"], r["window"])] = r
    for job in sys.argv[1:]:
        for r in run_job(job.rstrip("/")):
            old[(str(r["date"]), r["product"], r["window"])] = {k: r[k] for k in cols}
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, cols)
        w.writeheader()
        w.writerows(old[k] for k in sorted(old))


if __name__ == "__main__":
    main()
