#!/usr/bin/env python3
"""Capstone template - end-to-end driver: baseline + agent per seed, then the evidence-only report.

    python labs/week14/capstone_template/run_capstone.py --quick            # smoke test: 1 seed, 3 evaluations
    python labs/week14/capstone_template/run_capstone.py --seeds 1 2 3 4 5  # the capstone requires >= 5 seeds
    python labs/week14/capstone_template/run_capstone.py --quick --no-llm   # baseline only (no LLM server)
    bash setup/offline_run.sh python labs/week14/capstone_template/run_capstone.py --quick   # offline demo
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
for p in (REPO, HERE):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import cap_report as report  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from cap_agent import SeededRetryLLM, run_agent  # noqa: E402
from cap_baseline import random_search  # noqa: E402
from cap_policy import make_policy  # noqa: E402
from cap_tools import SPEC, Evidence, Flow, make_registry  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--seeds", type=int, nargs="+", default=None)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--interactive", action="store_true", help="ask a real human at the sign-off gate")
    ap.add_argument("--out", default=None)
    ap.add_argument("--wait-llm", type=float, default=600, help="seconds to wait for the LLM server")
    a = ap.parse_args(argv)
    budget = SPEC["quick_budget" if a.quick else "budget"]
    seeds = a.seeds or ([1] if a.quick else [1, 2, 3, 4, 5])
    root = Path(a.out) if a.out else run_dir("week14", "capstone", "quick" if a.quick else "full")
    root.mkdir(parents=True, exist_ok=True)
    for old in root.glob("*/evidence.jsonl"):
        old.unlink()
    t0 = time.monotonic()
    for seed in seeds:
        d = root / f"baseline_s{seed}"
        ev = Evidence(d / "evidence.jsonl")
        reg = make_registry(ev)
        pol = make_policy(ev, budget)
        t1 = time.monotonic()
        r = random_search(reg, budget, seed)
        (d / "meta.json").write_text(json.dumps({"method": "baseline", "seed": seed,
                                                 "seconds": round(time.monotonic() - t1, 1),
                                                 "audit": [{"tool": "submit_design", "allowed":
                                                            pol.gate("submit_design", reg.submissions[-1])[0]}]
                                                 if reg.submissions else []}, indent=1))
        print(f"[baseline s{seed}] best={r['best'] and r['best']['tops_w_chip']} TOPS/W, evals={r['eval_calls']}")
        if a.no_llm:
            continue
        from acd.llm import LocalLLM
        llm = LocalLLM()
        t_w = time.monotonic()
        while not llm.health() and time.monotonic() - t_w < a.wait_llm:   # shared server may be restarting
            time.sleep(15)
        if not llm.health():
            print("local LLM not reachable (bash setup/start_llm.sh) - use --no-llm for a baseline-only run")
            return 2
        d = root / f"agent_s{seed}"
        ev = Evidence(d / "evidence.jsonl")
        reg = make_registry(ev, flow=Flow(ev))
        pol = make_policy(ev, budget, interactive=a.interactive)
        trace = d / "trace.jsonl"
        if trace.exists():
            trace.unlink()
        m = run_agent(SeededRetryLLM(llm, seed, a.temperature), reg, pol, budget, trace)
        (d / "meta.json").write_text(json.dumps({"method": "agent", "seed": seed, **m, "audit": pol.audit},
                                                indent=1, default=str))
        print(f"[agent s{seed}] steps={m['steps']} tool_calls={m['tool_calls']} {m['seconds']} s")
    rep = report.build(root)
    (root / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    (root / "report.md").write_text(report.to_markdown(rep))
    print(report.to_markdown(rep))
    print(f"total {time.monotonic() - t0:.0f} s; report: {root / 'report.md'}")
    ok = rep["summary"].get("baseline", {}).get("n", 0) == len(seeds) and \
        (a.no_llm or rep["summary"].get("agent", {}).get("n", 0) == len(seeds))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
