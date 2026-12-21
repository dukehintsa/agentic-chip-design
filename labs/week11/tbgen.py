"""Experiment: can the generator grade itself? The LLM writes a self-checking testbench from
the spec alone; we then measure that testbench against independent ground truth:

  * false alarm      - does it FAIL the (correct) hidden reference RTL?
  * mutation score   - fraction of known-bad mutants it FAILS (hidden testbenches: 100%)
  * self-acceptance  - fraction of the generator's own WRONG designs (from the single-shot
                       experiment) that it would have accepted as PASS

A testbench "passes" a design iff it compiles, finishes, prints ALL TESTS PASSED and does
not print TESTS FAILED.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))

from acd.eda import run  # noqa: E402
from tasks import Task, mutant_sources, reference_source  # noqa: E402

TB_SYSTEM = ("You are a verification engineer. Write a self-checking Verilog testbench (iverilog -g2012). "
             "Reply with ONE ```verilog code block containing only the testbench module.")


def tb_prompt(task: Task) -> str:
    return (f"{task.spec()}\n\nWrite a self-checking testbench module named tb that instantiates "
            f"{task.top} as dut, applies directed and random stimulus covering the behaviour above, "
            "compares the outputs with expected values computed inside the testbench, and at the end "
            "prints exactly 'ALL TESTS PASSED' if there were no errors, otherwise 'TESTS FAILED', then "
            "calls $finish. Do not include the design itself.")


def extract_tb(text: str) -> str | None:
    blocks = re.findall(r"```[a-zA-Z]*\n(.*?)```", text, flags=re.S) + [text]
    for b in blocks:
        m = re.search(r"\bmodule\s+tb\b.*\bendmodule\b", b, flags=re.S)
        if m:
            return m.group(0) + "\n"
    return None


def run_tb(tb: Path, rtl_src: str, out: Path, tag: str) -> str:
    """-> 'PASS' | 'FAIL' | 'TB_ERROR' (does not compile / does not finish)."""
    out.mkdir(parents=True, exist_ok=True)
    rtl = out / f"{tag}.v"
    rtl.write_text(rtl_src)
    exe = out / f"{tag}.vvp"
    c = run(["iverilog", "-g2012", "-o", str(exe), str(tb), str(rtl)], timeout=60, log=out / f"{tag}.clog")
    if not c.ok:
        return "TB_ERROR"
    r = run(["vvp", "-n", str(exe)], timeout=30, log=out / f"{tag}.log", cwd=out)
    if r.returncode == 124:
        return "TB_ERROR"
    if "TESTS FAILED" in r.stdout:
        return "FAIL"
    if "ALL TESTS PASSED" in r.stdout:
        return "PASS"
    return "FAIL"


def evaluate_tb(tb_src: str | None, task: Task, out: Path, wrong_designs: list[str]) -> dict:
    if not tb_src:
        return {"valid": False, "reason": "no testbench in reply"}
    out.mkdir(parents=True, exist_ok=True)
    tb = out / "tb_llm.v"
    tb.write_text(tb_src)
    ref = run_tb(tb, reference_source(task), out, "ref")
    muts = [run_tb(tb, m, out, f"mut{i}") for i, m in enumerate(mutant_sources(task))]
    own = [run_tb(tb, w, out, f"own{i}") for i, w in enumerate(wrong_designs)]
    return {"valid": ref != "TB_ERROR", "ref": ref, "false_alarm": ref == "FAIL",
            "mutants_killed": sum(m == "FAIL" for m in muts), "mutants": len(muts),
            "own_wrong_accepted": sum(o == "PASS" for o in own), "own_wrong": len(own)}


def generate_and_evaluate(llm, task: Task, out: Path, seed: int, wrong_designs: list[str],
                          temperature: float = 0.7, compile_repairs: int = 2) -> dict:
    """Generate a testbench; feed back COMPILE errors only (never run results) up to
    `compile_repairs` times; then score it against the oracle."""
    out.mkdir(parents=True, exist_ok=True)
    msgs = [{"role": "system", "content": TB_SYSTEM}, {"role": "user", "content": tb_prompt(task)}]
    tb_src, rounds = None, 0
    for rounds in range(compile_repairs + 1):
        reply = llm.chat(msgs, temperature=temperature, seed=seed * 10 + rounds)["content"]
        (out / f"reply{rounds}.txt").write_text(reply)
        tb_src = extract_tb(reply)
        if tb_src is None:
            fb = "Your reply did not contain 'module tb ... endmodule'."
        else:
            (out / "tb_try.v").write_text(tb_src)
            (out / "dut.v").write_text(reference_source(task))   # compile-only check, never run
            c = run(["iverilog", "-g2012", "-o", str(out / "try.vvp"), str(out / "tb_try.v"), str(out / "dut.v")],
                    timeout=60)
            if c.ok:
                break
            errs = [l.replace(str(out) + "/", "") for l in c.stdout.splitlines() if "tb_try.v" in l][:6]
            fb = "The testbench does not compile with iverilog -g2012:\n" + "\n".join(errs)
        msgs = msgs[:2] + [{"role": "assistant", "content": f"```verilog\n{tb_src or ''}```"},
                           {"role": "user", "content": fb + "\nReply with the complete corrected testbench."}]
    res = evaluate_tb(tb_src, task, out, wrong_designs)
    res.update(task=task.name, seed=seed, compile_repairs_used=rounds)
    return res
