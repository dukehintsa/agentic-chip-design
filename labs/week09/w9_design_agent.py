#!/usr/bin/env python3
"""Week 9 part (a): GAA nanosheet design loop -- random search vs GP-BO vs an LLM agent that calls BO.

Problem: choose Lg, t_si, EOT and gate work function to MAXIMISE Ion at VDD = 0.7 V subject to
Ioff <= 100 pA/um, SS <= 68 mV/dec, DIBL <= 60 mV/V (w9_device.SPEC). Every method gets the same
budget of device evaluations. The LLM agent ("LLM orchestrates, BO optimises") has three tools:

    simulate_device(lg_nm, t_si_nm, eot_nm, phi_m_eV)   one evaluation of the fast model
    get_history(last)                                   compact table of what has been tried
    fit_surrogate_and_suggest(n)                        GP + constrained EI, returns n candidates

    python labs/week09/w9_design_agent.py                     # 3 seeds, all methods (needs the local LLM)
    python labs/week09/w9_design_agent.py --no-llm            # baselines only
    python labs/week09/w9_design_agent.py --seeds 1 --budget 12   # quick smoke run
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w9_bo as bo  # noqa: E402
import w9_device as dev  # noqa: E402
import w9_style as style  # noqa: E402
from w9_agentkit import WindowedLLM  # noqa: E402
from acd.agent import Agent  # noqa: E402
from acd.tools import ToolError, ToolRegistry  # noqa: E402
from acd.eda import run_dir  # noqa: E402


def summarise(t: dict) -> dict:
    m = t["m"]
    return {"eval": t["i"], **{k: round(v, 3) for k, v in t["x"].items()},
            "ion_uA_per_um": round(m["ion_uA_per_um"], 1), "ioff_pA_per_um": round(m["ioff_A_per_um"] * 1e12, 1),
            "ss_mV_dec": round(m["ss_mV_dec"], 1), "dibl_mV_V": round(m["dibl_mV_V"], 1),
            "vt_sat_V": round(m["vt_sat_V"], 3), "feasible": m["feasible"],
            "violated": [k for k, v in m["violations"].items() if v > 0]}


# --8<-- [start:tools]
def make_tools(h: bo.History, seed: int = 0, allow_bo: bool = True) -> ToolRegistry:
    reg = ToolRegistry()

    @reg.tool
    def simulate_device(lg_nm: float, t_si_nm: float, eot_nm: float, phi_m_eV: float) -> dict:
        """Simulate one nanosheet design (uses 1 evaluation of the budget). Returns Ion, Ioff, SS, DIBL, Vt and feasibility.

        Args:
            lg_nm: gate length in nm, 10 to 24
            t_si_nm: sheet thickness in nm, 3 to 8
            eot_nm: equivalent oxide thickness in nm, 0.6 to 1.2
            phi_m_eV: gate work function in eV, 4.35 to 4.75
        """
        if h.left <= 0:
            raise ToolError("Evaluation budget exhausted. Reply now with FINAL: and the best design.")
        x = {"lg_nm": lg_nm, "t_si_nm": t_si_nm, "eot_nm": eot_nm, "phi_m_eV": phi_m_eV}
        try:
            x = dev.check_params(x)
        except ValueError as e:
            raise ToolError(str(e))
        bo.evaluate(h, x, "agent")
        b = h.best()
        return {"result": summarise(h.trials[-1]), "evaluations_left": h.left,
                "best_so_far": {"eval": b["i"], "ion_uA_per_um": round(b["m"]["ion_uA_per_um"], 1),
                                "feasible": b["m"]["feasible"]}}

    @reg.tool
    def get_history(last: int = 5) -> dict:
        """Show the best design so far and the last few evaluations.

        Args:
            last: how many recent evaluations to list (1-10)
        """
        last = int(max(1, min(10, last)))
        b = h.best()
        n_feas = sum(t["m"]["feasible"] for t in h.trials)
        return {"evaluations_used": h.n, "evaluations_left": h.left, "n_feasible": n_feas,
                "best": summarise(b) if b else None, "recent": [summarise(t) for t in h.trials[-last:]],
                "spec": {"ioff_max_pA_per_um": 100, "ss_max_mV_dec": dev.SPEC["ss_max_mV_dec"],
                         "dibl_max_mV_V": dev.SPEC["dibl_max_mV_V"], "objective": "maximise ion_uA_per_um"}}

    if allow_bo:
        @reg.tool
        def fit_surrogate_and_suggest(n: int = 2) -> dict:
            """Fit Gaussian-process surrogates to all evaluations and return n promising designs (constrained expected improvement). Does not use the budget.

            Args:
                n: number of suggestions, 1 to 3
            """
            n = int(max(1, min(3, n)))
            if h.n < 4:
                xs = bo.initial_design(4, seed + 77)[h.n:h.n + n]
                return {"note": "fewer than 4 evaluations: space-filling suggestions", "suggestions":
                        [{k: round(v, 3) for k, v in x.items()} for x in xs]}
            sug = bo.suggest(h, n, seed)
            return {"suggestions": [{**{k: round(v, 3) for k, v in s["x"].items()},
                                     "predicted_ion_uA_per_um": round(s["pred_ion_uA_per_um"], 1),
                                     "p_feasible": round(s["p_feasible"], 2)} for s in sug],
                    "hint": "simulate these with simulate_device"}
    return reg
# --8<-- [end:tools]


# --8<-- [start:goal]
GOAL = """Design a GAA nanosheet n-FET (VDD = 0.7 V).
Objective: MAXIMISE ion_uA_per_um.
Constraints: ioff_pA_per_um <= 100, ss_mV_dec <= 68, dibl_mV_V <= 60.
Ranges: lg_nm 10-24, t_si_nm 3-8, eot_nm 0.6-1.2, phi_m_eV 4.35-4.75.
Budget: {budget} calls of simulate_device. fit_surrogate_and_suggest and get_history are free.
Physics hints: higher phi_m raises Vt (less Ion, much less Ioff); longer Lg and thinner t_si improve
SS and DIBL; thin EOT helps electrostatics but below ~0.75 nm gate leakage adds to Ioff.
Recommended loop: call fit_surrogate_and_suggest(n=2), then simulate_device on each suggestion
(copy the four numbers exactly), and repeat. You may also try your own designs.
When evaluations_left is 0, reply 'FINAL:' with the best feasible design and its numbers."""
GOAL_NO_BO = GOAL.split("Recommended loop")[0] + """Strategy: start near lg_nm=16, t_si_nm=5, eot_nm=0.85,
phi_m_eV=4.5, then change one or two parameters at a time based on which constraint is violated or
has slack. When evaluations_left is 0, reply 'FINAL:' with the best feasible design and its numbers."""
# --8<-- [end:goal]


def run_agent(llm, seed: int, budget: int, allow_bo: bool = True, trace: Path | None = None,
              verbose: bool = False, max_restarts: int = 3):
    h = bo.History(budget)
    reg = make_tools(h, seed, allow_bo)

    def gate(name, args):
        if name == "simulate_device" and h.left <= 0:
            return False, "budget exhausted; reply FINAL"
        return True, ""

    wl = WindowedLLM(llm, keep=12, seed=seed, temperature=0.4)
    ag = Agent(wl, reg, max_steps=2 * budget + 8, trace_path=trace, verbose=verbose, gate=gate)
    goal = (GOAL if allow_bo else GOAL_NO_BO).format(budget=budget)
    t0 = time.time()
    info = {"restarts": 0, "steps": 0}
    try:
        r = ag.run(goal)
        info["steps"] += r.steps
        # A 4B model sometimes declares victory with budget left. The orchestrator (not the LLM) checks
        # the budget and resumes the agent with a compact state summary, at most `max_restarts` times.
        while h.left > 0 and info["restarts"] < max_restarts:
            info["restarts"] += 1
            b = h.best()
            state = summarise(b) if b else "none"
            r = ag.run(f"{goal}\n\nRESUME: {h.n} evaluations used, {h.left} left. Best so far: "
                       f"{json.dumps(state)}. Keep going until evaluations_left is 0.")
            info["steps"] += r.steps
        info.update(final=r.final[:400], tool_calls=len(reg.log), llm_calls=llm.usage.calls,
                    max_prompt_chars=wl.max_seen)
    except Exception as e:  # LLM server unreachable etc.: report, keep partial history
        info["error"] = f"{type(e).__name__}: {e}"
    info["seconds"] = round(time.time() - t0, 1)
    bad = sum(1 for e in reg.log if not json.loads(json.dumps(e["result"], default=str)).get("ok", True))
    info["tool_errors"] = bad
    info["tool_counts"] = {n: sum(e["tool"] == n for e in reg.log) for n in reg.tools}
    return h, info


# --8<-- [start:scripted]
def scripted_tool_loop(seed: int, budget: int, q: int = 2) -> bo.History:
    """Control experiment WITHOUT an LLM: call the agent's own tools in the recommended pattern
    (fit_surrogate_and_suggest(q), then simulate every suggestion). Any gap between this and the
    LLM agent is due to the LLM, not to the tools."""
    h = bo.History(budget)
    reg = make_tools(h, seed)
    while h.left > 0:
        sug = json.loads(reg.call("fit_surrogate_and_suggest", {"n": q}))["suggestions"]
        for x in sug:
            if h.left <= 0:
                break
            reg.call("simulate_device", {k: x[k] for k in dev.NAMES})
    return h
# --8<-- [end:scripted]


def replay_trace(path: Path, budget: int):
    """Rebuild an agent's History from its JSONL trace (re-simulates every accepted simulate_device
    call; the fast model is deterministic). Returns (History, info) or None."""
    if not path.exists():
        return None
    h = bo.History(budget)
    info = {"steps": 0, "restarts": -1, "tool_counts": {}, "tool_errors": 0, "final": "", "replayed": True}
    for line in path.read_text().splitlines():
        d = json.loads(line)
        if d["kind"] == "goal":
            info["restarts"] += 1
        elif d["kind"] == "act":
            info["steps"] += 1
            info["tool_counts"][d["tool"]] = info["tool_counts"].get(d["tool"], 0) + 1
        elif d["kind"] == "observe":
            r = d["result"]
            if not r.get("ok", True):
                info["tool_errors"] += 1
            elif d["tool"] == "simulate_device" and h.left > 0:
                x = {k: r["result"][k] for k in dev.NAMES}
                bo.evaluate(h, x, "agent")
        elif d["kind"] == "final":
            info["final"] = d["text"][:400]
    return h, info


def padded(c: np.ndarray, budget: int) -> np.ndarray:
    """Best-so-far curve padded to the budget (an agent that stops early keeps its best value)."""
    if c.size == 0:
        return np.full(budget, np.nan)
    return np.concatenate([c, np.full(budget - c.size, c[-1])]) if c.size < budget else c[:budget]


def plot(curves: dict, budget: int, out: Path):
    import matplotlib.pyplot as plt
    style.setup()
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    x = np.arange(1, budget + 1)
    for k, (name, cs) in enumerate(curves.items()):
        A = np.array([padded(c, budget) for c in cs])
        A = np.where(np.isfinite(A), A, np.nan)
        with warnings.catch_warnings():          # columns before any feasible design are all-NaN
            warnings.simplefilter("ignore", RuntimeWarning)
            med = np.nanmedian(A, axis=0)
        for a in A:
            ax.plot(x, a, color=style.C[k], lw=0.8, alpha=0.35)
        ax.plot(x, med, color=style.C[k], lw=2.2, label=f"{name} (median of {len(cs)})")
    ax.set_ylim(bottom=300)
    ax.set_xlabel("device evaluations")
    ax.set_ylabel("best feasible Ion so far [uA/um]")
    ax.set_title("Nanosheet design: Ion at Ioff<=100 pA/um, SS<=68, DIBL<=60", fontsize=9.5)
    ax.legend(fontsize=8, loc="lower right")
    style.save(fig, "w9_design_convergence.png", out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--budget", type=int, default=20)
    ap.add_argument("--n-init", type=int, default=5)
    ap.add_argument("--parallel", type=int, default=3, help="concurrent agent runs (LLM server slots)")
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--llm-only", action="store_true", help="also run the agent WITHOUT the BO tool")
    ap.add_argument("--no-hifi", action="store_true", help="skip Week-2 verification of the final designs")
    ap.add_argument("--replay", action="store_true",
                    help="do not call the LLM: rebuild the agent runs from runs/week09/trace_design_*.jsonl")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args(argv)
    out = run_dir("week09")
    seeds = list(range(a.seeds))
    runs = {"random search": [], "GP-BO (cEI)": [], "scripted BO-tool loop (no LLM)": []}
    t0 = time.time()
    for s in seeds:
        runs["random search"].append((s, bo.random_search(a.budget, s), {}))
        t = time.time()
        runs["GP-BO (cEI)"].append((s, bo.bo_run(a.budget, a.n_init, s), {"seconds": round(time.time() - t, 1)}))
        runs["scripted BO-tool loop (no LLM)"].append((s, scripted_tool_loop(s, a.budget), {}))
        print(f"[design] seed {s}: random best {runs['random search'][-1][1].curve()[-1]:7.1f}, "
              f"BO best {runs['GP-BO (cEI)'][-1][1].curve()[-1]:7.1f}, scripted tool loop "
              f"{runs['scripted BO-tool loop (no LLM)'][-1][1].curve()[-1]:7.1f} uA/um")
    if a.replay:
        for name, tag in (("LLM agent + BO tool", "bo"), ("LLM agent, no BO", "nobo")):
            got = [(s, replay_trace(out / f"trace_design_{tag}_s{s}.jsonl", a.budget)) for s in seeds]
            runs[name] = [(s, *r) for s, r in got if r is not None]
            for s, h, info in runs[name]:
                print(f"[design] seed {s}: {name} (replayed from trace): {h.n} evals, best {h.curve()[-1]:7.1f} uA/um, "
                      f"{info['steps']} steps, {info['restarts']} resumes, {info['tool_errors']} tool errors, "
                      f"tools {info['tool_counts']}")
    elif not a.no_llm:
        from acd.llm import LocalLLM
        variants = [("LLM agent + BO tool", True)] + ([("LLM agent, no BO", False)] if a.llm_only else [])
        for name, allow in variants:
            runs[name] = []
            if not LocalLLM().health():
                print("[design] local LLM not reachable at", LocalLLM().url, "-> skipping agent runs")
                break
            tag = "bo" if allow else "nobo"
            for f in (out / f"trace_design_{tag}_s{s}.jsonl" for s in seeds):
                f.unlink(missing_ok=True)
            # one agent per seed, run concurrently (the local server has several slots)
            with ThreadPoolExecutor(max_workers=a.parallel) as ex:
                futs = [ex.submit(run_agent, LocalLLM(), s, a.budget, allow,
                                  out / f"trace_design_{tag}_s{s}.jsonl", a.verbose) for s in seeds]
                results = [f.result() for f in futs]
            for s, (h, info) in zip(seeds, results):
                runs[name].append((s, h, info))
                c = h.curve()
                print(f"[design] seed {s}: {name}: {h.n} evals, best {c[-1] if c.size else float('nan'):7.1f} "
                      f"uA/um, {info.get('steps')} steps, {info.get('restarts')} resumes, {info.get('tool_errors')} tool errors, "
                      f"{info['seconds']} s, tools {info.get('tool_counts')}" + (f" ERROR {info['error']}"
                                                                                  if "error" in info else ""))
    runs = {k: v for k, v in runs.items() if v}
    plot({k: [h.curve() for _, h, _ in v] for k, v in runs.items()}, a.budget, out)

    # high-fidelity verification of every method's final design (the 'DFT/TCAD check' of a real loop)
    res = {"budget": a.budget, "seeds": seeds, "spec": dev.SPEC, "methods": {}}
    verify = [] if a.no_hifi or not dev.have_week02() else \
        [(k, s, h.best()["x"]) for k, v in runs.items() for s, h, _ in v if h.best()]
    hifi = {}
    if verify:
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=3) as ex:
            for (k, s, _), m in zip(verify, ex.map(dev.simulate_hifi, [v[2] for v in verify])):
                hifi[(k, s)] = m
    for k, v in runs.items():
        rows = []
        for s, h, info in v:
            b = h.best()
            row = {"seed": s, "n_evals": h.n, "best_score": float(h.curve()[-1]) if h.n else None,
                   "best": summarise(b) if b else None, "info": info,
                   "curve": [float(c) for c in h.curve()]}
            if (k, s) in hifi:
                hm = hifi[(k, s)]
                row["hifi"] = {"ion_uA_per_um": hm["ion_uA_per_um"], "ioff_pA_per_um": hm["ioff_A_per_um"] * 1e12,
                               "ss_mV_dec": hm["ss_mV_dec"], "dibl_mV_V": hm["dibl_mV_V"], "feasible": hm["feasible"]}
            rows.append(row)
        res["methods"][k] = rows
    (out / "design_results.json").write_text(json.dumps(res, indent=1, default=float))

    print("\n[design] method                 seed  evals  best Ion(lo-fi)  feasible  | Week-2 check: Ion  Ioff[pA/um]  SS  feasible")
    for k, rows in res["methods"].items():
        for r in rows:
            b, hv = r["best"], r.get("hifi")
            hs = (f"{hv['ion_uA_per_um']:7.1f} {hv['ioff_pA_per_um']:8.1f} {hv['ss_mV_dec']:5.1f} {hv['feasible']!s:>5}"
                  if hv else "   (not verified)")
            print(f"[design] {k:22s} {r['seed']:4d} {r['n_evals']:6d} {b['ion_uA_per_um'] if b else float('nan'):12.1f}"
                  f"     {b['feasible'] if b else False!s:>5}   | {hs}")
        finals = np.array([r["best_score"] if r["best_score"] is not None else np.nan for r in rows], float)
        print(f"[design] {k:22s} best feasible Ion: mean {np.nanmean(finals):7.1f} +- {np.nanstd(finals):5.1f} "
              f"uA/um, {np.isfinite(finals).sum()}/{finals.size} seeds feasible")
    print(f"[design] figure: docs/assets/week09/w9_design_convergence.png   total {time.time() - t0:.0f} s")
    ok = all(r["best"] and r["best"]["feasible"] for r in res["methods"]["GP-BO (cEI)"])
    print(f"[design] {'PASS' if ok else 'FAIL'}: GP-BO found a feasible design for every seed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
