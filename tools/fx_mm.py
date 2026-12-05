#!/usr/bin/env python3
"""
Replay the market maker on every 6E and 6J window fixed in results/PREREG.md.

    python3 tools/fx_mm.py --round ENGINE --half ENGINE [--jobs 4] [--fresh]

ENGINE is a built run_backtest. --round is built from the commit before 8955ecf, where the
mid is rounded down to a whole tick; --half is HEAD, with the mid carried in half-ticks.
Each window is run under all four fill rules with both engines, starting flat.

Feeds come from tools/mbo_feed.py. Writes results/fx_mm/days.csv: one row per product, day,
window, fill rule and mid, with fills, contracts, PnL and drawdown in US$, the contract's
move over the window in ticks, and mean markouts per fill in ticks. Rows are appended as each
window finishes and windows already in the file are skipped, so a stopped run picks up where it
left off; --fresh starts the file again.
"""
import argparse
import csv
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from multiprocessing import Pool
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analytics"))
from markouts import markouts  # noqa: E402

FEEDS = os.path.expanduser("~/datasets/databento/cme_fx_futures/mm_feeds")
CHECKS = f"{FEEDS}/databento_cme_6e6j_feed_checks_d_20240101_20240816.csv"
OUT = ROOT / "results" / "fx_mm" / "days.csv"
RULES = ["touch", "through", "queue-proportional", "queue-behind"]
TICK = {"6E": 0.00005, "6J": 0.0000005}
TICK_USD = 6.25  # one tick, per contract, for both products
HORIZONS = ["0ms", "1s", "1m", "5m"]
COLS = ["date", "product", "window", "contract", "mid", "rule", "fills", "contracts", "orders",
        "end_position", "pnl_usd", "max_dd_usd", "move_ticks"] + [f"mo_{h}" for h in HORIZONS] + ["note"]


def windows():
    """(date, product, window, contract) for every weekday window with quotes."""
    out = []
    for r in csv.DictReader(open(CHECKS)):
        if date.fromisoformat(r["date"]).weekday() < 5:
            out.append((r["date"], r["product"], r["window"], r["contract"], int(r["rows"])))
    return sorted(out)


def summary_field(text, field):
    """The tick figure in brackets on a summary line, or the plain number."""
    m = re.search(rf"^{field}\s*:\s*(\S+)(?:\s+\(\s*(-?[\d.]+) ticks\))?", text, re.M)
    if not m:
        raise RuntimeError(f"no '{field}' line in the engine output")
    return float(m.group(2) or m.group(1))


def write_ini(path, product, rule):
    base = (ROOT / "data" / "default.ini").read_text()
    path.write_text(base + f"\nlog_level = warn\ntick_size = {TICK[product]}\nfill_rule = {rule}\n"
                           "pnl_csv =\ntrades_csv = fills.csv\n")


def unzip(src, dst):
    with gzip.open(src, "rb") as f, open(dst, "wb") as g:
        shutil.copyfileobj(f, g)


def run_window(job):
    (day, product, window, contract, nrows), engines = job
    base = dict(date=day, product=product, window=window, contract=contract)
    if nrows == 0:
        return [dict(base, mid=m, rule=r, note="no quotes") for m in engines for r in RULES]
    stem = f"{FEEDS}/databento_cme_{product.lower()}_%s_{window}_{day.replace('-', '')}.csv.gz"
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        tob, trades = tmp / "tob.csv", tmp / "trades.csv"
        unzip(stem % "tob", tob)
        unzip(stem % "trades", trades)
        feed = pd.read_csv(tob)
        mid = 0.5 * (feed["bid_px"] + feed["ask_px"])
        move = float(mid.iloc[-1] - mid.iloc[0])
        for mid_name, engine in engines.items():
            for rule in RULES:
                ini = tmp / "run.ini"
                write_ini(ini, product, rule)
                text = subprocess.run([engine, str(ini), str(tob), str(trades)], cwd=tmp,
                                      capture_output=True, text=True, check=True).stdout
                fills = pd.read_csv(tmp / "fills.csv")
                mo = markouts(feed, fills) if len(fills) else pd.DataFrame(columns=[f"mo_{h}" for h in HORIZONS])
                rows.append(dict(base, mid=mid_name, rule=rule,
                                 fills=int(summary_field(text, "fills")),
                                 contracts=int(fills["qty"].sum()) if len(fills) else 0,
                                 orders=int(summary_field(text, "orders submitted")),
                                 end_position=int(summary_field(text, "ending position")),
                                 pnl_usd=summary_field(text, "total PnL") * TICK_USD,
                                 max_dd_usd=summary_field(text, "max drawdown") * TICK_USD,
                                 move_ticks=move,
                                 **{f"mo_{h}": mo[f"mo_{h}"].mean() if len(mo) else float("nan") for h in HORIZONS},
                                 note=""))
    print(day, product, window, flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", required=True, help="run_backtest with the mid rounded down")
    ap.add_argument("--half", required=True, help="run_backtest with the mid in half-ticks")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--fresh", action="store_true", help="start days.csv again")
    a = ap.parse_args()
    engines = {"round": os.path.abspath(a.round), "half": os.path.abspath(a.half)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if a.fresh or not OUT.exists():
        OUT.write_text(",".join(COLS) + "\n")
    done = {(r["date"], r["product"], r["window"]) for r in csv.DictReader(open(OUT))}
    todo = [(w, engines) for w in windows() if w[:3] not in done]
    with Pool(a.jobs) as pool, open(OUT, "a", newline="") as f:
        out = csv.DictWriter(f, COLS)
        for rows in pool.imap_unordered(run_window, todo):
            out.writerows(rows)
            f.flush()
    print(f"{len(todo)} windows run, {len(windows()) - len(todo)} already in {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
