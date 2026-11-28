#!/usr/bin/env python3
"""
Run the pre-registered 6E and 6J study (results/PREREG.md) and write its tables.

    python3 tools/fx_study.py --round BIN --half BIN [--limit N]

BIN are two run_backtest builds: the mid rounded down (refactor) and the mid in half-ticks
(mid-half-tick). Every product, day and window in results/fx_mm/labels.csv is run under all
four fill rules with both builds. One window's feeds are unzipped into the work folder, run,
and deleted before the next. Writes in results/fx_mm/: days.csv, markouts.csv, summary.csv,
tests.csv.
"""
import argparse
import csv
import gzip
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analytics"))
from markouts import markouts  # noqa: E402

FEEDS = Path.home() / "datasets/databento/cme_fx_futures/mm_feeds"
WORK = FEEDS / "work_fxstudy"
OUT = ROOT / "results/fx_mm"
RULES = ["touch", "through", "queue-behind", "queue-proportional"]
MIDS = ["round", "half"]
TICK_USD = 6.25
HORIZONS = ("0ms", "1s", "1m", "5m")
TOKYO_DAYS = {"2024-01-23", "2024-03-19", "2024-07-31"}
BONF = 0.05 / 80


def summary_ticks(text, field):
    """The tick figure in brackets on a summary line, e.g. 'total PnL : 0.0100 (200.0000 ticks)'."""
    m = re.search(rf"^{field}\s*:.*\(\s*(-?[\d.]+) ticks\)", text, re.M)
    if not m:
        raise RuntimeError(f"no '{field}' line in the engine output")
    return float(m.group(1))


def unzip(src, dst):
    with gzip.open(src, "rb") as a, open(dst, "wb") as b:
        shutil.copyfileobj(a, b)


def run_window(row, win, bins, days, marks, failed):
    """All 8 runs of one product, day and window. Returns False when the window has no data."""
    day, prod = row["date"], row["product"]
    stem = f"databento_cme_{prod.lower()}_%s_{win}_{day.replace('-', '')}.csv.gz"
    q_gz, t_gz = FEEDS / (stem % "tob"), FEEDS / (stem % "trades")
    quotes_csv, trades_csv = WORK / "quotes.csv", WORK / "trades.csv"
    unzip(q_gz, quotes_csv)
    unzip(t_gz, trades_csv)
    try:
        quotes = pd.read_csv(quotes_csv)
        if quotes.empty:
            return False
        mid = 0.5 * (quotes["bid_px"] + quotes["ask_px"])
        move = mid.iloc[-1] - mid.iloc[0]
        base_ini = (ROOT / "data" / f"{prod.lower()}.ini").read_text()
        for rule in RULES:
            ini = WORK / "run.ini"
            ini.write_text(base_ini + f"\nfill_rule = {rule}\npnl_csv = {WORK}/pnl.csv\n"
                           f"trades_csv = {WORK}/blotter.csv\n")
            for version in MIDS:
                key = dict(product=prod, date=day, window=win, fill_rule=rule, mid=version)
                p = subprocess.run([bins[version], str(ini), str(quotes_csv), str(trades_csv)],
                                   capture_output=True, text=True)
                if p.returncode:
                    failed.append({**key, "error": (p.stderr or p.stdout).strip()[-200:]})
                    continue
                fills = pd.read_csv(WORK / "blotter.csv")
                days.append({**key, "status": "ok", "fills": len(fills), "contracts": int(fills["qty"].sum()),
                             "pnl_usd": summary_ticks(p.stdout, "total PnL") * TICK_USD,
                             "max_dd_usd": summary_ticks(p.stdout, "max drawdown") * TICK_USD,
                             "move_ticks": move})
                if len(fills):
                    m = markouts(quotes, fills)
                    marks.append({**key, "n": len(m), **{f"mo_{h}": m[f"mo_{h}"].sum() for h in HORIZONS}})
        return True
    finally:
        for f in (quotes_csv, trades_csv, WORK / "blotter.csv", WORK / "pnl.csv", WORK / "run.ini"):
            f.unlink(missing_ok=True)


def tstat(x):
    x = np.asarray(x, float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return np.nan, np.nan
    t = x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))
    return t, 2 * stats.t.sf(abs(t), len(x) - 1)


def ols(y, x):
    """Intercept and slope of y on x: coefficients, t-stats, p-value of the slope, R-squared."""
    X = np.column_stack([np.ones(len(x)), x])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    se = np.sqrt(np.diag(e @ e / (len(y) - 2) * np.linalg.inv(X.T @ X)))
    t = b / se
    r2 = 1 - (e @ e) / ((y - y.mean()) @ (y - y.mean()))
    return b, t, 2 * stats.t.sf(abs(t[1]), len(y) - 2), r2


