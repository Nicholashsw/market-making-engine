"""Build and execute the four L3 research notebooks (run from anywhere)."""
import subprocess
from pathlib import Path
import nbformat
from nbformat.v4 import new_notebook, new_markdown_cell as md, new_code_cell as code

HERE = Path(__file__).resolve().parent

SETUP = '''
from pathlib import Path
import numpy as np, pandas as pd, matplotlib.pyplot as plt
ROOT = Path.cwd().resolve().parents[1]          # notebooks/l3 -> repo root
RES, TAB, FIG = ROOT / "results/l3", ROOT / "results/l3/tables", ROOT / "figures/l3"
LAB = Path.home() / "datasets/databento/cme_fx_futures/l3_derived/replay_lab"
FIG.mkdir(parents=True, exist_ok=True)
INK, INK2, GRID = "#191919", "#666666", "#e7e7e7"
plt.rcParams.update({"figure.facecolor": "white", "axes.facecolor": "white", "savefig.facecolor": "white",
    "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.edgecolor": "#c2c2c2", "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.axisbelow": True,
    "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left",
    "legend.frameon": False, "figure.dpi": 100, "lines.linewidth": 2})
# fixed colour per entity (categorical order of the dataviz palette)
MODELS = ["touch", "through", "queue-behind", "queue-proportional", "l2-uniform", "l2-prob", "l2-age", "l3"]
PAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
MCOL = dict(zip(MODELS, PAL))
PCOL = {"6E": "#257de0", "6J": "#f47230"}
def norm(m): return "l2-age" if str(m).startswith("l2-age") else m
def save(fig, name):
    fig.savefig(FIG / name, dpi=150, bbox_inches="tight"); plt.show()
def shade(ax, rec):
    """Shade train / validation / test date ranges; rec has columns date (datetime) and split."""
    for (s, a) in zip(["train", "validation", "test"], [0.0, 0.07, 0.14]):
        d = rec.loc[rec.split == s, "date"]
        if len(d):
            ax.axvspan(d.min(), d.max(), color="#666666", alpha=a, lw=0)
            ax.text(d.min() + (d.max() - d.min()) / 2, 1.01, s, transform=ax.get_xaxis_transform(),
                    ha="center", va="bottom", fontsize=8, color=INK2)
'''

def run(name, cells):
    nb = new_notebook(cells=[code(SETUP) if c == "SETUP" else c for c in cells])
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    path = HERE / name
    nbformat.write(nb, path)
    subprocess.run(["jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace", str(path)],
                   check=True, cwd=HERE)

