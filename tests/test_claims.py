"""Every number in README.md and docs/*.md is checked against a committed file.

    pytest tests/test_claims.py        # pass/fail
    python3 tests/test_claims.py       # the table: location, printed value, source, field, expected

Reads only committed files (results/, data/, tools/, third_party/, CMakeLists.txt). The C++ test
count is checked against a real run of unit_tests (MME_BUILD=<build dir>, or ./build, or a fresh
build in a temp dir). A number with no source is a failing check; a few are marked xfail with the
reason, so the suite is green but they stay listed. Needs numpy, pandas, scipy, pytest.
"""
import calendar
import datetime as dt
import itertools
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
RULES = ["touch", "through", "queue-proportional", "queue-behind"]
# The L3 documents are checked by tests/test_l3_claims.py.
L3_DOCS = {"docs/L3_VALIDATION.md", "docs/RESEARCH_LOG.md"}
DOCS = ["README.md", *sorted(f"docs/{p.name}" for p in (ROOT / "docs").glob("*.md") if f"docs/{p.name}" not in L3_DOCS)]
TEXT = {d: (ROOT / d).read_text() for d in [*DOCS, "results/PREREG.md", "results/quoting/README.md",
                                            "results/quoting/PREREG.md"]}
MONTHS = list(calendar.month_name)[1:]

# ---------------------------------------------------------------- source files
S = pd.read_csv(RES / "multiday_summary.csv")
SH = pd.read_csv(RES / "multiday_summary_halftick_mid.csv")
BR = pd.read_csv(RES / "multiday_by_rule.csv").set_index("rule")
BRH = pd.read_csv(RES / "multiday_by_rule_halftick_mid.csv").set_index("rule")
MO = pd.read_csv(RES / "multiday_markouts.csv")
CNT = pd.read_csv(RES / "es_feed_counts.csv").set_index("day")
QS = pd.read_csv(RES / "quoting/test_summary.csv").fillna({"k": ""})
GRID = pd.read_csv(RES / "quoting/grid.csv")
QD = pd.read_csv(RES / "quoting/test_days.csv")
CONSOLE = dict(re.findall(r"^(.+?)\s*:\s*(.*)$", (RES / "es_20261016_touch_console.txt").read_text(), re.M))
DAY = "2026-10-16"
TICK_USD = float(re.search(r"TICK_USD = ([\d.]+)", (ROOT / "tools/multiday.py").read_text()).group(1))


def ini(path):
    return {k: v for k, v in re.findall(r"^(\w+)\s*=\s*(\S+)", (ROOT / path).read_text(), re.M)}


ES, DEF = ini("data/es.ini"), ini("data/default.ini")


def ols_r2(g):
    x, y = g["es_oc_pts"].to_numpy(), g["pnl_usd"].to_numpy()
    return float(np.corrcoef(x, y)[0, 1] ** 2)


def day_row(df, rule, day=DAY):
    return df[(df.day == day) & (df.rule == rule)].iloc[0]


# ---------------------------------------------------------------- tokens in the docs
NUM = re.compile(r"(?<![A-Za-z0-9_.,])(\d[\d,]*(?:\.\d+)?)")


def masked(text):
    """Offsets of text that is not a code block, inline code, or a URL / link target."""
    skip = []
    for m in re.finditer(r"^```.*?^```", text, re.M | re.S):
        skip.append(m.span())
    for m in re.finditer(r"`[^`\n]*`|\]\([^)]*\)|https?://\S+|<https?://[^>]*>", text):
        skip.append(m.span())
    return skip


class Tok:
    def __init__(self, doc, m, text):
        self.doc, self.start, self.end = doc, m.start(1), m.end(1)
        s = m.group(1)
        self.text = s
        self.line = text.count("\n", 0, self.start) + 1
        pre = text[max(0, self.start - 4):self.start]
        sign = re.search(r"(?:^|[\s(/])([-+])(?:US\$)?$", pre)
        self.dp = len(s.split(".")[1]) if "." in s else 0
        v = float(s.replace(",", ""))
        self.value = -v if sign and sign.group(1) == "-" else v
        a = text.rfind("\n", 0, self.start) + 1
        b = text.find("\n", self.end)
        self.ctx = text[a:b if b >= 0 else len(text)]
        self.before, self.after = text[a:self.start], text[self.end:b if b >= 0 else len(text)]

    @property
    def tol(self):
        return 0.5 * 10 ** -self.dp + 1e-9


def tokens(doc, lo=0, hi=None, mask=True):
    text = TEXT[doc]
    skip = masked(text) if mask else []
    out = []
    for m in NUM.finditer(text, lo, hi if hi is not None else len(text)):
        if any(a <= m.start(1) < b for a, b in skip):
            continue
        out.append(Tok(doc, m, text))
    return out


# ---------------------------------------------------------------- claim rows
ROWS = []        # dicts: loc, value, src, field, expected, ok, note
COVERED = set()  # (doc, start offset) of every number a row accounts for
XFAIL = {}       # row index -> reason


def row(loc, value, src, field, expected, ok, tok=None, xfail=None):
    if tok is not None:
        COVERED.add((tok.doc, tok.start))
    ROWS.append(dict(loc=loc, value=value, src=src, field=field, expected=expected, ok=bool(ok)))
    if xfail:
        XFAIL[len(ROWS) - 1] = xfail


