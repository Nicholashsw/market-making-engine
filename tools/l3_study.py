#!/usr/bin/env python3
"""
Order-level (L3) study of CME 6E and 6J: book reconstruction checks, cancel-position calibration
and the shadow test of the execution models.

    cmake --build build -j
    python3 tools/l3_study.py validate     # results/l3/reconstruction.csv
    python3 tools/l3_study.py cancelpos    # results/l3/cancel_position_<product>.csv (January only)
    python3 tools/l3_study.py shadow       # results/l3/shadow_summary.csv (+ order rows for two days in l3_derived/)

Every command exports one contract-day of MBO at a time (tools/mbo_export.py) into a work folder
outside the repo, runs build/l3_replay on it and deletes the export. Days and contracts are the
ones of the L1 study (the feed checks file). Sample split, fixed before any result was seen:
January 2024 calibrates (train), February and March validate, July and August are the test set.
"""
import argparse
import csv
import filecmp
import gzip
import json
import shutil
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from mbo_export import CHECKS, WORK, export  # noqa: E402

FEEDS = Path(CHECKS).parent
BIN = ROOT / "build/l3_replay"
OUT = ROOT / "results/l3"
# Order-level rows (real order IDs, prices, times) are derived from licensed data: kept outside the repo.
DERIVED = Path(WORK).parent / "l3_derived"
WINDOWS = {"main": (12, 20), "tokyo": (0, 6)}
HOUR = 3600 * 10**9
SHADOW_EVERY = 10                       # every 10th order joining the best is shadowed
ORDER_ROW_DAYS = {"2024-01-10", "2024-08-05"}  # order-level shadow rows kept for these days


def split(d):
    return "train" if d < "2024-02-01" else "validation" if d < "2024-04-01" else "test"


def days():
    todo = {}
    for r in csv.DictReader(open(CHECKS)):
        todo.setdefault((r["date"], r["product"]), []).append(r["window"])
    return sorted(todo.items())


def window(day, name):
    t0 = int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp()) * 10**9
    h0, h1 = WINDOWS[name]
    return str(t0 + h0 * HOUR), str(t0 + h1 * HOUR)


def run(*args):
    return subprocess.run([str(BIN), *map(str, args)], check=True, capture_output=True, text=True).stdout


def job(task, d, product, windows, wid):
    """Export one contract-day into a private work folder, run `task` on it, clean up."""
    day = date.fromisoformat(d)
    work = Path(WORK) / f"w{wid}"
    stem, meta = export(day, product, str(work))
    bin_, tick = stem + ".mbo.bin", meta["tick_1e9"]
    base = dict(date=d, product=product, contract=meta["contract"], split=split(d))
    rows = []
    try:
        if task == "validate":
            for w in windows:
                tob, trd, ref = work / "tob.csv", work / "trades.csv", work / "ref.csv"
                st = json.loads(run("validate", bin_, tick, meta["contract"], *window(day, w), tob, trd))
                same = {}
                for k, mine in (("tob", tob), ("trades", trd)):
                    with gzip.open(FEEDS / f"databento_cme_{product.lower()}_{k}_{w}_{day:%Y%m%d}.csv.gz", "rb") as f, \
                            open(ref, "wb") as g:
                        shutil.copyfileobj(f, g)
                    same[k] = filecmp.cmp(mine, ref, shallow=False)
                n = st["fill_head"] + st["fill_not_head"]
                rows.append(dict(base, window=w, match_algorithm=meta.get("match_algorithm"),
                                 market_depth_implied=meta.get("market_depth_implied"),
                                 definition_file=meta.get("definition_file"), source_sha256=meta["source_sha256"],
                                 tob_identical=same["tob"], trades_identical=same["trades"],
                                 fill_head_share=round(st["fill_head"] / n, 6) if n else "", **st))
        elif task == "cancelpos":
            counts = run("cancelpos", bin_, tick, *window(day, "main")).strip().split(",")
            rows.append(dict(base, **{f"b{i:02d}": int(c) for i, c in enumerate(counts)}))
        elif task == "shadow":
            summ = work / "summary.csv"
            args = ["shadow", bin_, tick, *window(day, "main"), SHADOW_EVERY,
                    OUT / f"cancel_position_{product.lower()}.csv", summ]
            if d in ORDER_ROW_DAYS:
                DERIVED.mkdir(parents=True, exist_ok=True)
                args.append(DERIVED / f"shadow_orders_{product.lower()}_{day:%Y%m%d}.csv")
            run(*args)
            rows += [dict(base, **r) for r in csv.DictReader(open(summ))]
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return rows


def write(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("task", choices=["validate", "cancelpos", "shadow"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    todo = days()
    if a.task == "cancelpos":
        todo = [t for t in todo if split(t[0][0]) == "train"]
    todo = todo[: a.limit or None]
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with ProcessPoolExecutor(a.jobs) as ex:
        futs = [ex.submit(job, a.task, d, p, w, i % a.jobs + 100 * (i // a.jobs)) for i, ((d, p), w) in enumerate(todo)]
        for i, f in enumerate(futs):
            got = f.result()
            rows += got
            print(f"[{i + 1}/{len(todo)}] {got[0]['date']} {got[0]['product']}", flush=True)
    if a.task == "validate":
        write(OUT / "reconstruction.csv", rows)
    elif a.task == "shadow":
        write(OUT / "shadow_summary.csv", rows)
    else:
        for prod in ("6E", "6J"):
            b = [sum(r[f"b{i:02d}"] for r in rows if r["product"] == prod) for i in range(20)]
            tot, cum = sum(b), 0
            with open(OUT / f"cancel_position_{prod.lower()}.csv", "w") as f:
                f.write("z_hi,cdf\n")
                for i, x in enumerate(b):
                    cum += x
                    f.write(f"{(i + 1) / 20:.2f},{cum / tot:.6f}\n")
        write(OUT / "cancel_position_counts.csv", rows)


if __name__ == "__main__":
    main()