# ---------------------------------------------------------------- 01
run("01_data_and_reconstruction.ipynb", [
md("# 01 Data and book reconstruction\nWhat data was replayed, and whether the order-by-order book rebuilt from CME MBO data agrees with the exchange. Everything here reads the per-day result files in `results/l3/`."),
"SETUP",
md("## Sample: days and contracts\nThe study window is 12:00 to 20:00 UTC (`window == 'main'`). Splits: train is January 2024, validation February to March, test July to August. The table counts days per product and split and lists the front contracts used."),
code('''rec = pd.read_csv(RES / "reconstruction.csv", parse_dates=["date"])
print("windows in file:", rec.window.value_counts().to_dict())
main = rec[rec.window == "main"].copy()
print(main.groupby(["product", "split"]).date.agg(days="count", first="min", last="max").to_string())
print()
print(main.groupby(["product", "contract"]).date.agg(days="count", first="min", last="max").to_string())
print("\\nNaN counts in main window:", main.isna().sum()[lambda s: s > 0].to_dict())
print(main[main.fill_head_share.isna()][["date", "product", "fills", "fill_head", "fill_not_head"]].to_string())'''),
md("## Reconstruction summary\nOne row per product and split (and the totals), from `tables/reconstruction_summary.csv`. `head_share` is the share of passive fills where the filled order was at the front of its reconstructed FIFO queue."),
code('''summ = pd.read_csv(TAB / "reconstruction_summary.csv")
show = ["product", "split", "days", "records", "fills", "passive_fills", "head_share", "aggressor_modify_share",
        "exceeds_visible_share", "crossed_share", "records_per_second", "tob_identical_all", "trades_identical_all"]
summ[show].style.format({"records": "{:,.0f}", "fills": "{:,.0f}", "passive_fills": "{:,.0f}", "head_share": "{:.3f}",
    "aggressor_modify_share": "{:.4f}", "exceeds_visible_share": "{:.4f}", "crossed_share": "{:.6f}", "records_per_second": "{:,.0f}"})'''),
md("## Share of passive fills at the head of the queue, per day\nEach point is one day. If the reconstructed queue is right and matching is FIFO, almost every passive fill hits the front order. Shading marks the train, validation and test periods. Read the level and any days that dip."),
code('''main["head_share_day"] = main.fill_head / (main.fill_head + main.fill_not_head)
fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True, sharey=True)
for ax, p in zip(axes, ["6E", "6J"]):
    d = main[main["product"] == p].sort_values("date")
    shade(ax, d)
    ax.plot(d.date, d.head_share_day, color=PCOL[p], marker="o", ms=3, lw=1.2)
    ax.set_title(p, loc="left", pad=14); ax.set_ylabel("share at head")
axes[1].set_xlabel("date")
fig.suptitle("Passive fills at the head of the reconstructed FIFO queue", x=0.01, ha="left", fontweight="bold")
fig.tight_layout(); save(fig, "01_head_share.png")
print(main.groupby("product").head_share_day.describe().round(3).to_string())'''),
md("## What happened to the order ahead of a non-head fill\nFor each fill that was not at the head, the first order ahead of it is followed afterwards. Totals over all days, by product. Bars show counts; the exact values are printed below the plot."),
code('''cols = ["blocker_cancel_same_ts", "blocker_cancel_later", "blocker_fill_later", "blocker_modify_later"]
tot = main.groupby("product")[cols].sum()
print(tot.to_string())
fig, ax = plt.subplots(figsize=(8, 3.8))
w = 0.38
for i, p in enumerate(["6E", "6J"]):
    x = np.arange(len(cols)) + (i - 0.5) * w
    ax.bar(x, tot.loc[p], w * 0.9, color=PCOL[p], label=p)
    for xi, v in zip(x, tot.loc[p]): ax.text(xi, v, f"{v:,.0f}", ha="center", va="bottom", fontsize=8, color=INK2)
ax.set_xticks(range(len(cols))); ax.set_xticklabels([c.replace("blocker_", "").replace("_", " ") for c in cols])
ax.set_ylabel("non-head fills"); ax.legend(title="product")
ax.set_title("Blocker behaviour after a non-head fill")
fig.tight_layout(); save(fig, "01_blockers.png")'''),
md("## Aggressor fills of modified orders\nSome `F` (fill) records are not passive fills: an order modified across the spread trades as the aggressor. This is their share of all `F` records per day (`fill_aggressor_modify / fills`). They are excluded from the queue tests."),
code('''main["agg_share"] = main.fill_aggressor_modify / main.fills
fig, ax = plt.subplots(figsize=(10, 3.8))
shade(ax, main)
for p in ["6E", "6J"]:
    d = main[main["product"] == p].sort_values("date")
    ax.plot(d.date, d.agg_share, color=PCOL[p], marker="o", ms=3, lw=1.2, label=p)
ax.set_ylabel("share of F records"); ax.legend(title="product", loc="upper right", bbox_to_anchor=(1, 0.93))
ax.set_title("Aggressor fills of modified orders", pad=14)
fig.tight_layout(); save(fig, "01_aggressor_modify.png")
print(main.groupby("product").agg_share.describe().round(4).to_string())'''),
md("## Consistency with the published L1 feed\nThe L1 feed (best quotes and trades) rebuilt from the L3 book should equal the published feed on every day. Counts of days where it does not:"),
code('''for p, g in main.groupby("product"):
    print(p, "days:", len(g), "| tob not identical:", int((~g.tob_identical.astype(bool)).sum()),
          "| trades not identical:", int((~g.trades_identical.astype(bool)).sum()))
print("all true:", bool(main.tob_identical.astype(bool).all() and main.trades_identical.astype(bool).all()))'''),
md("## Replay throughput\nRecords replayed divided by the wall-clock seconds of the replay, per day (one run per day, so it is noisy for short days)."),
code('''main["rps"] = (main.records / main.seconds).replace(np.inf, np.nan)
print("days with zero seconds (throughput undefined):", main.loc[main.rps.isna(), ["date", "product", "records", "seconds"]].values.tolist())
fig, ax = plt.subplots(figsize=(10, 3.8))
shade(ax, main)
for p in ["6E", "6J"]:
    d = main[main["product"] == p].sort_values("date")
    ax.plot(d.date, d.rps / 1e6, color=PCOL[p], marker="o", ms=3, lw=1.2, label=p)
ax.set_ylabel("million records / second"); ax.legend(title="product", loc="upper right", bbox_to_anchor=(1, 0.93))
ax.set_title("Replay throughput", pad=14)
fig.tight_layout(); save(fig, "01_throughput.png")
print(main.groupby("product").rps.describe().round(0).to_string())'''),
])