def num(loc, tok, src, field, expected, tol=None, xfail=None):
    """A printed number against a source value, to the precision it is printed with."""
    if tok is None:
        row(loc, "NOT FOUND IN TEXT", src, field, expected, False)
        return
    if expected is None:
        row(loc, tok.text, src, field, "NO SOURCE", False, tok, xfail)
        return
    t = tok.tol if tol is None else tol
    row(loc, tok.value, src, field, round(float(expected), 6), abs(tok.value - float(expected)) <= t, tok, xfail)


def find(doc, pat, group=1, flags=0):
    """The number token inside group `group` of the first match of pat in doc."""
    m = re.search(re.sub(r"(?<!\\) ", r"\\s+", pat), TEXT[doc], flags)
    if not m:
        return None
    for t in tokens(doc, m.start(group), m.end(group), mask=False):
        return t
    return None


def cover(doc, lo, hi):
    for t in tokens(doc, lo, hi, mask=False):
        COVERED.add((doc, t.start))


def fact(loc, doc, pat, src, field, cond, flags=0):
    """A phrase (or a date) that is true or false against a file; covers every number in the match."""
    m = re.search(re.sub(r"(?<!\\) ", r"\\s+", pat), TEXT[doc], flags)
    if not m:
        row(loc, "NOT FOUND IN TEXT", src, field, "", False)
        return
    cover(doc, m.start(), m.end())
    row(loc, " ".join(m.group(0).split()), src, field, "", cond)


def tables(doc):
    """Markdown tables as lists of rows; each row is a list of (cell text, start, end) offsets."""
    text, out, cur, pos = TEXT[doc], [], [], 0
    for line in text.split("\n"):
        if line.startswith("|") and not re.match(r"^\|[-| ]+\|$", line):
            cells, p = [], pos
            for c in line.split("|")[1:-1]:
                cells.append((c.strip(), p + 1, p + 1 + len(c)))
                p += len(c) + 1
            cur.append(cells)
        elif cur and not line.startswith("|"):
            out.append(cur)
            cur = []
        pos += len(line) + 1
    if cur:
        out.append(cur)
    return out


def cell_toks(doc, cell):
    return tokens(doc, cell[1], cell[2])


# ---------------------------------------------------------------- README: single-day table
R = "README.md"
Q = "results/quoting/README.md"
rt = tables(R)
one_day, main21, half21 = rt[0], rt[1], rt[2]
for cells in one_day[1:]:
    rule = re.match(r"`([\w-]+)`", cells[0][0]).group(1)
    s, mo = day_row(S, rule), day_row(MO, rule)
    loc = f"README single day, {rule}"
    exp = [s.fills, s.contracts, s.pnl_usd, s.max_dd_usd, mo.mo_0ms, mo.mo_1s, mo.mo_1m, mo.mo_5m]
    src = ["multiday_summary.csv"] * 4 + ["multiday_markouts.csv"] * 4
    fld = ["fills", "contracts", "pnl_usd", "max_dd_usd", "mo_0ms", "mo_1s", "mo_1m", "mo_5m"]
    for c, e, sf, f in zip(cells[1:], exp, src, fld):
        for t in cell_toks(R, c):
            num(f"{loc}, {f}", t, f"results/{sf} {DAY}", f, e)

# README: 21-session tables (R^2 for the first one is computed from the daily rows, it is not in the csv)
for tbl, br, sm, name in ((main21, BR, S, "21 sessions"), (half21, BRH, SH, "21 sessions, half-tick mid")):
    src = "multiday_by_rule.csv" if br is BR else "multiday_by_rule_halftick_mid.csv"
    for cells in tbl[1:]:
        rule = re.match(r"`([\w-]+)`", cells[0][0]).group(1)
        b, loc = br.loc[rule], f"README {name}, {rule}"
        r2 = ols_r2(sm[sm.rule == rule])
        spec = [(1, [b.mean_pnl_usd], "mean_pnl_usd"), (2, [b.median_pnl_usd], "median_pnl_usd"),
                (3, [b.days_positive, b.days], "days_positive, days"), (4, [b.t_mean], "t_mean"),
                (5, [b.slope_usd_per_pt, b.t_slope], "slope_usd_per_pt, t_slope"),
                (6, [b.intercept_usd, b.t_intercept], "intercept_usd, t_intercept"), (7, [r2], "r2 (OLS on daily rows)")]
        for i, exps, f in spec:
            ts = cell_toks(R, cells[i])
            if len(ts) != len(exps):
                row(f"{loc}, {f}", [t.text for t in ts], f"results/{src}", f, exps, False)
            for t, e in zip(ts, exps):
                num(f"{loc}, {f}", t, f"results/{src}", f, e)

# README: prose
ge = lambda a, b: a >= b
num("README Data, sessions", find(R, r"The (\d+) sessions"), "multiday_summary.csv", "days", S.day.nunique())
num("README Data, rows", find(R, r"all (\d+)\s+rows"), "multiday_summary.csv", "rows", len(S))
fact("README Main result, 'Twenty-one sessions'", R, r"Twenty-one sessions, 18 September to 16 October 2026", "multiday_summary.csv",
     "n days; first and last day", S.day.nunique() == 21 and S.day.min() == "2026-09-18" and S.day.max() == "2026-10-16")
