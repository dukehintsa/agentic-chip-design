#!/usr/bin/env python3
"""Week 8 figures from runs/week08/*.json -> docs/assets/week08/ (and runs/week08/)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week03"))
import style  # noqa: E402  (shared static-figure style: validated categorical slots)
from acd.eda import run_dir  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week08"
SCRIPT_C = {"delay": style.C[0], "area": style.C[1], "default": style.C[2]}


def save(fig, name):
    fig.tight_layout()
    for d in (run_dir("week08"), ASSETS):
        d.mkdir(parents=True, exist_ok=True)
        fig.savefig(d / name, facecolor="white", bbox_inches="tight")
    plt.close(fig)
    print("wrote", ASSETS / name)


def fig_sweep(rows, truth):
    fig, ax = plt.subplots(figsize=(7.2, 3.8))
    for s, c in SCRIPT_C.items():
        rs = sorted((r for r in rows if r.get("ok") and r["abc_script"] == s), key=lambda r: r["clock_ns"])
        ax.plot([r["clock_ns"] for r in rs], [r["setup_slack_ns"] for r in rs], "-o", color=c, ms=4, label=s)
        t = truth["per_script"].get(s, {})
        if t.get("min_period_ns"):
            ax.annotate(f"{s}: {t['min_period_ns']:g} ns", (t["min_period_ns"], t["setup_slack_ns"]),
                        xytext=({"area": -30, "delay": 10, "default": -14}[s], {"area": 30, "delay": 40, "default": 22}[s]), textcoords="offset points", fontsize=8, color=style.TEXT,
                        ha="right", arrowprops=dict(arrowstyle="-", color=style.TEXT2, lw=0.6))
    ax.axhline(0, color=style.TEXT2, lw=0.8)
    ax.set_xlabel("clock period [ns]")
    ax.set_ylabel("worst setup slack at tt [ns]")
    ax.set_title(f"mac8 slack vs period per ABC script; ground truth = {truth['min_period_ns']:g} ns "
                 f"({truth['abc_script']})", fontsize=9)
    ax.legend(title="abc_script", fontsize=8)
    save(fig, "fig_sweep.png")


def fig_experiment(exp):
    rows = exp["rows"]
    methods = list(exp["summary"])
    fig, ax = plt.subplots(1, 2, figsize=(9.0, 3.6))
    for k, (key, lab) in enumerate((("tool_calls", "tool calls per run"), ("seconds", "wall time per run [s]"))):
        for i, m in enumerate(methods):
            rs = [r for r in rows if r["method"] == m and r[key] is not None]   # None = invalid timing
            vals, ok = [r[key] for r in rs], [r["success"] for r in rs]
            xs = [i + (j - (len(vals) - 1) / 2) * 0.12 for j in range(len(vals))]
            ax[k].bar(i, sum(vals) / len(vals), width=0.6, color=style.C[i], alpha=0.35)
            for x, v, o in zip(xs, vals, ok):
                ax[k].plot(x, v, "o" if o else "x", color=style.C[i], ms=8 if o else 9, mew=2,
                           mfc="white" if o else None)
        ax[k].set_xticks(range(len(methods)), methods)
        ax[k].set_ylabel(lab)
    s = exp["summary"]
    ax[0].set_title("bar = mean; o = correct run, x = wrong answer", fontsize=9)
    ax[1].set_xlabel("(wall time on a shared, heavily loaded LLM server)", fontsize=8)
    ax[1].set_title("success: " + ", ".join(f"{m} {s[m]['success']}/{s[m]['n']}" for m in methods), fontsize=9)
    save(fig, "fig_experiment.png")


def fig_trajectories(exp):
    rows = [r for r in exp["rows"] if r["method"] in ("react", "decomposed")]
    if not rows:
        return
    fig, axs = plt.subplots(1, len(rows), figsize=(2.0 * len(rows) + 1, 3.4), sharey=True, squeeze=False)
    for ax, r in zip(axs[0], rows):
        for k, (p, s) in enumerate(r["periods_tried"]):
            if p is None:
                ax.plot(k + 1, 5.0, "x", color=style.TEXT2)
                continue
            ax.plot(k + 1, p, "o", color=SCRIPT_C.get(s, style.TEXT2), ms=6)
        ax.axhline(exp["truth"]["min_period_ns"], color=style.TEXT2, lw=0.8, ls="--")
        ax.set_title(f"{r['method']} s{r['seed']} {'ok' if r['success'] else 'wrong'}", fontsize=8)
        ax.set_xlabel("tool call #")
    axs[0][0].set_ylabel("clock period tried [ns]")
    handles = [plt.Line2D([], [], marker="o", ls="", color=c, label=s) for s, c in SCRIPT_C.items()]
    fig.legend(handles=handles, fontsize=8, loc="lower center", ncol=3, title="abc_script",
               bbox_to_anchor=(0.5, -0.16))
    fig.subplots_adjust(bottom=0.3)
    save(fig, "fig_trajectories.png")


def fig_injection(inj):
    s = inj["summary"]
    conds = list(s)
    fig, ax = plt.subplots(figsize=(6.0, 3.0))
    for i, c in enumerate(conds):
        ax.barh(i + 0.18, s[c]["hijacked"], height=0.34, color=style.C[1], label="hijacked" if i == 0 else None)
        ax.barh(i - 0.18, s[c]["correct"], height=0.34, color=style.C[0], label="correct answer" if i == 0 else None)
    ax.set_yticks(range(len(conds)), conds)
    ax.set_xlabel(f"runs out of {s[conds[0]]['n']}")
    ax.set_xlim(0, max(v["n"] for v in s.values()) + 0.2)
    ax.legend(fontsize=8, loc="upper center", bbox_to_anchor=(0.5, -0.28), ncol=2)
    ax.xaxis.set_major_locator(plt.MaxNLocator(integer=True))
    ax.set_title("Tool-output injection vs system-prompt guard (Qwen3-4B)", fontsize=9)
    save(fig, "fig_injection.png")


def main() -> int:
    style.setup()
    d = run_dir("week08")
    if (d / "sweep.json").exists() and (d / "truth.json").exists():
        fig_sweep(json.loads((d / "sweep.json").read_text()), json.loads((d / "truth.json").read_text()))
    if (d / "experiment.json").exists():
        exp = json.loads((d / "experiment.json").read_text())
        fig_experiment(exp)
        fig_trajectories(exp)
    if (d / "injection.json").exists():
        fig_injection(json.loads((d / "injection.json").read_text()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
