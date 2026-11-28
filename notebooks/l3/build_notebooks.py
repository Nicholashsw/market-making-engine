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
md("## Shadow test: real orders copied into each model\nEvery tenth real order that joined the best price is copied into each model. *Missed* = the order really filled, the model says no. *False* = the model fills an order that really did not (share of unfilled orders). Top row: all days; bottom row: test set (July-August) only.\n\n**L3 in this test cannot miss:** its copy sits directly in front of the real order, so the real order's own fill always fills it. Its false fills only count the FIFO exceptions (same-event cancels). The evidence for L3 is the head-of-queue test in notebook 01, not this chart."),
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
md("## Open loop: identical hypothetical orders in every model\nThe same join-the-best quotes are given to every model; L3 is the reference (justified by the head-of-queue test in notebook 01, not by the shadow test). Config h0.5 joins the best price, h1.5 sits one tick behind it. Panels: orders filled relative to L3 (1 = same as L3), false fills and missed fills as a share of L3 filled orders.\n\n**Note:** an earlier run stored a placeholder (about 1e18) for the queue-ahead error of the two queue rules at h1.5 when their position was unknown; the code below checks that none is left."),
code('''ol = pd.read_csv(TAB / "open_loop_by_model.csv")
ol["model"] = ol.model.map(norm)
bad = ol[(ol.ahead_mae.abs() > 1e6) | (ol.ahead_bias.abs() > 1e6)]
print("rows with placeholder ahead values (abs > 1e6):", len(bad), bad[["config", "product", "model"]].values.tolist())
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

# ---------------------------------------------------------------- 05
run("05_strategies_and_costs.ipynb", [
md("# 05 Strategies and costs\nClosed-loop quoting: 1 contract per quote, position limit 10, fills feed back into inventory and quotes. One configuration per family was chosen on the train split under L3 and member fees (`closed_selected.csv`); validation and test were not used to choose. Config c12 (family `replication`) is the old study's quoting re-run and is never a candidate. Fee scenarios: gross (none), exchange member, exchange non-member, all-in retail (`FEES.md`)."),
"SETUP",
code('''from IPython.display import display
ccfg = pd.read_csv(TAB / "closed_by_config.csv"); csel = pd.read_csv(TAB / "closed_selected.csv"); cday = pd.read_csv(TAB / "closed_daily.csv", parse_dates=["date"])
for d in (ccfg, csel, cday): d["model"] = d.model.map(norm)
SC = ["gross", "exchange_member", "exchange_nonmember", "all_in_retail"]
SCOL = dict(zip(SC, ["#257de0", "#f47230", "#00b894", "#f2a600"]))
FAM = ["fixed", "inventory", "micro", "queue"]; FCOL = dict(zip(FAM, ["#257de0", "#f47230", "#00b894", "#ee7fac"]))
SPL = ["train", "validation", "test"]
fees = pd.read_csv(RES / "fees.csv").groupby("scenario").usd_per_contract_per_side.sum()
print("per-side costs (USD):", fees[["exchange_member", "exchange_nonmember", "all_in_retail"]].round(3).to_dict())
print("selected configs:", csel[csel.model == "l3"][["family", "product", "config"]].drop_duplicates().values.tolist())
print("Bonferroni line in file:", csel.bonferroni_line.unique().tolist(), "| 0.05/8 =", 0.05 / 8)
print("NaN counts in closed_by_config:", ccfg.isna().sum()[lambda s: s > 0].to_dict())'''),
md("## (a) Selected configuration per family, by fee scenario and split (L3)\nMean daily P&L in US dollars per scenario with the t-statistic and p-value (member fees) against the Bonferroni line (0.05 divided by 8 tests). In the chart, bars are the mean and whiskers are the mean plus or minus 1.96 standard errors, where the standard error is mean / t. Whiskers that cross zero mean the result cannot be told from zero."),
code('''l3s = csel[(csel.model == "l3") & csel.split.isin(SPL)].copy()
l3s["clears_bonferroni"] = l3s.p_exchange_member < l3s.bonferroni_line
cols = ["family", "product", "config", "split", "days", "contracts_per_day"] + [f"mean_{s}_usd" for s in SC] + ["t_exchange_member", "p_exchange_member", "bonferroni_line", "clears_bonferroni"]
l3s["_o"] = l3s.split.map({s: i for i, s in enumerate(SPL)})
display(l3s.sort_values(["product", "family", "_o"])[cols].round(3).reset_index(drop=True))
def se(mean, t): return np.where((t == 0) | t.isna(), np.nan, np.abs(mean / t))
fig, axes = plt.subplots(2, 3, figsize=(15, 8), sharex=True)
for r, p in enumerate(["6E", "6J"]):
    for c, sp in enumerate(SPL):
        ax = axes[r, c]; d = l3s[(l3s["product"] == p) & (l3s.split == sp)].set_index("family").reindex(FAM)
        for i, s in enumerate(SC):
            x = np.arange(len(FAM)) + (i - 1.5) * 0.2
            ax.bar(x, d[f"mean_{s}_usd"], 0.18, color=SCOL[s], label=s.replace("_", " "),
                   yerr=1.96 * se(d[f"mean_{s}_usd"], d[f"t_{s}"]), error_kw={"ecolor": INK2, "lw": 1, "capsize": 2})
        ax.axhline(0, color=INK, lw=1); ax.set_xticks(range(len(FAM))); ax.set_xticklabels(FAM)
        ax.set_title(f"{p}, {sp}"); ax.set_ylabel("USD per day")
axes[0, 0].legend(fontsize=8)
fig.tight_layout(); save(fig, "05_selected_pnl_by_fee.png")'''),
md("## (b) Cumulative daily P&L after member fees (L3, selected configs)\nCumulative sum of daily P&L over trading days (day number, so the gap between spring and summer is not drawn). Shading marks train, validation and test."),
code('''sel_map = csel[csel.model == "l3"][["family", "product", "config"]].drop_duplicates()
fig, axes = plt.subplots(2, 1, figsize=(10, 7))
for ax, p in zip(axes, ["6E", "6J"]):
    first = True
    for fam in FAM:
        cfg = sel_map[(sel_map["product"] == p) & (sel_map.family == fam)].config.iloc[0]
        d = cday[(cday["product"] == p) & (cday.config == cfg) & (cday.model == "l3")].sort_values("date").reset_index(drop=True)
        if first:
            shade(ax, pd.DataFrame({"date": d.index, "split": d.split})); first = False
        ax.plot(d.index, d.net_exchange_member_usd.cumsum(), color=FCOL[fam], label=f"{fam} ({cfg})")
    ax.axhline(0, color=INK, lw=1); ax.set_title(p, pad=14); ax.set_ylabel("cumulative USD"); ax.legend(fontsize=8, loc="lower left")
axes[1].set_xlabel("trading day")
fig.tight_layout(); save(fig, "05_cumulative_pnl.png")
print(cday[cday.model == "l3"].groupby("product").date.nunique().to_dict(), "trading days per product")'''),
md("## (c) Drawdown and inventory per family\nMean absolute inventory (contracts) and maximum drawdown (US dollars) for the selected configs under L3, over all days. The position limit is 10 contracts, so inventory near the limit means the quoter is often stuck with a position. The table gives the same by split."),
code('''ins = csel[(csel.model == "l3") & (csel.split == "all")].set_index(["product", "family"])
display(csel[(csel.model == "l3") & csel.split.isin(SPL)].pivot_table(index=["product", "family"], columns="split", values=["inv_mean_abs", "max_dd_usd"])[["inv_mean_abs", "max_dd_usd"]].round(2))
fig, axes = plt.subplots(1, 2, figsize=(11, 4))
for ax, col, lab in zip(axes, ["inv_mean_abs", "max_dd_usd"], ["mean |inventory| (contracts)", "max drawdown (USD)"]):
    for i, p in enumerate(["6E", "6J"]):
        ax.bar(np.arange(4) + (i - 0.5) * 0.38, [ins.loc[(p, f), col] for f in FAM], 0.36, color=PCOL[p], label=p)
    ax.set_xticks(range(4)); ax.set_xticklabels(FAM); ax.set_ylabel(lab); ax.set_title(lab)
axes[0].legend(title="product")
fig.tight_layout(); save(fig, "05_drawdown_inventory.png")'''),
md("## (d) Break-even cost per side, by config (L3, train)\nThe fee per contract per side at which the config's P&L on train would be zero (gross P&L divided by contracts). Bars below zero lose before any fee. Dashed lines are the member and retail per-side costs. The axis is symmetric-log (linear between -1 and 1). Config c12 (replication) is left out."),
code('''from matplotlib.patches import Patch
be = ccfg[(ccfg.model == "l3") & (ccfg.split == "train") & (ccfg.config != "c12")]
fig, axes = plt.subplots(1, 2, figsize=(13, 4.5), sharey=True)
for ax, p in zip(axes, ["6E", "6J"]):
    d = be[be["product"] == p].sort_values("config")
    ax.bar(d.config, d.breakeven_usd_per_side, color=[FCOL[f] for f in d.family])
    ax.axhline(fees["exchange_member"], color=INK, ls="--", lw=1.2)
    ax.axhline(fees["all_in_retail"], color=INK2, ls=":", lw=1.5)
    ax.axhline(0, color=INK, lw=1); ax.set_yscale("symlog", linthresh=1); ax.set_title(f"{p} break-even per side"); ax.set_xlabel("config")
axes[0].set_ylabel("USD per contract per side")
axes[0].legend(handles=[plt.Line2D([], [], color=INK, ls="--", label="member fee per side"), plt.Line2D([], [], color=INK2, ls=":", label="retail all-in per side")], fontsize=8)
axes[1].legend(handles=[Patch(color=FCOL[f], label=f) for f in FAM], fontsize=8, title="family")
fig.tight_layout(); save(fig, "05_breakeven.png")
print(be.pivot_table(index=["config", "family"], columns="product", values="breakeven_usd_per_side").round(3).to_string())'''),
md("## (e) Same strategies under different fill models\nThe selected configs run under touch, queue-proportional, l2-age and L3 (all days). Left: mean daily P&L after member fees. Right: contracts filled per day (log axis). A bar that changes sign between models means the fill model decides the answer; config c01 is the case to look at in the printed table."),
code('''M4 = ["touch", "queue-proportional", "l2-age", "l3"]
sm = csel[csel.split == "all"].copy(); sm["cfg"] = sm.family + " " + sm.config
order = sm[sm.model == "l3"].copy(); order["_o"] = order.family.map({f: i for i, f in enumerate(FAM)}); order = order.sort_values("_o")
display(csel[csel.split.isin(["all", "test"])].pivot_table(index=["product", "family", "config"], columns=["split", "model"], values="mean_exchange_member_usd")
        .reindex(columns=pd.MultiIndex.from_product([["all", "test"], M4])).round(1))
fig, axes = plt.subplots(2, 2, figsize=(13, 7.5))
for r, p in enumerate(["6E", "6J"]):
    cfgs = order[order["product"] == p].cfg.tolist()
    for c, (col, lab) in enumerate([("mean_exchange_member_usd", "member-net P&L, USD per day"), ("contracts_per_day", "contracts per day")]):
        ax = axes[r, c]
        for i, m in enumerate(M4):
            d = sm[(sm["product"] == p) & (sm.model == m)].set_index("cfg").reindex(cfgs)
            ax.bar(np.arange(len(cfgs)) + (i - 1.5) * 0.2, d[col], 0.18, color=MCOL[m], label=m)
        ax.set_xticks(range(len(cfgs))); ax.set_xticklabels(cfgs); ax.set_title(f"{p}: {lab}"); ax.set_ylabel(lab)
        if col == "mean_exchange_member_usd": ax.axhline(0, color=INK, lw=1)
        else: ax.set_yscale("log")
axes[0, 0].legend(fontsize=8)
fig.tight_layout(); save(fig, "05_models_on_selected.png")
c01 = csel[csel.config == "c01"]
print("c01 member-net mean per day by model and split:"); print(c01.pivot_table(index=["product", "model"], columns="split", values="mean_exchange_member_usd")[["train", "validation", "test", "all"]].round(1).to_string())'''),
md("## (f) Replication c12 against the old L1 study\nConfig c12 re-runs the old study's quoting (2 ticks from the mid) under each fill model, with member fees and 1 contract. Left and middle: new results per model (all days). Right: the old study's mean daily P&L for its fill rules (touch, through, queue-behind, queue-proportional) with the half-tick mid, for calm, event and stressed days. **Scales differ:** the old study used 10-lot quotes and no fees, so compare signs and the ranking of fill rules, not dollar sizes."),
code('''c12 = ccfg[(ccfg.config == "c12") & (ccfg.split == "all")].set_index(["product", "model"])
print(c12[["contracts_per_day", "mean_gross_usd", "mean_exchange_member_usd", "t_exchange_member", "markout_1s_ticks"]].round(2).to_string())
old = pd.read_csv(ROOT / "results/fx_mm/summary.csv")
old = old[old.group.isin(["calm", "event", "stressed"])]
print("\\nold study, mean daily P&L (USD), by mid convention:")
print(old.pivot_table(index=["product", "fill_rule", "mid"], columns="group", values="mean_pnl_usd")[["calm", "event", "stressed"]].round(0).to_string())
oh = old[old.mid == "half"]; G = ["calm", "event", "stressed"]; OR = ["touch", "through", "queue-behind", "queue-proportional"]
fig, axes = plt.subplots(2, 3, figsize=(15, 7.5))
for r, p in enumerate(["6E", "6J"]):
    for c, (col, lab) in enumerate([("mean_exchange_member_usd", "member-net USD per day"), ("contracts_per_day", "contracts per day")]):
        ax = axes[r, c]; v = [c12.loc[(p, m), col] for m in M4]
        ax.bar(M4, v, color=[MCOL[m] for m in M4]); ax.axhline(0, color=INK, lw=1); ax.set_title(f"{p} c12 new: {lab}"); ax.tick_params(axis="x", rotation=20)
    ax = axes[r, 2]
    for i, g in enumerate(G):
        d = oh[(oh["product"] == p) & (oh.group == g)].set_index("fill_rule").reindex(OR)
        ax.bar(np.arange(4) + (i - 1) * 0.27, d.mean_pnl_usd, 0.25, color=["#257de0", "#f47230", "#00b894"][i], label=g)
    ax.set_xticks(range(4)); ax.set_xticklabels(OR, rotation=20); ax.axhline(0, color=INK, lw=1)
    ax.set_title(f"{p} old study (10 lots, no fees)"); ax.set_ylabel("USD per day")
axes[0, 2].legend(fontsize=8, title="day group")
fig.tight_layout(); save(fig, "05_replication_vs_old.png")'''),
])

# ---------------------------------------------------------------- 06
run("06_conclusions.ipynb", [
md("# 06 Conclusions\nOne short summary per question. Each is a small table printed from the result files, with 6E and 6J side by side, and at most one figure. The reasoning behind each belief is in `docs/RESEARCH_LOG.md`."),
"SETUP",
code('''from IPython.display import display
PR = ["6E", "6J"]
summ = pd.read_csv(TAB / "reconstruction_summary.csv")
sh = pd.read_csv(TAB / "shadow_by_model.csv"); sh["model"] = sh.model.map(norm)
ol = pd.read_csv(TAB / "open_loop_by_model.csv"); ol["model"] = ol.model.map(norm)
lat = pd.read_csv(TAB / "latency.csv"); lat["model"] = lat.model.map(norm)
csel = pd.read_csv(TAB / "closed_selected.csv"); csel["model"] = csel.model.map(norm)
cross = {}'''),
md("## 1. Is the rebuilt order book right?\nShare of passive fills at the head of the FIFO queue, other consistency shares, and whether the L1 feed rebuilt from the book equals the published one. Figure: head share by split."),
code('''r = summ[summ["product"].isin(PR)]
display(r[r.split == "all"].set_index("product")[["days", "records", "passive_fills", "head_share", "aggressor_modify_share", "exceeds_visible_share", "trade_side_none_share", "crossed_share", "records_per_second", "tob_identical_all", "trades_identical_all"]].T)
fig, ax = plt.subplots(figsize=(6.5, 3.8))
for i, p in enumerate(PR):
    d = r[(r["product"] == p) & (r.split != "all")].set_index("split").reindex(["train", "validation", "test"])
    ax.bar(np.arange(3) + (i - 0.5) * 0.38, d.head_share, 0.36, color=PCOL[p], label=p)
ax.set_xticks(range(3)); ax.set_xticklabels(["train", "validation", "test"]); ax.set_ylim(0.8, 1); ax.set_ylabel("share of fills at head"); ax.legend(); ax.set_title("Head-of-queue share by split")
fig.tight_layout(); save(fig, "06_reconstruction.png")
cross["share of fills at head of queue"] = r[r.split == "all"].set_index("product").head_share'''),
md("## 2. How wrong are the fill models?\nAgainst real orders, all days: share of real fills missed, false fills (share of unfilled orders) and filled size relative to real. Figure: missed and false fill rates by model."),
code('''s = sh[sh.split == "all"]
display(s.pivot_table(index="model", columns="product", values=["miss_rate", "false_rate", "qty_ratio"]).reindex(MODELS).round(4))
fig, axes = plt.subplots(1, 2, figsize=(12, 4))
for ax, col, lab in zip(axes, ["miss_rate", "false_rate"], ["missed real fills (%)", "false fills (% of unfilled)"]):
    for i, p in enumerate(PR):
        d = s[s["product"] == p].set_index("model").reindex(MODELS)
        ax.bar(np.arange(len(MODELS)) + (i - 0.5) * 0.38, d[col] * 100, 0.36, color=PCOL[p], label=p)
    ax.set_xticks(range(len(MODELS))); ax.set_xticklabels(MODELS, rotation=45, ha="right"); ax.set_title(lab); ax.set_ylabel("%")
axes[0].legend(title="product")
fig.tight_layout(); save(fig, "06_execution_models.png")
cross["L3 false-fill rate"] = s[s.model == "l3"].set_index("product").false_rate
cross["queue-proportional missed-fill rate"] = s[s.model == "queue-proportional"].set_index("product").miss_rate'''),
md("## 3. How much do fills lose to adverse selection?\nMarkout of the L3 model for join-the-best quotes (config h0.5), ticks per contract, by horizon. Negative means the price moved against the fill. Figure: markout curve by product."),
code('''H = ["markout_100ms_ticks", "markout_1s_ticks", "markout_5s_ticks", "markout_30s_ticks"]; HL = ["100 ms", "1 s", "5 s", "30 s"]
m = ol[(ol.model == "l3") & (ol.config == "h0.5")].set_index("product")
display(m[["orders", "orders_filled"] + H].round(4))
fig, ax = plt.subplots(figsize=(6, 4))
for p in PR: ax.plot(HL, m.loc[p, H].astype(float), color=PCOL[p], marker="o", label=p)
ax.axhline(0, color=INK, lw=1); ax.set_ylabel("ticks per contract"); ax.set_xlabel("time after fill"); ax.legend(); ax.set_title("L3 markout, config h0.5")
fig.tight_layout(); save(fig, "06_adverse_selection.png")
cross["L3 markout at 1 s, h0.5 (ticks)"] = m.markout_1s_ticks'''),
md("## 4. Does latency matter?\nL3 model, no extra feed delay: fill share and markouts against order-entry latency. Figure: fill share against latency."),
code('''l = lat[(lat.model == "l3") & (lat.feed_ns == 0)].copy(); l["entry_us"] = l.entry_ns / 1e3
display(l.pivot_table(index="entry_us", columns="product", values=["fill_share", "markout_100ms_ticks", "markout_1s_ticks"]).round(4))
fig, ax = plt.subplots(figsize=(6, 4))
for p in PR:
    d = l[l["product"] == p].sort_values("entry_us"); ax.plot(d.entry_us, d.fill_share, color=PCOL[p], marker="o", label=p)
ax.set_xscale("log"); ax.set_xlabel("order-entry latency (microseconds)"); ax.set_ylabel("fill share"); ax.legend(); ax.set_title("L3 fill share vs latency")
fig.tight_layout(); save(fig, "06_latency.png")
d = l.pivot_table(index="entry_us", columns="product", values="fill_share").sort_index()
cross["fill share, fastest / slowest entry"] = d.iloc[0] / d.iloc[-1]'''),
md("## 5. Does any strategy make money?\nPre-registered selected configuration per family under L3, test split: mean daily P&L after member fees, t-statistic and p against the Bonferroni line. Figure: mean daily member-net P&L with 95% whiskers (mean / t is the standard error)."),
code('''t = csel[(csel.model == "l3") & (csel.split == "test")].copy()
t["clears_bonferroni"] = t.p_exchange_member < t.bonferroni_line
display(t.set_index(["product", "family"])[["config", "contracts_per_day", "mean_gross_usd", "mean_exchange_member_usd", "t_exchange_member", "p_exchange_member", "bonferroni_line", "clears_bonferroni", "days_pos_exchange_member", "days"]].round(3))
FAM = ["fixed", "inventory", "micro", "queue"]
fig, ax = plt.subplots(figsize=(8, 4))
for i, p in enumerate(PR):
    d = t[t["product"] == p].set_index("family").reindex(FAM)
    e = np.where((d.t_exchange_member == 0) | d.t_exchange_member.isna(), np.nan, np.abs(d.mean_exchange_member_usd / d.t_exchange_member))
    ax.bar(np.arange(4) + (i - 0.5) * 0.38, d.mean_exchange_member_usd, 0.36, color=PCOL[p], label=p, yerr=1.96 * e, error_kw={"ecolor": INK2, "lw": 1, "capsize": 2})
ax.axhline(0, color=INK, lw=1); ax.set_xticks(range(4)); ax.set_xticklabels(FAM); ax.set_ylabel("USD per day"); ax.legend(title="product"); ax.set_title("Test split, L3, member fees")
fig.tight_layout(); save(fig, "06_strategies.png")
cross["best family, member-net USD per day (test)"] = t.groupby("product").mean_exchange_member_usd.max()
cross["families below Bonferroni line (test)"] = t.groupby("product").clears_bonferroni.sum()'''),
md("## 6. 6E against 6J\nThe same headline measures side by side, collected from the cells above."),
code('''display(pd.DataFrame(cross).T[PR].round(4))'''),
md("## Belief updates\nThe beliefs held before the study and what changed are written up one by one in `docs/RESEARCH_LOG.md`, with the test, the result and the remaining uncertainty:\n\n- Entry 1: what the old pipeline kept (order-level information).\n- Entry 2: FIFO matching and its one kind of exception.\n- Entry 3: hidden size (rejected; a probe bug).\n- Entries 4 to 6: the touch rule, more granular data, and carrying an L2 calibration across populations.\n- Entry 7: whether joining the best earns the half-spread.\n- Entry 8: latency.\n- Entry 9: strategy families under realistic execution.\n- Entry 10: costs and break-even.\n- Entry 11: why the original 6E/6J study failed.\n- Entry 12: ES and the next experiment.\n\nThe figures behind them are in notebooks 01 to 05."),
])
