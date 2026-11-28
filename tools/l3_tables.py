#!/usr/bin/env python3
"""
Summary tables of the L3 study, from the per-day results in results/l3/.

    python3 tools/l3_tables.py

Writes results/l3/tables/*.csv. Every number quoted in docs/L3_VALIDATION.md,
docs/RESEARCH_LOG.md and the README's L3 section comes from one of these files.
"""
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
R = ROOT / "results/l3"
T = R / "tables"
TICK_USD = 6.25
SPLITS = ["train", "validation", "test"]


def fees():
    """Per-side cost per contract for each scenario, from fees.csv (USD)."""
    f = pd.read_csv(R / "fees.csv")
    tot = f.groupby("scenario")["usd_per_contract_per_side"].sum()
    want = {"gross": 0.0}
    for k in ("exchange_member", "exchange_nonmember", "all_in_retail"):
        if k in tot:
            want[k] = float(tot[k])
    return want


def tstat(x):
    x = np.asarray(x, float)
    if len(x) < 2 or x.std(ddof=1) == 0:
        return np.nan, np.nan
    t = x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))
    return t, 2 * stats.t.sf(abs(t), len(x) - 1)


def reconstruction():
    d = pd.read_csv(R / "reconstruction.csv")
    m = d[d.window == "main"]
    keys = ["records", "fills", "fill_aggressor_modify", "fill_head", "fill_not_head", "fill_exceeds_visible",
            "cancel_after_fill", "modify_after_fill", "cancel_voluntary", "modify_keep", "modify_lose",
            "unknown_cancel", "unknown_modify", "unknown_fill", "blocker_cancel_same_ts", "blocker_cancel_later",
            "blocker_fill_later", "blocker_modify_later", "trade_side_none", "trades", "crossed_boundaries",
            "boundaries", "seconds"]
    out = []
    groups = [*m.groupby(["product", "split"]), *[((p, "all"), g) for p, g in m.groupby("product")], (("both", "all"), m)]
    for (prod, sp), g in groups:
        s = g[keys].sum()
        out.append(dict(product=prod, split=sp, days=len(g), **s.to_dict(),
                        passive_fills=s.fills - s.fill_aggressor_modify,
                        head_share=s.fill_head / (s.fill_head + s.fill_not_head),
                        aggressor_modify_share=s.fill_aggressor_modify / s.fills,
                        exceeds_visible_share=s.fill_exceeds_visible / s.fills,
                        trade_side_none_share=s.trade_side_none / s.trades,
                        crossed_share=s.crossed_boundaries / s.boundaries,
                        records_per_second=s.records / s.seconds,
                        tob_identical_all=bool(g.tob_identical.all()), trades_identical_all=bool(g.trades_identical.all())))
    pd.DataFrame(out).to_csv(T / "reconstruction_summary.csv", index=False)


def shadow():
    d = pd.read_csv(R / "shadow_summary.csv")
    cols = ["n", "real_filled", "model_filled", "both", "false_fill", "missed", "real_qty", "model_qty"]
    out = []
    for sp in ["all", *SPLITS]:
        g = d if sp == "all" else d[d.split == sp]
        for (prod, model), x in g.groupby(["product", "model"], sort=False):
            s = x[cols].sum()
            w = x.ahead_n.fillna(0)
            out.append(dict(split=sp, product=prod, model=model, **s.to_dict(),
                            miss_rate=s.missed / s.real_filled, false_rate=s.false_fill / (s.n - s.real_filled),
                            qty_ratio=s.model_qty / s.real_qty,
                            ahead_mae=(x.ahead_mae.fillna(0) * w).sum() / w.sum() if w.sum() else np.nan,
                            ahead_bias=(x.ahead_bias.fillna(0) * w).sum() / w.sum() if w.sum() else np.nan))
    pd.DataFrame(out).to_csv(T / "shadow_by_model.csv", index=False)