# ---------------------------------------------------------------- 02
run("02_microstructure_and_queues.ipynb", [
md("# 02 Microstructure and queues\nWhere cancellations happen in the queue, what the displayed book looked like in two 10-minute slices, and how our hypothetical 1-contract quotes sit in the queue under each fill model. The slices are 6EH4 on 2024-01-10 14:00-14:10 UTC and 6JU4 on 2024-08-05 13:25-13:35 UTC (open loop, join-the-best quotes). Only aggregates and plots are shown from the event data."),
"SETUP",
md("## Where in the queue do cancellations come from?\nFor cancelled size at the best price, the curve shows the share that sat in the front fraction z of the queue (front = 0, back = 1). The dashed diagonal is what cancellations spread evenly over the queue would give. A curve below the diagonal means cancellations come mostly from the back, so an order at the front moves up less than an even-spread model assumes."),
code('''fig, ax = plt.subplots(figsize=(5.5, 5))
ax.plot([0, 1], [0, 1], ls="--", color="#999999", lw=1.5, label="uniform")
for p in ["6E", "6J"]:
    c = pd.read_csv(RES / f"cancel_position_{p.lower()}.csv")
    ax.plot(np.r_[0, c.z_hi], np.r_[0, c.cdf], color=PCOL[p], label=p)
    print(p, "cdf at z=0.5:", round(float(np.interp(0.5, c.z_hi, c.cdf)), 3))
ax.set_xlabel("position in queue z (0 = front, 1 = back)"); ax.set_ylabel("share of cancelled size at or in front of z")
ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.set_aspect("equal"); ax.legend()
ax.set_title("Cancel position (train, January)")
fig.tight_layout(); save(fig, "02_cancel_position_cdf.png")
cnt = pd.read_csv(RES / "cancel_position_counts.csv")
print("counts rows:", len(cnt), "| splits:", cnt.split.unique().tolist(), "| cancels counted per product:",
      cnt.groupby("product")[[c for c in cnt.columns if c.startswith("b")]].sum().sum(axis=1).to_dict())'''),
md("## Order book depth\nColour is the displayed size at each price (five levels per side, last value in each second); white means no displayed level in the top five. The line is the mid price. Prices are in ticks. Read how deep the book is, how the touch moves, and how the spread differs between the two products."),
code('''SL = {"6EH4": ("20240110", "open"), "6JU4": ("20240805", "open")}
def load(contract, model, loop=None):
    day, lp = SL[contract]
    return pd.read_parquet(LAB / f"{contract}_{day}_{lp}_{model}.parquet")
fig, axes = plt.subplots(2, 1, figsize=(10, 7))
for ax, c in zip(axes, SL):
    d = load(c, "l3")
    t = ((d.ts_ns - d.ts_ns.iloc[0]) // 10**9).astype(int)
    n = t.max() + 1
    last = d.groupby(t).last().reindex(range(n)).ffill()
    lo, hi = int(np.floor(d.mid.min())) - 4, int(np.ceil(d.mid.max())) + 4
    grid = np.full((hi - lo + 1, n), np.nan)
    for side in ["bid", "ask"]:
        for k in range(1, 6):
            px, sz = last[f"{side}{k}_px"].to_numpy(), last[f"{side}{k}_sz"].to_numpy()
            ok = (px >= lo) & (px <= hi) & (sz > 0)
            grid[(px - lo)[ok].astype(int), np.where(ok)[0]] = sz[ok]
    pm = ax.pcolormesh(np.arange(n + 1) / 60, np.arange(lo, hi + 2) - 0.5, grid, cmap="Blues",
                       vmin=0, vmax=np.nanpercentile(grid, 98))
    ax.plot((np.arange(n) + 0.5) / 60, last.mid, color="#ec4647", lw=1.5, label="mid")
    ax.set_ylim(lo - 0.5, hi + 0.5); ax.set_title(c); ax.set_ylabel("price (ticks)"); ax.grid(False)
    fig.colorbar(pm, ax=ax, label="displayed size (contracts)", pad=0.01)
    ax.legend(loc="upper right")
    print(c, "events:", len(d), "| median spread (ticks):", float((d.ask1_px - d.bid1_px).median()),
          "| median best bid size:", float(d.bid1_sz.median()))
axes[1].set_xlabel("minutes from slice start")
fig.tight_layout(); save(fig, "02_depth_heatmap.png")'''),
md("## Our hypothetical quotes in the L3 queue\nFor the L3 model: contracts ahead of our bid and ask (blue) and behind (orange), through the slice. Our quote has size 1, so `qbid_left` never goes below 1; a fill is therefore taken from the change in `inventory` (up = bid filled, down = ask filled) and marked on the line. A drop in `ahead` without a fill is a cancellation in front of us; a jump up is a re-quote at a new price."),
code('''def fills(d):
    inv = d.inventory.diff()
    return inv > 0, inv < 0          # bid fills, ask fills
for c in SL:
    d = load(c, "l3"); t = (d.ts_ns - d.ts_ns.iloc[0]) / 6e10
    print(c, "qbid_left values:", sorted(d.qbid_left.dropna().unique().tolist()),
          "| bid fills:", int(fills(d)[0].sum()), "| ask fills:", int(fills(d)[1].sum()))
    fig, axes = plt.subplots(2, 1, figsize=(10, 6), sharex=True)
    for ax, side, f in zip(axes, ["qbid", "qask"], fills(d)):
        ahead, behind = d[f"{side}_ahead"], d[f"{side}_behind"]
        ax.step(t, ahead, where="post", color="#257de0", lw=1.3, label="ahead")
        ax.step(t, behind, where="post", color="#f47230", lw=1.3, label="behind")
        prev = ahead.ffill().shift(1)
        ax.scatter(t[f], prev[f], s=40, color="#191919", zorder=3, edgecolor="white", label="fill")
        ax.set_ylabel("contracts"); ax.set_title(("bid" if side == "qbid" else "ask") + f" ({c}, L3)")
        ax.legend(ncol=3, loc="upper right")
    axes[1].set_xlabel("minutes from slice start")
    fig.tight_layout(); save(fig, f"02_queue_evolution_{c.lower()}.png")'''),
md("## Queue ahead of our bid under each model\nThe same quote rule is run through each fill model, so models differ in where they think we are in the queue. Touch and through do not track a queue and show nothing. Queue-behind never lets cancellations move us up, so it stays above the others; L3 is the exact queue."),
code('''names = {"6EH4": ["touch", "through", "queue-behind", "queue-proportional", "l2-age4096", "l3"],
         "6JU4": ["touch", "through", "queue-behind", "queue-proportional", "l2-age32", "l3"]}
fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=False)
for ax, c in zip(axes, SL):
    for m in names[c]:
        d = load(c, m); t = (d.ts_ns - d.ts_ns.iloc[0]) / 6e10
        a = d.qbid_ahead
        if a.notna().sum() == 0:
            print(c, m, ": no queue tracked (qbid_ahead all NaN)"); continue
        mk = norm(d.model.iloc[0])
        ax.step(t, a, where="post", color=MCOL[mk], lw=1.4 if mk != "l3" else 2.2, label=mk, alpha=0.9)
    ax.set_title(c + " (bid side)"); ax.set_ylabel("contracts ahead"); ax.legend(ncol=4, loc="upper right")
axes[1].set_xlabel("minutes from slice start")
fig.tight_layout(); save(fig, "02_queue_ahead_by_model.png")'''),
])

