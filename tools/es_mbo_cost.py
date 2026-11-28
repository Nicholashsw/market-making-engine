#!/usr/bin/env python3
"""
Price (never download) Databento MBO for ESZ6 on the 21 sessions of the L1 study, and a pilot.

    python3 tools/es_mbo_cost.py --estimate     # offline estimate, no key: results/l3/es_mbo_estimate.csv
    python3 tools/es_mbo_cost.py                # exact quote; reads the key from DATABENTO_API_KEY

Offline estimate. Databento bills GLBX.MDP3 by uncompressed DBN size. Both earlier purchases cost
the same per GB: ES mbp-1, 21 sessions, US$15.6873 for 116,972,662 records x 80 bytes, and 6E/6J
MBO July-August 2024, US$9.59 for 5.72 GB, both about US$1.676 per GB. An MBO record is 56 bytes.
The number of ES MBO records is not known without a quote; it is bracketed from the 6E/6J data as
R = (full-day MBO records) / (top-of-book updates + trades in the session window), which is 2.39
(6E median) to 6.02 (largest 6E/6J day) (`results/l3/reconstruction.csv` against the feed checks);
R = 10 is an assumption for a deeper, busier ES book, not a measurement. Estimate per session =
R x ES mbp-1 records x 56 bytes x US$1.676 per GB.

The sessions are the days in results/es_feed_counts.csv. An order-level book needs the
snapshot at the start of the UTC day, so the full UTC day (00:00 to 24:00) is what a rebuild
needs; the 13:30 to 20:00 UTC request (the window of the L1 study) is priced for comparison
only. Pilots: 16 Oct 2026 (the session in the README) and the first three sessions. Writes
results/l3/es_mbo_cost.csv with the quoted cost and billable size of each request.
"""
import csv
import os
import sys
from datetime import date, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DAYS = [r["day"] for r in csv.DictReader(open(ROOT / "results/es_feed_counts.csv"))]


def price(client, day, start, end):
    # get_cost and get_billable_size only quote the request; nothing is downloaded or billed.
    q = dict(dataset="GLBX.MDP3", schema="mbo", symbols=["ESZ6"], stype_in="raw_symbol",
             start=f"{day}T{start}", end=end)
    return client.metadata.get_cost(**q), client.metadata.get_billable_size(**q)


RATE_USD_PER_GB = 15.6873 / (116_972_662 * 80 / 1e9)   # ES mbp-1 bill; 6E/6J MBO gives the same
RATIOS = {"low_R2.39_6E_median": 2.39, "mid_R6.02_fx_max": 6.02, "high_R10_assumed": 10.0}


def estimate():
    counts = {r["day"]: int(r["mbp1_records"]) for r in csv.DictReader(open(ROOT / "results/es_feed_counts.csv"))}
    sets = {"all_21_sessions": DAYS, "pilot_1_session_20261016": ["2026-10-16"], "pilot_3_sessions_first3": DAYS[:3]}
    rows = []
    for label, days in sets.items():
        n = sum(counts[d] for d in days)
        for name, r in RATIOS.items():
            gb = r * n * 56 / 1e9
            rows.append(dict(request=label, sessions=len(days), mbp1_records=n, scenario=name,
                             est_mbo_gb=round(gb, 2), usd_per_gb=round(RATE_USD_PER_GB, 3),
                             est_cost_usd=round(gb * RATE_USD_PER_GB, 2)))
    out = ROOT / "results/l3/es_mbo_estimate.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for r in rows:
        print(r)


def main():
    if "--estimate" in sys.argv:
        return estimate()
    import databento as db

    key = os.environ.get("DATABENTO_API_KEY")
    if not key:
        raise SystemExit("set DATABENTO_API_KEY in this shell first (see START_HERE.md); nothing is downloaded")
    client = db.Historical(key)
    rows = []
    for d in DAYS:
        nxt = (date.fromisoformat(d) + timedelta(days=1)).isoformat()
        for label, start, end in (("full_utc_day", "00:00:00Z", f"{nxt}T00:00:00Z"),
                                  ("1330_2000_utc", "13:30:00Z", f"{d}T20:00:00Z")):
            cost, size = price(client, d, start, end)
            rows.append(dict(day=d, request=label, cost_usd=round(cost, 4), billable_bytes=size))
            print(rows[-1], flush=True)
    full = [r for r in rows if r["request"] == "full_utc_day"]
    win = [r for r in rows if r["request"] == "1330_2000_utc"]
    one = [r for r in full if r["day"] == "2026-10-16"]
    totals = [("all_21_full_utc_day", full), ("all_21_1330_2000_utc", win),
              ("pilot_1_session_20261016", one), ("pilot_3_sessions_first3", full[:3])]
    for label, rs in totals:
        rows.append(dict(day="total", request=label, cost_usd=round(sum(r["cost_usd"] for r in rs), 4),
                         billable_bytes=sum(r["billable_bytes"] for r in rs)))
        print(rows[-1])
    out = ROOT / "results/l3/es_mbo_cost.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
