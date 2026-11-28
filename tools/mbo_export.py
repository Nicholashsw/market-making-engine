#!/usr/bin/env python3
"""
Export one UTC day of Databento MBO for one CME contract to a flat binary file for the C++ replay.

    python3 tools/mbo_export.py DATE PRODUCT [--out DIR]      e.g. 2024-01-10 6E

Nothing is aggregated or dropped: every record of the contract is written in file order with
ts_recv, ts_event, order_id, price (1e-9 units), size, sequence, action, side and flags, as
48-byte little-endian records (layout in market_data/MboFile.hpp). A sidecar .json holds the
contract, tick, record count, the sha256 of the source DBN file and the instrument definition
fields that matter for matching (match_algorithm, market_depth_implied). The contract is the one
the L1 study used that day (column `contract` of the feed checks file), so L1, L2 and L3 runs
share instruments and dates.

The files are large (about 100 MB per contract-day) and licensed, so they go to a work folder
outside the repo and the replay deletes them after use.
"""
import argparse
import csv
import glob
import hashlib
import json
import os
from datetime import date

import databento as db
import numpy as np

ROOT = os.path.expanduser("~/datasets/databento/cme_fx_futures")
JOBS = [f"{ROOT}/databento_cme_6e6j_mbo_20240101_20240331", f"{ROOT}/databento_cme_6e6j_mbo_20240722_20240816"]
DEFS = f"{ROOT}/databento_cme_6e6j_definition_20240101_20240331"
CHECKS = f"{ROOT}/mm_feeds/databento_cme_6e6j_feed_checks_d_20240101_20240816.csv"
WORK = f"{ROOT}/l3_work"
TICK = {"6E": 50_000, "6J": 500}  # min price increment in 1e-9 units

REC = np.dtype([("ts_recv", "<u8"), ("ts_event", "<u8"), ("order_id", "<u8"), ("price", "<i8"),
                ("size", "<u4"), ("sequence", "<u4"), ("action", "S1"), ("side", "S1"),
                ("flags", "u1"), ("pad", "S5")])
assert REC.itemsize == 48


def contract_for(day, product):
    for r in csv.DictReader(open(CHECKS)):
        if r["date"] == str(day) and r["product"] == product and r["window"] == "main":
            return r["contract"]
    raise SystemExit(f"{day} {product}: not in {CHECKS}")


def source_file(day):
    for job in JOBS:
        p = f"{job}/glbx-mdp3-{day:%Y%m%d}.mbo.dbn.zst"
        if os.path.exists(p):
            return p
    raise SystemExit(f"no MBO file for {day}")


def definition(sym, day):
    """Last definition of `sym` on or before `day` (Jan to Mar files only; later days use the
    last one available, which the sidecar records)."""
    files = sorted(glob.glob(f"{DEFS}/glbx-mdp3-*.definition.dbn.zst"))
    files = [f for f in files if os.path.basename(f)[10:18] <= f"{day:%Y%m%d}"] or files[:1]
    for f in reversed(files):
        df = db.DBNStore.from_file(f).to_df()
        if df.empty:
            continue
        df = df[df["raw_symbol"] == sym]
        if len(df):
            r = df.iloc[-1]
            return {"definition_file": os.path.basename(f), "match_algorithm": str(r["match_algorithm"]),
                    "market_depth_implied": int(r["market_depth_implied"]),
                    "min_price_increment": float(r["min_price_increment"])}
    return {"definition_file": None}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def export(day, product, out=WORK):
    sym = contract_for(day, product)
    src = source_file(day)
    store = db.DBNStore.from_file(src)
    iid = [int(m["symbol"]) for s, ms in store.mappings.items() for m in ms[-1:] if s == sym][0]
    os.makedirs(out, exist_ok=True)
    stem = f"{out}/{sym}_{day:%Y%m%d}"
    n = 0
    with open(stem + ".mbo.bin", "wb") as f:
        for a in store.to_ndarray(count=2_000_000):
            a = a[a["instrument_id"] == iid]
            r = np.zeros(len(a), REC)
            for k in ("ts_recv", "ts_event", "order_id", "price", "size", "sequence", "action", "side", "flags"):
                r[k] = a[k]
            r.tofile(f)
            n += len(a)
    meta = {"date": str(day), "product": product, "contract": sym, "instrument_id": iid,
            "tick_1e9": TICK[product], "records": n, "source": os.path.basename(src),
            "source_sha256": sha256(src), **definition(sym, day)}
    json.dump(meta, open(stem + ".json", "w"), indent=1)
    return stem, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", type=date.fromisoformat)
    ap.add_argument("product", choices=list(TICK))
    ap.add_argument("--out", default=WORK)
    a = ap.parse_args()
    stem, meta = export(a.date, a.product, a.out)
    print(stem, json.dumps(meta))


if __name__ == "__main__":
    main()