# ---------------------------------------------------------------- 03
run("03_execution_models.ipynb", [
md("# 03 Execution models\nHow far each fill model is from what really happened (the shadow test on real orders) and from the L3 model (the open-loop test on identical hypothetical orders). Models: touch, through, queue-behind, queue-proportional, l2-uniform, l2-prob, l2-age and l3."),
"SETUP",
md("## Shadow test: real orders copied into each model\nEvery tenth real order that joined the best price is copied into each model. *Missed* = the order really filled, the model says no. *False* = the model fills an order that really did not (share of unfilled orders). Top row: all days; bottom row: test set (July-August) only."),
code('''sh = pd.read_csv(TAB / "shadow_by_model.csv")
print("splits:", sh.split.unique().tolist(), "| NaN columns:", sh.isna().sum()[lambda s: s > 0].to_dict())
def grouped(ax, df, col, scale=1.0, zero=None):
    x = np.arange(len(MODELS)); w = 0.38
    for i, p in enumerate(["6E", "6J"]):
        v = df[df["product"] == p].set_index("model").reindex(MODELS)[col] * scale
        ax.bar(x + (i - 0.5) * w, v, w * 0.9, color=PCOL[p], label=p)
    ax.set_xticks(x); ax.set_xticklabels(MODELS, rotation=45, ha="right")
    if zero is not None: ax.axhline(zero, color=INK2, lw=1)
sh["model"] = sh.model.map(norm)
fig, axes = plt.subplots(2, 2, figsize=(11, 7), sharex=True)
for r, s in enumerate(["all", "test"]):
    d = sh[sh.split == s]
    grouped(axes[r, 0], d, "miss_rate", 100); axes[r, 0].set_title(f"missed real fills ({s})"); axes[r, 0].set_ylabel("% of real fills")
    grouped(axes[r, 1], d, "false_rate", 100); axes[r, 1].set_title(f"false fills ({s})"); axes[r, 1].set_ylabel("% of unfilled orders")
axes[0, 0].legend(title="product")
fig.tight_layout(); save(fig, "03_shadow_miss_false.png")
print((sh[sh.split.isin(["all", "test"])].pivot_table(index="model", columns=["split", "product"], values=["miss_rate", "false_rate"]) * 100).reindex(MODELS).round(2).to_string())'''),
md("## Filled quantity and queue-ahead error\nLeft: filled size in the model divided by real filled size (1 = right, dashed line). Middle and right: error of the queue-ahead estimate, in contracts, measured at prints at the order's price. Bias above 0 means the model thinks more is ahead than really is; below 0 means too little. Touch and through track no queue and have no bar."),
code('''fig, axes = plt.subplots(2, 3, figsize=(13, 7), sharex=True)
for r, s in enumerate(["all", "test"]):
    d = sh[sh.split == s]
    grouped(axes[r, 0], d, "qty_ratio"); axes[r, 0].axhline(1, color=INK2, ls="--", lw=1); axes[r, 0].set_title(f"filled size vs real ({s})"); axes[r, 0].set_ylabel("model / real")
    grouped(axes[r, 1], d, "ahead_mae"); axes[r, 1].set_title(f"queue-ahead MAE ({s})"); axes[r, 1].set_ylabel("contracts")
    grouped(axes[r, 2], d, "ahead_bias", zero=0); axes[r, 2].set_title(f"queue-ahead bias ({s})"); axes[r, 2].set_ylabel("contracts")
axes[0, 0].legend(title="product")
fig.tight_layout(); save(fig, "03_shadow_qty_ahead.png")'''),
md("## Open loop: identical hypothetical orders in every model\nThe same join-the-best quotes are given to every model; L3 is the reference. Config h0.5 joins the best price, h1.5 sits one tick behind it. Panels: orders filled relative to L3 (1 = same as L3), false fills and missed fills as a share of L3 filled orders.\n\n**Note:** for config h1.5 the `ahead_mae` and `ahead_bias` of queue-behind and queue-proportional hold a placeholder value (of the order of 1e18) and are invalid. They are blanked in the code and not plotted anywhere."),
code('''ol = pd.read_csv(TAB / "open_loop_by_model.csv")
ol["model"] = ol.model.map(norm)
bad = ol[(ol.ahead_mae.abs() > 1e6) | (ol.ahead_bias.abs() > 1e6)]
print("placeholder ahead values blanked for:", bad[["config", "product", "model"]].values.tolist())
ol.loc[bad.index, ["ahead_mae", "ahead_bias"]] = np.nan
l3 = ol[ol.model == "l3"].set_index(["config", "product"]).orders_filled
ol["false_share"] = ol.false_fills / [l3[(c, p)] for c, p in zip(ol.config, ol["product"])]
ol["missed_share"] = ol.missed / [l3[(c, p)] for c, p in zip(ol.config, ol["product"])]
fig, axes = plt.subplots(2, 3, figsize=(13, 7), sharex=True)
for r, cfg in enumerate(["h0.5", "h1.5"]):
    d = ol[ol.config == cfg]
    grouped(axes[r, 0], d, "fills_vs_l3"); axes[r, 0].axhline(1, color=INK2, ls="--", lw=1); axes[r, 0].set_title(f"orders filled vs L3 ({cfg})")
    grouped(axes[r, 1], d, "false_share", 100); axes[r, 1].set_title(f"false fills vs L3 ({cfg})"); axes[r, 1].set_ylabel("% of L3 filled orders")
    grouped(axes[r, 2], d, "missed_share", 100); axes[r, 2].set_title(f"missed fills vs L3 ({cfg})"); axes[r, 2].set_ylabel("% of L3 filled orders")
axes[0, 0].legend(title="product")
fig.tight_layout(); save(fig, "03_open_loop_vs_l3.png")
print(ol.pivot_table(index="model", columns=["config", "product"], values=["fills_vs_l3", "false_share", "missed_share"]).reindex(MODELS).round(3).to_string())'''),
md("## Open loop: queue-ahead error of the hypothetical quotes\nSame idea as the shadow test, for the hypothetical quotes. The invalid h1.5 values noted above are left out, so those bars are missing on purpose."),
code('''fig, axes = plt.subplots(2, 2, figsize=(11, 7), sharex=True)
for r, cfg in enumerate(["h0.5", "h1.5"]):
    d = ol[ol.config == cfg]
    grouped(axes[r, 0], d, "ahead_mae"); axes[r, 0].set_title(f"queue-ahead MAE ({cfg})"); axes[r, 0].set_ylabel("contracts")
    grouped(axes[r, 1], d, "ahead_bias", zero=0); axes[r, 1].set_title(f"queue-ahead bias ({cfg})"); axes[r, 1].set_ylabel("contracts")
axes[0, 0].legend(title="product")
fig.tight_layout(); save(fig, "03_open_loop_ahead.png")'''),
])

