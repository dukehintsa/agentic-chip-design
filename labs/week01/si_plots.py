"""Figures for the Week 1 lab (static PNGs, white surface). Saved to runs/week01/ and docs/assets/week01/."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

# categorical slots, fixed order (validated reference palette, light mode)
C = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#e4e4e4"
ASSETS = Path(__file__).resolve().parents[2] / "docs" / "assets" / "week01"


def setup():
    plt.rcParams.update({
        "figure.dpi": 110, "savefig.dpi": 130, "font.size": 10,
        "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2, "ytick.color": TEXT2,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False,
        "lines.linewidth": 2.0, "legend.frameon": False,
    })


def _publish(out: Path) -> bool:
    """Copy figures to docs/assets only for a default lab run (not for --out experiments or --fast)."""
    from acd.eda import RUNS
    return Path(out).resolve() == (RUNS / "week01").resolve()


def save(fig, name, out: Path):
    fig.tight_layout()
    for d in (out, ASSETS) if _publish(out) else (out,):
        d.mkdir(parents=True, exist_ok=True)
        fig.savefig(d / name, facecolor="white")
    plt.close(fig)


def week01_figs(out, xpath, ticks, bands, nocc, egrid, dos, a_scan, e_scan, a0, dk, e_extra, nocc2,
                eg, shift):
    setup()
    # --- band structure + DOS
    fig, (ax, axd) = plt.subplots(1, 2, figsize=(8.5, 4.4), gridspec_kw={"width_ratios": [3, 1]},
                                  sharey=True)
    nb = bands.shape[1]
    for b in range(nb):
        col = C[0] if b < nocc else C[1]
        ax.plot(xpath, bands[:, b], color=col, lw=1.6)
    for b in range(nocc, nb):
        ax.plot(xpath, bands[:, b] + shift, color=C[1], lw=1.0, ls="--", alpha=0.7)
    ax.axhline(0, color=TEXT2, lw=0.6)
    ax.set_xticks(ticks)
    ax.set_xticklabels(["L", r"$\Gamma$", "X"])
    ax.set_xlim(xpath[0], xpath[-1])
    ax.set_ylim(-13, 7)
    ax.set_ylabel(r"$E - E_\mathrm{VBM}$ [eV]")
    ax.set_title(f"Si, LDA, gth-dzvp: indirect Eg = {eg:.2f} eV (dashed: +{shift:.2f} eV scissor)",
                 fontsize=9)
    ax.text(xpath[2], -11.5, "valence bands", color=C[0], fontsize=9)
    ax.text(xpath[2], 5.5, "conduction bands", color=C[1], fontsize=9)
    axd.plot(dos, egrid, color=C[0], lw=1.4)
    axd.fill_betweenx(egrid, 0, dos, where=egrid <= 0.01, color=C[0], alpha=0.25, lw=0)
    axd.set_xlabel("DOS [states/eV/cell]")
    axd.set_xlim(0, None)
    save(fig, "si_bands_dos.png", out)

    # --- E(a)
    fig, ax = plt.subplots(figsize=(4.8, 3.4))
    e = (np.array(e_scan) - min(e_scan)) * 27.211386 * 1000
    ax.plot(a_scan, e, "o", color=C[0], ms=7, label="PySCF LDA points")
    if len(a_scan) >= 3:
        c = np.polyfit(a_scan, e, 2)
        g = np.linspace(min(a_scan), max(a_scan), 100)
        ax.plot(g, np.polyval(c, g), color=C[0], lw=1.4, label="fit")
    ax.axvline(a0, color=C[1], lw=1.2, ls="--")
    ax.axvline(5.431, color=TEXT2, lw=1.0, ls=":")
    ax.text(a0, e.max() * 0.9, f" a0 = {a0:.3f} A", color=TEXT, fontsize=9)
    ax.text(5.431, e.max() * 0.7, " exp 5.431 A", color=TEXT2, fontsize=9)
    ax.set_xlabel("lattice constant a [A]")
    ax.set_ylabel("E - Emin [meV/cell]")
    ax.legend(fontsize=8, loc="upper center")
    save(fig, "si_eos.png", out)

    # --- effective-mass fits
    fig, axs = plt.subplots(1, 2, figsize=(8.0, 3.3))
    lab = [("CB longitudinal", e_extra[0:5, nocc2], C[1]), ("CB transverse", e_extra[5:10, nocc2], C[2])]
    for name, y, col in lab:
        yy = y - y.min()
        axs[0].plot(dk, yy * 1000, "o", color=col, ms=6, label=name)
        c = np.polyfit(dk, yy, 2)
        g = np.linspace(dk.min(), dk.max(), 80)
        axs[0].plot(g, np.polyval(c, g) * 1000, color=col, lw=1.4)
    axs[0].set_xlabel(r"$\Delta k$ from CBM [1/bohr]")
    axs[0].set_ylabel("E - E_CBM [meV]")
    axs[0].legend(fontsize=8)
    vb = e_extra[10:15]
    for idx, name, col in ((nocc2 - 1, "heavy hole [100]", C[0]), (nocc2 - 3, "light hole [100]", C[6])):
        axs[1].plot(np.abs(dk), vb[:, idx] * 1000, "o", color=col, ms=6, label=name)
        c = np.polyfit(dk, vb[:, idx], 2)
        g = np.linspace(0, np.abs(dk).max(), 60)
        axs[1].plot(g, np.polyval(c, g) * 1000, color=col, lw=1.4)
    axs[1].set_xlabel(r"$|k|$ from $\Gamma$ [1/bohr]")
    axs[1].set_ylabel("E - E_VBM [meV]")
    axs[1].legend(fontsize=8)
    save(fig, "si_mass_fits.png", out)