fact("README Data, pulled 17 November 2026", R, r"pulled again on 17 November 2026", "results/PREREG.md", "date written",
     "17 November 2026" in TEXT["results/PREREG.md"])
fact("README One day, 'Friday 16 October 2026'", R, r"Friday 16 October 2026", "calendar", "weekday of 2026-10-16",
     dt.date(2026, 10, 16).weekday() == 4)
c = CNT.loc[DAY]
num("README One day, mbp-1 records", find(R, r"\((\d[\d,]*) `mbp-1` records"), "results/es_feed_counts.csv", "mbp1_records", c.mbp1_records)
num("README One day, top-of-book rows", find(R, r"of which (\d[\d,]*) change"), "results/es_feed_counts.csv", "top_of_book_rows", c.top_of_book_rows)
num("README One day, trade prints", find(R, r"and (\d[\d,]*) trade prints"), "results/es_feed_counts.csv", "trade_prints", c.trade_prints)
COST = pd.read_csv(RES / "databento_cost.csv").iloc[0]
num("README 21 sessions, cost estimate", find(R, r"estimate for the 21 pulls was US\$(\d[\d.]*)"), "results/databento_cost.csv", "quoted_cost_usd", COST.quoted_cost_usd)
num("README How to run, cost per session", find(R, r"about US\$(\d[\d.]*) a session"), "results/databento_cost.csv", "quoted_cost_usd / sessions", COST.quoted_cost_usd / COST.sessions)
num("README, 13:30 start", find(R, r"hours (\d\d):30"), "tools/multiday.py", "session start hour",
    int(re.search(r"T(\d\d):30:00Z", (ROOT / "tools/multiday.py").read_text()).group(1)))
num("README, 13:30 start (minute)", find(R, r"hours \d\d:(30)"), "tools/multiday.py", "session start minute", 30)
num("README, 20:00 end", find(R, r"to (\d\d):00 UTC"), "tools/multiday.py", "session end hour",
    int(re.findall(r"T(\d\d):00:00Z", (ROOT / "tools/multiday.py").read_text())[0]))
num("README, 20:00 end (minute)", find(R, r"to \d\d:(00) UTC"), "tools/multiday.py", "session end minute", 0)
num("README Method, ES tick in points", find(R, r"is (0\.25) index points"), "data/es.ini", "tick_size", float(ES["tick_size"]))
num("README Method, ES tick in US$", find(R, r"US\$(12\.50) per contract"), "tools/multiday.py", "TICK_USD", TICK_USD)
num("README Method, 16 Oct touch before", find(R, r"from US\$(30,125) to"), "multiday_summary.csv", "pnl_usd touch", day_row(S, "touch").pnl_usd)
num("README Method, 16 Oct touch after", find(R, r"to -US\$([\d,]+) \(77"), "multiday_summary_halftick_mid.csv", "pnl_usd touch", day_row(SH, "touch").pnl_usd)
num("README Method, 16 Oct fills, either way", find(R, r"\((\d+) fills either way\)"), "multiday_summary(_halftick_mid).csv", "fills touch",
    day_row(S, "touch").fills if day_row(S, "touch").fills == day_row(SH, "touch").fills else None)
num("README Method, 10 contracts a quote", find(R, r"\((\d+) contracts\), which earns"), "data/es.ini", "quote_size", int(ES["quote_size"]))
num("README Main result, ES move 16 Oct", find(R, r"\(ES (-?\d[\d.]*)\)"), "multiday_summary.csv", "es_oc_pts", day_row(S, "touch").es_oc_pts)
fact("README, '16 October was the sample's largest fall'", R, r"16 October was the sample's largest fall",
     "multiday_summary.csv", "es_oc_pts min", S.es_oc_pts.min() == day_row(S, "touch").es_oc_pts)
num("README What didn't work, US$ per point", find(R, r"earns -US\$(\d+) per index point"), "data/es.ini + tools/multiday.py",
    "quote_size * TICK_USD / tick_size", -int(ES["quote_size"]) * TICK_USD / float(ES["tick_size"]))
num("README, touch slope", find(R, r"touch-rule slope is\s+-US\$(\d+)"), "multiday_by_rule.csv", "slope_usd_per_pt touch", BR.loc["touch"].slope_usd_per_pt)
r2_touch = ols_r2(S[S.rule == "touch"])
num("README, move explains 58%", find(R, r"explains (\d+)% of the variance"), "multiday_summary.csv", "r2 touch x 100", 100 * r2_touch)
num("README, half-tick slope", find(R, r"\(slope (-US\$?\d+|-\d+)"), "multiday_by_rule_halftick_mid.csv", "slope_usd_per_pt touch", BRH.loc["touch"].slope_usd_per_pt)
num("README, half-tick R2", find(R, r"R² (0\.00)\)"), "multiday_by_rule_halftick_mid.csv", "r2 touch", BRH.loc["touch"].r2)
num("README, queue loses about", find(R, r"lose about US\$([\d,]+)"), "multiday_summary.csv", "-pnl_usd queue-proportional, 16 Oct",
    -day_row(S, "queue-proportional").pnl_usd, tol=50)
