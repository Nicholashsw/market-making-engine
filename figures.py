"""Hero chart: daily P&L vs the market move, published mid vs half-tick mid."""
from pathlib import Path
import numpy as np
import pandas as pd
# --- shared chart style (identical in every repo's figures.py) ---------------------------
# Palette: first three categorical slots of the validated reference palette (pass all-pairs
# CVD checks in light mode). Ink and grid are text tokens, never series colours.
import matplotlib as mpl
import matplotlib.pyplot as plt

SURFACE, INK, INK2, GRID = "#fcfcfb", "#0b0b0b", "#52514e", "#e4e3df"
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"

mpl.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10,
    "axes.titlesize": 11, "axes.titleweight": "regular", "axes.titlelocation": "left",
    "axes.labelsize": 9.5, "axes.labelcolor": INK2, "axes.edgecolor": INK2, "axes.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.facecolor": SURFACE, "figure.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 9, "ytick.labelsize": 9,
    "xtick.major.size": 0, "ytick.major.size": 0, "lines.linewidth": 2,
    "legend.frameon": False, "figure.dpi": 100, "savefig.dpi": 200,
})
FIGSIZE = (7.2, 4.0)   # one hero size for all six projects


def finish(fig, ax, title, subtitle, path):
    """Title (what the chart says) and subtitle (what is plotted, from which file), then save."""
    ax.set_title(title, color=INK, pad=22)
    ax.text(0, 1.02, subtitle, transform=ax.transAxes, color=INK2, fontsize=8.5, va="bottom")
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
# -------------------------------------------------------------------------------------------

ROOT = Path(__file__).parent


def hero():
    fig, host = plt.subplots(figsize=FIGSIZE)
    host.set_axis_off()
    a0 = host.inset_axes([0.09, 0.0, 0.40, 0.90])
    a1 = host.inset_axes([0.57, 0.0, 0.40, 0.90], sharey=a0)
    axes = [a0, a1]
    a1.tick_params(labelleft=False)
    panels = [("multiday_summary.csv", "multiday_by_rule.csv", "Published mid", BLUE),
              ("multiday_summary_halftick_mid.csv", "multiday_by_rule_halftick_mid.csv", "Half-tick mid", ORANGE)]
    for ax, (summ, byrule, name, col) in zip(axes, panels):
        d = pd.read_csv(ROOT / "results" / summ).query("rule == 'touch'")
        r = pd.read_csv(ROOT / "results" / byrule).query("rule == 'touch'").iloc[0]
        x, y = d.es_oc_pts.to_numpy(), d.pnl_usd.to_numpy()
        ax.scatter(x, y, s=22, color=col, edgecolor=SURFACE, linewidth=1, zorder=3)
        xs = np.array([x.min(), x.max()])
        ax.plot(xs, r.intercept_usd + r.slope_usd_per_pt * xs, color=INK2, lw=1.2, zorder=2)
        ax.axhline(0, color=INK2, lw=0.6)
        ax.text(0.03, 0.03, name, transform=ax.transAxes, color=INK, fontsize=10, weight='bold')
        ax.text(0.97, 0.95, f"slope {r.slope_usd_per_pt:,.0f} $/pt\nt = {r.t_slope:.2f}", transform=ax.transAxes,
                ha="right", va="top", color=INK, fontsize=9)
        ax.set_xlabel("ES open-to-close move (points)")
    axes[0].set_ylabel("Daily P&L ($)")
    axes[0].yaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
    finish(fig, host, "P&L falls as the market rises, but only under the published mid",
           "Touch rule, 21 days, OLS line. Files: multiday_summary*.csv, multiday_by_rule*.csv",
           ROOT / "figures" / "hero.png")


if __name__ == "__main__":
    hero()
