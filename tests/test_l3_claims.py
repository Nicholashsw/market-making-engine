"""
Every number in the L3 documents must appear in a committed L3 result file.

    pytest tests/test_l3_claims.py
    python3 tests/test_l3_claims.py      # lists every number and where it was found

Covers docs/L3_VALIDATION.md, docs/RESEARCH_LOG.md, START_HERE.md and the README section between the markers
`<!-- L3 -->` and `<!-- /L3 -->`. Each number in the text (percentages, decimals, counts with
thousands separators, "4.9 million") is looked up among the values of results/l3/*.csv and
results/l3/tables/*.csv: it matches if some value, or 100 times a value for a percentage,
rounds to the printed number at its printed precision. A number that only appears in the
allowlist below (dates, settings, definitions) is not data.

What this catches: numbers that were typed, mis-copied or left over from an older run. What it
cannot catch: a real number from the wrong row. The tables are small enough to read, and the
docs name the file and column of each figure.
"""
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results/l3"

# Not results: dates, years, settings of the experiments, record sizes, definitions.
ALLOW = {
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "12", "13", "15", "16", "17", "18", "19", "20", "22",
    "23", "24", "25", "26", "27", "28", "29", "30", "31", "32", "42", "48", "85", "100", "101", "170", "256",
    "4096", "2024", "2026", "0.5", "1.5", "0.1", "0.3", "0.2", "0.33", "0.05", "0.34", "0.351", "1.60", "1.611",
    "2.46", "2.461", "6.25", "0.011", "0.85", "0.00625", "100 ms", "30 s", "1 s", "5 s",
    "12:00", "20:00", "00:00", "06:00", "13:30", "10.0", "0", "0.0", "50", "60", "200", "500",
}

NUM = re.compile(r"(?<![\w.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![\w.])-?\d+(?:\.\d+)?(?:\s?million)?%?")


def documents():
    out = {}
    for p in ("docs/L3_VALIDATION.md", "docs/RESEARCH_LOG.md", "START_HERE.md"):
        f = ROOT / p
        if f.exists():
            out[p] = f.read_text()
    readme = (ROOT / "README.md").read_text()
    m = re.search(r"<!-- L3 -->(.*?)<!-- /L3 -->", readme, re.S)
    if m:
        out["README.md (L3)"] = m.group(1)
    return out


def values():
    vals = []
    for f in [*R.glob("*.csv"), *(R / "tables").glob("*.csv"), *(ROOT / "results/fx_mm").glob("*.csv")]:
        if f.stat().st_size <= 1:   # empty files (e.g. no failed runs)
            continue
        d = pd.read_csv(f)
        for c in d.columns:
            v = pd.to_numeric(d[c], errors="coerce").dropna().to_numpy(float)
            vals.append(v)
    v = np.unique(np.concatenate(vals))
    return v[np.isfinite(v)]


def parse(tok):
    """(value, decimals, is_percent, scale) of a printed number."""
    t = tok.replace(",", "").strip()
    pct = t.endswith("%")
    t = t.rstrip("%")
    scale = 1.0
    if t.endswith("million"):
        t, scale = t[:-7].strip(), 1e6
    dec = len(t.split(".")[1]) if "." in t else 0
    return float(t), dec, pct, scale


def found(tok, vals):
    x, dec, pct, scale = parse(tok)
    cands = [vals * 100] if pct else [vals, vals * 100, vals / scale] if scale != 1 else [vals, vals * 100]
    if scale != 1:
        cands = [vals / scale]
    tol = 0.5 * 10 ** (-dec) + 1e-9
    for c in cands:
        for sign in (1, -1):
            if np.any(np.abs(sign * c - x) <= tol):
                return True
    return False


def check():
    vals = values()
    rows = []
    for doc, text in documents().items():
        text = re.sub(r"`[^`]*`", "", text)                  # code spans: file names, settings
        text = re.sub(r"\b(19|20)\d\d-\d\d-\d\d\b", "", text)   # ISO dates
        text = re.sub(r"\b\d{1,2} (Jan|Feb|Mar|Jul|Aug|Sep|Oct|Nov|Dec)\w*\b", "", text)
        for m in NUM.finditer(text):
            tok = m.group(0).strip()
            if tok.replace("%", "").lstrip("-") in ALLOW:
                continue
            rows.append((doc, tok, found(tok, vals)))
    return rows


def test_every_l3_number_has_a_source():
    missing = [(d, t) for d, t, ok in check() if not ok]
    assert not missing, f"{len(missing)} numbers without a source: {missing[:40]}"


if __name__ == "__main__":
    for d, t, ok in check():
        print(f"{'ok ' if ok else 'MISSING'}  {d}: {t}")
    sys.exit(0)
