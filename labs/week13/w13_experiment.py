#!/usr/bin/env python3
"""Week 13 - multi-seed comparison at equal budget: hierarchical LLM agents vs the same skeleton with
random specialists (no LLM) vs random search vs NSGA-II-style search. Metric: hypervolume (HV) of the
feasible TOPS/W-vs-GOPS front, reference point (GOPS_MIN, 0), also as a fraction of the true front's HV
(known here because the frozen landscape makes exhaustive evaluation cheap).

Equal budget: each baseline gets as many full-stack evaluations as the LLM campaign of the same seed
spent tool units (device_whatif + synthesize_and_time + full-stack evaluations). Every baseline call
returns a complete design point, so this comparison favours the baselines.

    python labs/week13/w13_experiment.py --quick          # 1 seed, 2 rounds, budget 28  (~5-15 min)
    python labs/week13/w13_experiment.py --full           # 3 seeds, 3 rounds, budget 40 (~20-60 min)
    python labs/week13/w13_experiment.py --no-llm         # skeleton + baselines only (seconds)
"""
from __future__ import annotations

import argparse
import json
import statistics as stats
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w13_agents as wa  # noqa: E402
import w13_baselines as wb  # noqa: E402
import w13_stack as ws  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.llm import LocalLLM  # noqa: E402


def anytime(ev: wb.Evaluator) -> list[tuple[int, float]]:
    pts, out = [], []
    for i, (k, m) in enumerate(ev.trials, 1):
        if m["feasible"]:
            pts.append((m["gops"], m["tops_w"]))
        out.append((i, ws.hypervolume_2d(pts)))
    return out


def summarise(runs: list, true_hv: float) -> dict:
    methods = [m for m in ("llm", "skeleton", "random", "nsga") if m in runs[0]]
    summ = {}
    print(f"\n{'method':10s} {'HV mean':>8s} {'sd':>6s} {'% true':>7s} {'HV(pref)':>9s}  per seed")
    for m in methods:
        hv = [r[m]["hv"] for r in runs]
        hp = [r[m]["hv_pref"] for r in runs]
        summ[m] = {"hv": hv, "hv_pref": hp, "mean": stats.mean(hv), "sd": stats.pstdev(hv),
                   "frac": stats.mean(hv) / true_hv, "pref_mean": stats.mean(hp)}
        print(f"{m:10s} {summ[m]['mean']:8.3f} {summ[m]['sd']:6.3f} {100 * summ[m]['frac']:6.1f}% "
              f"{summ[m]['pref_mean']:9.3f}  {', '.join(f'{x:.2f}' for x in hv)}")
    return summ


def run_nonllm(st, row: dict, s: int, budget: int, rounds: int, tag: str, eq: int) -> None:
    c = wa.Campaign(st, seed=s, budget=budget, rounds=rounds, mode="skeleton",
                    out=run_dir("week13", f"{tag}_skeleton_seed{s}"), quiet=True)
    r = c.run()
    row["skeleton"] = {k: r[k] for k in ("hv", "hv_pref", "spent", "spent_by_agent", "n_full_trials", "n_feasible",
                                         "front", "releases", "preference", "llm", "seconds", "hv_curve",
                                         "injected_fault_recovered", "work_orders", "submissions")}
    row["skeleton"]["n_failures"] = len(r["failures"])
    row["skeleton"]["n_contract_violations"] = len(r["contract_violations"])
    for meth, fn in wb.METHODS.items():
        ev = fn(st, eq, s)
        row[meth] = {"hv": ev.hv(), "hv_pref": ev.hv(pref=True), "budget": eq,
                     "n_feasible": len(ev.feasible_points()), "hv_curve": anytime(ev),
                     "front": [{"gops": g, "tops_w": t} for g, t in ws.pareto_2d(ev.feasible_points())]}


