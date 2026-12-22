#!/usr/bin/env python3
"""Week 8 - your first offline EDA agent (ReAct over typed EDA tools, local LLM).

    python labs/week08/run_agent.py                       # default goal, one ReAct agent, seed 0
    python labs/week08/run_agent.py --seed 3 --temperature 0.5
    python labs/week08/run_agent.py --decompose           # one small ReAct sub-agent per ABC script
    python labs/week08/run_agent.py --plan                # LLM writes a JSON plan first (plan-and-execute)
    python labs/week08/run_agent.py --quick               # 1 tool, <=3 steps: CPU / offline smoke test
    python labs/week08/run_agent.py --goal "Is mac8 timing-clean at 9 ns with the area script?"

Every message, tool call and observation is appended to a JSONL trace in runs/week08/traces/
(one file per agent); every synthesis result is also stored as a trial in the SQLite design
memory runs/week08/memory.sqlite. The FINAL answer is graded against runs/week08/truth.json
(written by baseline.py) when that file exists and the goal is the default one.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import eda_tools as et  # noqa: E402
from acd.agent import SYSTEM_DEFAULT, Agent  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.llm import LocalLLM, extract_json  # noqa: E402
from acd.memory import DesignMemory  # noqa: E402

DEFAULT_GOAL = ("Find the smallest clock period (in 0.25 ns steps) at which mac8 meets setup timing "
                "at the tt corner, and report area and power there.")
QUICK_GOAL = ("Check whether mac8 meets setup timing at a clock period of 8.0 ns at the tt corner "
              "(abc_script 'area'), and report the setup slack, area and power.")
SUB_GOAL = ("Find the smallest clock period (in 0.25 ns steps, at most 10.0 ns) at which mac8 meets "
            "setup timing at the tt corner using abc_script='{s}', and report area and power there. "
            "If even 10.0 ns fails, say so.")
SCRIPTS = ("delay", "area", "default")

# Task-specific engineering knowledge, kept short: success criterion, grid, procedure, answer format.
RULES = """

