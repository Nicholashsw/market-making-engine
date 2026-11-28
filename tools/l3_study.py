#!/usr/bin/env python3
"""
Order-level (L3) study of CME 6E and 6J: book reconstruction checks, cancel-position calibration
and the shadow test of the execution models.

    cmake --build build -j
    python3 tools/l3_study.py validate     # results/l3/reconstruction.csv
    python3 tools/l3_study.py cancelpos    # results/l3/cancel_position_<product>.csv (January only)
    python3 tools/l3_study.py shadow       # results/l3/shadow_summary.csv (+ order rows for two days in l3_derived/)
    python3 tools/l3_study.py quote EXP    # EXP = calib | open | latency | closed -> results/l3/quote_<EXP>.csv

The quoting experiments are fixed in results/l3/PREREG.md.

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


RHOS = [1, 2, 4, 8, 16, 32, 64, 128, 256, 1024, 4096]
L1 = ["touch", "through", "queue-behind", "queue-proportional"]
LAT = dict(feed_ns=0, entry_ns=100_000, cancel_ns=100_000, fill_ns=100_000)
CLOSED_GRID = ([dict(family="fixed", h=h) for h in (0.5, 1.5)]
               + [dict(family="inventory", h=h, skew=k) for h in (0.5, 1.5) for k in (0.1, 0.3)]
               + [dict(family="micro", micro=1, h=h, skew=k) for h in (0.5, 1.5) for k in (0.1, 0.3)]
               + [dict(family="queue", micro=1, h=0.5, skew=0.3, toxic=t, sticky=2) for t in (0.2, 0.33)]
               # Replication of the published 6E/6J study's quoting (data/6e.ini on fx-study): not a
               # candidate strategy, never selected; amendment 1 of results/l3/PREREG.md.
               + [dict(family="replication", h=2, skew=0.05, size=10, maxpos=200)])


def rho(product):
    for r in csv.DictReader(open(OUT / "l2_age_rho.csv")):
        if r["product"] == product:
            return r["rho"]
    raise SystemExit("run `quote calib` first")


def quote_configs(exp, product):
    """List of (config label, key=value settings) for one experiment and product."""
    if exp == "calib":
        models = ["queue-behind", "queue-proportional", *[f"l2-age:{r}" for r in RHOS], "l3"]
        return [("join", dict(LAT, loop="open", family="fixed", h=0.5, models=",".join(models)))]
    age = f"l2-age:{rho(product)}"
    if exp == "open":
        models = ",".join(L1 + ["l2-uniform", "l2-prob", age, "l3"])
        return [(f"h{h}", dict(LAT, loop="open", family="fixed", h=h, models=models)) for h in (0.5, 1.5)]
    if exp == "latency":
        out = []
        for e in (10_000, 100_000, 1_000_000, 10_000_000):
            for f in (0, 1_000_000):
                out.append((f"entry{e}_feed{f}", dict(LAT, loop="open", family="fixed", h=0.5, entry_ns=e,
                                                      cancel_ns=e, feed_ns=f, models=f"queue-proportional,{age},l3")))
        return out
    if exp == "closed":
        models = f"touch,queue-proportional,{age},l3"
        return [(f"c{i:02d}", dict(LAT, loop="closed", models=models, **c)) for i, c in enumerate(CLOSED_GRID)]
    raise SystemExit(f"unknown experiment {exp}")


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
        elif task.startswith("quote:"):
            exp = task.split(":")[1]
            for label, cfg in quote_configs(exp, product):
                summ = work / "q.csv"
                kv = dict(cfg, mbo=bin_, tick=tick, cdf=OUT / f"cancel_position_{product.lower()}.csv", out=summ)
                kv["w0"], kv["w1"] = window(day, "main")
                run("quote", *[f"{k}={v}" for k, v in kv.items()])
                rows += [dict(base, config=label, **r) for r in csv.DictReader(open(summ))]
        elif task == "shadow":
            summ = work / "summary.csv"
            args = ["shadow", bin_, tick, *window(day, "main"), SHADOW_EVERY,
                    OUT / f"cancel_position_{product.lower()}.csv", rho(product), summ]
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
    ap.add_argument("task", choices=["validate", "cancelpos", "shadow", "quote"])
    ap.add_argument("exp", nargs="?", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args()
    todo = days()
    task = f"quote:{a.exp}" if a.task == "quote" else a.task
    if a.task == "cancelpos" or a.exp == "calib":
        todo = [t for t in todo if split(t[0][0]) == "train"]
    todo = todo[: a.limit or None]
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    with ProcessPoolExecutor(a.jobs) as ex:
        futs = [ex.submit(job, task, d, p, w, i % a.jobs + 100 * (i // a.jobs)) for i, ((d, p), w) in enumerate(todo)]
        for i, f in enumerate(futs):
            got = f.result()
            rows += got
            print(f"[{i + 1}/{len(todo)}] {got[0]['date']} {got[0]['product']}", flush=True)
    if a.task == "validate":
        write(OUT / "reconstruction.csv", rows)
    elif a.task == "shadow":
        write(OUT / "shadow_summary.csv", rows)
    elif a.task == "quote":
        write(OUT / f"quote_{a.exp}.csv", rows)
        if a.exp == "calib":
            # rho: smallest mean absolute queue-ahead error against L3, pooled over train days.
            best = []
            for prod in ("6E", "6J"):
                err = {}
                for r in rows:
                    if r["product"] == prod and r["model"].startswith("l2-age:") and r["ahead_n"] not in ("", "0"):
                        e = err.setdefault(r["model"][7:], [0.0, 0])
                        e[0] += float(r["ahead_mae"]) * int(r["ahead_n"])
                        e[1] += int(r["ahead_n"])
                rho_best = min(err, key=lambda k: err[k][0] / err[k][1])
                best.append(dict(product=prod, rho=rho_best, ahead_mae=round(err[rho_best][0] / err[rho_best][1], 4)))
            write(OUT / "l2_age_rho.csv", best)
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
