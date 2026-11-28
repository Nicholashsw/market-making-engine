#!/usr/bin/env python3
"""
Event-by-event replay files for the interactive notebooks (no engine dependency on them).

    python3 tools/replay_export.py DATE PRODUCT HH:MM MINUTES [--loop open|closed] [--family ...]

Exports the day's MBO, runs `l3_replay quote` with an event dump for MINUTES from HH:MM UTC and
writes, to ~/datasets/databento/cme_fx_futures/l3_derived/replay_lab/ (derived from licensed
data, so outside the repo), one Parquet file per model: <contract>_<date>_<loop>_<model>.parquet
with the columns documented in apps/l3_quote.cpp (events_out), plus the fills with markout mids
(<...>_fills.parquet) and the run summary (<...>_summary.csv). The export is deleted afterwards.
"""
import argparse
import csv
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from mbo_export import WORK, export  # noqa: E402

OUT = Path(WORK).parent / "l3_derived/replay_lab"


def rho(product):
    for r in csv.DictReader(open(ROOT / "results/l3/l2_age_rho.csv")):
        if r["product"] == product:
            return r["rho"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", type=date.fromisoformat)
    ap.add_argument("product")
    ap.add_argument("start")
    ap.add_argument("minutes", type=int)
    ap.add_argument("--loop", default="open")
    ap.add_argument("--family", default="fixed")
    ap.add_argument("--extra", nargs="*", default=[], help="more key=value settings for l3_replay quote")
    ap.add_argument("--bin", default=str(ROOT / "build/l3_replay"))
    a = ap.parse_args()
    work = Path(WORK) / "replay"
    stem, meta = export(a.date, a.product, str(work))
    t0 = int(datetime(a.date.year, a.date.month, a.date.day, tzinfo=timezone.utc).timestamp()) * 10**9
    hh, mm = map(int, a.start.split(":"))
    e0 = t0 + (hh * 60 + mm) * 60 * 10**9
    tag = f"{meta['contract']}_{a.date:%Y%m%d}_{a.loop}"
    OUT.mkdir(parents=True, exist_ok=True)
    models = f"touch,through,queue-behind,queue-proportional,l2-age:{rho(a.product)},l3"
    try:
        subprocess.run([a.bin, "quote", f"mbo={stem}.mbo.bin", f"tick={meta['tick_1e9']}", f"w0={t0 + 12 * 3600 * 10**9}",
                        f"w1={t0 + 20 * 3600 * 10**9}", f"cdf={ROOT}/results/l3/cancel_position_{a.product.lower()}.csv",
                        f"loop={a.loop}", f"family={a.family}", f"models={models}", *a.extra,
                        f"out={OUT / (tag + '_summary.csv')}", f"fills_out={work / 'fills.csv'}",
                        f"events_out={work / 'events.csv'}", f"ev_t0={e0}", f"ev_t1={e0 + a.minutes * 60 * 10**9}",
                        f"symbol={meta['contract']}"], check=True)
        ev = pd.read_csv(work / "events.csv", dtype={"mbo_action": str, "mbo_side": str})
        for m, g in ev.groupby("model"):
            g.to_parquet(OUT / f"{tag}_{m.replace(':', '')}.parquet", index=False)
        pd.read_csv(work / "fills.csv").to_parquet(OUT / f"{tag}_fills.parquet", index=False)
    finally:
        for f in work.glob("*"):
            f.unlink()
        work.rmdir()
    print(sorted(p.name for p in OUT.glob(tag + "*")))


if __name__ == "__main__":
    main()
