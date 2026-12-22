#!/usr/bin/env python3
"""Week 12 figures -> docs/assets/week12/ (from runs/week12/*.json and the result cache).

    landscape.png     est. min period of every front-end configuration (fast fidelity)
    fidelity_gap.png  synth-STA slack vs post-PnR evaluator slack for every cached PnR run
    best_so_far.png   is drawn by experiment.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))
import ppa  # noqa: E402
from acd.eda import run_dir  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week12"
RTL_COLORS = {"base": "#257de0", "booth": "#f47230", "pipe2": "#00b894"}
ABC_MARK = {"default": "o", "delay": "s", "area": "^"}


def _style(ax):
    ax.grid(alpha=0.25, lw=0.6)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)


def landscape():
    p = run_dir("week12") / "landscape.json"
    if not p.exists():
        return False
    rows = json.loads(p.read_text())
    fig, ax = plt.subplots(figsize=(7.5, 4.2))
    off = {"default": -0.12, "delay": 0.0, "area": 0.12}
    for r in rows:
        if r["est_min_period_ns"] is None:
            continue
        ax.plot(r["synth_target_ns"] + off[r["abc_script"]], r["est_min_period_ns"], ABC_MARK[r["abc_script"]],
                color=RTL_COLORS[r["rtl"]], ms=8, mec="white", mew=1.5)
    for rtl, c in RTL_COLORS.items():
        ax.plot([], [], "o", color=c, ms=8, label=f"rtl={rtl}")
    for abc, mk in ABC_MARK.items():
        ax.plot([], [], mk, color="#666666", ms=7, label=f"abc={abc}")
    ax.axhline(5.0, color="#666666", ls="--", lw=1)
    ax.set_xlabel("ABC delay target synth_target_ns (ns)")
    ax.set_ylabel("estimated min period at tt (ns)")
    ax.set_title("Fast-fidelity landscape of mac8 (reference SDC, no wires)", fontsize=10)
    ax.legend(frameon=False, fontsize=8, ncol=2, loc="upper left")
    _style(ax)
    fig.tight_layout()
    fig.savefig(ASSETS / "landscape.png", dpi=130)
    plt.close(fig)
    return True


def fidelity_gap():
    pts = []
    for f in ppa.cache_dir().glob("*.json"):
        try:
            j = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        if j.get("fidelity") != "pnr" or not j.get("ok") or j.get("io_frac", 0.2) != 0.2 or j.get("flow_extra"):
            continue
        ev = j.get("signoff") or {}
        if ev.get("setup_slack_ns") is None:
            continue
        fast = ppa.synth_sta({a: j["knobs"][a] for a in ppa.FRONT_KEYS})
        if fast.get("ok"):
            pts.append((fast["setup_slack_ns"], ev["setup_slack_ns"], j["knobs"]))
    if not pts:
        return False
    fig, ax = plt.subplots(figsize=(5.6, 4.6))
    for x, y, k in pts:
        ax.plot(x, y, "o", color=RTL_COLORS[k["rtl"]], ms=9, mec="white", mew=1.5,
                alpha=1.0 if k["repair_timing"] else 0.45)
    lo = min(min(p[0] for p in pts), min(p[1] for p in pts)) - 0.2
    hi = max(max(p[0] for p in pts), max(p[1] for p in pts)) + 0.2
    ax.plot([lo, hi], [lo, hi], color="#666666", lw=1, ls="--")
    ax.text(lo + 0.35, lo + 0.15, "y = x", ha="left", color="#666666", fontsize=8)
    ax.axhline(0, color="#999999", lw=0.8)
    ax.axvline(0, color="#999999", lw=0.8)
    for rtl, c in RTL_COLORS.items():
        if any(k["rtl"] == rtl for _, _, k in pts):
            ax.plot([], [], "o", color=c, ms=8, label=rtl)
    ax.legend(frameon=False, fontsize=8, title="rtl (faded: repair off)", title_fontsize=8, loc="upper left")
    ax.set_xlabel("fast fidelity: synth-STA setup slack (ns)")
    ax.set_ylabel("slow fidelity: post-PnR evaluator slack (ns)")
    ax.set_title(f"Fidelity gap, {len(pts)} cached PnR runs", fontsize=10)
    _style(ax)
    fig.tight_layout()
    fig.savefig(ASSETS / "fidelity_gap.png", dpi=130)
    plt.close(fig)
    return True


def main(argv=None) -> int:
    ASSETS.mkdir(parents=True, exist_ok=True)
    print("landscape.png", landscape())
    print("fidelity_gap.png", fidelity_gap())
    return 0


if __name__ == "__main__":
    sys.exit(main())