Rules for timing tasks:
- A clock period meets timing when setup_slack_ns >= 0 (meets_timing = true).
- Clock periods must be on the 0.25 ns grid (e.g. 6.75, 7.0, 7.25).
- est_grid_period_ns is the first grid period worth trying; confirm it by running the tool.
- A period P is proven smallest when P meets and P-0.25 does not (same abc_script).
{procedure}
Final answer format: FINAL: period=<P> ns, abc_script=<s>, area=<A> um^2, power=<W> mW"""
PROC_ALL = """- The abc_script choice changes the result: compare 'delay', 'area' and 'default'.
Procedure: for EACH abc_script, run at 8.0 ns, then at its est_grid_period_ns, then step by 0.25 ns
until P meets and P-0.25 fails. Report the script with the smallest P."""
PROC_ONE = """Procedure: run at 8.0 ns, then at est_grid_period_ns, then step by 0.25 ns (down if it
meets, up if it fails) until P meets and P-0.25 fails."""
SYSTEM = SYSTEM_DEFAULT + RULES.format(procedure=PROC_ALL)
SYSTEM_SUB = SYSTEM_DEFAULT + RULES.format(procedure=PROC_ONE)
# --quick: answer exactly the question asked (no search procedure), so 1 tool call + FINAL suffices
SYSTEM_QUICK = SYSTEM_DEFAULT + """
Do only what the user asks; do not explore other clock periods.
Final answer format: FINAL: meets=<yes/no>, slack=<S> ns, area=<A> um^2, power=<W> mW"""

PLAN_PROMPT = """You are planning an EDA task for a tool-using agent. Tools available:
{tools}
Goal: {goal}
Return ONLY a JSON object {{"steps": ["...", "..."]}} with 3-6 short, concrete steps (name tools and values)."""


class SeededLLM:
    """Wrap LocalLLM so every request carries a sampling seed and temperature."""

    def __init__(self, llm: LocalLLM, seed: int | None, temperature: float | None):
        self.llm, self.seed, self.temperature = llm, seed, temperature
        self.usage = llm.usage

    def chat(self, messages, tools=None, **kw):
        kw.setdefault("seed", self.seed)
        kw.setdefault("temperature", self.temperature)
        return self.llm.chat(messages, tools=tools, **kw)


def _args(entry: dict) -> dict:
    a = entry["args"]
    try:
        a = json.loads(a) if isinstance(a, str) else a
    except json.JSONDecodeError:
        return {}
    return a if isinstance(a, dict) else {}


def make_plan(llm, reg, goal: str, tools: list[str]) -> list[str]:
    """Plan-and-execute: one LLM call that decomposes the goal into steps (JSON)."""
    desc = "\n".join(f"- {s['function']['name']}: {s['function']['description'][:120]}"
                     for s in reg.schemas(tools))
    txt = llm.chat([{"role": "user", "content": PLAN_PROMPT.format(tools=desc, goal=goal)}])["content"]
    try:
        steps = extract_json(txt).get("steps", [])
        return [str(s) for s in steps][:6]
    except (ValueError, AttributeError):
        return []


def run(goal: str = DEFAULT_GOAL, seed: int | None = 0, temperature: float | None = 0.2,
        max_steps: int = 14, tools: list[str] | None = None, plan: bool = False,
        trace: Path | None = None, system: str = SYSTEM, verbose: bool = True,
        reg=None, memory: Path | None = None, gate=None, llm=None, tag: str = "agent") -> dict:
    """Run one agent episode; returns a JSON-able summary (also used by experiment.py)."""
    reg = reg if reg is not None else et.make_registry()
    tools = tools or ["synthesize_and_time", "read_report"]
    llm = llm or SeededLLM(LocalLLM(), seed, temperature)
    mem = DesignMemory(memory or run_dir("week08") / "memory.sqlite")
    n_log0 = len(reg.log)

    def on_obs(name, args, result):           # episodic memory: every evaluated design point
        if name == "synthesize_and_time" and result.get("ok"):
            mem.add_trial("mac8_min_period", {k: result[k] for k in ("clock_ns", "abc_script")},
                          {k: result[k] for k in ("setup_slack_ns", "area_um2", "power_mw")},
                          "ok", agent=f"week08-{tag}-seed{seed}")

    context, plan_steps = None, []
    if plan:
        plan_steps = make_plan(llm, reg, goal, tools)
        if plan_steps:
            context = "Plan:\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(plan_steps))
    trace = trace or run_dir("week08", "traces") / f"{tag}_seed{seed}_{time.strftime('%H%M%S')}.jsonl"
    u0 = dict(llm.usage.as_dict())
    agent = Agent(llm, reg, system=system, max_steps=max_steps, trace_path=trace,
                  tool_subset=tools, on_observation=on_obs, verbose=verbose, gate=gate)
    t0 = time.monotonic()
    res = agent.run(goal, context=context)
    calls = reg.log[n_log0:]
    u1 = llm.usage.as_dict()
    out = {"goal": goal, "seed": seed, "temperature": temperature, "plan": plan_steps,
           "final": res.final, "success_flag": res.success, "steps": res.steps,
           "tool_calls": res.tool_calls, "tool_errors": sum(1 for e in calls if not e["result"].get("ok")),
           "periods_tried": [[_args(e).get("clock_ns"), _args(e).get("abc_script", "delay")]
                             for e in calls if e["tool"] == "synthesize_and_time"],
           "usage": {k: round(u1[k] - u0.get(k, 0), 2) for k in u1},
           "seconds": round(time.monotonic() - t0, 1), "trace": str(trace)}
    _grade(out, goal)
    return out


def run_decomposed(seed: int | None = 0, temperature: float | None = 0.2, max_steps: int = 8,
                   verbose: bool = True, reg=None, llm=None) -> dict:
    """Decomposition: a scripted planner splits the goal into one sub-goal per ABC script,
    a fresh ReAct sub-agent (small context) solves each, and code aggregates the answers."""
    reg = reg if reg is not None else et.make_registry()
    llm = llm or SeededLLM(LocalLLM(), seed, temperature)
    t0 = time.monotonic()
    subs = []
    for s in SCRIPTS:
        r = run(SUB_GOAL.format(s=s), seed, temperature, max_steps, ["synthesize_and_time"],
                system=SYSTEM_SUB, verbose=verbose, reg=reg, llm=llm, tag=f"sub-{s}")
        r["script"] = s
        r["parsed"] = et.grade_answer(r["final"], {"min_period_ns": -1})   # parse only
        subs.append(r)
    # Verify each sub-claim against the tool results actually observed (never trust the text):
    # the claimed period must have been run for that script and must meet timing.
    ok = []
    for r in subs:
        p = r["parsed"]["period_ns"]
        obs = reg.synth_cache.get(("mac8", round(p, 4), r["script"])) if p else None
        r["verified"] = bool(obs and obs["meets_timing"])
        if r["verified"]:
            ok.append((p, r["script"], obs))
    if ok:
        p, s, obs = min(ok, key=lambda x: (x[0], x[2]["area_um2"]))
        final = (f"FINAL: period={p:g} ns, abc_script={s}, "
                 f"area={obs['area_um2']} um^2, power={obs['power_mw']} mW")
    else:
        final = "FINAL: no sub-agent found a verified period that meets timing"
    out = {"goal": DEFAULT_GOAL, "mode": "decomposed", "seed": seed, "temperature": temperature,
           "final": final, "success_flag": bool(ok),
           "steps": sum(r["steps"] for r in subs), "tool_calls": sum(r["tool_calls"] for r in subs),
           "tool_errors": sum(r["tool_errors"] for r in subs),
           "periods_tried": [pt for r in subs for pt in r["periods_tried"]],
           "usage": {k: round(sum(r["usage"][k] for r in subs), 2) for k in subs[0]["usage"]},
           "seconds": round(time.monotonic() - t0, 1),
           "sub_finals": {r["script"]: r["final"][:200] for r in subs},
           "sub_verified": {r["script"]: r["verified"] for r in subs},
           "traces": [r["trace"] for r in subs]}
    _grade(out, DEFAULT_GOAL)
    return out


def _grade(out: dict, goal: str) -> None:
    truth_p = run_dir("week08") / "truth.json"
    if truth_p.exists() and goal == DEFAULT_GOAL:
        out["grade"] = et.grade_answer(out["final"], json.loads(truth_p.read_text()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Week 8 ReAct EDA agent (local LLM, offline)")
    ap.add_argument("--goal", default=None)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--temperature", type=float, default=0.2)
    ap.add_argument("--max-steps", type=int, default=14)
    ap.add_argument("--plan", action="store_true", help="plan-and-execute: the LLM makes a JSON plan first")
    ap.add_argument("--decompose", action="store_true", help="one ReAct sub-agent per ABC script")
    ap.add_argument("--quick", action="store_true", help="tiny run (1 tool, <=3 steps) for CPU/offline checks")
    ap.add_argument("--trace", default=None, help="JSONL trace path (default runs/week08/traces/...)")
    a = ap.parse_args(argv)
    if not LocalLLM().health():
        print("Local LLM not reachable at $ACD_LLM_URL. Start it: bash setup/start_llm.sh", file=sys.stderr)
        return 2
    if a.decompose:
        out = run_decomposed(a.seed, a.temperature, min(a.max_steps, 8))
    elif a.quick:
        out = run(a.goal or QUICK_GOAL, a.seed, a.temperature, min(a.max_steps, 3), ["synthesize_and_time"],
                  trace=Path(a.trace) if a.trace else None, system=SYSTEM_QUICK, tag="quick")
    else:
        out = run(a.goal or DEFAULT_GOAL, a.seed, a.temperature, a.max_steps, None, a.plan,
                  Path(a.trace) if a.trace else None)
    print("\n=== summary ===")
    print(json.dumps({k: v for k, v in out.items() if k not in ("goal", "periods_tried")}, indent=1))
    print("periods tried:", " ".join(f"{p}/{s}" for p, s in out["periods_tried"]))
    return 0 if out["success_flag"] else 1


if __name__ == "__main__":
    sys.exit(main())
