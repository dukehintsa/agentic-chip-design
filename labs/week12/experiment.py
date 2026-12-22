#!/usr/bin/env python3
"""Week 12 - agent vs random search vs Bayesian optimisation at equal budget, several seeds.

Each method gets N_FAST fast (synth+STA) and N_PNR slow (place/CTS/global-route + evaluator)
evaluations. Score = shortest clock period that the SignoffEvaluator calls clean (lower is better).
Writes runs/week12/experiment.json and docs/assets/week12/best_so_far.png.

    python labs/week12/experiment.py --seeds 1 2 3                 # all three methods
    python labs/week12/experiment.py --seeds 1 --methods random bo # no LLM needed
    python labs/week12/experiment.py --plot-only                   # redraw from experiment.json
"""
from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))
import baselines  # noqa: E402
import closure_agent  # noqa: E402
from acd.eda import run_dir  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week12"
COLORS = {"agent": "#257de0", "random": "#f47230", "bo": "#00b894"}   # categorical slots 1-3
LABELS = {"agent": "LLM agent (Qwen3-4B)", "random": "random search", "bo": "Bayesian opt. (GP-EI)"}


def best_so_far(history: list[dict], fidelity: str) -> list[float | None]:
    """After each evaluation (x axis = all evaluations in call order): for 'pnr' the best
    evaluator-clean period so far; for 'synth' the best est_min_period_ns so far."""
    out, best = [], None
    for h in history:
        p = None
        if fidelity == "pnr" and h["fidelity"] == "pnr" and h["clean"]:
            p = h["knobs"]["clock_ns"]
        if fidelity == "synth" and h["fidelity"] == "synth" and h.get("est_min_period_ns"):
            p = h["est_min_period_ns"]
        if p is not None:
            best = p if best is None else min(best, p)
        out.append(best)
    return out


def plot(rows: list[dict], path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.4), sharey=True, sharex=True)
    for ax, fid, title in ((axes[0], "synth", "fast fidelity: best estimated min period"),
                           (axes[1], "pnr", "slow fidelity: best evaluator-clean period after PnR")):
        for m in COLORS:
            first = True
            for r in [r for r in rows if r["method"] == m]:
                y = best_so_far(r["history"], fid)
                x = list(range(1, len(y) + 1))
                xs = [a for a, b in zip(x, y) if b is not None]
                ys = [b for b in y if b is not None]
                if not ys:
                    continue
                off = {"agent": -0.04, "random": 0.0, "bo": 0.04}[m]   # de-overlap identical steps
                ax.step(xs, [v + off for v in ys], where="post", color=COLORS[m], lw=2, alpha=0.85,
                        label=LABELS[m] if first else None)
                ax.plot(xs[-1], ys[-1] + off, "o", ms=8, color=COLORS[m], mec="white", mew=2)
                first = False
        ax.axhline(5.0, color="#666666", lw=1, ls="--")
        ax.text(0.02, 5.03, "5 ns (commercial-synthesis reference)", color="#666666", fontsize=8, va="bottom",
                transform=ax.get_yaxis_transform())
        ax.set_title(title, fontsize=10, color="#191919")
        ax.set_xlabel("evaluation count (fast + PnR, in call order)")
        ax.grid(alpha=0.25, lw=0.6)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    axes[0].set_ylabel("clock period (ns), lower is better")
    axes[1].set_xlim(0.5, 11.5)
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, fontsize=9, loc="lower center", ncol=3,
               bbox_to_anchor=(0.5, -0.04))
    fig.text(0.5, -0.09, "one line per seed; small vertical offsets separate identical curves; "
             "marker = final value; budget = 8 fast + 3 PnR evaluations", ha="center", fontsize=8, color="#666666")
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=130, bbox_inches="tight")
    plt.close(fig)


def summary(rows: list[dict]) -> dict:
    out = {}
    for m in COLORS:
        rr = [r for r in rows if r["method"] == m]
        if not rr:
            continue
        b = [r["best_period_ns"] for r in rr]
        ok = [x for x in b if x is not None]
        out[m] = {"seeds": [r["seed"] for r in rr], "best_period_ns": b,
                  "mean_best_ns": round(stats.mean(ok), 3) if ok else None,
                  "n_success": len(ok), "fast_used": [r["fast_used"] for r in rr],
                  "pnr_used": [r["pnr_used"] for r in rr],
                  "rtl_of_best": [(r.get("best_knobs") or {}).get("rtl") for r in rr],
                  "seconds": [r["seconds"] for r in rr]}
        if m == "agent":
            out[m].update({"llm_calls": [r["usage"]["calls"] for r in rr],
                           "tool_errors": [r["tool_errors"] for r in rr],
                           "claim_verified": [r["claim_verified"] for r in rr],
                           "finished": [r["finished"] for r in rr]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--methods", nargs="+", default=["random", "bo", "agent"], choices=list(COLORS))
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--plot-only", action="store_true")
    ap.add_argument("--resume", action="store_true", help="keep finished (method, seed) rows from --out")
    ap.add_argument("--out", default="experiment.json")
    a = ap.parse_args(argv)
    p = run_dir("week12") / a.out
    if a.plot_only:
        rows = json.loads(p.read_text())["rows"]
    else:
        rows = json.loads(p.read_text())["rows"] if a.resume and p.exists() else []
        done = {(r["method"], r["seed"]) for r in rows}
        t0 = time.time()
        for s in a.seeds:
            for m in a.methods:
                if (m, s) in done:
                    print(f"=== {m} seed {s}: already in {p.name} (--resume) ===")
                    continue
                print(f"=== {m} seed {s} ===", flush=True)
                if m == "agent":
                    r = closure_agent.run_episode(s, a.temperature, verbose=False)
                else:
                    r = baselines.run(m, s)
                rows.append(r)
                print(f"    best period {r['best_period_ns']} ns  knobs {r.get('best_knobs')}  "
                      f"fast {r['fast_used']} pnr {r['pnr_used']}  {r['seconds']} s", flush=True)
                p.write_text(json.dumps({"rows": rows}, indent=1, default=str))
        print(f"total {time.time() - t0:.0f} s")
    summ = summary(rows)
    p.write_text(json.dumps({"rows": rows, "summary": summ}, indent=1, default=str))
    plot(rows, ASSETS / ("best_so_far.png" if a.out == "experiment.json" else Path(a.out).stem + ".png"))
    print(json.dumps(summ, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