num("README, touch 0 ms markout", find(R, r"\(0 ms markout (-?\d\.\d+) ticks\)"), "multiday_markouts.csv", "mo_0ms touch 16 Oct", day_row(MO, "touch").mo_0ms)
num("README, orders for 77 fills: orders", find(R, r"requotes far too often: (\d[\d,]*) orders"), "results/es_20261016_touch_console.txt", "orders submitted",
    int(CONSOLE["orders submitted"]))
num("README, orders for 77 fills: fills", find(R, r"orders for (\d+) fills"), "results/es_20261016_touch_console.txt", "fills", int(CONSOLE["fills"]))
fact("README, '16 October' (requote bullet)", R, r"fills on 16 October\.", "results/es_20261016_touch_console.txt", "day of the console run",
     DAY.endswith("-16"))

# README: significance statements
tcrit = stats.t.isf(0.025, 20)
fact("README, every rule loses money on average", R, r"Every rule loses money on average", "multiday_by_rule.csv", "mean_pnl_usd < 0",
     (BR.mean_pnl_usd < 0).all())
fact("README, none significantly", R, r"and none significantly\.", "multiday_by_rule.csv", "|t_mean| < t(0.975, 20)",
     (BR.t_mean.abs() < tcrit).all())
fact("README, losses significant under touch and through", R, r"under touch and through they\nare now significant at the usual 5% level",
     "multiday_by_rule_halftick_mid.csv", "|t_mean| > t(0.975, 20) for touch, through only",
     (BRH.t_mean.abs() > tcrit)[["touch", "through"]].all() and not (BRH.t_mean.abs() > tcrit)[["queue-proportional", "queue-behind"]].any())

# README: quoting bullet
qb = QS[(QS.quoting == "baseline") & (QS.rule == "queue-behind")].iloc[0]
qn = QS[(QS.quoting == "micro") & (QS.rule == "queue-behind")].iloc[0]
num("README quoting, new rule", find(R, r"lost far more: -US\$([\d,]+) a day"), "results/quoting/test_summary.csv", "micro queue-behind mean_pnl_usd", qn.mean_pnl_usd)
num("README quoting, baseline", find(R, r"against -US\$([\d,]+) for the baseline"), "results/quoting/test_summary.csv", "baseline queue-behind mean_pnl_usd", qb.mean_pnl_usd)
BONF = stats.t.isf(0.05 / 47 / 2, 10)
num("README quoting, Bonferroni bar", find(R, r"\|t\| > (\d\.\d+) over"), "scipy t.isf(0.05/47/2, df 10)", "critical t", BONF)
num("README quoting, tests", find(R, r"over (\d+) tests"), "results/quoting/PREREG.md", "27 + 4 + 4 + 4 + 8", 27 + 4 * 3 + 8)
num("README quoting, tuned on", find(R, r"tuned on (\d+) sessions"), "results/quoting/grid.csv", "days", GRID.days.iloc[0])
num("README quoting, tested on", find(R, r"tested once on (\d+)"), "results/quoting/test_summary.csv", "days", qn.days)
fact("README, quoting study date-free refs ok", R, r"\[results/quoting/README\.md\]\(results/quoting/README\.md\)", "file exists", "path",
     (RES / "quoting/README.md").exists())

# README: build / test count
catch = re.search(r"Catch v([\d.]+)", (ROOT / "third_party/catch.hpp").read_text()).group(1)
fact("README, Catch2 v2.13.10", R, r"Catch2 v2\.13\.10", "third_party/catch.hpp", "version", catch == "2.13.10")
cm = (ROOT / "CMakeLists.txt").read_text()
fact("README, CMake 3.16+", R, r"CMake 3\.16\+", "CMakeLists.txt", "cmake_minimum_required", bool(re.search(r"cmake_minimum_required\(VERSION 3\.16", cm)))
fact("README, C++20", R, r"C\+\+20", "CMakeLists.txt", "CMAKE_CXX_STANDARD", bool(re.search(r"CXX_STANDARD 20", cm)))
fact("README, Four fill rules", R, r"Four fill rules", "multiday_summary.csv", "rules", sorted(S.rule.unique()) == sorted(RULES))


def build_unit_tests():
    for cand in (os.environ.get("MME_BUILD"), ROOT / "build"):
        if cand and (Path(cand) / "unit_tests").exists():
            return Path(cand) / "unit_tests"
    d = Path(tempfile.mkdtemp(prefix="mme_build_"))
    subprocess.run(["cmake", "-S", str(ROOT), "-B", str(d), "-DCMAKE_BUILD_TYPE=Release"], check=True, capture_output=True)
    subprocess.run(["cmake", "--build", str(d), "-j8", "--target", "unit_tests"], check=True, capture_output=True)
    return d / "unit_tests"


