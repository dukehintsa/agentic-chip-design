"""Capstone template - the LLM agent (acd.Agent ReAct loop, local model, governed by policy.py)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.agent import SYSTEM_DEFAULT, Agent  # noqa: E402
from cap_tools import SPEC  # noqa: E402

RULES = """
Design rules:
- First call synthesize_pe for a (clock_ns, abc_script); only then evaluate_array with the same values.
- A design is feasible when timing_met is true, gops >= {gops} and area_mm2 <= {area}.
- Shorter clock_ns gives more throughput, which lets you lower vdd; lower vdd raises TOPS/W.
- Larger n gives more throughput but more area (n=32 exceeds the area limit).
- Strategy: first find ONE feasible point (e.g. n=16, vdd=1.8), then lower vdd in steps of
  0.1-0.2 V while gops stays >= {gops}. Read the 'violations' field after every evaluation.
- When you have a feasible design with high tops_w_chip, call submit_design with exactly its values,
  then reply with 'FINAL:' and the submitted values. Never invent numbers."""


def goal_text(budget: dict) -> str:
    k, c = SPEC["knobs"], SPEC["constraints"]
    return (f"{SPEC['description']}\nConstraints: gops >= {c['gops_min']}, area_mm2 <= {c['area_mm2_max']}, "
            f"PE timing met.\nKnobs: clock_ns in {k['clock_ns']}, abc_script in {k['abc_script']}, n in {k['n']}, "
            f"vdd {k['vdd']['min']}-{k['vdd']['max']} V.\nBudget: {budget['synthesize_pe']} synthesize_pe calls and "
            f"{budget['evaluate_array']} evaluate_array calls. Then submit_design once.")


class SeededRetryLLM:
    """Pin seed/temperature; wait out a restarting local server instead of failing the run."""

    def __init__(self, llm, seed, temperature, tries=40, wait_s=15.0):
        self.llm, self.seed, self.temperature, self.tries, self.wait_s = llm, seed, temperature, tries, wait_s
        self.usage = llm.usage

    def chat(self, messages, tools=None, **kw):
        kw.setdefault("seed", self.seed)
        kw.setdefault("temperature", self.temperature)
        for i in range(self.tries):
            try:
                return self.llm.chat(messages, tools=tools, **kw)
            except RuntimeError as e:
                if ("Cannot reach" not in str(e) and "HTTP 5" not in str(e)) or i == self.tries - 1:
                    raise
                time.sleep(self.wait_s)


def run_agent(llm, reg, policy, budget: dict, trace: Path, verbose: bool = True) -> dict:
    c = SPEC["constraints"]
    agent = Agent(llm, reg, system=SYSTEM_DEFAULT + RULES.format(gops=c["gops_min"], area=c["area_mm2_max"]),
                  max_steps=budget["evaluate_array"] + budget["synthesize_pe"] + 3, trace_path=trace,
                  gate=policy.gate, tool_subset=["synthesize_pe", "evaluate_array", "submit_design"],
                  verbose=verbose)
    t0 = time.monotonic()
    res = agent.run(goal_text(budget))
    follow_up = False
    if not reg.submissions:
        # Contract violation: small models often write "FINAL" without calling submit_design (W13).
        # Recover with ONE short follow-up episode whose context is built from the evidence log
        # by code (not from the model's text). The report records that a follow-up was needed.
        feas = [r for r in reg.flow_evidence() if r["kind"] == "evaluate_array" and r["feasible"]]
        if feas:
            follow_up = True
            lines = "\n".join(f"- clock_ns={r['clock_ns']}, abc_script={r['abc_script']}, n={r['n']}, "
                              f"vdd={r['vdd']}: tops_w_chip={r['tops_w_chip']}" for r in feas)
            agent.max_steps = 3
            agent.tool_subset = ["submit_design"]     # only the missing action is allowed now
            res2 = agent.run("You stopped without calling submit_design. Feasible designs measured by the "
                             f"tools:\n{lines}\nCall submit_design with the values of the design you "
                             "choose (a tool call, not text), then reply FINAL.")
            res.final += "\n[follow-up] " + res2.final
            res.tool_calls += res2.tool_calls
    return {"final_text_unverified": res.final[:500], "steps": res.steps, "finished": res.success,
            "tool_calls": res.tool_calls, "follow_up": follow_up, "usage": llm.usage.as_dict(),
            "seconds": round(time.monotonic() - t0, 1)}