def summarise(d):
    """summary.csv and tests.csv from the ok rows of days.csv."""
    rows, tests = [], []
    d = d.assign(stress_regime=d["regime_period"] == "stress")
    main = d[d["window"] == "main"]
    for (prod, rule, mid), g in main.groupby(["product", "fill_rule", "mid"], sort=False):
        nt = g[g["thin"] == 0]
        groups = {"calm": nt[(nt["event"] == 0) & (nt["stressed"] == 0)], "event": nt[nt["event"] == 1],
                  "stressed": nt[nt["stressed"] == 1], "thin": g[g["thin"] == 1],
                  "baseline": nt[nt["regime_period"] == "baseline"], "stress": nt[nt["regime_period"] == "stress"]}
        base = dict(product=prod, fill_rule=rule, mid=mid)
        pvals = {}
        for name, s in groups.items():
            y = s["pnl_usd"].to_numpy()
            t, p = tstat(y)
            pvals[name] = (t, p)
            rows.append({**base, "group": name, "days": len(y), "mean_pnl_usd": y.mean() if len(y) else np.nan,
                         "median_pnl_usd": np.median(y) if len(y) else np.nan, "days_positive": int((y > 0).sum()),
                         "t_mean": t, "p": p})
        tk = d[(d["product"] == prod) & (d["fill_rule"] == rule) & (d["mid"] == mid) & (d["window"] == "tokyo")]
        if len(tk):
            y = tk["pnl_usd"].to_numpy()
            t, p = tstat(y)
            rows.append({**base, "group": "tokyo", "days": len(y), "mean_pnl_usd": y.mean(), "median_pnl_usd": np.median(y),
                         "days_positive": int((y > 0).sum()), "t_mean": t, "p": p})
        y, x = g["pnl_usd"].to_numpy(), g["move_ticks"].to_numpy()
        (a, b), (ta, tb), pb, r2 = ols(y, x)
        rows.append({**base, "group": "ols_on_move_main", "days": len(y), "slope_usd_per_tick": b, "intercept_usd": a,
                     "t_slope": tb, "t_intercept": ta, "p": pb, "r2": r2})
        # Stress minus baseline regime: Welch t on non-thin days.
        bs, ss = groups["baseline"]["pnl_usd"], groups["stress"]["pnl_usd"]
        w = stats.ttest_ind(ss, bs, equal_var=False)
        tests += [{**base, "test": f"mean_{n}", "estimate": s["pnl_usd"].mean(), "t": pvals[n][0], "p": pvals[n][1]}
                  for n, s in groups.items() if n in ("calm", "event", "stressed")]
        tests.append({**base, "test": "stress_minus_baseline", "estimate": ss.mean() - bs.mean(),
                      "t": w.statistic, "p": w.pvalue})
        tests.append({**base, "test": "slope_on_move", "estimate": b, "t": tb, "p": pb})
    tests = pd.DataFrame(tests)
    tests["clears_bonferroni"] = tests["p"] < BONF
    return pd.DataFrame(rows), tests


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", required=True)
    ap.add_argument("--half", required=True)
    ap.add_argument("--limit", type=int, help="run only the first N windows (check runs)")
    ap.add_argument("--only", help="comma list of date_product to run (check runs)")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    bins = {"round": a.round, "half": a.half}
    labels = pd.read_csv(OUT / "labels.csv")
    WORK.mkdir(exist_ok=True)

    todo = []
    for r in labels.to_dict("records"):
        todo.append((r, "main"))
        if r["product"] == "6J" and r["date"] in TOKYO_DAYS:
            todo.append((r, "tokyo"))
    if a.only:
        keep = set(a.only.split(","))
        todo = [t for t in todo if f"{t[0]['date']}_{t[0]['product']}" in keep]
    todo = todo[:a.limit]

    days, marks, failed, no_data = [], [], [], []
    for i, (r, win) in enumerate(todo):
        try:
            ok = run_window(r, win, bins, days, marks, failed)
        except Exception as e:  # a read or parse error is reported, not skipped
            failed.append(dict(product=r["product"], date=r["date"], window=win, fill_rule="", mid="", error=repr(e)[:200]))
            ok = True
        if not ok:
            no_data.append({"product": r["product"], "date": r["date"], "window": win})
        print(f"{i + 1}/{len(todo)} {r['date']} {r['product']} {win}", flush=True)
    shutil.rmtree(WORK, ignore_errors=True)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    lab = labels.set_index(["date", "product"])
    d = pd.DataFrame(days)
    for c in ("rv", "event", "stressed", "thin", "regime"):
        d[c] = [lab.loc[(x, y), c] for x, y in zip(d["date"], d["product"])]
    d["regime_period"] = np.where(d["date"] < "2024-06-01", "baseline", "stress")
    cols = ["product", "date", "window", "fill_rule", "mid", "status", "fills", "contracts", "pnl_usd", "max_dd_usd",
            "move_ticks", "rv", "event", "stressed", "thin", "regime", "regime_period"]
    nd = pd.DataFrame(no_data).assign(status="no_data") if no_data else pd.DataFrame()
    all_days = pd.concat([d[cols], nd], ignore_index=True).round(6)
    all_days[["fills", "contracts"]] = all_days[["fills", "contracts"]].astype("Int64")
    all_days.to_csv(out / "days.csv", index=False)
    pd.DataFrame(failed).to_csv(out / "failed_runs.csv", index=False)

    m = pd.DataFrame(marks)
    m["label"] = [lab.loc[(x, y), "regime"] for x, y in zip(m["date"], m["product"])]
    g = m.groupby(["product", "fill_rule", "mid", "label"], sort=False)
    mk = g[["n"] + [f"mo_{h}" for h in HORIZONS]].sum()
    for h in HORIZONS:
        mk[f"mo_{h}"] = mk[f"mo_{h}"] / mk["n"]
    mk.rename(columns={"n": "fills"}).round(4).reset_index().to_csv(out / "markouts.csv", index=False)

    s, t = summarise(d)
    s.round(6).to_csv(out / "summary.csv", index=False)
    t.round(6).to_csv(out / "tests.csv", index=False)
    print(f"ok {len(d)} runs, failed {len(failed)}, no_data {len(no_data)}")


if __name__ == "__main__":
    main()
