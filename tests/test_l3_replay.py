"""
Regression tests for build/l3_replay on a seeded synthetic MBO stream (no licensed data).

The stream follows the CME/Databento patterns the L3 book relies on: a clear, adds, cancels,
size-down modifies, and aggressive orders that produce a T and one F per resting order in FIFO
order, followed by a C (full fill) or a size-down M (partial fill) per filled order. Run with
`pytest tests/test_l3_replay.py` after `cmake --build build`.
"""
import csv
import json
import random
import subprocess
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / "build/l3_replay"
TICK = 1000
UNDEF = np.iinfo(np.int64).max
LAST = 128
REC = np.dtype([("ts_recv", "<u8"), ("ts_event", "<u8"), ("order_id", "<u8"), ("price", "<i8"),
                ("size", "<u4"), ("sequence", "<u4"), ("action", "S1"), ("side", "S1"),
                ("flags", "u1"), ("pad", "S5")])


def synthetic(n_events=20_000, seed=7):
    rng = random.Random(seed)
    rows, ts, seq, oid = [], 1_000_000_000, 0, 1
    book = {"B": {}, "A": {}}            # side -> {px: [[oid, size], ...]} in FIFO order

    def emit(action, side, o, px, size, last=True):
        rows.append((ts + 2_000, ts, o, UNDEF if px is None else px * TICK, size, seq, action, side,
                     LAST if last else 0))

    emit("R", "N", 0, None, 0)
    for _ in range(n_events):
        ts += rng.randint(1_000, 2_000_000)
        seq += 1
        bb = max(book["B"]) if book["B"] else 100
        ba = min(book["A"]) if book["A"] else 101
        u = rng.random()
        if u < 0.45 or not book["B"] or not book["A"]:
            side = rng.choice("BA")
            px = bb - rng.randint(0, 3) if side == "B" else ba + rng.randint(0, 3)
            size = rng.randint(1, 9)
            book[side].setdefault(px, []).append([oid, size])
            emit("A", side, oid, px, size)
            oid += 1
        elif u < 0.80:
            side = rng.choice("BA")
            px = rng.choice(sorted(book[side]))
            q = book[side][px]
            i = rng.randrange(len(q))
            o, size = q[i]
            if size > 1 and rng.random() < 0.3:
                q[i][1] = size - 1                       # size-down modify keeps priority
                emit("M", side, o, px, size - 1)
            else:
                q.pop(i)
                emit("C", side, o, px, size)
            if not q:
                del book[side][px]
        else:
            aggr = rng.choice("BA")                      # B: a buyer lifts the best offer
            rest = "A" if aggr == "B" else "B"
            px = ba if aggr == "B" else bb
            q = book[rest][px]
            left = want = rng.randint(1, sum(s for _, s in q))
            emit("T", aggr, oid, px, want, last=False)
            oid += 1
            fills = []
            for o_s in q:
                if left == 0:
                    break
                take = min(left, o_s[1])
                emit("F", rest, o_s[0], px, take, last=False)
                fills.append((o_s, take))
                left -= take
            for k, (o_s, take) in enumerate(fills):
                o_s[1] -= take
                last = k == len(fills) - 1
                if o_s[1] == 0:
                    emit("C", rest, o_s[0], px, take, last=last)
                else:
                    emit("M", rest, o_s[0], px, o_s[1], last=last)
            book[rest][px] = [o_s for o_s in q if o_s[1] > 0]
            if not book[rest][px]:
                del book[rest][px]
    return rows


@pytest.fixture(scope="module")
def mbo(tmp_path_factory):
    if not BIN.exists():
        pytest.skip("build/l3_replay not built")
    rows = synthetic()
    a = np.zeros(len(rows), REC)
    for k, name in enumerate(("ts_recv", "ts_event", "order_id", "price", "size", "sequence", "action", "side", "flags")):
        a[name] = [r[k] for r in rows]
    d = tmp_path_factory.mktemp("mbo")
    a.tofile(d / "synthetic.mbo.bin")
    (d / "uniform.csv").write_text("z_hi,cdf\n")       # empty CDF = uniform cancels
    return d, int(a["ts_recv"][0]), int(a["ts_recv"][-1]) + 1


