"""Governed autonomy (Week 13).

Autonomy levels used in this course (adapted from SAE J3016 driving levels):

  L1  Assist      - agent only suggests; a human runs every tool.
  L2  Partial     - agent runs read-only / analysis tools; every state-changing
                    or expensive tool needs human approval.
  L3  Conditional - agent runs everything inside a sandbox and budget; human
                    approves at signoff gates (e.g. tape-out-like 'release').
  L4  High        - agent runs and signs off within a policy envelope; humans
                    audit traces afterwards.
  L5  Full        - no human in the loop (not permitted in this course).

A Policy turns these into a gate function for `acd.agent.Agent(gate=...)`.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class Policy:
    level: int = 3
    dangerous_tools: set[str] = field(default_factory=set)   # need approval below L4
    signoff_tools: set[str] = field(default_factory=set)     # need approval below L4 even at L3
    forbidden_tools: set[str] = field(default_factory=set)
    max_calls: dict[str, int] = field(default_factory=dict)  # per-tool budget
    # approver(tool, args) -> bool; default asks on the terminal, or auto-denies if non-interactive
    approver: Callable[[str, dict], bool] | None = None
    audit: list = field(default_factory=list)
    _counts: dict = field(default_factory=dict)

    def _approve(self, tool: str, args: dict) -> bool:
        if self.approver:
            return self.approver(tool, args)
        if not sys.stdin.isatty():
            return False
        ans = input(f"\n[HUMAN GATE] Agent wants to run {tool}({json.dumps(args)}). Approve? [y/N] ")
        return ans.strip().lower().startswith("y")

    def gate(self, tool: str, args: dict) -> tuple[bool, str]:
        def decide(ok, why):
            self.audit.append({"tool": tool, "args": args, "allowed": ok, "why": why})
            return ok, why

        if self.level >= 5:
            return decide(False, "L5 (no human oversight) is not permitted by course policy")
        if tool in self.forbidden_tools:
            return decide(False, f"{tool} is forbidden by policy")
        n = self._counts.get(tool, 0)
        if tool in self.max_calls and n >= self.max_calls[tool]:
            return decide(False, f"budget for {tool} exhausted ({self.max_calls[tool]} calls)")
        needs_human = (
            self.level <= 1
            or (self.level == 2 and tool in self.dangerous_tools | self.signoff_tools)
            or (self.level == 3 and tool in self.signoff_tools)
        )
        if needs_human and not self._approve(tool, args):
            return decide(False, f"human approval required at L{self.level} and was not given")
        self._counts[tool] = n + 1
        return decide(True, "approved" if needs_human else "within policy")
