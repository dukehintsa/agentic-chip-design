#!/usr/bin/env python3
"""Week 8 - agent vs baseline over several seeds (the honest comparison).

Methods (each starts from an EMPTY tool cache, so tool calls really run Yosys + OpenSTA):
  react       one ReAct agent with the default goal (run_agent.run)
  decomposed  one ReAct sub-agent per ABC script + verified, code-side aggregation
  baseline    scripted bisection over all three scripts (baseline.bisect_all), deterministic

Metrics: success (period, area and power match the full-sweep ground truth), partial
(the reported period is the true minimum for the script the agent reported), tool calls,
LLM calls, tokens, wall time. Needs runs/week08/truth.json (run baseline.py first).
Output: runs/week08/experiment.json and experiment.md

    python labs/week08/experiment.py --seeds 1 2 3 [--methods react decomposed]
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import baseline as bl  # noqa: E402
import eda_tools as et  # noqa: E402
import run_agent as ra  # noqa: E402
from acd.eda import run_dir  # noqa: E402


def partial_ok(out: dict, truth: dict) -> bool:
    g = out.get("grade") or {}
    s = next((s for s in ra.SCRIPTS if f"abc_script={s}" in out["final"].replace(" ", "")), None)
    per = truth["per_script"].get(s or "", {})
    return bool(g.get("period_ns") is not None and per.get("min_period_ns") == g["period_ns"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--methods", nargs="+", default=["react", "decomposed"])
    ap.add_argument("--temperature", type=float, default=0.5)
    a = ap.parse_args(argv)
    truth = json.loads((run_dir("week08") / "truth.json").read_text())
    rows = []
    for m in a.methods:
        for seed in a.seeds:
            reg = et.make_registry(out_dir=run_dir("week08", "exp_tools", f"{m}_{seed}"))
            if m == "react":
                out = ra.run(seed=seed, temperature=a.temperature, verbose=False, reg=reg, tag="exp-react")
            else:
                out = ra.run_decomposed(seed=seed, temperature=a.temperature, verbose=False, reg=reg)
            row = {"method": m, "seed": seed, "success": out["grade"]["success"],
                   "partial": partial_ok(out, truth), "final": out["final"][:300],
                   "tool_calls": out["tool_calls"], "tool_errors": out["tool_errors"],
                   "llm_calls": out["usage"]["calls"],
                   "tokens": out["usage"]["prompt_tokens"] + out["usage"]["completion_tokens"],
                   "prompt_tokens": out["usage"]["prompt_tokens"],
                   "completion_tokens": out["usage"]["completion_tokens"],
                   "seconds": out["seconds"], "periods_tried": out["periods_tried"]}
            rows.append(row)
            print(f"{m:10s} seed={seed} success={row['success']!s:5s} partial={row['partial']!s:5s} "
                  f"calls={row['tool_calls']:2d} llm={row['llm_calls']:2d} tok={row['tokens']:6d} "
                  f"t={row['seconds']:5.1f}s | {row['final'][:90]!r}", flush=True)
    t0 = time.monotonic()
    b = bl.bisect_all(et.make_registry(out_dir=run_dir("week08", "exp_tools", "baseline")), 5.0, 10.0)
    rows.append({"method": "baseline", "seed": None,
                 "success": b.get("min_period_ns") == truth["min_period_ns"]
                 and abs(b["area_um2"] - truth["area_um2"]) < 1e-6, "partial": True,
                 "final": f"period={b.get('min_period_ns')} ns, abc_script={b.get('abc_script')}, "
                          f"area={b.get('area_um2')} um^2, power={b.get('power_mw')} mW",
                 "tool_calls": b["calls"], "tool_errors": 0, "llm_calls": 0, "tokens": 0,
                 "prompt_tokens": 0, "completion_tokens": 0, "seconds": round(time.monotonic() - t0, 1),
                 "periods_tried": [[x["clock_ns"], x["abc_script"]] for x in b["log"]]})
    print(f"baseline   bisect_all: {rows[-1]['final']}  calls={b['calls']} t={rows[-1]['seconds']} s")

    summ = {}
    for m in a.methods + ["baseline"]:
        rs = [r for r in rows if r["method"] == m]
        summ[m] = {"n": len(rs), "success": sum(r["success"] for r in rs), "partial": sum(r["partial"] for r in rs),
                   "tool_calls_mean": round(st.mean(r["tool_calls"] for r in rs), 1),
                   "llm_calls_mean": round(st.mean(r["llm_calls"] for r in rs), 1),
                   "tokens_mean": round(st.mean(r["tokens"] for r in rs)),
                   "seconds_mean": round(st.mean(r["seconds"] for r in rs), 1)}
    (run_dir("week08") / "experiment.json").write_text(json.dumps({"truth": truth, "summary": summ, "rows": rows},
                                                                  indent=1))
    md = ["| method | runs | success | right period for its script | tool calls | LLM calls | tokens | wall time (s) |",
          "|---|---|---|---|---|---|---|---|"]
    for m, s in summ.items():
        md.append(f"| {m} | {s['n']} | {s['success']}/{s['n']} | {s['partial']}/{s['n']} | {s['tool_calls_mean']} | "
                  f"{s['llm_calls_mean']} | {s['tokens_mean']} | {s['seconds_mean']} |")
    (run_dir("week08") / "experiment.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