def run(*args):
    return subprocess.run([str(BIN), *map(str, args)], check=True, capture_output=True, text=True).stdout


def test_validate_rebuilds_a_fifo_book_exactly(mbo):
    d, w0, w1 = mbo
    st = json.loads(run("validate", d / "synthetic.mbo.bin", TICK, "SYN", w0, w1, d / "tob.csv", d / "tr.csv"))
    assert st["unknown_cancel"] == st["unknown_modify"] == st["unknown_fill"] == 0
    assert st["fill_not_head"] == 0 and st["fill_head"] == st["fills"] > 0
    assert st["fill_exceeds_visible"] == 0 and st["crossed_boundaries"] == 0
    assert st["cancel_after_fill"] + st["modify_after_fill"] == st["fills"]


def test_every_mode_is_deterministic(mbo):
    d, w0, w1 = mbo
    outs = []
    for k in range(2):
        run("shadow", d / "synthetic.mbo.bin", TICK, w0, w1, 3, d / "uniform.csv", 32, d / f"s{k}.csv", d / f"o{k}.csv")
        run("quote", f"mbo={d / 'synthetic.mbo.bin'}", f"tick={TICK}", f"w0={w0}", f"w1={w1}", "loop=open",
            "models=touch,through,queue-behind,queue-proportional,l2-uniform,l2-age:32,l3", f"out={d / f'q{k}.csv'}")
        run("quote", f"mbo={d / 'synthetic.mbo.bin'}", f"tick={TICK}", f"w0={w0}", f"w1={w1}", "loop=closed",
            "family=queue", "micro=1", "skew=0.3", "toxic=0.2", "sticky=2",
            "models=touch,queue-proportional,l3", f"out={d / f'c{k}.csv'}")
        outs.append([(d / f"{p}{k}.csv").read_text() for p in "soqc"])
    assert outs[0] == outs[1]


def test_l3_shadow_matches_reality_when_the_market_is_fifo(mbo):
    d, w0, w1 = mbo
    run("shadow", d / "synthetic.mbo.bin", TICK, w0, w1, 1, d / "uniform.csv", 32, d / "s.csv")
    rows = {r["model"]: r for r in csv.DictReader(open(d / "s.csv"))}
    l3 = rows["l3"]
    assert int(l3["real_filled"]) > 100
    assert l3["false_fill"] == l3["missed"] == "0"
    assert l3["real_qty"] == l3["model_qty"]
    assert float(l3["ahead_mae"]) == 0.0
    assert int(rows["touch"]["missed"]) > 0          # the touch rule misses fills at the best


def test_open_loop_models_get_identical_instructions(mbo):
    d, w0, w1 = mbo
    run("quote", f"mbo={d / 'synthetic.mbo.bin'}", f"tick={TICK}", f"w0={w0}", f"w1={w1}", "loop=open",
        "models=touch,queue-proportional,l3", f"out={d / 'q.csv'}")
    rows = list(csv.DictReader(open(d / "q.csv")))
    assert len({(r["orders"], r["cancels"]) for r in rows}) == 1
    l3 = [r for r in rows if r["model"] == "l3"][0]
    assert l3["vs_l3_false"] == l3["vs_l3_missed"] == "0"
    for r in rows:   # P&L after the closing trade = P&L marked at the mid - cost of closing
        gross, mid_end, liq = (float(r[k]) for k in ("pnl_gross_ticks", "pnl_mid_end_ticks", "liq_cost_ticks"))
        assert abs(gross - (mid_end - liq)) < 1e-6 * max(1.0, abs(gross))
        assert int(r["liq_contracts"]) == abs(int(r["buys"]) - int(r["sells"]))