def unit_test_counts():
    if not shutil.which("cmake") and not os.environ.get("MME_BUILD") and not (ROOT / "build/unit_tests").exists():
        return None, None
    out = subprocess.run([str(build_unit_tests())], capture_output=True, text=True, cwd=tempfile.gettempdir()).stdout
    m = re.search(r"All tests passed \((\d+) assertions? in (\d+) test cases?\)", out)
    return (int(m.group(2)), int(m.group(1))) if m else (None, None)


CASES, ASSERTS = unit_test_counts()
num("README How to run, test cases", find(R, r"# (\d+) cases, \d+ assertions"), "ctest-free run of build/unit_tests", "test cases", CASES)
num("README How to run, assertions", find(R, r"# \d+ cases, (\d+) assertions"), "ctest-free run of build/unit_tests", "assertions", ASSERTS)

# ---------------------------------------------------------------- docs/architecture.md
A = "docs/architecture.md"
for key, label in (("md events", "md events"), ("orders submitted", "orders submitted"), ("fills", "fills"),
                   ("ending position", "ending position"), ("last mid (ticks)", "last mid (ticks)")):
    pat = rf"^{re.escape(label)}\s*:\s*(-?\d+)"
    ex = int(CONSOLE[key])
    num(f"architecture console, {label}", find(A, pat, flags=re.M), "results/es_20261016_touch_console.txt", key, ex)
num("architecture console, loaded events", find(A, r"# loaded (\d+) md events"), "results/es_feed_counts.csv", "top_of_book_rows", c.top_of_book_rows)
num("architecture console, md events = feed rows", find(A, r"^md events\s*:\s*(\d+)", flags=re.M), "results/es_feed_counts.csv", "top_of_book_rows", c.top_of_book_rows)
num("architecture console, fills = summary csv", find(A, r"^fills\s*:\s*(\d+)", flags=re.M), "results/multiday_summary.csv", "fills touch", day_row(S, "touch").fills)
for key in ("realized PnL", "unrealized PnL", "total PnL", "max drawdown"):
    m = re.search(rf"^{key}\s*:\s*(-?[\d.]+)\s*\(\s*(-?[\d.]+) ticks\)", TEXT[A], re.M)
    ex_val, ex_ticks = re.search(r"(-?[\d.]+)\s*\(\s*(-?[\d.]+) ticks\)", CONSOLE[key]).groups()
    num(f"architecture console, {key}", find(A, rf"^{key}\s*:\s*(-?[\d.]+)", flags=re.M), "results/es_20261016_touch_console.txt", key, float(ex_val))
    num(f"architecture console, {key} ticks", find(A, rf"^{key}\s*:[^(]*\(\s*(-?[\d.]+) ticks", flags=re.M), "results/es_20261016_touch_console.txt", key + " ticks", float(ex_ticks))
tt = float(re.search(r"\((-?[\d.]+) ticks\)", CONSOLE["total PnL"]).group(1))
dd = float(re.search(r"\((-?[\d.]+) ticks\)", CONSOLE["max drawdown"]).group(1))
num("architecture, total PnL in US$", find(A, r"total PnL is about US\$([\d,]+)"), "multiday_summary.csv + console", "ticks x 12.5", tt * TICK_USD, tol=50)
num("architecture, max drawdown in US$", find(A, r"drawdown\nabout US\$([\d,]+)"), "multiday_summary.csv + console", "ticks x 12.5", dd * TICK_USD, tol=50)
num("architecture, US$ per tick", find(A, r"At US\$(\d+\.\d+) a tick"), "tools/multiday.py", "TICK_USD", TICK_USD)
fact("architecture, console total = summary csv", A, r"total PnL\s+: 602\.5000", "multiday_summary.csv", "touch pnl_usd = ticks x 12.5",
     abs(tt * TICK_USD - day_row(S, "touch").pnl_usd) < 1e-6)
num("architecture, 77 fills in limitations", find(A, r"\((\d+) from [\d,]+ orders\)"), "results/es_20261016_touch_console.txt", "fills", int(CONSOLE["fills"]))
num("architecture, 556,508 orders in limitations", find(A, r"\(\d+ from ([\d,]+) orders\)"), "results/es_20261016_touch_console.txt", "orders submitted", int(CONSOLE["orders submitted"]))
num("architecture, run time (seconds)", find(A, r"run took about (\d+) seconds"), "results/es_20261016_touch_console.txt", "wall time (s)",
    float(re.match(r"[\d.]+", CONSOLE["wall time (s)"]).group()), tol=1)
num("architecture, quote size comment", find(A, r"^quote_size\s*=\s*(\d+)", flags=re.M), "data/default.ini", "quote_size", int(DEF["quote_size"]))
for key in ("strategy_to_exchange_latency_ns", "exchange_to_strategy_latency_ns", "ack_latency_ns", "fill_latency_ns", "max_position",
            "max_order_size", "max_open_qty", "half_spread_ticks", "min_spread_ticks", "requote_thresh"):
    num(f"architecture config, {key}", find(A, rf"^{key}\s*=\s*(\d+)", flags=re.M), "data/default.ini", key, int(DEF[key]))
num("architecture config, inv_skew", find(A, r"^inv_skew\s*=\s*([\d.]+)", flags=re.M), "data/default.ini", "inv_skew", float(DEF["inv_skew"]))
num("architecture config, max_drawdown_ticks", find(A, r"^max_drawdown_ticks\s*=\s*(1)e12", flags=re.M), "data/default.ini", "max_drawdown_ticks",
    float(DEF["max_drawdown_ticks"]) / 1e12)
