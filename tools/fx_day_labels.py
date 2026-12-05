#!/usr/bin/env python3
"""
Label each 6E and 6J day: thin, event, realised volatility, stressed.

Usage: python3 tools/fx_day_labels.py   (run from the repo root, after tools/mbo_feed.py)

Reads the main-window tob files and the feed_checks file from
~/datasets/databento/cme_fx_futures/mm_feeds/ and writes results/fx_mm/labels.csv and
results/fx_mm/thresholds.csv.

  thin:     a US holiday in HOLIDAYS, or fewer main-window trade prints than half the product's
            median over the baseline days.
  event:    the day is in EVENTS (PREREG calendar).
  rv:       sqrt of the sum of squared 5-minute log changes of the mid over 12:00 to 20:00 UTC.
  stressed: rv above twice the product's median rv over the baseline days.
"""
import csv
import gzip
import os
from datetime import date

import numpy as np

FEEDS = os.path.expanduser("~/datasets/databento/cme_fx_futures/mm_feeds")
HOLIDAYS = {"2024-01-15", "2024-02-19"}
EVENTS = set("2024-" + d for d in (
    "01-05 02-02 03-08 01-11 02-13 03-12 01-31 03-20 01-25 03-07 01-23 03-19 "
    "07-05 08-02 07-11 08-14 07-31 07-18 "
    "05-01").split())  # 05-01: FOMC, supplementary 6J day (Amendment 1)
BASE = ("2024-01-02", "2024-03-28")
H = 3600 * 10**9


def realised_vol(day, prod):
    ts, mid = [], []
    with gzip.open(f"{FEEDS}/databento_cme_{prod.lower()}_tob_main_{day.replace('-', '')}.csv.gz", "rt") as f:
        next(f)
        for line in f:
            t, _, bp, _, ap, _ = line.split(",")
            ts.append(int(t)); mid.append((int(bp) + int(ap)) / 2)
    t0 = (ts[0] // (24 * H)) * 24 * H + 12 * H
    grid = t0 + np.arange(97) * 5 * 60 * 10**9
    # Last mid at or before each 5-minute mark; the first quote stands in before it exists.
    idx = np.clip(np.searchsorted(ts, grid, side="right") - 1, 0, None)
    return float(np.sqrt(np.sum(np.diff(np.log(np.array(mid)[idx])) ** 2)))


def main():
    rows = [r for r in csv.DictReader(open(f"{FEEDS}/databento_cme_6e6j_feed_checks_d_20240101_20240816.csv")) if r["window"] == "main"]
    day = {(r["date"], r["product"]): dict(date=r["date"], product=r["product"], contract=r["contract"],
                                           trades=int(r["trades"]), rv=realised_vol(r["date"], r["product"]) if int(r["rows"]) else float("nan"))
           for r in rows}
    out_thr = []
    for p in ("6E", "6J"):
        base = [d for (dt, q), d in day.items() if q == p and BASE[0] <= dt <= BASE[1]
                and date.fromisoformat(dt).weekday() < 5]
        thr = 2 * float(np.nanmedian([d["rv"] for d in base]))
        trade_floor = 0.5 * float(np.median([d["trades"] for d in base]))
        out_thr.append(dict(product=p, baseline_median_rv=thr / 2, stress_threshold=thr,
                            baseline_median_trades=2 * trade_floor, thin_trade_floor=trade_floor,
                            baseline_days=len(base)))
        for (dt, q), d in day.items():
            if q == p:
                d["stressed"] = int(d["rv"] > thr)  # false for a day with no quotes
                d["thin"] = int(dt in HOLIDAYS or d["trades"] < trade_floor)
                d["event"] = int(dt in EVENTS)
    for (dt, q), d in day.items():
        d["stressed_6j"] = day[(dt, "6J")]["stressed"]
        d["regime"] = "thin" if d["thin"] else "+".join(
            [n for n in ("event", "stressed") if d[n]]) or "calm"
    cols = ["date", "product", "contract", "thin", "event", "rv", "stressed", "stressed_6j", "regime", "trades"]
    os.makedirs("results/fx_mm", exist_ok=True)
    with open("results/fx_mm/labels.csv", "w", newline="") as f:
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(day[k] for k in sorted(day))
    with open("results/fx_mm/thresholds.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(out_thr[0]))
        w.writeheader()
        w.writerows(out_thr)


if __name__ == "__main__":
    main()
