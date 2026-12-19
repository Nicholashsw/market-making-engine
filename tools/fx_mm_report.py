#!/usr/bin/env python3
"""
Tables and tests for the 6E and 6J replay, as fixed in results/PREREG.md.

    python3 tools/fx_mm_report.py   (from the repo root, after tools/fx_mm.py and tools/fx_day_labels.py)

Uses the main window (12:00 to 20:00 UTC) only. Pre-registered days are the baseline
(January to March 2024) and the stress window (22 July to 16 August 2024); the four 6J
intervention days bought later (Amendment 1) are reported as "supplementary" and are in
none of the 80 tests. Writes, in results/fx_mm/:
  summary.csv  per product, fill rule, mid, period and day group: days, mean and median daily
               PnL, days positive, t of the mean
  by_cell.csv  per product, fill rule and mid over the pre-registered non-thin days: daily PnL,
               fill-weighted mean markouts, and the OLS of daily PnL on the contract's move
  tests.csv    the 80 pre-registered tests with p-values and the Bonferroni verdict
  windows.csv  every non-main window (Tokyo, post-FOMC): fills, PnL and markouts per fill
               rule and mid; exploratory, not tested (Amendment 2)
"""
import numpy as np
import pandas as pd
from scipy import stats

RES = "results/fx_mm"
ALPHA = 0.05 / 80
HORIZONS = ["0ms", "1s", "1m", "5m"]


def period(d):
    if d <= "2024-03-29":
        return "baseline"
    if "2024-07-22" <= d <= "2024-08-16":
        return "stress"
    return "supplementary"


def mean_t(y):
    """Mean, its plain t-statistic and two-sided p."""
    n = len(y)
    if n < 2 or y.std(ddof=1) == 0:
        return y.mean() if n else np.nan, np.nan, np.nan
    t = y.mean() / (y.std(ddof=1) / np.sqrt(n))
    return y.mean(), t, 2 * stats.t.sf(abs(t), n - 1)


def ols(y, x):
    """Intercept and slope with plain OLS t-statistics and p-values."""
    X = np.column_stack([np.ones(len(x)), x])
    b, *_ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ b
    se = np.sqrt(np.diag(e @ e / (len(y) - 2) * np.linalg.inv(X.T @ X)))
    t = b / se
    return b, t, 2 * stats.t.sf(np.abs(t), len(y) - 2)


def groups(g):
    """The day groups of PREREG.md. Stressed means 6J's flag for both products."""
    ok = g[g["thin"] == 0]
    return {"all": ok, "calm": ok[(ok["event"] == 0) & (ok["stressed_6j"] == 0)],
            "event": ok[ok["event"] == 1], "stressed": ok[ok["stressed_6j"] == 1],
            "stressed_own": ok[ok["stressed"] == 1], "thin": g[g["thin"] == 1]}


def main():
    days = pd.read_csv(f"{RES}/days.csv")
    labels = pd.read_csv(f"{RES}/labels.csv")
    d = days[(days["window"] == "main") & (days["note"].isna())].merge(labels, on=["date", "product"], how="left",
                                                                        suffixes=("", "_label"))
    d["period"] = d["date"].map(period)
    cell = ["product", "rule", "mid"]

    summary = []
    for key, g in d.groupby(cell, sort=False):
        for per, gp in [("preregistered", g[g["period"] != "supplementary"])] + list(g.groupby("period")):
            for name, gg in groups(gp).items():
                y = gg["pnl_usd"].to_numpy()
                m, t, _ = mean_t(y)
                summary.append(dict(zip(cell, key), period=per, group=name, days=len(y), mean_pnl_usd=m,
                                    median_pnl_usd=np.median(y) if len(y) else np.nan,
                                    days_positive=int((y > 0).sum()), t_mean=t))

    by_cell, tests = [], []
    for key, g in d[(d["period"] != "supplementary") & (d["thin"] == 0)].groupby(cell, sort=False):
        y, x = g["pnl_usd"].to_numpy(), g["move_ticks"].to_numpy()
        m, t, _ = mean_t(y)
        (a, b), (ta, tb), (_, pb) = ols(y, x)
        w = g["fills"].to_numpy()
        mo = {f"mo_{h}": np.nansum(g[f"mo_{h}"] * w) / w.sum() for h in HORIZONS}
        by_cell.append(dict(zip(cell, key), days=len(y), mean_pnl_usd=m, median_pnl_usd=np.median(y),
                            days_positive=int((y > 0).sum()), t_mean=t, fills=int(w.sum()), **mo,
                            slope_usd_per_tick=b, t_slope=tb, intercept_usd=a, t_intercept=ta))
        gs = groups(g)
        for name in ("calm", "event", "stressed"):
            est, t, p = mean_t(gs[name]["pnl_usd"].to_numpy())
            tests.append(dict(zip(cell, key), test=f"mean_{name}", estimate=est, t=t, p=p, n=len(gs[name])))
        s, base = (g.loc[g["period"] == k, "pnl_usd"] for k in ("stress", "baseline"))
        t, p = stats.ttest_ind(s, base, equal_var=False)
        tests.append(dict(zip(cell, key), test="stress_minus_baseline", estimate=s.mean() - base.mean(),
                          t=t, p=p, n=len(s) + len(base)))
        tests.append(dict(zip(cell, key), test="slope_on_move", estimate=b, t=tb, p=pb, n=len(y)))

    tests = pd.DataFrame(tests)
    tests["clears_bonferroni"] = tests["p"] < ALPHA
    pd.DataFrame(summary).to_csv(f"{RES}/summary.csv", index=False)
    pd.DataFrame(by_cell).to_csv(f"{RES}/by_cell.csv", index=False)
    tests.to_csv(f"{RES}/tests.csv", index=False)
    w = days[days["window"] != "main"].sort_values(["window", "product", "date", "rule", "mid"])
    w[["window", "product", "date", "rule", "mid", "fills", "pnl_usd"] + [f"mo_{h}" for h in HORIZONS]].to_csv(
        f"{RES}/windows.csv", index=False)
    print(pd.DataFrame(by_cell).round(2).to_string(index=False))
    print(f"\n{len(tests)} tests, {int(tests['clears_bonferroni'].sum())} clear p < {ALPHA:.6f}")


if __name__ == "__main__":
    main()
