#!/usr/bin/env python3
"""Week 4 lab driver: verify mac8 by simulation, bug injection, formal and equivalence.

Steps
  1. self-checking constrained-random testbench on mac8 (Icarus Verilog), VCD + coverage
  2. same testbench on three injected bugs (with and without the directed tests)
  3. formal property check of mac8 with Yosys `sat -tempinduct` (BMC + k-induction),
     property by property, on the good design and on each bug
  4. combinational equivalence: behavioural vs hand-written Booth multiplier
     (equiv_make/equiv_simple/equiv_induct, and a SAT miter); then a buggy Booth
  5. figures (waveform from the VCD, coverage closure) -> docs/assets/week04/

Usage:  python labs/week04/run_lab.py [--quick] [--seed N]
Exit code 0 only if every expectation holds (good design passes, every bug is caught).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

from acd.eda import require, run, run_dir  # noqa: E402
from vcd import plot_waves, read_vcd  # noqa: E402

MAC8 = REPO / "labs" / "common" / "rtl" / "mac8.v"
BUGGY = HERE / "rtl" / "mac8_buggy.v"
TB = HERE / "tb" / "tb_mac8.v"
PROPS = HERE / "formal" / "mac8_props.sv"
MUL_BEHAV, MUL_BOOTH = HERE / "rtl" / "mul8_behav.v", HERE / "rtl" / "mul8_booth.v"
ASSETS = REPO / "docs" / "assets" / "week04"
BUGS = ["SEXT", "PRIO", "FWD"]
PROPERTIES = ["p1_clr", "p2_fwd", "p3_hold", "p4_acc", "p5_rst"]


# ------------------------------------------------------------- simulation
def simulate(rtl: Path, out: Path, defines=(), plusargs=(), tag="sim") -> dict:
    """Compile tb_mac8 + rtl with Icarus, run it, parse the scoreboard/coverage lines."""
    out.mkdir(parents=True, exist_ok=True)
    exe = out / f"{tag}.vvp"
    vcd = out / f"{tag}.vcd"
    comp = run(["iverilog", "-g2012", *[f"-D{d}" for d in defines], "-o", str(exe), str(TB), str(rtl)],
               log=out / f"{tag}.compile.log", timeout=120)
    if not comp.ok:
        return {"ok": False, "result": "COMPILE_ERROR", "log": comp.tail(10)}
    r = run(["vvp", "-n", str(exe), f"+vcd={vcd}", *plusargs], log=out / f"{tag}.log", timeout=300)
    txt = r.stdout
    m = re.search(r"TB RESULT: (\w+) errors=(\d+) checks=(\d+) cycles=(\d+) coverage=(\d+)/(\d+) "
                  r"seed=(-?\d+) first_error_cycle=(-?\d+)", txt)
    if not m:
        return {"ok": False, "result": "NO_RESULT", "log": r.tail(10)}
    cov_phase = {p: (int(h), int(n)) for p, h, n in
                 re.findall(r"COVERAGE phase=(\w+) cycle=\d+ bins_hit=(\d+)/(\d+)", txt)}
    final_bins = {}
    for name, hits in re.findall(r"^COV (.+?) (\d+)$", txt, flags=re.M):
        final_bins[name] = int(hits)              # last phase wins
    return {
        "ok": True, "result": m.group(1), "errors": int(m.group(2)), "checks": int(m.group(3)),
        "cycles": int(m.group(4)), "coverage": (int(m.group(5)), int(m.group(6))),
        "seed": int(m.group(7)), "first_error_cycle": int(m.group(8)),
        "coverage_by_phase": cov_phase, "bins": final_bins,
        "covtrace": [(int(c), int(h)) for c, h in re.findall(r"^COVTRACE (\d+) (\d+)$", txt, flags=re.M)],
        "directed": re.findall(r"^DIRECTED (ok  |FAIL) (.+)$", txt, flags=re.M),
        "mismatches": re.findall(r"^MISMATCH .+$", txt, flags=re.M)[:3],
        "vcd": str(vcd), "log": str(out / f"{tag}.log"),
    }


# ----------------------------------------------------------------- formal
def prove(rtl: Path, out: Path, defines=(), prop: str | None = None, tag="formal",
          maxsteps: int = 12) -> dict:
    """BMC + k-induction of mac8_props with yosys sat. prop=None -> all properties."""
    out.mkdir(parents=True, exist_ok=True)
    keep = (f"chformal -assert -remove t:$check mac8_props/{prop} %d\n" if prop else "")
    defs = " ".join(f"-D{d}" for d in defines)
    ys = (f"read_verilog -formal {defs} {rtl}\n"
          f"read_verilog -formal -sv {PROPS}\n"
          f"prep -top mac8_props\n{keep}"
          "async2sync\nflatten\nopt_clean\n"
          f"sat -tempinduct -prove-asserts -set-init-zero -maxsteps {maxsteps} -verify "
          f"-show-inputs -dump_vcd {out / (tag + '.cex.vcd')}\n")
    script = out / f"{tag}.ys"
    script.write_text(ys)
    r = run(["yosys", "-q", "-l", str(out / f"{tag}.log"), str(script)], timeout=300)
    log = (out / f"{tag}.log").read_text(errors="replace")
    if "Induction step proven: SUCCESS" in log:
        k = re.findall(r"Trying induction with length (\d+)", log)
        return {"status": "PROVEN", "k": int(k[-1]) if k else None, "seconds": round(r.seconds, 2)}
    if "model found for base case: FAIL" in log:
        steps = re.findall(r"^\s+(\d+)\s+\\rst_n", log, flags=re.M)
        return {"status": "FAIL", "cex_len": int(steps[-1]) if steps else None,
                "cex_vcd": str(out / (tag + ".cex.vcd")), "seconds": round(r.seconds, 2)}
    return {"status": "UNKNOWN", "tail": r.tail(5), "seconds": round(r.seconds, 2)}


# ------------------------------------------------------------ equivalence
def equivalence(out: Path, defines=(), miter_proof: bool = True, tag="eq") -> dict:
    out.mkdir(parents=True, exist_ok=True)
    defs = " ".join(f"-D{d}" for d in defines)
    res = {}
    ys = (f"read_verilog {MUL_BEHAV}\nread_verilog {defs} {MUL_BOOTH}\nprep\n"
          "equiv_make mul8_behav mul8_booth equiv\nhierarchy -top equiv\nflatten\n"
          "equiv_simple\nequiv_induct\nequiv_status -assert\n")
    (out / f"{tag}_equiv.ys").write_text(ys)
    r = run(["yosys", "-q", "-l", str(out / f"{tag}_equiv.log"), str(out / f"{tag}_equiv.ys")], timeout=600)
    log = (out / f"{tag}_equiv.log").read_text(errors="replace")
    m = re.findall(r"Of those cells (\d+) are proven and (\d+) are unproven", log)
    res["equiv"] = {"equivalent": r.ok, "proven_bits": int(m[-1][0]) if m else None,
                    "unproven_bits": int(m[-1][1]) if m else None, "seconds": round(r.seconds, 1)}
    if miter_proof:
        ys = (f"read_verilog {MUL_BEHAV}\nread_verilog {defs} {MUL_BOOTH}\nprep\n"
              "miter -equiv -flatten -make_outputs mul8_behav mul8_booth miter\nhierarchy -top miter\n"
              "sat -verify -prove trigger 0 -show-inputs -show-outputs miter\n")
        (out / f"{tag}_miter.ys").write_text(ys)
        r = run(["yosys", "-q", "-l", str(out / f"{tag}_miter.log"), str(out / f"{tag}_miter.ys")], timeout=900)
        log = (out / f"{tag}_miter.log").read_text(errors="replace")
        cex = {k: int(v) for k, v in re.findall(r"^\s+\\(in_a|in_b|gold_p|gate_p)\s+(\d+)", log, flags=re.M)}
        if cex:
            sx = lambda v, w: v - (1 << w) if v >= 1 << (w - 1) else v  # noqa: E731
            cex = {"a": sx(cex["in_a"], 8), "b": sx(cex["in_b"], 8),
                   "gold_p": sx(cex["gold_p"], 16), "gate_p": sx(cex["gate_p"], 16)}
        res["miter"] = {"equivalent": r.ok and "SUCCESS" in log, "counterexample": cex or None,
                        "seconds": round(r.seconds, 1)}
    return res


# ---------------------------------------------------------------- figures
def figures(good: dict) -> list[Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ASSETS.mkdir(parents=True, exist_ok=True)
    order = ["clk", "rst_n", "en", "clr", "a", "b", "a_out", "acc"]
    raw = read_vcd(good["vcd"], order)
    sigs = {k: raw[k] for k in order}
    w = plot_waves(sigs, ASSETS / "mac8_wave.png", t_end=200_000,
                   signed={"a": 8, "b": 8, "a_out": 8, "acc": 20},
                   title="tb_mac8 (seed 1): directed phase, first 200 ns - rendered from the VCD")

    fig, ax = plt.subplots(figsize=(7, 3.2))
    tr = good["covtrace"]
    ax.step([0] + [c for c, _ in tr], [good["coverage_by_phase"]["directed"][0]] + [h for _, h in tr],
            where="post", color="#257de0", lw=2)
    nrand_end = 6 + 2000
    ax.axvline(nrand_end, color="#666666", lw=1, ls="--")
    ax.text(nrand_end - 30, 12.35, "constrained random", ha="right", fontsize=8, color="#666666")
    ax.text(nrand_end + 30, 12.35, "biased", ha="left", fontsize=8, color="#666666")
    n = good["coverage"][1]
    ax.set_ylim(0, n + 1)
    ax.set_xlabel("cycle")
    ax.set_ylabel(f"bins hit (of {n})")
    ax.set_title("mac8 functional coverage closure (seed 1)", fontsize=10, color="#191919")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(color="#e6e6e6", lw=0.8)
    fig.tight_layout()
    c = ASSETS / "coverage_closure.png"
    fig.savefig(c, dpi=150)
    plt.close(fig)
    return [w, c]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="skip the ~1 min SAT-miter proof of the good multiplier")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    require("iverilog", "vvp", "yosys")
    t0 = time.time()
    out = run_dir("week04")
    ok = True
    summary: dict = {}

    def expect(cond: bool, msg: str):
        nonlocal ok
        print(f"    expect: {msg}: {'PASS' if cond else 'FAIL'}")
        ok &= bool(cond)

    print("[1] simulation of mac8 (seed %d)" % a.seed, flush=True)
    good = simulate(MAC8, out / "sim", plusargs=[f"+seed={a.seed}"], tag="mac8")
    print(f"    {good.get('result')}: {good.get('checks')} checks, {good.get('errors')} errors, "
          f"coverage by phase {good.get('coverage_by_phase')}")
    expect(good.get("result") == "PASS", "good design passes")
    expect(good["coverage"][0] == good["coverage"][1], "100% of coverage bins hit after biased phase")
    expect(good["coverage_by_phase"]["random"][0] < good["coverage"][1],
           "pure constrained-random leaves holes (wrap bins)")
    shutil.copy(good["vcd"], out / "tb_mac8.vcd")
    seeds = {}
    for s in (2, 3, 42):
        r = simulate(MAC8, out / "sim", plusargs=[f"+seed={s}"], tag=f"mac8_seed{s}")
        seeds[s] = (r["result"], r["coverage"])
    print(f"    other seeds: {seeds}")
    expect(all(v[0] == "PASS" for v in seeds.values()), "passes for seeds 2, 3, 42")
    summary["sim"] = {k: good[k] for k in ("result", "errors", "checks", "cycles", "coverage",
                                            "coverage_by_phase", "bins")}
    summary["sim"]["other_seeds"] = seeds

    print("[2] bug injection", flush=True)
    summary["bugs"] = {}
    for bug in BUGS:
        full = simulate(BUGGY, out / "sim", defines=[f"BUG_{bug}"], plusargs=[f"+seed={a.seed}"], tag=f"bug_{bug}")
        rnd = simulate(BUGGY, out / "sim", defines=[f"BUG_{bug}"],
                       plusargs=[f"+seed={a.seed}", "+nodirected"], tag=f"bug_{bug}_rnd")
        failed_dir = [d[1].split(":")[0] for d in full["directed"] if d[0] == "FAIL"]
        print(f"    BUG_{bug}: {full['result']} ({full['errors']} mismatching cycles); directed tests failing: "
              f"{failed_dir}; random-only first mismatch at cycle {rnd['first_error_cycle']}")
        if full["mismatches"]:
            print(f"      e.g. {full['mismatches'][0][:150]}")
        expect(full["result"] == "FAIL" and rnd["result"] == "FAIL", f"BUG_{bug} caught by the testbench")
        summary["bugs"][bug] = {"sim": full["result"], "errors": full["errors"],
                                "directed_failing": failed_dir, "random_first_error_cycle": rnd["first_error_cycle"]}

    print("[3] formal: yosys sat -tempinduct, per property", flush=True)
    matrix = {}
    for design, rtl, defs in [("mac8", MAC8, [])] + [(f"BUG_{b}", BUGGY, [f"BUG_{b}"]) for b in BUGS]:
        row = {}
        for p in PROPERTIES:
            row[p] = prove(rtl, out / "formal", defines=defs, prop=p, tag=f"{design}_{p}")
        matrix[design] = row
        cells = "  ".join(f"{p}={v['status']}" + (f"(k={v['k']})" if v['status'] == 'PROVEN' else
                                                  f"(cex {v.get('cex_len')} cyc)" if v['status'] == 'FAIL' else "")
                          for p, v in row.items())
        print(f"    {design:9s} {cells}")
    expect(all(v["status"] == "PROVEN" for v in matrix["mac8"].values()), "all properties proven on mac8")
    expect(matrix["BUG_SEXT"]["p4_acc"]["status"] == "FAIL", "P4 catches BUG_SEXT")
    expect(matrix["BUG_PRIO"]["p1_clr"]["status"] == "FAIL", "P1 catches BUG_PRIO")
    expect(matrix["BUG_FWD"]["p2_fwd"]["status"] == "FAIL", "P2 catches BUG_FWD")
    summary["formal"] = matrix
    lines = ["| design | " + " | ".join(PROPERTIES) + " |", "|---" * (len(PROPERTIES) + 1) + "|"]
    for d, row in matrix.items():
        lines.append(f"| {d} | " + " | ".join(
            (f"proven (k={v['k']})" if v["status"] == "PROVEN" else
             f"**FAIL** (cex {v.get('cex_len')} cyc)" if v["status"] == "FAIL" else v["status"])
            for v in row.values()) + " |")
    (out / "formal_matrix.md").write_text("\n".join(lines) + "\n")

    print("[4] equivalence: mul8_behav vs mul8_booth", flush=True)
    eq_good = equivalence(out / "equiv", miter_proof=not a.quick, tag="booth")
    eq_bug = equivalence(out / "equiv", defines=["BOOTH_BUG"], tag="booth_bug")
    print(f"    correct Booth: equiv_* -> {eq_good['equiv']}")
    if "miter" in eq_good:
        print(f"                   SAT miter -> {eq_good['miter']}")
    print(f"    buggy Booth:   equiv_* -> {eq_bug['equiv']}")
    print(f"                   SAT miter -> {eq_bug['miter']}")
    expect(eq_good["equiv"]["equivalent"], "correct Booth proven equivalent")
    expect(not eq_bug["equiv"]["equivalent"] and eq_bug["miter"]["counterexample"] is not None,
           "buggy Booth refuted with a counterexample")
    cex = eq_bug["miter"]["counterexample"] or {}
    if cex:
        expect(cex["a"] * cex["b"] == cex["gold_p"] and cex["gate_p"] != cex["gold_p"],
               f"counterexample is real: {cex['a']}*{cex['b']} = {cex['gold_p']}, Booth gives {cex['gate_p']}")
    summary["equivalence"] = {"booth": eq_good, "booth_bug": eq_bug}

    print("[5] figures", flush=True)
    figs = figures(good)
    for f in figs:
        print(f"    wrote {f.relative_to(REPO)}")
    summary["figures"] = [str(f) for f in figs]
    summary["seconds"] = round(time.time() - t0, 1)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(f"[done] {summary['seconds']} s, overall {'PASS' if ok else 'FAIL'}; results in {out}")
    print("    view the waveform:  gtkwave runs/week04/tb_mac8.vcd")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