def quote_open():
    p = R / "quote_open.csv"
    if not p.exists():
        return
    d = pd.read_csv(p)
    agg = d.groupby(["config", "product", "model"], sort=False).agg(
        days=("date", "nunique"), orders=("orders", "sum"), orders_filled=("orders_filled", "sum"),
        false_fills=("vs_l3_false", "sum"), missed=("vs_l3_missed", "sum"), contracts=("contracts", "sum"))
    for h in ("100ms", "1s", "5s", "30s"):
        d[f"mo_{h}_w"] = d[f"markout_{h}_ticks"].fillna(0) * d.markout_n
        agg[f"markout_{h}_ticks"] = d.groupby(["config", "product", "model"], sort=False)[f"mo_{h}_w"].sum() / \
            d.groupby(["config", "product", "model"], sort=False).markout_n.sum()
    w = d.ahead_n.fillna(0)
    d["mae_w"], d["bias_w"] = d.ahead_mae.fillna(0) * w, d.ahead_bias.fillna(0) * w
    g = d.groupby(["config", "product", "model"], sort=False)
    agg["ahead_mae"] = g.mae_w.sum() / g.ahead_n.sum()
    agg["ahead_bias"] = g.bias_w.sum() / g.ahead_n.sum()
    for c in "qctmpl":
        if f"n_{c}" in d:
            d[f"mo_{c}_w"] = d[f"markout_1s_{c}_ticks"].fillna(0) * d[f"n_{c}"]
            agg[f"contracts_{c}"] = g[f"n_{c}"].sum()
            agg[f"markout_1s_{c}_ticks"] = d.groupby(["config", "product", "model"], sort=False)[f"mo_{c}_w"].sum() / g[f"n_{c}"].sum()
    ref = agg.xs("l3", level="model")["orders_filled"]
    agg["fills_vs_l3"] = [r.orders_filled / ref.loc[(c, p)] for (c, p, _), r in agg.iterrows()]
    agg.reset_index().to_csv(T / "open_loop_by_model.csv", index=False)


def latency():
    p = R / "quote_latency.csv"
    if not p.exists():
        return
    d = pd.read_csv(p)
    for h in ("100ms", "1s", "5s", "30s"):
        d[f"mo_{h}_w"] = d[f"markout_{h}_ticks"].fillna(0) * d.markout_n
    g = d.groupby(["entry_ns", "feed_ns", "product", "model"])
    out = g.agg(days=("date", "nunique"), orders=("orders", "sum"), orders_filled=("orders_filled", "sum"),
                contracts=("contracts", "sum"))
    for h in ("100ms", "1s", "5s", "30s"):
        out[f"markout_{h}_ticks"] = g[f"mo_{h}_w"].sum() / g.markout_n.sum()
    out["fill_share"] = out.orders_filled / out.orders
    out.reset_index().to_csv(T / "latency.csv", index=False)


def closed():
    p = R / "quote_closed.csv"
    if not p.exists():
        return
    d = pd.read_csv(p)
    fee = fees()
    d["gross_usd"] = d.pnl_gross_ticks * TICK_USD
    for k, c in fee.items():
        d[f"net_{k}_usd"] = d.gross_usd - c * d.contracts
    d.to_csv(T / "closed_daily.csv", index=False)
    rows = []
    both = pd.concat([d, d.assign(split="all")])
    for (cfg, fam, prod, model, sp), g in both.groupby(["config", "family", "product", "model", "split"]):
        r = dict(config=cfg, family=fam, product=prod, model=model, split=sp, days=len(g),
                 h=g["h"].iloc[0], skew=g["skew"].iloc[0], micro=g["micro"].iloc[0], toxic=g["toxic"].iloc[0], sticky=g["sticky"].iloc[0],
                 size=g["size"].iloc[0], contracts_per_day=g.contracts.mean(), fills_per_day=g.fills.mean(),
                 orders_per_day=g.orders.mean(), inv_mean_abs=g.inv_mean_abs.mean(), max_dd_usd=(g.max_drawdown_ticks * TICK_USD).mean(),
                 liq_cost_usd_per_day=(g.liq_cost_ticks * TICK_USD).mean(),
                 markout_1s_ticks=np.average(g.markout_1s_ticks.fillna(0), weights=g.markout_n) if g.markout_n.sum() else np.nan,
                 breakeven_usd_per_side=g.gross_usd.sum() / g.contracts.sum() if g.contracts.sum() else np.nan)
        for k in fee:
            y = g[f"net_{k}_usd"]
            t, pv = tstat(y)
            r[f"mean_{k}_usd"], r[f"t_{k}"], r[f"p_{k}"], r[f"days_pos_{k}"] = y.mean(), t, pv, int((y > 0).sum())
        rows.append(r)
    s = pd.DataFrame(rows)
    s.to_csv(T / "closed_by_config.csv", index=False)
    # Pre-registered selection: per family and product, best mean member-net on train under L3.
    cand = s[(s.model == "l3") & (s.split == "train") & (s.family != "replication")]
    pick = cand.loc[cand.groupby(["family", "product"])["mean_exchange_member_usd"].idxmax(), ["family", "product", "config"]]
    sel = s.merge(pick, on=["family", "product", "config"])
    sel["bonferroni_line"] = 0.05 / 8
    sel.to_csv(T / "closed_selected.csv", index=False)


def main():
    T.mkdir(parents=True, exist_ok=True)
    reconstruction()
    shadow()
    quote_open()
    latency()
    closed()
    print("written", sorted(p.name for p in T.glob("*.csv")))


if __name__ == "__main__":
    main()
