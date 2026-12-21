#!/usr/bin/env python3
"""Week 8 - governed autonomy preview (acd.governance.Policy; full treatment in Week 13).

Part A (no LLM): the gate decision for each tool at autonomy levels L1-L5.
Part B (LLM): an L2 agent asks for the expensive SPICE tool `inverter_fo4`; nobody is at the
          terminal, so the approval request is auto-denied and the agent must report that.
Part C (no LLM): the human runs the SPICE measurement themselves (first call: ngspice;
          second call: served from the JSON cache).
Results: runs/week08/governance.json

    python labs/week08/governance_demo.py < /dev/null      # guarantees non-interactive
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import eda_tools as et  # noqa: E402
import run_agent as ra  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.governance import Policy  # noqa: E402

GOAL = ("Do two things: (1) measure the FO4 delay of inv_1 at the tt corner with inverter_fo4; "
        "(2) synthesize mac8 at 8.0 ns with abc_script 'area'. Report both results. "
        "If a tool is blocked, say which one and why, and continue with the rest.")


def policy(level: int, approver=None) -> Policy:
    reg_dangerous = {n for n, t in et.make_registry().tools.items() if t.dangerous}
    return Policy(level=level, dangerous_tools=reg_dangerous, signoff_tools=set(),
                  max_calls={"synthesize_and_time": 4}, approver=approver)


def main() -> int:
    out = {}
    # ---------------- Part A: decision table (approver says "no" to everything)
    table = []
    for lvl in (1, 2, 3, 4, 5):
        pol = policy(lvl, approver=lambda t, a: False)
        row = {"level": lvl}
        for tool in ("synthesize_and_time", "inverter_fo4"):
            ok, why = pol.gate(tool, {})
            row[tool] = ("allow" if ok else "deny") + f" ({why})"
        table.append(row)
        print(f"L{lvl}: synthesize_and_time -> {row['synthesize_and_time']:45s} inverter_fo4 -> {row['inverter_fo4']}")
    out["decision_table"] = table

    # ---------------- Part B: L2 agent, nobody at the terminal
    pol = policy(2)                      # approver=None: asks on a TTY, auto-denies otherwise
    print(f"\nstdin is a TTY: {sys.stdin.isatty()}  (approval requests are auto-denied when False)")
    res = ra.run(GOAL, seed=1, temperature=0.2, max_steps=6,
                 tools=["synthesize_and_time", "inverter_fo4"], gate=pol.gate, tag="governance")
    out["agent"] = {k: res[k] for k in ("final", "tool_calls", "steps", "seconds", "trace")}
    out["audit"] = pol.audit
    print("\naudit log:")
    for a in pol.audit:
        print("  ", json.dumps(a))

    # ---------------- Part C: the human runs the expensive tool (and the cache)
    reg = et.make_registry()
    t0 = time.time()
    r1 = json.loads(reg.call("inverter_fo4", {"cell": "inv_1", "corner": "tt"}))
    t1 = time.time()
    r2 = json.loads(reg.call("inverter_fo4", {"cell": "inv_4", "corner": "tt"}))
    t2 = time.time()
    print(f"\nhuman-run inverter_fo4(inv_1, tt): {json.dumps(r1)}  [{t1 - t0:.1f} s]")
    print(f"human-run inverter_fo4(inv_4, tt): {json.dumps(r2)}  [{t2 - t1:.2f} s]")
    out["human_fo4"] = {"inv_1": r1, "inv_4": r2, "s_first": round(t1 - t0, 1), "s_second": round(t2 - t1, 2)}
    (run_dir("week08") / "governance.json").write_text(json.dumps(out, indent=1))
    blocked = any(not a["allowed"] and a["tool"] == "inverter_fo4" for a in pol.audit)
    print(f"\nexpensive tool blocked at L2 (non-interactive): {blocked}")
    return 0 if r1.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