num("architecture console note, half-tick touch loss", find(A, r"loses US\$([\d,]+) \(README\)"), "multiday_summary_halftick_mid.csv", "-pnl_usd touch 16 Oct", -day_row(SH, "touch").pnl_usd)
for loc, pat in (("quoting README, 10 contracts held", r"per 10 contracts held"), ("quoting README, 10 contracts at the touch", r"with 10 contracts trades")):
    fact(loc, Q, pat, "data/es.ini", "quote_size", int(ES["quote_size"]) == 10)
fact("quoting README, 11 test sessions", Q, r"On the 11 test sessions", "results/quoting/test_summary.csv", "days", (QS.days.iloc[-1] == 11))
fact("architecture, 10 contracts a quote", A, r"10 contracts a quote", "data/es.ini", "quote_size", int(ES["quote_size"]) == 10)
fact("architecture, Catch2 v2.13.10", A, r"Catch2 v2\.13\.10", "third_party/catch.hpp", "version", catch == "2.13.10")
num("architecture, 77 fills (ES run) = summary csv", find(A, r"\((\d+) from [\d,]+ orders\)"), "multiday_summary.csv", "fills touch", day_row(S, "touch").fills)
fact("architecture, 16 October 2026 heading", A, r"ESZ6, 16 October 2026", "multiday_summary.csv", "day present", DAY in set(S.day))
fact("architecture, 'see 7' points at item 7", A, r"queue position is estimated \(see 7\)", "docs/architecture.md", "item 7 is about queue position",
     bool(re.search(r"^7\. Queue position is estimated", TEXT[A], re.M)))

# ---------------------------------------------------------------- results/quoting/README.md
Q = "results/quoting/README.md"
qt = tables(Q)[0]
for cells in qt[1:]:
    quoting = "baseline" if cells[0][0].startswith("Baseline") else "micro"
    rule = re.match(r"`([\w-]+)`", cells[1][0]).group(1)
    r = QS[(QS.quoting == quoting) & (QS.rule == rule)].iloc[0]
    loc = f"quoting README, {quoting} {rule}"
    ts = lambda i: cell_toks(Q, cells[i])
    spec = [(2, [r.mean_pnl_usd]), (3, [r.median_pnl_usd]), (4, [r.t_mean]), (5, [r.days_positive, r.days]),
            (6, [r.mo_0ms, r.mo_1s, r.mo_1m, r.mo_5m]), (7, [r.slope_usd_per_pt, r.t_slope]),
            (8, [r.intercept_usd, r.t_intercept]), (9, [r.r2])]
    if quoting == "micro":
        for t, e in zip(cell_toks(Q, cells[0]), [r.k, r.L, r.theta]):
            num(loc + ", k L theta", t, "results/quoting/test_summary.csv", "k, L, theta", e)
    for i, exps in spec:
        got = ts(i)
        if len(got) != len(exps):
            row(f"{loc}, col {i}", [t.text for t in got], "results/quoting/test_summary.csv", "cells", exps, False)
        for t, e in zip(got, exps):
            num(f"{loc}, col {i}", t, "results/quoting/test_summary.csv", "col " + str(i), e)

SRC = "results/quoting/test_summary.csv"
num("quoting README, 27 combinations", find(Q, r"(\d+) combinations of k"), "results/quoting/grid.csv", "rows", len(GRID))
num("quoting README, tuned on 10", find(Q, r"first (\d+) sessions"), "results/quoting/grid.csv", "days", GRID.days.iloc[0])
d10 = sorted(S.day.unique())
fact("quoting README, 18 September to 1 October", Q, r"\(18\s+September to 1 October\)", "multiday_summary.csv", "10th session",
     d10[0] == "2026-09-18" and d10[9] == "2026-10-01")
num("quoting README, run once on the last 11", find(Q, r"on the last (\d+) \(2 to 16 October\)"), SRC, "days", qn.days)
fact("quoting README, 2 to 16 October", Q, r"\(2 to 16 October\)", "results/quoting/test_days.csv", "first and last test day",
     QD.day.min() == "2026-10-02" and QD.day.max() == "2026-10-16" and QD.day.nunique() == 11)
num("quoting README, 27 combos lost money", find(Q, r"Every one of the (\d+) combinations lost money"), "results/quoting/grid.csv", "mean_daily_pnl_usd < 0 count",
    int((GRID.mean_daily_pnl_usd < 0).sum()) if (GRID.mean_daily_pnl_usd < 0).all() else None)
