"""Shared matplotlib style for Week 10 figures (static PNGs on a white surface)."""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

# categorical slots in fixed order (validated reference palette, light mode)
C = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#e4e4e4"

REPO = Path(__file__).resolve().parents[2]
ASSETS = REPO / "docs" / "assets" / "week10"


def setup():
    plt.rcParams.update({
        "figure.dpi": 110, "savefig.dpi": 130, "font.size": 10,
        "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2, "ytick.color": TEXT2,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False,
        "lines.linewidth": 2.0, "lines.markersize": 4, "legend.frameon": False,
        "axes.prop_cycle": matplotlib.cycler(color=C),
    })


def save(fig, name: str, outdir: Path | None = None, assets: bool = True):
    """Save to runs/week10/ (outdir) and, if assets, to docs/assets/week10/."""
    fig.tight_layout()
    paths = []
    for d in filter(None, [outdir, ASSETS if assets else None]):
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        fig.savefig(p, facecolor="white")
        paths.append(p)
    plt.close(fig)
    return paths
