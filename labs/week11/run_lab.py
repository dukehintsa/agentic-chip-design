#!/usr/bin/env python3
"""Week 11 lab driver: spec -> RTL generation with and without feedback, graded by hidden oracles.

Steps
  0. oracle self-check (no LLM): every hidden testbench passes its reference RTL and kills
     every mutant; formal_check proves the references and refutes the mutants
  1. single-shot generation, n samples per task          -> pass@1, pass@k (Chen et al. 2021)
  2. scripted repair loop  generate->lint->simulate->fix  -> success within B candidates
  3. ReAct tool-calling agent (write_rtl/lint/simulate)   -> success within B candidates
  4. self-grading experiment: LLM-written testbenches vs the hidden oracle
  5. bonus: bug triage on the Week 4 mac8 mutants (LLM vs heuristic baseline)
  6. tables (runs/week11/results.md) and, with --full/--figures, figures -> docs/assets/week11/

Usage
  python labs/week11/run_lab.py --quick      # ~10-15 min with a free local LLM (default of run_all.sh)
  python labs/week11/run_lab.py --full       # the pass@k experiment (~1-2 h on a shared 4B server)
  python labs/week11/run_lab.py --oracle-only  # step 0 only, no LLM (~1 min)
  python labs/week11/run_lab.py --smoke      # counter4 only, ~4 LLM calls (used for the offline check)
Exit code 0 iff the oracle self-check passes and every LLM experiment ran to completion
(the model failing a task is a RESULT, not an error).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

from acd.eda import require, run_dir  # noqa: E402
from acd.llm import LocalLLM  # noqa: E402
import rtlagent as ra  # noqa: E402
import tbgen  # noqa: E402
import triage  # noqa: E402
from tasks import ORDER, TASKS, mutant_sources, reference_source  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week11"
RERUN = False      # --rerun: ignore cached attempts

MODES = {
    "quick": dict(tasks=["counter4", "satadd8", "seqdet"], n_single=2, loop_seeds=[1], agent_seeds=[1],
                  agent_tasks=["satadd8"], budget=4, tb_tasks=["satadd8"], tb_seeds=[1],
                  triage_seeds=[1], ks=[1, 2]),
    "smoke": dict(tasks=["counter4"], n_single=1, loop_seeds=[1], agent_seeds=[1], agent_tasks=["counter4"],
                  budget=3, tb_tasks=[], tb_seeds=[], triage_seeds=[], ks=[1]),
    "full": dict(tasks=ORDER, n_single=10, loop_seeds=[1, 2, 3], agent_seeds=[1, 2, 3],
                 agent_tasks=ORDER, budget=5, tb_tasks=["counter4", "satadd8", "seqdet"], tb_seeds=[1, 2],
                 triage_seeds=[1, 2, 3], ks=[1, 3, 5, 10]),
}


# ----------------------------------------------------------------- step 0
def oracle_selfcheck(out: Path, tasks: list[str]) -> tuple[bool, list]:
    rows, ok = [], True
    for name in tasks:
        t = TASKS[name]
        d = out / name
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"{name}.v"
        f.write_text(reference_source(t))
        sims = [ra.simulate_file(f, t, d / "sim", seed=s, tag=f"s{s}")["result"]
                for s in (ra.FEEDBACK_SEED, *ra.HELDOUT_SEEDS)]
        lint = ra.lint_file(f, t, d / "lint")
        frm = ra.formal_file(f, t, d / "formal")["status"]
        killed_sim = killed_formal = 0
        muts = mutant_sources(t) if t.mutants else []
        for i, m in enumerate(muts):
            fm = d / f"mut{i}" / f"{name}.v"
            fm.parent.mkdir(parents=True, exist_ok=True)
            fm.write_text(m)
            killed_sim += ra.simulate_file(fm, t, fm.parent / "sim")["result"] == "FAIL"
            killed_formal += ra.formal_file(fm, t, fm.parent / "formal")["status"] == "FAIL"
        good = (all(s == "PASS" for s in sims) and lint["ok"] and not lint["warnings"]
                and frm in ("PROVEN", "BOUNDED_PASS") and killed_sim == len(muts) and killed_formal == len(muts))
        ok &= good
        rows.append(dict(task=name, ref_sim="/".join(sims), lint=lint["ok"], formal=frm,
                         mutants=len(muts), killed_by_tb=killed_sim, killed_by_formal=killed_formal, ok=good))
        print(f"    {name:9s} ref sim {'/'.join(sims):14s} lint={'ok' if lint['ok'] else 'FAIL'} "
              f"formal={frm:12s} mutants killed: tb {killed_sim}/{len(muts)}, formal {killed_formal}/{len(muts)}"
              f"  {'PASS' if good else 'FAIL'}", flush=True)
    return ok, rows


# ------------------------------------------------------------- LLM steps
def _job(method: str, task: str, seed: int, out: Path, budget: int):
    t = TASKS[task]
    d = out / method / task / f"s{seed}"
    cache = d / "attempt.json"
    if cache.exists() and not RERUN:   # resume: finished attempts are not re-generated
        a = ra.Attempt(**json.loads(cache.read_text()))
        print(f"    {method:11s} {task:9s} seed {seed:2d}: {'PASS' if a.passed else 'fail'} (cached)", flush=True)
        return a
    llm = LocalLLM(max_tokens=1500)    # one client per job: usage counters are per attempt
    if method == "single_shot":
        a = ra.single_shot(llm, t, d, seed)
    elif method == "repair_loop":
        a = ra.repair_loop(llm, t, d, seed, budget=budget)
    else:
        a = ra.react_agent(llm, t, d, seed, budget=budget)
    a.tokens = llm.usage.prompt_tokens + llm.usage.completion_tokens
    cache.write_text(json.dumps(asdict(a) | {"tokens": a.tokens}, default=str))
    print(f"    {method:11s} {task:9s} seed {seed:2d}: {'PASS' if a.passed else 'fail'} "
          f"(feedback-seed {'PASS' if a.feedback_pass else 'fail'}, formal {a.formal}, "
          f"{a.candidates} cand., {a.llm_calls} calls, {a.seconds:.0f} s)", flush=True)
    return a


def run_jobs(jobs, out, budget, workers):
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_job, m, t, s, out, budget) for m, t, s in jobs]
        res = []
        for f in futs:
            try:
                res.append(f.result())
            except Exception as e:  # infrastructure error: record and keep going
                print(f"    job error: {type(e).__name__}: {e}", flush=True)
                res.append(None)
    return res


def summarize(attempts, tasks, ks, n_single):
    tab = {}
    for name in tasks:
        row = {}
        ss = [a for a in attempts if a and a.method == "single_shot" and a.task == name]
        c = sum(a.passed for a in ss)
        row["single_n"], row["single_c"] = len(ss), c
        for k in ks:
            if len(ss) >= k:
                row[f"pass@{k}"] = round(ra.pass_at_k(len(ss), c, k), 3)
        for m in ("repair_loop", "react_agent"):
            at = [a for a in attempts if a and a.method == m and a.task == name]
            if at:
                row[m] = dict(runs=len(at), success=sum(a.passed for a in at),
                              mean_candidates=round(sum(a.candidates for a in at) / len(at), 2),
                              mean_calls=round(sum(a.llm_calls for a in at) / len(at), 2),
                              mean_seconds=round(sum(a.seconds for a in at) / len(at), 1))
        allat = [a for a in attempts if a and a.task == name]
        row["feedback_vs_heldout_disagree"] = sum(a.feedback_pass != a.passed for a in allat)
        row["sim_vs_formal_disagree"] = sum(
            (a.passed != (a.formal in ("PROVEN", "BOUNDED_PASS"))) for a in allat if a.formal)
        tab[name] = row
    return tab


def results_md(tab, ks, budget, oracle_rows, tb_rows, tri_rows) -> str:
    L = ["## Oracle self-check (no LLM)", "",
         "| task | reference sim (seeds 1/101/202) | formal | mutants killed (tb / formal) |", "|---|---|---|---|"]
    for r in oracle_rows:
        L.append(f"| {r['task']} | {r['ref_sim']} | {r['formal']} | "
                 f"{r['killed_by_tb']}/{r['mutants']} / {r['killed_by_formal']}/{r['mutants']} |")
    L += ["", f"## Generation results (held-out grading; budget B = {budget} RTL candidates)", ""]
    hdr = "| task | single-shot c/n | " + " | ".join(f"pass@{k}" for k in ks) + \
          " | repair loop (succ/runs, cand., calls) | ReAct agent (succ/runs, cand., calls) |"
    L += [hdr, "|---" * (3 + len(ks) + 1) + "|"]
    for name, r in tab.items():
        cells = [f"{r['single_c']}/{r['single_n']}"] + [f"{r.get(f'pass@{k}', '-')}" for k in ks]
        for m in ("repair_loop", "react_agent"):
            x = r.get(m)
            cells.append(f"{x['success']}/{x['runs']}, {x['mean_candidates']}, {x['mean_calls']}" if x else "-")
        L.append(f"| {name} | " + " | ".join(cells) + " |")
    if tb_rows:
        L += ["", "## LLM-written testbenches vs the hidden oracle", "",
              "| task | seed | compiles+runs | false alarm on reference | mutants killed | own wrong designs accepted |",
              "|---|---|---|---|---|---|"]
        for r in tb_rows:
            if r.get("valid"):
                L.append(f"| {r['task']} | {r['seed']} | yes | {'YES' if r['false_alarm'] else 'no'} | "
                         f"{r['mutants_killed']}/{r['mutants']} | {r['own_wrong_accepted']}/{r['own_wrong']} |")
            else:
                L.append(f"| {r['task']} | {r['seed']} | no ({r.get('reason', r.get('ref'))}) | - | - | - |")
    if tri_rows:
        L += ["", "## Bug triage on Week 4 mac8 mutants", "",
              "| bug | seed | true line(s) | LLM line | LLM exact | LLM fix passes | baseline line | baseline exact |",
              "|---|---|---|---|---|---|---|---|"]
        for r in tri_rows:
            L.append(f"| {r['bug']} | {r['seed']} | {r['truth_lines']} | {r['llm_line']} | {r['llm_exact']} | "
                     f"{r['llm_fix_passes']} | {r['baseline_line']} | {r['baseline_exact']} |")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------- figures
def figures(attempts, tab, tasks, budget):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ASSETS.mkdir(parents=True, exist_ok=True)
    ink, ink2, grid = "#191919", "#666666", "#e6e6e6"
    cols = ["#257de0", "#f47230", "#00b894", "#f2a600"]
    out = []

    # (a) success per task at equal candidate budget
    series = [("single-shot pass@1", lambda r: r.get("pass@1")),
              (f"single-shot pass@{budget}", lambda r: r.get(f"pass@{budget}")),
              (f"repair loop ({budget} cand.)", lambda r: r["repair_loop"]["success"] / r["repair_loop"]["runs"]
               if r.get("repair_loop") else None),
              (f"ReAct agent ({budget} cand.)", lambda r: r["react_agent"]["success"] / r["react_agent"]["runs"]
               if r.get("react_agent") else None)]
    fig, ax = plt.subplots(figsize=(9, 3.6))
    w = 0.2
    for j, (lab, fn) in enumerate(series):
        xs, ys = [], []
        for i, n in enumerate(tasks):
            v = fn(tab[n])
            if v is not None:
                xs.append(i + (j - 1.5) * w)
                ys.append(max(v, 0.01))
        ax.bar(xs, ys, width=w - 0.03, color=cols[j], label=lab)
    ax.set_xticks(range(len(tasks)), tasks)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("success rate (held-out grading)")
    ax.set_title("Qwen3-4B spec -> RTL: sampling vs feedback at an equal budget of RTL candidates",
                 fontsize=10, color=ink)
    ax.legend(fontsize=8, frameon=False, ncol=4, loc="upper center", bbox_to_anchor=(0.5, -0.12))
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="y", color=grid, lw=0.8)
    ax.set_axisbelow(True)
    fig.tight_layout()
    p = ASSETS / "success_by_task.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    out.append(p)

    # (b) pass@k curves for single-shot sampling
    fig, ax = plt.subplots(figsize=(6, 3.4))
    pal = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
    for i, n in enumerate(tasks):
        r = tab[n]
        if r["single_n"] < 2:
            continue
        ks = list(range(1, r["single_n"] + 1))
        ys = [ra.pass_at_k(r["single_n"], r["single_c"], k) for k in ks]
        ax.plot(ks, ys, color=pal[i % len(pal)], lw=2, marker="o", ms=4, label=n)
    ax.set_xlabel("k (independent samples, no feedback)")
    ax.set_ylabel("pass@k (unbiased estimator)")
    ax.set_ylim(-0.03, 1.05)
    ax.set_title("Single-shot pass@k per task", fontsize=10, color=ink)
    ax.legend(fontsize=8, frameon=False, ncol=2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(color=grid, lw=0.8)
    fig.tight_layout()
    p = ASSETS / "passk_curves.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    out.append(p)

    # (c) repair-loop progress: mismatching checks per iteration
    fig, ax = plt.subplots(figsize=(6, 3.4))
    for i, n in enumerate(tasks):
        for a in [a for a in attempts if a and a.method == "repair_loop" and a.task == n]:
            xs, ys = [], []
            for e in a.trace:
                if e["event"] == "sim":
                    xs.append(e["iter"])
                    ys.append(max(e["errors"] or 0, 0) + 0.5)
                elif e["event"] in ("lint_fail", "no_code"):
                    pass
            if xs:
                ax.plot(xs, ys, color=pal[i % len(pal)], lw=1.5, marker="o", ms=4, alpha=0.85,
                        label=n if a.seed == min(x.seed for x in attempts if x and x.method == "repair_loop"
                                                 and x.task == n) else None)
    ax.set_yscale("log")
    ax.set_xlabel("repair iteration (RTL candidate #)")
    ax.set_ylabel("mismatching checks + 0.5")
    ax.set_title("Repair loop: testbench mismatches per iteration (0.5 = PASS)", fontsize=10, color=ink)
    ax.legend(fontsize=8, frameon=False, ncol=2)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.grid(color=grid, lw=0.8)
    fig.tight_layout()
    p = ASSETS / "repair_progress.png"
    fig.savefig(p, dpi=150)
    plt.close(fig)
    out.append(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--quick", action="store_true", help="small subset (default)")
    g.add_argument("--full", action="store_true", help="all tasks, n=10 samples, 3 seeds per method")
    g.add_argument("--oracle-only", action="store_true", help="step 0 only (no LLM)")
    g.add_argument("--smoke", action="store_true", help="tiny end-to-end run (counter4 only; for CPU/offline checks)")
    ap.add_argument("--tasks", nargs="*", help="override the task list")
    ap.add_argument("--workers", type=int, default=2, help="parallel LLM jobs (server slots)")
    ap.add_argument("--rerun", action="store_true", help="regenerate attempts even if cached in runs/week11/<mode>")
    ap.add_argument("--figures", action="store_true", help="write figures to docs/assets/week11 (implied by --full)")
    a = ap.parse_args()
    require("iverilog", "vvp", "yosys")
    global RERUN
    RERUN = a.rerun
    mode = "full" if a.full else "smoke" if a.smoke else "quick"
    cfg = dict(MODES[mode])
    if a.tasks:
        cfg["tasks"] = a.tasks
        cfg["tb_tasks"] = [t for t in cfg["tb_tasks"] if t in a.tasks]
        cfg["agent_tasks"] = [t for t in cfg["agent_tasks"] if t in a.tasks] or a.tasks[:1]
    out = run_dir("week11", mode)
    t0 = time.time()
    summary: dict = {"mode": mode, "config": cfg}

    print("[0] oracle self-check: hidden testbenches + formal vs reference RTL and mutants", flush=True)
    ok, orows = oracle_selfcheck(run_dir("week11", "oracle"), ORDER if a.oracle_only else cfg["tasks"])
    summary["oracle"] = orows
    print(f"    expect: every reference passes and every mutant is killed: {'PASS' if ok else 'FAIL'}")
    if a.oracle_only or not ok:
        (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
        print(f"[done] {time.time() - t0:.1f} s, overall {'PASS' if ok else 'FAIL'}")
        return 0 if ok else 1

    llm = LocalLLM()
    if not llm.health():
        print(f"    local LLM not reachable at {llm.url}. Start it: bash setup/start_llm.sh")
        return 2
    budget, ks = cfg["budget"], cfg["ks"]

    print(f"[1] single-shot generation: n={cfg['n_single']} samples/task, T=0.7", flush=True)
    jobs = [("single_shot", t, s) for t in cfg["tasks"] for s in range(1, cfg["n_single"] + 1)]
    attempts = run_jobs(jobs, out, budget, a.workers)

    print(f"[2] scripted repair loop (generate -> lint -> simulate -> fix), budget {budget}", flush=True)
    jobs = [("repair_loop", t, s) for t in cfg["tasks"] for s in cfg["loop_seeds"]]
    attempts += run_jobs(jobs, out, budget, a.workers)

    print(f"[3] ReAct agent with tools write_rtl/lint/simulate, budget {budget} writes", flush=True)
    jobs = [("react_agent", t, s) for t in cfg["agent_tasks"] for s in cfg["agent_seeds"]]
    attempts += run_jobs(jobs, out, budget, a.workers)

    (out / "attempts_partial.json").write_text(json.dumps(
        [{k: v for k, v in asdict(x).items()} for x in attempts if x], indent=1, default=str))

    print("[4] self-grading: LLM-written testbenches vs hidden oracle", flush=True)
    tb_rows = []
    for t in cfg["tb_tasks"]:
        wrong = [(out / "single_shot" / t / f"s{x.seed}" / f"{t}.v").read_text()
                 for x in attempts if x and x.method == "single_shot" and x.task == t and not x.passed
                 and (out / "single_shot" / t / f"s{x.seed}" / f"{t}.v").exists()]
        for s in cfg["tb_seeds"]:
            try:
                r = tbgen.generate_and_evaluate(LocalLLM(max_tokens=3000), TASKS[t], out / "tbgen" / t / f"s{s}",
                                                s, wrong)
            except Exception as e:  # noqa: BLE001 - report and continue
                r = {"task": t, "seed": s, "valid": False, "reason": f"{type(e).__name__}: {e}"[:120]}
            tb_rows.append(r)
            print(f"    {t} seed {s}: {r}", flush=True)

    print("[5] bonus: bug triage on Week 4 mac8 mutants", flush=True)
    tri_rows = []
    for bug in ("SEXT", "PRIO", "FWD"):
        for s in cfg["triage_seeds"]:
            try:
                r = triage.triage_once(LocalLLM(max_tokens=800), bug, out / "triage" / bug / f"s{s}", seed=s)
            except Exception as e:  # noqa: BLE001
                print(f"    triage error: {e}")
                continue
            tri_rows.append(r)
            print(f"    BUG_{bug} seed {s}: true {r['truth_lines']} | LLM line {r['llm_line']} "
                  f"(exact {r['llm_exact']}, fix passes {r['llm_fix_passes']}) | baseline {r['baseline_line']} "
                  f"(exact {r['baseline_exact']})", flush=True)

    print("[6] summary", flush=True)
    good = [x for x in attempts if x]
    tab = summarize(good, cfg["tasks"], ks, cfg["n_single"])
    md = results_md(tab, ks, budget, orows, tb_rows, tri_rows)
    print(md)
    (out / "results.md").write_text(md)
    summary.update(table=tab, testbenches=tb_rows, triage=tri_rows,
                   attempts=[{k: v for k, v in asdict(x).items() if k != "trace"} | {"tokens": x.tokens}
                             for x in good],
                   traces={f"{x.method}/{x.task}/s{x.seed}": x.trace for x in good if x.method == "repair_loop"})
    if a.full or a.figures:
        for f in figures(good, tab, cfg["tasks"], budget):
            print(f"    wrote {f.relative_to(REPO)}")
    infra_ok = all(x is not None for x in attempts)
    summary["seconds"] = round(time.time() - t0, 1)
    summary["llm_calls"] = sum(x.llm_calls for x in good)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(f"    expect: all LLM jobs ran without infrastructure errors: {'PASS' if infra_ok else 'FAIL'}")
    print(f"[done] {summary['seconds']} s, {summary['llm_calls']} LLM calls, overall "
          f"{'PASS' if ok and infra_ok else 'FAIL'}; results in {out}")
    return 0 if ok and infra_ok else 1


if __name__ == "__main__":
    sys.exit(main())