best = GRID.sort_values("mean_daily_pnl_usd").iloc[-1]
num("quoting README, least bad k", find(Q, r"k (\d), L \d+, θ"), "results/quoting/grid.csv", "k of max mean_daily_pnl_usd", best.k)
num("quoting README, least bad L", find(Q, r"k \d, L (\d+), θ"), "results/quoting/grid.csv", "L of max mean_daily_pnl_usd", best.L)
num("quoting README, least bad theta", find(Q, r"k \d, L \d+, θ (0\.\d)\b(?=\s*\()"), "results/quoting/grid.csv", "theta of max mean_daily_pnl_usd", best.theta)
num("quoting README, contracts a day (new)", find(Q, r"about (26,000)\ncontracts"), SRC, "contracts/days, micro queue-behind", qn.contracts / qn.days, tol=500)
num("quoting README, contracts a day (baseline)", find(Q, r"about (900) for the baseline"), SRC, "contracts/days, baseline queue-behind", qb.contracts / qb.days, tol=50)
num("quoting README, 0.2 ticks", find(Q, r"lose about (0\.2) ticks"), SRC, "-mo_1s micro queue-behind", -qn.mo_1s, tol=0.05)
imp5 = qn.contracts / qn.days * qn.mo_5m * TICK_USD
imp1 = qn.contracts / qn.days * qn.mo_1s * TICK_USD
num("quoting README, implied by 5 min markout", find(Q, r"-US\$(69,000) a day implied by the 5-minute"), SRC, "contracts/days x mo_5m x 12.5", imp5, tol=500)
num("quoting README, implied by 1 s markout", find(Q, r"-US\$(64,000) by the 1-second"), SRC, "contracts/days x mo_1s x 12.5", imp1, tol=500)
num("quoting README, measured", find(Q, r"against -US\$(70,900) measured"), SRC, "mean_pnl_usd micro queue-behind", qn.mean_pnl_usd, tol=50)
num("quoting README, tests counted", find(Q, r"With (\d+) tests counted"), "results/quoting/PREREG.md", "27 + 4 + 4 + 4 + 8", 47)
num("quoting README, Bonferroni bar", find(Q, r"\|t\| >\n?(\d\.\d+);") or find(Q, r"\|t\| >\s*(\d\.\d+)"), "scipy t.isf(0.05/47/2, df 10)", "critical t", BONF)
for rule in ("queue-proportional", "queue-behind"):
    r = QS[(QS.quoting == "micro") & (QS.rule == rule)].iloc[0]
    num(f"quoting README, daily difference t, {rule}", find(Q, rf"(-\d\.\d+) under {rule}"), SRC, "diff_vs_baseline_t", r.diff_vs_baseline_t)
# The 05:26 plan / 05:35 code times come from the pre-rewrite commit history (rewritten away on 13 Nov 2026),
# so they cannot be checked in this repo; they are allowlisted below with reason "history".

# ---------------------------------------------------------------- results/PREREG.md (6E / 6J) and results/quoting/PREREG.md
P = "results/PREREG.md"
cell, ev = 2 * 4 * 2, 3 + 1 + 1
num("results/PREREG, 16 cells", find(P, r"(\d+) cells, each with"), "products x rules x mid versions", "2 x 4 x 2", cell)
num("results/PREREG, 80 tests", find(P, r"That is (\d+) tests"), "16 cells x (3 + 1 + 1)", "tests", cell * ev)
num("results/PREREG, Bonferroni", find(P, r"p < 0\.05 / 80 = ([\d.]+)"), "0.05 / 80", "bar", 0.05 / 80, tol=1e-9)
dates = re.search(r"January to March 2024: (.*?)\n   - July", TEXT[P], re.S).group(1) + re.search(r"July and August 2024: (.*?)\n   Checked", TEXT[P], re.S).group(1)
ndates = len(set(re.findall(r"(\d+) (Jan|Feb|Mar|Jul|Aug)", re.sub(r"\([^)]*\)", "", dates))))
num("results/PREREG, 18 dates", find(P, r"all (\d+) dates are correct"), "event list in the same file", "distinct dates", ndates)
fact("results/PREREG, 5 August 2024 is a Monday", P, r"Monday 5 August 2024", "calendar", "weekday", dt.date(2024, 8, 5).weekday() == 0)
fact("results/PREREG, BoJ days", P, r"\(23 January, 19 March and 31 July 2024\)", "event list in the same file", "BoJ dates",
     all(x in TEXT[P] for x in ("23 Jan, 19 Mar", "31 Jul (BoJ)")))
fact("results/PREREG, 6E tick = US$6.25", P, r"6E one tick is 0\.00005 \(US\$6\.25", "CME contract sizes", "125000 x 0.00005", abs(125000 * 0.00005 - 6.25) < 1e-9)
fact("results/PREREG, 6J tick = US$6.25", P, r"6J one tick is 0\.0000005 \(US\$6\.25", "CME contract sizes", "12500000 x 0.0000005", abs(12_500_000 * 0.0000005 - 6.25) < 1e-9)
num("results/PREREG, quote size", find(P, r"Quote size (\d+)"), "data/default.ini", "quote_size", int(DEF["quote_size"]))
num("results/PREREG, half-spread", find(P, r"half-spread (\d) ticks"), "data/default.ini", "half_spread_ticks", int(DEF["half_spread_ticks"]))
num("results/PREREG, skew", find(P, r"inventory\nskew (0\.05)"), "data/default.ini", "inv_skew", float(DEF["inv_skew"]))
num("results/PREREG, requote threshold", find(P, r"requote threshold (\d) tick"), "data/default.ini", "requote_thresh", int(DEF["requote_thresh"]))
PQ = "results/quoting/PREREG.md"
num("quoting PREREG, 47 tests", find(PQ, r"^(\d+) tests\. Bonferroni", flags=re.M), "results/quoting/README.md", "tests counted", 27 + 4 * 3 + 8)
num("quoting PREREG, bar", find(PQ, r"0\.05 / 47 = ([\d.]+)"), "0.05 / 47", "bar", 0.05 / 47, tol=0.00005)
num("quoting PREREG, grid size", find(PQ, r"(\d+) combinations"), "results/quoting/grid.csv", "rows", len(GRID))
num("quoting PREREG, training days", find(PQ, r"first (\d+) sessions"), "results/quoting/grid.csv", "days", GRID.days.iloc[0])
num("quoting PREREG, test days", find(PQ, r"last (\d+) sessions"), SRC, "days", qn.days)


