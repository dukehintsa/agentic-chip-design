"""Bonus: bug-triage agent. Given a Week 4 mac8 mutant and its failing testbench summary
(mismatches + waveform excerpt + formal counterexample), localize the faulty line and
propose a one-line fix. Graded against the known mutation, and the fix is re-simulated.

Non-LLM baseline at equal budget (one guess): "first non-constant assignment to the first
mismatching signal" -- a crude spectrum-style heuristic.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

from acd.eda import run  # noqa: E402
from acd.llm import extract_json  # noqa: E402
from rtlagent import formal_file, simulate_file  # noqa: E402
from tasks import TASKS  # noqa: E402

BUGGY = REPO / "labs" / "week04" / "rtl" / "mac8_buggy.v"
# a regex that identifies the truly faulty line(s) of each mutant (ground truth for grading)
TRUTH = {"SEXT": [r"addend = \{4'b0000, prod\}"],
         "PRIO": [r"^\s*if \(en\)\s*$", r"else if \(clr\)"],
         "FWD": [r"if \(en\) begin"]}


def mutant_source(bug: str, out: Path) -> str:
    """Preprocess mac8_buggy.v for one bug and strip comments/blank lines (no 'BUG:' hints)."""
    out.mkdir(parents=True, exist_ok=True)
    r = run(["iverilog", "-E", f"-DBUG_{bug}", "-o", str(out / "pp.v"), str(BUGGY)], timeout=30)
    if not r.ok:
        raise RuntimeError(r.tail(5))
    lines = []
    for l in (out / "pp.v").read_text().splitlines():
        l = l.split("//")[0].rstrip()
        if l.strip() and not l.strip().startswith("`"):
            lines.append(l)
    return "\n".join(lines) + "\n"


def truth_lines(src: str, bug: str) -> set[int]:
    return {i for i, l in enumerate(src.splitlines(), 1) for p in TRUTH[bug] if re.search(p, l)}


def baseline_guess(src: str, sim: dict) -> int | None:
    """First mismatching signal -> first assignment to it that is not a constant (reset/clear)."""
    sig = None
    for m in sim.get("first_mismatches", []):
        for name, got, exp in re.findall(r"(\w+)=(-?\d+) \(exp (-?\d+)\)", m):
            if got != exp:
                sig = name
                break
        if sig:
            break
    if sig is None:
        return None
    for i, l in enumerate(src.splitlines(), 1):
        if re.search(rf"\b{sig}\s*<=", l) and not re.search(r"<=\s*\d+'s?d0\s*;", l):
            return i
    return None


SYSTEM = ("You are a hardware verification engineer. You localize bugs in Verilog RTL from "
          "testbench evidence. Answer ONLY with a JSON object.")


def triage_once(llm, bug: str, out: Path, seed: int = 1, temperature: float = 0.2) -> dict:
    task = TASKS["mac8"]
    src = mutant_source(bug, out)
    rtl = out / "mac8.v"
    rtl.write_text(src)
    sim = simulate_file(rtl, task, out / "sim", seed=1)
    frm = formal_file(rtl, task, out / "formal")
    numbered = "\n".join(f"{i:2d}: {l}" for i, l in enumerate(src.splitlines(), 1))
    evidence = {k: sim[k] for k in ("result", "errors", "checks", "first_mismatches", "waveform") if k in sim}
    if frm.get("status") == "FAIL":
        evidence["formal_counterexample"] = frm["counterexample"]
    prompt = (f"Specification:\n{task.spec()}\n\nRTL under test (line numbers added):\n{numbered}\n\n"
              f"Evidence from the reference testbench and formal check:\n{json.dumps(evidence, indent=1)}\n\n"
              "Which single line is wrong? Reply with JSON: {\"line\": <int>, \"fixed_line\": "
              "\"<corrected Verilog for that line>\", \"explanation\": \"<one sentence>\"}")
    reply = llm.chat([{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                     temperature=temperature, seed=seed)["content"]
    (out / "prompt.txt").write_text(prompt)
    (out / "reply.txt").write_text(reply)
    truth = truth_lines(src, bug)
    res = {"bug": bug, "seed": seed, "truth_lines": sorted(truth), "sim_errors": sim.get("errors"),
           "formal": frm.get("status")}
    try:
        ans = extract_json(reply)
        line = int(ans.get("line"))
    except (ValueError, TypeError, AttributeError):
        ans, line = {}, None
    res["llm_line"] = line
    res["llm_exact"] = line in truth
    res["llm_within1"] = line is not None and any(abs(line - t) <= 1 for t in truth)
    res["explanation"] = str(ans.get("explanation", ""))[:200]
    # apply the proposed one-line fix and re-run the (hidden) testbench
    fixed = False
    if line and 1 <= line <= len(src.splitlines()) and isinstance(ans.get("fixed_line"), str):
        lines = src.splitlines()
        lines[line - 1] = ans["fixed_line"]
        (out / "fixed").mkdir(exist_ok=True)
        f = out / "fixed" / "mac8.v"
        f.write_text("\n".join(lines) + "\n")
        fixed = simulate_file(f, task, out / "fixed" / "sim", seed=101).get("result") == "PASS"
    res["llm_fix_passes"] = fixed
    b = baseline_guess(src, sim)
    res["baseline_line"] = b
    res["baseline_exact"] = b in truth
    res["baseline_within1"] = b is not None and any(abs(b - t) <= 1 for t in truth)
    return res
