#!/usr/bin/env python3
"""Week 5 lab driver: synthesize + STA the course MAC (mac8) end to end.

Steps
  1. mac8 @ 5 ns, default ABC script, STA at tt/ss/ff  -> multi-corner table
  2. sweep clock target x ABC preset (default/area/delay) (+ Booth multiplier)
  3. confirm the best estimated fmax by re-synthesizing at that period
  4. figures -> docs/assets/week05/, tables/JSON -> runs/week05/

Usage:  python labs/week05/run_lab.py [--quick]
Exit code 0 only if every step succeeded and the sanity checks passed.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

from acd.eda import run_dir  # noqa: E402
from synth import corner_libs, flow, sta, sta_corners, synthesize, write_sdc  # noqa: E402

RTL = REPO / "labs" / "common" / "rtl" / "mac8.v"
ASSETS = REPO / "docs" / "assets" / "week05"

# palette (validated categorical slots, light mode) and text inks
C = ["#257de0", "#f47230", "#00b894", "#6a4ce2"]
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


def fmt(x, nd=3):
    return "-" if x is None else f"{x:.{nd}f}"


def step1_corners(out: Path) -> dict:
    print("[1] mac8 @ 5 ns, default ABC, STA at tt/ss/ff", flush=True)
    s = synthesize(RTL, "mac8", 5.0, out / "mac8_5ns")
    assert s["ok"], s["error"]
    corners = sta_corners(s["netlist"], s["sdc"], corner_libs(), out / "mac8_5ns")
    rows = ["| corner | Liberty | setup slack (ns) | TNS (ns) | hold slack (ns) | power (mW) |",
            "|---|---|---|---|---|---|"]
    for c, r in corners.items():
        assert r["ok"], (c, r["error"])
        rows.append(f"| {c} | {Path(r['libs'][0]).name.replace('sky130_fd_sc_hd__', '')} | "
                    f"{r['setup_slack_ns']:+.3f} | {r['tns_ns']:.3f} | {r['hold_slack_ns']:+.3f} | "
                    f"{r['power_mw']:.3f} |")
    table = "\n".join(rows)
    print(f"    area {s['area_um2']:.1f} um^2, {s['cell_count']} cells, {s['flop_count']} flops")
    print("    " + table.replace("\n", "\n    "))
    (out / "corners.md").write_text(table + "\n")
    cp = corners["tt"]["critical_path"]
    print(f"    tt critical path: {cp['startpoint']} -> {cp['endpoint']}, "
          f"arrival {cp['arrival_ns']:.3f} ns, required {cp['required_ns']:.3f} ns, {cp['n_cells']} cells")
    return {"synth": s, "sta": corners}


def step2_sweep(out: Path, periods, configs) -> list[dict]:
    print(f"[2] sweep: periods {periods} x {[c[0] for c in configs]}", flush=True)
    rows = []
    for label, abc, booth in configs:
        for p in periods:
            r = flow(RTL, "mac8", p, out / "sweep" / f"{label}_{p:g}ns", abc_script=abc,
                     extra={"booth": booth})["summary"]
            assert r["ok"], (label, p, r["error"])
            r["label"] = label
            rows.append(r)
            print(f"    {label:13s} P={p:5.2f} ns  area {r['area_um2']:8.1f} um^2  cells {r['cell_count']:4d}  "
                  f"slack {r['setup_slack_ns']:+7.3f}  Pmin~{r['min_period_ns_est']:.3f} ns  "
                  f"power {r['power_mw']:.3f} mW", flush=True)
    lines = ["| config | target (ns) | area (um^2) | cells | setup slack (ns) | est. min period (ns) | power (mW) |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['label']} | {r['clock_ns']:g} | {r['area_um2']:.1f} | {r['cell_count']} | "
                     f"{r['setup_slack_ns']:+.3f} | {r['min_period_ns_est']:.3f} | {r['power_mw']:.3f} |")
    (out / "sweep.md").write_text("\n".join(lines) + "\n")
    return rows


def step3_confirm(out: Path, rows) -> dict:
    """Is the min-period estimate right?  (a) re-time the SAME netlist with an SDC at the
    estimated period (must meet);  (b) re-synthesize at that period (may not: the
    netlist ABC produces depends on the target, and the dependence is not monotonic)."""
    best = min(rows, key=lambda r: r["min_period_ns_est"])
    p = math.ceil(best["min_period_ns_est"] * 10) / 10        # round up to 0.1 ns
    d = out / "sweep" / f"{best['label']}_{best['clock_ns']:g}ns"
    print(f"[3] confirm: best config {best['label']} @ target {best['clock_ns']:g} ns "
          f"(Pmin~{best['min_period_ns_est']:.3f} ns)", flush=True)
    sdc = write_sdc(out / "confirm" / f"mac8_{p:g}ns.sdc", p)
    same = sta(d / "mac8.netlist.v", sdc, corner_libs()["tt"], out / "confirm", tag="same_netlist")
    assert same["ok"], same["error"]
    print(f"    (a) same netlist re-timed at {p} ns: setup slack {same['setup_slack_ns']:+.3f} ns "
          f"-> {'MET' if same['setup_slack_ns'] >= 0 else 'VIOLATED'}  (fmax ~ {1000 / p:.0f} MHz at tt)")
    abc = None if best["abc_script"] == "default" else best["abc_script"]
    booth = best["label"].endswith("+booth")
    resyn = flow(RTL, "mac8", p, out / "confirm" / "resynth", abc_script=abc, extra={"booth": booth})["summary"]
    assert resyn["ok"], resyn["error"]
    print(f"    (b) re-synthesized with target {p} ns: area {resyn['area_um2']:.1f} um^2, setup slack "
          f"{resyn['setup_slack_ns']:+.3f} ns -> {'MET' if resyn['setup_slack_ns'] >= 0 else 'VIOLATED'}")
    return {"label": best["label"], "from_target_ns": best["clock_ns"], "period_ns": p,
            "same_netlist_slack_ns": same["setup_slack_ns"],
            "resynth_slack_ns": resyn["setup_slack_ns"], "resynth_area_um2": resyn["area_um2"]}


def figures(corner_res: dict, rows: list[dict], confirm: dict) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": INK2, "axes.labelcolor": INK,
                         "xtick.color": INK2, "ytick.color": INK2, "axes.spines.top": False,
                         "axes.spines.right": False})
    ASSETS.mkdir(parents=True, exist_ok=True)
    made = []

    # (a) area vs achieved min period, one line per config (points ordered by target)
    fig, axs = plt.subplots(1, 2, figsize=(10, 4))
    labels = list(dict.fromkeys(r["label"] for r in rows))
    for i, lab in enumerate(labels):
        pts = sorted((r for r in rows if r["label"] == lab), key=lambda r: -r["clock_ns"])
        x = [r["min_period_ns_est"] for r in pts]
        y = [r["area_um2"] for r in pts]
        axs[0].plot(x, y, "-o", color=C[i], lw=2, ms=6, mec="white", mew=1.5, label=lab)
        if len({(round(a, 3), round(b, 1)) for a, b in zip(x, y)}) == 1:      # all targets -> same netlist
            axs[0].annotate(f"{lab}: all {len(pts)} targets\ngive the same netlist", (x[0], y[0]),
                            xytext=(8, -4), textcoords="offset points", fontsize=8, color=INK2, va="top")
        axs[1].plot([r["clock_ns"] for r in pts], [r["setup_slack_ns"] for r in pts], "-o",
                    color=C[i], lw=2, ms=6, mec="white", mew=1.5, label=lab)
    axs[0].set_xlabel("achieved min clock period at tt (ns, estimated)")
    axs[0].set_ylabel("cell area (um$^2$)")
    axs[0].set_title("mac8: area vs delay (each point = one clock target)", color=INK, fontsize=10)
    axs[1].axhline(0, color=INK2, lw=1)
    axs[1].set_xlabel("clock target given to synthesis (ns)")
    axs[1].set_ylabel("worst setup slack at tt (ns)")
    axs[1].set_title("setup slack vs target", color=INK, fontsize=10)
    for ax in axs:
        ax.grid(color=GRID, lw=0.8)
        ax.legend(frameon=False, fontsize=9)
    fig.tight_layout()
    p = ASSETS / "area_delay_tradeoff.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    made.append(p)

    # (b) critical path staircase (tt, 5 ns)
    rep = Path(corner_res["sta"]["tt"]["report"]).read_text()
    block = rep.split("Startpoint:")
    import re
    crit = corner_res["sta"]["tt"]["critical_path"]
    for b in block[1:]:
        if b.strip().startswith(crit["startpoint"]) and "Path Type: max" in b and crit["endpoint"] in b.split("\n")[1]:
            arr = b.split("data arrival time")[0]
            break
    steps = re.findall(r"^\s+(?:\d+\s+[\d.]+\s+)?[\d.]+\s+([\d.]+)\s+([\d.]+)\s+[\^v]\s+(\S+)\s+\((\S+)\)", arr, flags=re.M)
    outs = [(float(t), cell.replace("sky130_fd_sc_hd__", "")) for d, t, pin, cell in steps
            if "/" in pin and pin.split("/")[1] in ("X", "Y", "Q", "Q_N", "COUT", "SUM")]
    fig, ax = plt.subplots(figsize=(10, 3.6))
    in_delay = 0.2 * 5.0          # set_input_delay used by synth.write_sdc at 5 ns
    ax.barh(0, in_delay, left=0, color=GRID, edgecolor="white", height=0.5)
    ax.text(in_delay / 2, 0.38, "input\ndelay", ha="center", va="bottom", fontsize=7, color=INK2)
    # one segment per cell, from cumulative arrival times at cell outputs
    times = [in_delay] + [t for t, _ in outs]
    for k in range(1, len(times)):
        ax.barh(0, times[k] - times[k - 1], left=times[k - 1], color=C[0] if k % 2 else "#7fb2ec",
                edgecolor="white", height=0.5)
    ax.axvline(crit["required_ns"], color=C[1], lw=2)
    ax.text(crit["required_ns"], 0.42, f" required {crit['required_ns']:.2f} ns", color=INK, fontsize=9)
    ax.text(times[-1], -0.42, f"arrival {crit['arrival_ns']:.2f} ns  (slack {crit['slack_ns']:+.2f} ns)",
            ha="right", color=INK, fontsize=9)
    ax.set_yticks([])
    ax.set_ylim(-0.6, 0.7)
    ax.set_xlabel("time from launch clock edge (ns)")
    ax.set_title(f"mac8 critical path at tt, 5 ns target: {crit['startpoint']} -> {crit['endpoint']} "
                 f"({len(outs)} cell stages; alternating shades = successive cells)", color=INK, fontsize=10)
    ax.grid(axis="x", color=GRID, lw=0.8)
    fig.tight_layout()
    p = ASSETS / "critical_path_tt_5ns.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    made.append(p)

    # (c) multi-corner slack bars
    fig, ax = plt.subplots(figsize=(6, 3.4))
    cs = list(corner_res["sta"])
    setup = [corner_res["sta"][c]["setup_slack_ns"] for c in cs]
    hold = [corner_res["sta"][c]["hold_slack_ns"] for c in cs]
    xs = range(len(cs))
    ax.bar([x - 0.2 for x in xs], setup, 0.38, color=C[0], label="setup slack")
    ax.bar([x + 0.2 for x in xs], hold, 0.38, color=C[2], label="hold slack")
    for x, v in zip(xs, setup):
        ax.text(x - 0.2, v + (0.15 if v >= 0 else -0.15), f"{v:+.2f}", ha="center",
                va="bottom" if v >= 0 else "top", fontsize=8, color=INK)
    for x, v in zip(xs, hold):
        ax.text(x + 0.2, v + 0.15, f"{v:+.2f}", ha="center", va="bottom", fontsize=8, color=INK)
    ax.axhline(0, color=INK2, lw=1)
    ax.set_xticks(list(xs), [f"{c}\n{Path(corner_res['sta'][c]['libs'][0]).stem.split('__')[1]}" for c in cs])
    ax.set_ylabel("slack (ns)")
    ax.set_title("mac8 @ 5 ns, one netlist, three PVT corners", color=INK, fontsize=10)
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.legend(frameon=False, fontsize=9)
    ymin = min(setup) - 1.2
    ax.set_ylim(ymin, max(max(setup), max(hold)) + 1.0)
    fig.tight_layout()
    p = ASSETS / "multicorner_slack.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    made.append(p)
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="fewer sweep points (CI / smoke)")
    a = ap.parse_args()
    t0 = time.time()
    out = run_dir("week05")
    if a.quick:
        periods, configs = [10, 3], [("default", None, False), ("area", "area", False)]
    else:
        periods = [10, 7, 5, 4, 3, 2]
        configs = [("default", None, False), ("area", "area", False), ("delay", "delay", False),
                   ("default+booth", None, True)]
    corner_res = step1_corners(out)
    rows = step2_sweep(out, periods, configs)
    confirm = step3_confirm(out, rows)
    figs = figures(corner_res, rows, confirm)
    summary = {
        "corners_5ns": {c: {k: r[k] for k in ("setup_slack_ns", "tns_ns", "hold_slack_ns", "power_mw")}
                        for c, r in corner_res["sta"].items()},
        "area_5ns_um2": corner_res["synth"]["area_um2"],
        "sweep": rows, "confirm": confirm, "figures": [str(f) for f in figs],
        "seconds": round(time.time() - t0, 1),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))

    # sanity checks (physics/tool expectations, not exact numbers)
    sta5 = corner_res["sta"]
    checks = {
        "ss slower than tt slower than ff": sta5["ss"]["setup_slack_ns"] < sta5["tt"]["setup_slack_ns"]
                                            < sta5["ff"]["setup_slack_ns"],
        "hold met at all corners": all(r["hold_slack_ns"] >= 0 for r in sta5.values()),
        "36 flip-flops (20 acc + 8 a_out + 8 b_out)": corner_res["synth"]["flop_count"] == 36,
        "power grows with frequency": all(
            r1["power_mw"] > r0["power_mw"] for lab in {r["label"] for r in rows}
            for r0, r1 in [sorted([r for r in rows if r["label"] == lab], key=lambda r: r["clock_ns"])[::-1][:2]]),
        "same netlist meets timing at its estimated min period": confirm["same_netlist_slack_ns"] >= 0,
    }
    for k, v in checks.items():
        print(f"    check: {k}: {'PASS' if v else 'FAIL'}")
    print(f"[done] {time.time() - t0:.0f} s; results in {out}; figures in {ASSETS}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
