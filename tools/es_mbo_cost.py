#!/usr/bin/env python3
"""
Price (never download) Databento MBO for ESZ6 on the 21 sessions of the L1 study, and a pilot.

    DATABENTO_API_KEY=... python3 tools/es_mbo_cost.py

The sessions are the days in results/es_feed_counts.csv. An order-level book needs the
snapshot at the start of the UTC day, so the full UTC day (00:00 to 24:00) is what a rebuild
needs; the 13:30 to 20:00 UTC request (the window of the L1 study) is priced for comparison
only. Pilots: 16 Oct 2026 (the session in the README) and the first three sessions. Writes
results/l3/es_mbo_cost.csv with the quoted cost and billable size of each request.
"""
import csv
import os
from datetime import date, timedelta
from pathlib import Path

import databento as db

ROOT = Path(__file__).resolve().parents[1]
DAYS = [r["day"] for r in csv.DictReader(open(ROOT / "results/es_feed_counts.csv"))]


def price(client, day, start, end):
    q = dict(dataset="GLBX.MDP3", schema="mbo", symbols=["ESZ6"], stype_in="raw_symbol",
             start=f"{day}T{start}", end=end)
    return client.metadata.get_cost(**q), client.metadata.get_billable_size(**q)


def main():
    client = db.Historical(os.environ["DATABENTO_API_KEY"])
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
