#!/usr/bin/env python3
"""Week 13 - figures for the lecture/tutorial (docs/assets/week13/).

    python labs/week13/w13_plots.py                       # uses runs/week13/experiment_{full,quick,custom}.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))
import w13_stack as ws  # noqa: E402
from acd.eda import RUNS  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week13"
C = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
TEXT, TEXT2, GRID, MUTED = "#191919", "#666666", "#e4e4e4", "#bdbdbd"
NAMES = {"llm": "LLM multi-agent", "skeleton": "skeleton, random specialists", "random": "random search",
         "nsga": "NSGA-II-style"}
COL = {"llm": C[0], "skeleton": C[1], "random": C[2], "nsga": C[3]}
plt.rcParams.update({
    "figure.dpi": 110, "savefig.dpi": 130, "font.size": 10, "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT,
    "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "lines.linewidth": 2.0, "legend.frameon": False})


def save(fig, name):
    ASSETS.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(ASSETS / name, facecolor="white")
    plt.close(fig)
    print(f"[fig] {ASSETS / name}")


def stair(front):
    """Points of the dominated-region boundary (maximise both), for a step plot."""
    f = sorted(front)
    xs, ys = [], []
    for g, t in f:
        xs.append(g)
        ys.append(t)
    return xs, ys


def fig_landscape(st):
    ex = ws.exhaustive(st)
    feas = [(m["gops"], m["tops_w"], m["pref_ok"]) for k, m in ex["rows"] if m["feasible"]]
    fig, ax = plt.subplots(figsize=(6.8, 4.2))
    ax.scatter([p[0] for p in feas if not p[2]], [p[1] for p in feas if not p[2]], s=6, color=MUTED,
               label=f"feasible, Ioff > {ws.IOFF_PREF_NA:g} nA/um", lw=0)
    ax.scatter([p[0] for p in feas if p[2]], [p[1] for p in feas if p[2]], s=6, color="#9dc8f7",
               label=f"feasible, Ioff <= {ws.IOFF_PREF_NA:g} nA/um", lw=0)
    f = ex["front"]
    ax.plot([p[0] for p in f], [p[1] for p in f], "o-", color=TEXT, ms=4, lw=1.4, label="true Pareto front")
    fp = ws.exhaustive(st, pref=True)["front"]
    ax.plot([p[0] for p in fp], [p[1] for p in fp], "s--", color=C[0], ms=4, lw=1.4,
            label="front within the human's leakage budget")
    ax.axvline(ws.GOPS_MIN, color=C[1], lw=1.2, ls=":")
    ax.text(ws.GOPS_MIN + 1, 0.06, f"GOPS >= {ws.GOPS_MIN:g}", color=TEXT2, fontsize=8, va="bottom")
    ax.set_xlabel("throughput [GOPS]")
    ax.set_ylabel("array TOPS/W (PE + wires + SRAM)")
    ax.set_title(f"Design space: {ex['n']:,} grid points, {ex['n_feasible']:,} feasible", fontsize=10)
    ax.legend(fontsize=8, loc="upper right", markerscale=2)
    save(fig, "landscape.png")


def fig_fronts(exp):
    r = exp["runs"][0]
    fig, ax = plt.subplots(figsize=(6.8, 4.2))
    tf = exp["true_front"]
    ax.plot([p[0] for p in tf], [p[1] for p in tf], "-", color=MUTED, lw=4, label="true front", zorder=1)
    for m, mk in (("llm", "o"), ("skeleton", "s"), ("random", "^"), ("nsga", "D")):
        if m not in r:
            continue
        fr = sorted((p["gops"], p["tops_w"]) for p in r[m]["front"])
        ax.plot([p[0] for p in fr], [p[1] for p in fr], mk + "-", color=COL[m], ms=6, lw=1.4,
                mec="white", mew=1.2, label=f"{NAMES[m]} (HV {r[m]['hv']:.1f})", zorder=3)
    ax.axvline(ws.GOPS_MIN, color=C[1], lw=1.0, ls=":")
    ax.set_xlabel("throughput [GOPS]")
    ax.set_ylabel("array TOPS/W")
    ax.set_title(f"Pareto fronts found, seed {r['seed']} (true HV {exp['true_hv']:.1f})", fontsize=10)
    ax.legend(fontsize=8)
    save(fig, "fronts.png")


def fig_hv(exp):
    methods = [m for m in ("llm", "skeleton", "random", "nsga") if m in exp["runs"][0]]
    seeds = [r["seed"] for r in exp["runs"]]
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 3.8))
    w = 0.8 / len(methods)
    for j, key, ttl, ref in ((0, "hv", "hypervolume (formal constraints)", exp["true_hv"]),
                             (1, "hv_pref", "hypervolume within the human's leakage budget", exp["true_hv_pref"])):
        ax = axs[j]
        for i, m in enumerate(methods):
            xs = [k + (i - (len(methods) - 1) / 2) * w for k in range(len(seeds))]
            ax.bar(xs, [r[m][key] for r in exp["runs"]], width=w * 0.92, color=COL[m], label=NAMES[m])
        ax.axhline(ref, color=TEXT, lw=1.0, ls="--")
        ax.text(len(seeds) - 0.5, ref, "true front", fontsize=8, color=TEXT2, ha="right", va="bottom")
        ax.set_xticks(range(len(seeds)), [f"seed {s}" for s in seeds])
        ax.set_ylabel("HV [GOPS x TOPS/W]")
        ax.set_title(ttl, fontsize=10)
        ax.grid(axis="x", visible=False)
    axs[0].legend(fontsize=8, loc="upper left")
    save(fig, "hv_bars.png")


def fig_curves(exp):
    methods = [m for m in ("llm", "skeleton", "random", "nsga") if m in exp["runs"][0]]
    fig, ax = plt.subplots(figsize=(6.8, 4.0))
    for m in methods:
        for i, r in enumerate(exp["runs"]):
            cur = r[m]["hv_curve"]
            if not cur:
                continue
            xs, ys = [0] + [c[0] for c in cur], [0] + [c[1] for c in cur]
            ax.step(xs, ys, where="post", color=COL[m], lw=1.6, alpha=0.9,
                    label=NAMES[m] if i == 0 else None)
    ax.axhline(exp["true_hv"], color=TEXT, lw=1.0, ls="--")
    ax.set_xlabel("budget units spent (tool calls; one full evaluation = 1 for the baselines)")
    ax.set_ylabel("HV of feasible front")
    ax.set_title("Anytime performance (all seeds)", fontsize=10)
    ax.legend(fontsize=8, loc="upper left")
    save(fig, "hv_vs_budget.png")


def fig_budget(exp):
    runs = [r for r in exp["runs"] if "llm" in r]
    if not runs:
        return
    agents = sorted({a for r in runs for a in r["llm"]["spent_by_agent"]})
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 3.6))
    ax = axs[0]
    bottom = [0] * len(runs)
    for i, a in enumerate(agents):
        v = [r["llm"]["spent_by_agent"].get(a, 0) for r in runs]
        ax.bar([f"seed {r['seed']}" for r in runs], v, bottom=bottom, color=C[i % len(C)], label=a,
               edgecolor="white", linewidth=2)
        bottom = [b + x for b, x in zip(bottom, v)]
    ax.set_ylabel("budget units")
    ax.set_title(f"Where the evaluation budget went (cap {exp['budget']})", fontsize=10)
    ax.legend(fontsize=8)
    ax.grid(axis="x", visible=False)
    ax = axs[1]
    roles = sorted({a for r in runs for a in r["llm"]["llm"]})
    bottom = [0] * len(runs)
    for i, a in enumerate(roles):
        v = [r["llm"]["llm"].get(a, {}).get("seconds", 0) / 60 for r in runs]
        ax.bar([f"seed {r['seed']}" for r in runs], v, bottom=bottom, color=C[i % len(C)], label=a,
               edgecolor="white", linewidth=2)
        bottom = [b + x for b, x in zip(bottom, v)]
    ax.set_ylabel("LLM wall time [min] (summed over threads)")
    ax.set_title("Where the LLM time went", fontsize=10)
    ax.legend(fontsize=8)
    ax.grid(axis="x", visible=False)
    save(fig, "budget_allocation.png")


def fig_architecture():
    fig, ax = plt.subplots(figsize=(9.5, 4.6))
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 6)
    ax.axis("off")

    def box(x, y, w, h, title, sub, color):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                    fc="white", ec=color, lw=2))
        ax.text(x + w / 2, y + h * 0.64, title, ha="center", va="center", fontsize=9.5, color=TEXT, weight="bold")
        ax.text(x + w / 2, y + h * 0.28, sub, ha="center", va="center", fontsize=7.6, color=TEXT2)

    def arrow(p, q, text="", dy=0.12, rad=0.0):
        ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=12, color=TEXT2, lw=1.2,
                                     connectionstyle=f"arc3,rad={rad}"))
        if text:
            ax.text((p[0] + q[0]) / 2, (p[1] + q[1]) / 2 + dy, text, fontsize=7.2, color=TEXT2, ha="center")

    box(3.6, 4.7, 2.8, 1.0, "Planner (LLM)", "WORK_ORDER: region, scripts, budget split", C[0])
    box(0.2, 2.6, 2.9, 1.2, "Device agent", "device_whatif, submit_devices\nW2 nanosheet model", C[2])
    box(3.55, 2.6, 2.9, 1.2, "Impl agent(s), 1 per script", "synthesize_and_time, submit_impl\nW8 tool: Yosys+OpenSTA", C[2])
    box(6.9, 2.6, 2.9, 1.2, "Aggregator (code)", "re-check claims, device x impl,\nW7 system model, failures", C[1])
    box(6.9, 0.3, 2.9, 1.3, "Release agent (LLM)", "get_front, release\nPolicy L3: sign-off gate", C[0])
    box(3.55, 0.3, 2.9, 1.3, "DesignMemory (SQLite)", "trials, Pareto, failure log,\npreference notes", C[6])
    box(0.2, 0.3, 2.9, 1.3, "Human (scripted)", "approve / reject + reason\n-> preference feedback", C[4])
    arrow((4.4, 4.7), (1.7, 3.8), "typed JSON")
    arrow((5.0, 4.7), (5.0, 3.8))
    arrow((2.4, 3.8), (7.6, 3.8), rad=-0.1)
    ax.text(6.2, 4.12, "DEVICE_SHORTLIST", fontsize=7.2, color=TEXT2, ha="center")
    arrow((6.45, 3.0), (6.9, 3.0))
    ax.text(6.67, 2.75, "IMPL_\nSHORTLIST", fontsize=6.5, color=TEXT2, ha="center", va="top")
    arrow((8.35, 2.6), (8.35, 1.6), "trials")
    arrow((7.6, 2.6), (6.1, 1.6), "log")
    arrow((6.9, 0.95), (6.45, 0.95))
    arrow((6.9, 0.65), (3.1, 0.65))
    ax.text(5.0, 0.12, "RELEASE_REQUEST -> gate -> human", fontsize=7.2, color=TEXT2, ha="center")
    arrow((3.1, 1.25), (3.55, 1.25))
    arrow((3.33, 1.6), (3.65, 4.75))
    ax.text(3.25, 2.2, "compact summary\n+ feedback", fontsize=7.2, color=TEXT2, ha="right")
    ax.set_title("Week 13 hierarchical DTCO team: fixed skeleton, LLM-chosen parameters, code-verified results",
                 fontsize=10, color=TEXT)
    save(fig, "architecture.png")


def fig_memory():
    p = RUNS / "week13" / "memory_demo" / "memory_demo.json"
    if not p.exists():
        return
    d = json.loads(p.read_text())
    sc = d["pareto_scaling"]
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.6))
    ax = axs[0]
    ax.plot([r["n"] for r in sc], [r["t_pareto_s"] for r in sc], "o-", color=C[0], label="DesignMemory.pareto")
    ax.plot([r["n"] for r in sc], [r["t_fast_s"] for r in sc], "s-", color=C[1], label="sort-based front + SQL load")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("trials in memory")
    ax.set_ylabel("time per front query [s]")
    ax.legend(fontsize=8)
    ax.set_title("Pareto query cost vs history length", fontsize=10)
    ax = axs[1]
    cc = d["context_chars"]
    labels = list(cc)
    ax.barh(labels, [cc[k] / 4 for k in labels], color=[C[2], C[3], C[0]])
    ax.set_xscale("log")
    for i, k in enumerate(labels):
        ax.text(cc[k] / 4 * 1.15, i, f"~{cc[k] // 4:,} tokens", va="center", fontsize=8, color=TEXT)
    ax.axvline(16384, color=TEXT2, ls="--", lw=1)
    ax.text(16384 * 1.1, 2.35, "16k context", fontsize=8, color=TEXT2)
    ax.set_xlabel("approx. tokens (chars / 4)")
    ax.set_title(f"What fits in the context ({d['n_total']:,} trials)", fontsize=10)
    ax.grid(axis="y", visible=False)
    save(fig, "memory_scaling.png")


def main() -> int:
    st = ws.Stack(live=False)
    fig_architecture()
    fig_landscape(st)
    fig_memory()
    for tag in ("full", "quick", "custom"):
        p = RUNS / "week13" / f"experiment_{tag}.json"
        if p.exists():
            exp = json.loads(p.read_text())
            print(f"[fig] using {p}")
            fig_fronts(exp)
            fig_hv(exp)
            fig_curves(exp)
            fig_budget(exp)
            break
    return 0


if __name__ == "__main__":
    sys.exit(main())