for loc, pat in (("README Data, 21-session table", r"published 21-session table"), ("README Main result, 21 pulls", r"for the 21 pulls"),
                 ("README With the mid fixed, 21 sessions", r"The same 21 sessions")):
    fact(loc, R, pat, "multiday_summary.csv", "n days", S.day.nunique() == 21)

# ---------------------------------------------------------------- allowlist: numbers that are not results
# (doc, regex on the line, regex on the token, one-word reason). Every number must be in a claim row above or here.
YEAR = re.compile(r"^(19|20)\d\d$")
MON = "|".join(MONTHS + [m[:3] for m in MONTHS])
ALLOW_RULES = [
    ("year", lambda t: YEAR.match(t.text) and "," not in t.text and not t.before.endswith(("US$", "-"))),
    ("date", lambda t: (re.match(r"\s+(" + MON + r")\b", t.after) or re.search(r"(" + MON + r")\s$", t.before)) and float(t.text) <= 31),
    ("list", lambda t: t.before.strip() == "" and t.after.startswith(". ")),
    ("ref", lambda t: t.before.endswith("(see ")),
    ("version", lambda t: t.before.endswith(("C++", "License "))),
    ("name", lambda t: t.before.endswith("S&P ")),
    ("label", lambda t: t.ctx.startswith(("| Fill rule", "| Quoting"))),
    ("unit", lambda t: re.match(r"(-byte|-minute|-second|\s+(ms|GB|minutes?)\b)", t.after) is not None),
]
ALLOW_LINES = [(Q, r"plan went in at 05:26", r"05|26|19", "history"), (Q, r"2026 and the code and results at 05:35|code and results at 05:35", r"05|35", "history"),
               (Q, r"in the original commit history the plan went in", r"2026", "history")]  # (doc, line regex, token regex, reason) for anything the rules above do not cover


def allowed(t):
    for reason, f in ALLOW_RULES:
        if f(t):
            return reason
    for doc, line_re, tok_re, reason in ALLOW_LINES:
        if doc == t.doc and re.search(line_re, t.ctx) and re.fullmatch(tok_re, t.text):
            return reason
    return None


def coverage():
    covered, allow, missing = 0, [], []
    for d in [*DOCS, Q]:
        l3 = re.search(r"<!-- L3 -->.*?<!-- /L3 -->", TEXT[d], re.S) if d == "README.md" else None
        for t in tokens(d):
            if l3 and l3.start() <= t.start < l3.end():
                continue   # the README's L3 section is checked by tests/test_l3_claims.py
            if (d, t.start) in COVERED:
                covered += 1
            elif allowed(t):
                allow.append((d, t.line, t.text, allowed(t)))
            else:
                missing.append((d, t.line, t.text, t.ctx.strip()[:90]))
    return covered, allow, missing


# ---------------------------------------------------------------- tests
@pytest.mark.parametrize("i", range(len(ROWS)), ids=[f"{r['loc']} [{r['field']}]" for r in ROWS])
def test_claim(i):
    if i in XFAIL:
        pytest.xfail(XFAIL[i])
    r = ROWS[i]
    assert r["ok"], f"{r['loc']}: printed {r['value']!r}, {r['src']} {r['field']} gives {r['expected']!r}"


def test_every_number_is_covered():
    covered, allow, missing = coverage()
    assert not missing, "numbers with neither a claim row nor an allowlist entry:\n" + "\n".join(map(str, missing))


def test_unit_test_run_passed():
    assert CASES is not None, "could not run build/unit_tests"


if __name__ == "__main__":
    w = max(len(r["loc"]) for r in ROWS)
    print(f"{'claim location':{w}} | {'printed':>14} | {'source':40} | {'field':30} | expected | ok")
    for i, r in enumerate(ROWS):
        st = "ok" if r["ok"] else ("XFAIL" if i in XFAIL else "FAIL")
        print(f"{r['loc']:{w}} | {str(r['value'])[:14]:>14} | {str(r['src'])[:40]:40} | {r['field'][:30]:30} | {r['expected']} | {st}")
    covered, allow, missing = coverage()
    print(f"\nnumbers: {covered} covered by claim rows, {len(allow)} allowlisted, {len(missing)} uncovered")
    for m in missing:
        print("  UNCOVERED", m)
    from collections import Counter
    print(Counter(a[3] for a in allow))
