#!/usr/bin/env python3
"""Week 6 lab driver: mac8 RTL -> GDSII with OpenROAD, signoff with magic/netgen, plus a small sweep.

Steps
  1. baseline  : run_flow(mac8, clock 10 ns, util 0.40) with full signoff (GDS, DRC, LVS, PNG)
  2. sweep     : core_util in {0.25, 0.55} (+0.70 with --full)  (full signoff, density = util+0.15)
     + fail_demo: util 0.55 with place_density 0.60 -> must fail *structured* at stage gpl
  3. tight clk : clock 5 ns, util 0.40              (timing repair under pressure)
  4. figures   -> docs/assets/week06/, summary table/JSON -> runs/week06/

Usage:  python labs/week06/run_lab.py [--quick | --full] [--no-figures]
  --quick   baseline only (about 1.5-2.5 min)
  --full    add the util 0.70 point (detailed routing on met1-met3 is slow there)
Exit code 0 only if the baseline completed every stage, LVS matched and the sweep runs
returned structured results (a sweep point is allowed to *fail* -- that is a result -- but
it must fail with a named stage).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

from acd.eda import run_dir  # noqa: E402
from flow import render_gds, run_flow  # noqa: E402

RTL = REPO / "labs" / "common" / "rtl" / "mac8.v"
ASSETS = REPO / "docs" / "assets" / "week06"

COLS = ["tag", "ok", "failed_stage", "core_util_target", "core_util", "die_area_um2", "instances",
        "place_density", "wns_ns", "tns_ns", "hold_wns_ns", "power_mw", "ir_drop_vpwr_mv", "route_wirelength_um", "grt_wirelength_um",
        "clock_skew_ns", "drt_violations", "drc_violations", "lvs_match", "runtime_s"]


def fmt(v):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.4g}"
    return str(v)


def one(tag: str, root: Path, **kw) -> dict:
    t0 = time.time()
    print(f"\n=== {tag}: {kw}", flush=True)
    m = run_flow(RTL, "mac8", out_dir=root / tag, verbose=True, **kw)
    m["tag"] = tag
    m["core_util_target"] = kw.get("core_util", 0.40)
    m["place_density"] = kw.get("place_density", 0.60)
    print(f"--- {tag}: ok={m['ok']} failed_stage={m['failed_stage']} wns={m['wns_ns']} "
          f"wl={m['route_wirelength_um']} drc={m['drc_violations']} lvs={m['lvs_match']} "
          f"({time.time() - t0:.0f} s)", flush=True)
    if not m["ok"]:
        print("    error tail:\n      " + "\n      ".join((m["error_tail"] or "").splitlines()[-6:]))
    return m


def figures(runs: list[dict], base: dict) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, ink2, grid = "#191919", "#666666", "#e6e6e6"
    blue, orange = "#257de0", "#f47230"
    ASSETS.mkdir(parents=True, exist_ok=True)
    out = []

    # 1) full layout + zoom
    gds = base["files"].get("gds")
    if gds:
        p = ASSETS / "mac8_layout.png"
        if render_gds(gds, p, 1400):
            out.append(p)
        cx, cy = base.get("die_w_um", 120) / 2, base.get("die_h_um", 120) / 2
        p = ASSETS / "mac8_layout_zoom.png"
        if render_gds(gds, p, 1000, box=(cx - 10, cy - 10, cx + 10, cy + 10)):
            out.append(p)

    # 2) utilisation sweep: three small panels sharing the x axis (no dual axes)
    sw = sorted([r for r in runs if r["tag"].startswith("util")] + [base], key=lambda r: r["core_util_target"])
    xs = [r["core_util_target"] for r in sw]
    panels = [("die_area_um2", "Die area (µm²)"), ("route_wirelength_um", "Routed wirelength (µm)"),
              ("wns_ns", "Worst setup slack (ns)")]
    fig, axs = plt.subplots(1, 3, figsize=(11, 3.4))
    for ax, (key, lab) in zip(axs, panels):
        pts = [(x, r[key]) for x, r in zip(xs, sw) if r.get(key) is not None and r["ok"]]
        failed = [x for x, r in zip(xs, sw) if not r["ok"]]
        if pts:
            ax.plot([p[0] for p in pts], [p[1] for p in pts], color=blue, lw=2, marker="o", ms=8)
            for x, y in pts:
                ax.annotate(f"{y:.3f}" if abs(y) < 10 else f"{y:,.0f}", (x, y),
                            textcoords="offset points", xytext=(0, 9), ha="center", fontsize=8, color=ink)
            ax.margins(x=0.12, y=0.22)
        for x in failed:
            ax.axvline(x, color=orange, lw=1.5, ls="--")
            ax.text(x, ax.get_ylim()[1], " flow failed", color=ink2, fontsize=8, va="top")
        ax.set_title(lab, fontsize=10, color=ink, loc="left", pad=10)
        ax.set_xlabel("target core utilisation", color=ink2, fontsize=9)
        ax.grid(True, color=grid, lw=0.8)
        ax.tick_params(colors=ink2, labelsize=8)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    fig.suptitle("mac8 @ 10 ns: effect of core utilisation (sky130_fd_sc_hd, OpenROAD)",
                 fontsize=11, color=ink, x=0.01, ha="left")
    fig.tight_layout()
    p = ASSETS / "util_sweep.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    out.append(p)

    # 3) stage runtimes of the baseline
    st = [(k, v["seconds"]) for k, v in base["stages"].items() if v["status"] in ("ok", "warn")]
    fig, ax = plt.subplots(figsize=(7, 3.4))
    ax.barh([k for k, _ in st][::-1], [v for _, v in st][::-1], color=blue, height=0.6)
    for i, (k, v) in enumerate(st[::-1]):
        ax.text(v, i, f" {v:.1f} s", va="center", fontsize=8, color=ink)
    ax.set_xlabel("wall-clock seconds (4 threads)", color=ink2, fontsize=9)
    ax.set_title(f"Baseline flow stage runtimes (total {base['runtime_s']:.0f} s)", fontsize=10,
                 color=ink, loc="left")
    ax.grid(True, axis="x", color=grid, lw=0.8)
    ax.tick_params(colors=ink2, labelsize=8)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    p = ASSETS / "stage_runtime.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    out.append(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="baseline only")
    ap.add_argument("--no-figures", action="store_true")
    ap.add_argument("--full", action="store_true",
                    help="also run util 0.70 (met1-met3 routing is congested there: +2-8 min)")
    ap.add_argument("--replot", action="store_true",
                    help="only redraw figures from existing runs/week06/*/metrics.json")
    a = ap.parse_args()
    t0 = time.time()
    root = run_dir("week06")
    if a.replot:
        runs = []
        for f in sorted(root.glob("*/metrics.json")):
            m = json.loads(f.read_text())
            m["tag"], m["core_util_target"] = f.parent.name, m["knobs"]["core_util"]
            runs.append(m)
        base = next(r for r in runs if r["tag"] == "base")
        for p in figures(runs, base):
            print("figure:", p.relative_to(REPO))
        return 0
    base = one("base", root, clock_ns=10.0, core_util=0.40)
    runs = [base]
    if not a.quick:
        for u in ((0.25, 0.55, 0.70) if a.full else (0.25, 0.55)):
            # RePlAce needs target density > achieved utilisation (cells + taps), so scale it
            runs.append(one(f"util{int(u * 100):02d}", root, clock_ns=10.0, core_util=u,
                            place_density=round(max(0.60, u + 0.15), 2)))
        # deliberate failure: util 0.55 with the default density 0.60 -> GPL-0302 at stage gpl
        runs.append(one("fail_demo", root, clock_ns=10.0, core_util=0.55, place_density=0.60))
        runs.append(one("clk5", root, clock_ns=5.0, core_util=0.40))

    rows = [{c: r.get(c) for c in COLS} for r in runs]
    (root / "summary.json").write_text(json.dumps(rows, indent=2))
    print("\n| " + " | ".join(COLS) + " |")
    print("|" + "---|" * len(COLS))
    for r in rows:
        print("| " + " | ".join(fmt(r[c]) for c in COLS) + " |")

    if not a.no_figures:
        for p in figures(runs, base):
            print("figure:", p.relative_to(REPO))

    problems = []
    if not base["ok"]:
        problems.append(f"baseline failed at {base['failed_stage']}")
    if base["lvs_match"] is not True:
        problems.append("baseline LVS mismatch")
    if base["drc_violations"]:
        problems.append(f"baseline magic DRC reports {base['drc_violations']} violation(s); "
                        f"see {base['files'].get('drc_report')}")
    for r in runs[1:]:
        if r["ok"] and r["drc_violations"]:
            print(f"WARNING: {r['tag']}: magic DRC reports {r['drc_violations']} violation(s)")
    for r in runs:
        if not r["ok"] and not r["failed_stage"]:
            problems.append(f"{r['tag']}: unstructured failure")
        if r["tag"].startswith("util") and not r["ok"]:
            problems.append(f"{r['tag']} failed at {r['failed_stage']}")
        if r["tag"] == "fail_demo" and (r["ok"] or r["failed_stage"] != "gpl"):
            problems.append("fail_demo did not fail at gpl as expected")
    print(f"\nTotal lab runtime: {time.time() - t0:.0f} s")
    if problems:
        print("FAIL:", "; ".join(problems))
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
