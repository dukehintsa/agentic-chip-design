"""Capstone template - governance: autonomy level, budgets and the human sign-off gate.

Level L3 (conditional autonomy): the agent runs analysis tools on its own inside a budget, but
`submit_design` is a sign-off tool and needs a human approval. In batch runs the "human" is a
scripted reviewer that approves only designs whose feasibility is in the evidence log; pass
interactive=True to be asked on the terminal instead. Justify your own level in the report.
"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.governance import Policy  # noqa: E402


# --8<-- [start:scripted_reviewer]
def scripted_reviewer(evidence):
    """Approve a submission only if the same knobs were evaluated and found feasible by the tools."""
    def approve(tool: str, args: dict) -> bool:
        try:
            key = (float(args["clock_ns"]), args["abc_script"], int(args["n"]), round(float(args["vdd"]), 2))
        except (KeyError, TypeError, ValueError):
            return False
        for r in evidence.rows():
            if r["kind"] == "evaluate_array" and \
                    (r["clock_ns"], r["abc_script"], r["n"], round(r["vdd"], 2)) == key:
                return bool(r["feasible"])
        return False
    return approve
# --8<-- [end:scripted_reviewer]


def make_policy(evidence, budget: dict, level: int = 3, interactive: bool = False) -> Policy:
    return Policy(level=level,
                  signoff_tools={"submit_design"},
                  forbidden_tools=set(),
                  max_calls={**budget, "submit_design": 2},
                  approver=None if interactive else scripted_reviewer(evidence))