# ---------------------------------------------------------------- 04
run("04_adverse_selection_and_latency.ipynb", [
md("# 04 Adverse selection and latency\nMarkout is the move of the mid after a fill, in ticks per contract, signed so that a negative number is a loss to us (the price moved against the fill). It measures adverse selection."),
"SETUP",
md("## Markout curves by model\nMarkout at 100 ms, 1 s, 5 s and 30 s after the fill, per model, for h0.5 (join the best) and h1.5 (one tick behind). The horizontal line is zero. A join quote starts at +0.5 tick against the mid, so a markout near zero or above means the fill earned roughly the half-spread. Models that fill more of the bad (fast-moving) orders show lower markouts."),
code('''ol = pd.read_csv(TAB / "open_loop_by_model.csv"); ol["model"] = ol.model.map(norm)
H = ["markout_100ms_ticks", "markout_1s_ticks", "markout_5s_ticks", "markout_30s_ticks"]; HL = ["100 ms", "1 s", "5 s", "30 s"]
fig, axes = plt.subplots(2, 2, figsize=(11, 7), sharex=True)
for r, cfg in enumerate(["h0.5", "h1.5"]):
    for c, p in enumerate(["6E", "6J"]):
        ax = axes[r, c]
        for m in MODELS:
            d = ol[(ol.config == cfg) & (ol["product"] == p) & (ol.model == m)]
            ax.plot(HL, d[H].iloc[0], color=MCOL[m], marker="o", ms=5, lw=2.2 if m == "l3" else 1.5, label=m)
        ax.axhline(0, color=INK, lw=1); ax.set_title(f"{p}, {cfg}"); ax.set_ylabel("ticks per contract")
axes[0, 0].legend(ncol=2, fontsize=8)
axes[1, 0].set_xlabel("time after fill"); axes[1, 1].set_xlabel("time after fill")
fig.tight_layout(); save(fig, "04_markout_curves.png")
print(ol[ol.model == "l3"][["config", "product"] + H].round(3).to_string(index=False))'''),
md("## L3 markout by day\nOne point per day for the L3 model with config h0.5, averaged over fills (each day weighted by its `markout_n` when pooling contracts). Shading marks train, validation and test. Read whether adverse selection is stable across days and whether the test period (which includes the 5 August yen-carry unwind) stands out."),
code('''q = pd.read_csv(RES / "quote_open.csv", parse_dates=["date"])
q = q[(q.model == "l3") & (q.config == "h0.5")]
print("NaN markout rows:", int(q[H[0]].isna().sum()), "of", len(q), "| rows with markout_n == 0:", int((q.markout_n == 0).sum()))
def wavg(g):
    w = g.markout_n.where(g[H[0]].notna(), 0)
    return pd.Series({h: np.average(g[h].fillna(0), weights=w) if w.sum() > 0 else np.nan for h in H})
day = q.groupby(["product", "date", "split"]).apply(wavg, include_groups=False).reset_index()
fig, axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
for ax, p in zip(axes, ["6E", "6J"]):
    d = day[day["product"] == p].sort_values("date")
    shade(ax, d)
    for h, l, col in zip(H, HL, ["#257de0", "#f47230", "#00b894", "#f2a600"]):
        ax.plot(d.date, d[h], color=col, marker="o", ms=3, lw=1.2, label=l)
    ax.axhline(0, color=INK, lw=1); ax.set_ylabel("ticks per contract"); ax.set_title(f"{p}, L3, h0.5", pad=14)
axes[0].legend(ncol=4, loc="lower left", fontsize=8)
fig.tight_layout(); save(fig, "04_markout_by_day.png")
print(day.groupby(["product", "split"])[H].mean().round(3).to_string())'''),
md("## Latency sensitivity\nFill share (orders filled / orders) and the 100 ms and 1 s markouts against order-entry latency (log axis; cancel latency moves with it). Solid lines: no extra feed delay; dashed: 1 ms extra feed delay. Slower entry joins the queue later, so fill share and markout change; read the gap between solid and dashed for the effect of a delayed feed."),
code('''lat = pd.read_csv(TAB / "latency.csv"); lat["model"] = lat.model.map(norm)
print("entry_ns:", sorted(lat.entry_ns.unique()), "| feed_ns:", sorted(lat.feed_ns.unique()), "| models:", sorted(lat.model.unique()))
print("NaN:", lat.isna().sum()[lambda s: s > 0].to_dict())
mets = [("fill_share", "fill share"), ("markout_100ms_ticks", "markout 100 ms (ticks)"), ("markout_1s_ticks", "markout 1 s (ticks)")]
fig, axes = plt.subplots(2, 3, figsize=(13, 7), sharex=True)
for r, p in enumerate(["6E", "6J"]):
    for c, (col, lab) in enumerate(mets):
        ax = axes[r, c]
        for m in [m for m in MODELS if m in lat.model.unique()]:
            for fd, ls in [(0, "-"), (lat.feed_ns.max(), "--")]:
                d = lat[(lat["product"] == p) & (lat.model == m) & (lat.feed_ns == fd)].sort_values("entry_ns")
                ax.plot(d.entry_ns / 1e3, d[col], color=MCOL[m], ls=ls, marker="o", ms=4, lw=1.6)
        ax.set_xscale("log"); ax.set_title(f"{p}: {lab}"); ax.set_ylabel(lab)
        if col != "fill_share": ax.axhline(0, color=INK, lw=1)
        if r == 1: ax.set_xlabel("order-entry latency (microseconds, log)")
from matplotlib.lines import Line2D
hs = [Line2D([], [], color=MCOL[m], lw=2, label=m) for m in MODELS if m in lat.model.unique()]
hs += [Line2D([], [], color=INK2, ls="-", label="feed delay 0"), Line2D([], [], color=INK2, ls="--", label=f"feed delay {lat.feed_ns.max()/1e6:g} ms")]
axes[0, 0].legend(handles=hs, fontsize=8)
fig.tight_layout(); save(fig, "04_latency_sensitivity.png")'''),
])