def update_nonllm(path: Path) -> int:
    res = json.loads(path.read_text())
    st = ws.Stack(live=False)
    for row in res["runs"]:
        eq = row["llm"]["spent"] if "llm" in row else res["budget"]
        run_nonllm(st, row, row["seed"], res["budget"], res["rounds"], res["tag"], eq)
        print(f"[update] seed {row['seed']}: skeleton HV {row['skeleton']['hv']:.3f}, random {row['random']['hv']:.3f}, "
              f"nsga {row['nsga']['hv']:.3f} (budget {eq})")
    res["summary"] = summarise(res["runs"], res["true_hv"])
    path.write_text(json.dumps(res, indent=1, default=str))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--seeds", type=int, nargs="+")
    ap.add_argument("--rounds", type=int)
    ap.add_argument("--budget", type=int)
    ap.add_argument("--temperature", type=float, default=0.4)
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--resume", action="store_true", help="reuse finished LLM campaigns (result.json) of this tag")
    ap.add_argument("--update-nonllm", metavar="JSON",
                    help="re-run skeleton/random/nsga for the seeds in an existing experiment JSON, keep its LLM runs")
    a = ap.parse_args(argv)
    seeds = a.seeds or ([1] if a.quick or not a.full else [1, 2, 3])
    rounds = a.rounds or (2 if a.quick else 3)
    budget = a.budget or (28 if a.quick else 40)
    tag = "quick" if a.quick else "full" if a.full else "custom"
    if a.update_nonllm:
        return update_nonllm(Path(a.update_nonllm))
    if not a.no_llm and not LocalLLM().health():
        print("local LLM not reachable (bash setup/start_llm.sh); use --no-llm for the baselines only")
        return 2
    st = ws.Stack(live=False)
    true = ws.exhaustive(st)
    true_pref = ws.exhaustive(st, pref=True)
    print(f"[truth] grid {true['n']} points, true-front HV {true['hv']:.3f} (with Ioff preference "
          f"{true_pref['hv']:.3f}); budget {budget}, rounds {rounds}, seeds {seeds}")
    t0 = time.monotonic()
    runs = []
    for s in seeds:
        row = {"seed": s}
        modes = ["skeleton"] + ([] if a.no_llm else ["llm"])
        for mode in modes:
            t1 = time.monotonic()
            prev = run_dir("week13", f"{tag}_{mode}_seed{s}") / "result.json"
            if a.resume and mode == "llm" and prev.exists():
                r = json.loads(prev.read_text())          # finished campaign from an interrupted run
                print(f"[resume] reusing {prev}")
            else:
                c = wa.Campaign(st, seed=s, budget=budget, rounds=rounds, mode=mode, temperature=a.temperature,
                                out=run_dir("week13", f"{tag}_{mode}_seed{s}"), quiet=(mode == "skeleton"))
                r = c.run()
            row[mode] = {k: r[k] for k in ("hv", "hv_pref", "spent", "spent_by_agent", "n_full_trials", "n_feasible",
                                           "front", "releases", "preference", "llm", "seconds", "hv_curve",
                                           "injected_fault_recovered", "work_orders", "submissions")}
            row[mode]["n_failures"] = len(r["failures"])
            row[mode]["n_contract_violations"] = len(r["contract_violations"])
            print(f"[{mode}] seed {s}: HV {r['hv']:.3f} ({100 * r['hv'] / true['hv']:.1f} %), HV(pref) "
                  f"{r['hv_pref']:.3f}, spent {r['spent']}/{budget} {r['spent_by_agent']}, "
                  f"{r['n_feasible']}/{r['n_full_trials']} feasible, failures {len(r['failures'])}, "
                  f"violations {len(r['contract_violations'])}, releases "
                  f"{[(x['trial_id'], x['approved']) for x in r['releases']]}, {time.monotonic() - t1:.0f} s",
                  flush=True)
        eq = row["llm"]["spent"] if "llm" in row else budget
        for meth, fn in wb.METHODS.items():
            ev = fn(st, eq, s)
            row[meth] = {"hv": ev.hv(), "hv_pref": ev.hv(pref=True), "budget": eq,
                         "n_feasible": len(ev.feasible_points()), "hv_curve": anytime(ev),
                         "front": [{"gops": g, "tops_w": t} for g, t in ws.pareto_2d(ev.feasible_points())]}
            print(f"[{meth}] seed {s}: budget {eq}, HV {ev.hv():.3f} ({100 * ev.hv() / true['hv']:.1f} %), "
                  f"HV(pref) {ev.hv(pref=True):.3f}")
        runs.append(row)
    methods = [m for m in ("llm", "skeleton", "random", "nsga") if m in runs[0]]
    summ = {}
    print(f"\n{'method':10s} {'HV mean':>8s} {'sd':>6s} {'% true':>7s} {'HV(pref)':>9s}  per seed")
    for m in methods:
        hv = [r[m]["hv"] for r in runs]
        hp = [r[m]["hv_pref"] for r in runs]
        summ[m] = {"hv": hv, "hv_pref": hp, "mean": stats.mean(hv), "sd": stats.pstdev(hv),
                   "frac": stats.mean(hv) / true["hv"], "pref_mean": stats.mean(hp)}
        print(f"{m:10s} {summ[m]['mean']:8.3f} {summ[m]['sd']:6.3f} {100 * summ[m]['frac']:6.1f}% "
              f"{summ[m]['pref_mean']:9.3f}  {', '.join(f'{x:.2f}' for x in hv)}")
    res = {"tag": tag, "seeds": seeds, "rounds": rounds, "budget": budget, "temperature": a.temperature,
           "true_hv": true["hv"], "true_hv_pref": true_pref["hv"], "true_front": true["front"],
           "true_front_pref": true_pref["front"], "runs": runs, "summary": summ,
           "seconds": round(time.monotonic() - t0, 1)}
    out = run_dir("week13") / f"experiment_{tag}.json"
    out.write_text(json.dumps(res, indent=1, default=str))
    print(f"[done] {out} in {res['seconds']} s")
    ok = all(r[m]["hv"] > 0 for r in runs for m in methods if m != "llm")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
