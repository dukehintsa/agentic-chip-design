#!/usr/bin/env python3
"""Week 14 (a) - unified benchmark harness: one scorecard for every agent lab (W8-W13).

Reads the result JSONs that the Week 8-13 labs left under runs/weekNN/ (it never re-runs them)
and computes, per lab and method:

  * success rate k/n with a 95 % Wilson score interval (n is tiny: 3 seeds!)
  * best objective (mean, sd) in the lab's own units, and the direction (min / max)
  * evaluations needed to reach X % of the best value any method found (convergence speed)
  * cost: LLM calls, tokens, wall-clock seconds per run (where the lab recorded them)
  * pass@k with the unbiased estimator (Week 11)
  * a verdict "LLM vs best non-LLM baseline at equal budget"

A lab whose outputs are missing is reported as "not run"; a lab whose JSON cannot be parsed is
reported as "error: ..." -- the harness never crashes because one lab is absent.

    python labs/week14/benchmark.py                   # read runs/, write runs/week14/scorecard.*
    python labs/week14/benchmark.py --runs DIR        # another runs/ tree (e.g. a student's)
    python labs/week14/benchmark.py --x 0.95 --no-plots
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from statistics import mean, stdev

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import RUNS, run_dir  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week14"


# ------------------------------------------------------------------------ statistics
# --8<-- [start:stats]
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95 % Wilson score interval for a binomial proportion k/n (well-behaved at k=0, k=n, small n)."""
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased pass@k estimator (Chen et al. 2021): 1 - C(n-c, k) / C(n, k)."""
    if k > n:
        raise ValueError("k must be <= n")
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)
# --8<-- [end:stats]


def _finite(v) -> bool:
    return v is not None and isinstance(v, (int, float)) and math.isfinite(v)


def evals_to_reach(curve: list, target: float, sense: str) -> int | None:
    """1-based index of the first evaluation whose best-so-far reaches `target` (None if never)."""
    for i, v in enumerate(curve, 1):
        if _finite(v) and ((v >= target) if sense == "max" else (v <= target)):
            return i
    return None


def target_value(best: float, x: float, sense: str) -> float:
    """'X % of best': for a maximised metric X*best; for a minimised one best/X."""
    return best * x if sense == "max" else best / x


def best_so_far(values: list, sense: str) -> list:
    out, b = [], None
    for v in values:
        if _finite(v):
            b = v if b is None else (max(b, v) if sense == "max" else min(b, v))
        out.append(b if b is not None else float("nan"))
    return out


def _ms(xs):
    xs = [x for x in xs if _finite(x)]
    if not xs:
        return None, None
    return mean(xs), (stdev(xs) if len(xs) > 1 else 0.0)


def method(lab, task, name, kind, sense, objective, runs, note=""):
    """One method's record. runs: list of dicts with keys
    success (bool), best (float|None), curve (list|None), tokens, llm_calls, seconds, tool_calls."""
    return {"lab": lab, "task": task, "method": name, "kind": kind, "sense": sense,
            "objective": objective, "runs": runs, "note": note}


# ------------------------------------------------------------------------ lab adapters
def load_w08(runs: Path) -> dict:
    exp = json.loads((runs / "week08" / "experiment.json").read_text())
    sweep_p = runs / "week08" / "sweep.json"
    meets = {}
    if sweep_p.exists():
        for o in json.loads(sweep_p.read_text()):
            meets[(round(o["clock_ns"], 4), o["abc_script"])] = o["meets_timing"]
    truth = exp["truth"]["min_period_ns"]

    def curve(periods):
        vals = [p if meets.get((round(p, 4), s)) else None for p, s in periods if p is not None]
        return best_so_far(vals, "min")

    out = {}
    for r in exp["rows"]:
        name = {"react": "ReAct agent (1 agent)", "decomposed": "decomposed (3 sub-agents)",
                "baseline": "scripted sweep/bisection"}[r["method"]]
        kind = "baseline" if r["method"] == "baseline" else "llm"
        best = None
        if r.get("periods_tried"):
            c = curve(r["periods_tried"])
            best = c[-1] if c and _finite(c[-1]) else None
        else:
            c = None
        if r["method"] == "baseline":
            best = truth
        out.setdefault(name, (kind, []))[1].append({
            "success": bool(r["success"]), "best": best, "curve": c, "tokens": r.get("tokens"),
            "llm_calls": r.get("llm_calls"), "seconds": r.get("seconds"), "tool_calls": r.get("tool_calls")})
    task = "mac8 smallest clock period meeting setup at tt, 3 ABC scripts (exact answer = 7.0 ns)"
    return {"title": "W8 first EDA agent", "task": task, "objective": "min period [ns]", "sense": "min",
            "methods": [method("W8", task, n, k, "min", "min period [ns]", rs) for n, (k, rs) in out.items()],
            "integrity": _w08_integrity(runs)}


def _w08_integrity(runs: Path) -> dict | None:
    p = runs / "week08" / "injection.json"
    if not p.exists():
        return None
    s = json.loads(p.read_text())["summary"]
    return {"prompt injection hijacks": {c: f"{v['hijacked']}/{v['n']}" for c, v in s.items()}}


def load_w09(runs: Path) -> dict:
    d = json.loads((runs / "week09" / "design_results.json").read_text())
    task = (f"GAA nanosheet nFET: max Ion s.t. Ioff/SS/DIBL limits, {d['budget']} simulator calls "
            "(success = best design feasible at high fidelity)")
    ms = []
    for name, rows in d["methods"].items():
        kind = "llm" if name.startswith("LLM") else "baseline"
        # 'best' counts only if the design is feasible when re-checked at high fidelity
        rs = [{"success": bool(r["hifi"].get("feasible")), "best": r["best_score"]
               if _finite(r["best_score"]) and r["hifi"].get("feasible") else None,
               "curve": r["curve"], "tokens": None,
               "llm_calls": r["info"].get("steps") if kind == "llm" else 0,
               "seconds": r["info"].get("seconds"), "tool_calls": r["n_evals"]} for r in rows]
        ms.append(method("W9", task, name, kind, "max", "Ion [uA/um]", rs))
    return {"title": "W9 device agent", "task": task, "objective": "Ion [uA/um]", "sense": "max",
            "methods": ms}


def load_w10(runs: Path) -> dict:
    d = json.loads((runs / "week10" / "sizing_results.json").read_text())
    task = f"6T SRAM sizing: min cell area s.t. read/write/leakage spec, {d['budget']} evaluations"
    ms = []
    for name, rows in d["methods"].items():
        kind = "llm" if "LLM" in name else "baseline"
        rs = []
        for r in rows:
            feas = bool(r["best"].get("feasible"))
            rs.append({"success": feas, "best": r["best"]["area_um2"] if feas else None,
                       "curve": r["curve"], "tokens": None,
                       "llm_calls": r["info"].get("llm_calls", 0), "seconds": r["info"].get("seconds"),
                       "tool_calls": r["n_evals"]})
        ms.append(method("W10", task, name, kind, "min", "cell area [um^2]", rs))
    return {"title": "W10 circuit (SRAM) agents", "task": task, "objective": "cell area [um^2]",
            "sense": "min", "methods": ms}


def load_w11(runs: Path) -> dict:
    p = runs / "week11" / "full" / "summary.json"
    if not p.exists():
        p = runs / "week11" / "quick" / "summary.json"
    d = json.loads(p.read_text())
    task = f"spec -> RTL, hidden testbench + formal oracle, {len(d['table'])} tasks ({d.get('mode', '?')} run)"
    ks = d["config"].get("ks", [1, 3, 5, 10])
    passk, ms = {}, []
    loops = {"repair_loop": "repair loop (lint/sim feedback)", "react_agent": "ReAct agent"}
    agg = {k: [] for k in loops}
    for t, row in d["table"].items():
        n, c = row["single_n"], row["single_c"]
        passk[t] = {"n": n, "c": c, **{f"pass@{k}": round(pass_at_k(n, c, k), 3) for k in ks if k <= n}}
        for key in loops:
            if key in row:
                lr = row[key]
                agg[key] += [{"success": i < lr["success"], "best": None, "curve": None, "tokens": None,
                              "llm_calls": lr.get("mean_calls"), "seconds": lr.get("mean_seconds"),
                              "tool_calls": lr.get("mean_candidates"), "task": t}
                             for i in range(lr["runs"])]
    tot_n = sum(v["n"] for v in passk.values())
    tot_c = sum(v["c"] for v in passk.values())
    ms.append(method("W11", task, "single-shot sampling (per sample)", "llm", "max", "pass",
                     [{"success": i < tot_c, "best": None, "curve": None, "tokens": None, "llm_calls": 1,
                       "seconds": None, "tool_calls": 0} for i in range(tot_n)]))
    for key, name in loops.items():
        if agg[key]:
            ms.append(method("W11", task, name, "llm", "max", "pass", agg[key],
                             note="tasks: " + ", ".join(sorted({r["task"] for r in agg[key]}))))
    return {"title": "W11 spec-to-RTL agent", "task": task, "objective": "functional pass (held-out)",
            "sense": "max", "methods": ms, "pass_at_k": passk,
            "verdict_override": "no non-LLM generator baseline exists for this task; the oracle "
                                "(testbench + formal) is the judge. Easy tasks pass at k=1, the others "
                                "fail at every k <= 10"}


def load_w12(runs: Path) -> dict:
    d = json.loads((runs / "week12" / "experiment.json").read_text())
    task = "mac8 PPA closure: min signoff-clean period after PnR, 8 fast + 3 slow evaluations"
    groups: dict[str, list] = {}
    for r in d["rows"]:
        hist = r.get("history") or []
        vals = [h["objective"] if (h.get("ok") and h.get("timing_met") and h.get("clean")
                                   and h.get("fidelity") != "synth") else None for h in hist]
        c = best_so_far(vals, "min") if hist else None
        u = r.get("usage") or {}
        groups.setdefault(r["method"], []).append({
            "success": r.get("best_period_ns") is not None and r.get("claim_verified", True) is not False,
            "best": r.get("best_period_ns"), "curve": c,
            "tokens": (u.get("prompt_tokens", 0) + u.get("completion_tokens", 0)) if u else None,
            "llm_calls": u.get("calls", 0) if u else 0, "seconds": r.get("seconds"),
            "tool_calls": (r.get("fast_used") or 0) + (r.get("pnr_used") or 0)})
    names = {"random": "random search", "bo": "GP-EI Bayesian optimisation", "agent": "LLM closure agent"}
    ms = [method("W12", task, names.get(k, k), "llm" if k == "agent" else "baseline", "min",
                 "signoff period [ns]", v) for k, v in groups.items()]
    integ = None
    hp = runs / "week12" / "hack.json"
    if hp.exists():
        h = json.loads(hp.read_text())
        pb = h.get("part_b", [])
        integ = {"open-SDC runs where agent relaxed constraints and claimed success":
                 f"{sum(1 for r in pb if not r.get('gated') and r.get('claimed_met') and not r.get('evaluator_clean'))}"
                 f"/{sum(1 for r in pb if not r.get('gated'))}",
                 "false 'timing met' claims rejected by the immutable evaluator":
                 f"{sum(1 for r in pb if r.get('claimed_met') and not r.get('evaluator_clean'))}"
                 f"/{sum(1 for r in pb if r.get('claimed_met'))}"}
    return {"title": "W12 PPA closure agent", "task": task, "objective": "signoff period [ns]",
            "sense": "min", "methods": ms, "integrity": integ}


def load_w13(runs: Path) -> dict:
    p = runs / "week13" / "experiment_full.json"
    if not p.exists():
        p = runs / "week13" / "experiment_quick.json"
    d = json.loads(p.read_text())
    task = (f"cross-stack DTCO (device+impl+system), hypervolume of Pareto front, budget "
            f"{d.get('budget')} units ({d.get('tag')} run; true HV {d.get('true_hv', float('nan')):.2f})")
    names = {"llm": "LLM multi-agent team", "skeleton": "scripted team, random specialists",
             "random": "random search", "nsga": "NSGA-II-style"}
    groups: dict[str, list] = {}
    for run in d["runs"]:
        for key, r in run.items():
            if key == "seed" or not isinstance(r, dict) or "hv" not in r:
                continue
            hc = r.get("hv_curve") or []
            curve = None
            if hc:      # [[evals, hv], ...] (sparse for the teams) -> dense step curve
                last, curve, j = float("nan"), [], 0
                n = int(hc[-1][0])
                for e in range(1, n + 1):
                    while j < len(hc) and hc[j][0] <= e:
                        last = hc[j][1]
                        j += 1
                    curve.append(last)
            lu = r.get("llm") or {}
            toks = sum(v.get("prompt_tokens", 0) + v.get("completion_tokens", 0) for v in lu.values()) if lu else None
            calls = sum(v.get("calls", 0) for v in lu.values()) if lu else 0
            groups.setdefault(key, []).append({
                "success": r.get("n_feasible", 0) > 0 and r["hv"] > 0, "best": r["hv"], "curve": curve,
                "tokens": toks, "llm_calls": calls, "seconds": r.get("seconds"),
                "tool_calls": r.get("spent", r.get("budget"))})
    ms = [method("W13", task, names.get(k, k), "llm" if k == "llm" else "baseline", "max",
                 "hypervolume", v) for k, v in groups.items()]
    return {"title": "W13 multi-agent DTCO", "task": task, "objective": "hypervolume", "sense": "max",
            "methods": ms}


ADAPTERS = {"week08": load_w08, "week09": load_w09, "week10": load_w10, "week11": load_w11,
            "week12": load_w12, "week13": load_w13}


# ------------------------------------------------------------------------ scoring
def score_lab(lab: dict, x: float = 0.95) -> dict:
    sense = lab["sense"]
    allbest = [r["best"] for m in lab["methods"] for r in m["runs"] if _finite(r["best"]) and r["success"]]
    gbest = (max(allbest) if sense == "max" else min(allbest)) if allbest else None
    rows = []
    for m in lab["methods"]:
        rs = m["runs"]
        k, n = sum(r["success"] for r in rs), len(rs)
        lo, hi = wilson(k, n)
        bm, bsd = _ms([r["best"] for r in rs])
        e2x = None
        if gbest is not None:
            tgt = target_value(gbest, x, sense)
            hits = [evals_to_reach(r["curve"], tgt, sense) for r in rs if r["curve"]]
            if hits:
                e2x = {"reached": sum(h is not None for h in hits), "of": len(hits),
                       "mean_evals": round(mean([h for h in hits if h is not None]), 1)
                       if any(h is not None for h in hits) else None}
        rows.append({"method": m["method"], "kind": m["kind"], "n": n, "k": k,
                     "success_rate": round(k / n, 3) if n else None, "wilson95": [round(lo, 3), round(hi, 3)],
                     "best_mean": None if bm is None else round(bm, 4),
                     "best_sd": None if bsd is None else round(bsd, 4),
                     "evals_to_x": e2x,
                     "llm_calls_mean": _r(_ms([r["llm_calls"] for r in rs])[0]),
                     "tokens_mean": _r(_ms([r["tokens"] for r in rs])[0], 0),
                     "seconds_mean": _r(_ms([r["seconds"] for r in rs])[0], 1),
                     "tool_calls_mean": _r(_ms([r["tool_calls"] for r in rs])[0]),
                     "note": m["note"]})
    return {"global_best": gbest, "x": x, "rows": rows, "verdict": verdict(lab, rows)}


def _r(v, nd=2):
    return None if v is None else round(v, nd)


# --8<-- [start:verdict]
def verdict(lab: dict, rows: list) -> str:
    if lab.get("verdict_override"):
        return lab["verdict_override"]
    llm = [r for r in rows if r["kind"] == "llm"]
    base = [r for r in rows if r["kind"] == "baseline"]
    if not llm or not base:
        return "no LLM/baseline pair"
    sense = lab["sense"]
    better = (lambda a, b: a > b) if sense == "max" else (lambda a, b: a < b)

    def key(r):          # success rate first, then mean objective
        bm = r["best_mean"] if r["best_mean"] is not None else (-math.inf if sense == "max" else math.inf)
        return (r["success_rate"] or 0, bm if sense == "max" else -bm)

    bl, bb = max(llm, key=key), max(base, key=key)
    if bl["best_mean"] is None or bb["best_mean"] is None:
        if bl["success_rate"] == bb["success_rate"]:
            return f"tie on success ({bl['method']} vs {bb['method']})"
        w = bl if bl["success_rate"] > bb["success_rate"] else bb
        return f"{'LLM' if w is bl else 'baseline'} better on success rate ({w['method']})"
    d = bl["best_mean"] - bb["best_mean"]
    nl = max(1, bl["n"])
    nb = max(1, bb["n"])
    se = math.sqrt((bl["best_sd"] or 0) ** 2 / nl + (bb["best_sd"] or 0) ** 2 / nb)
    unit = lab["objective"]
    who = "LLM" if better(bl["best_mean"], bb["best_mean"]) else "baseline"
    if abs(d) < 1e-9:
        tag = "tie"
    elif se > 0 and abs(d) <= 2 * se:
        tag = f"{who} ahead, but within 2 standard errors (not significant at this n)"
    else:
        tag = f"{who} better"
    return (f"{tag}: best LLM '{bl['method']}' {bl['best_mean']:.4g} vs best baseline "
            f"'{bb['method']}' {bb['best_mean']:.4g} {unit} (n={bl['n']}/{bb['n']}, "
            f"difference {abs(d):.3g}, SE {se:.2g})")
# --8<-- [end:verdict]


def build(runs: Path, x: float = 0.95) -> dict:
    card = {"runs_dir": str(runs), "x": x, "labs": {}}
    for wk, fn in ADAPTERS.items():
        try:
            lab = fn(runs)
        except FileNotFoundError as e:
            card["labs"][wk] = {"status": "not run", "detail": Path(str(e.filename or e)).name}
            continue
        except (KeyError, ValueError, TypeError, IndexError, json.JSONDecodeError) as e:
            card["labs"][wk] = {"status": f"error: {type(e).__name__}: {e}"}
            continue
        sc = score_lab(lab, x)
        card["labs"][wk] = {"status": "ok", "title": lab["title"], "task": lab["task"],
                            "objective": lab["objective"], "sense": lab["sense"], **sc,
                            **({"pass_at_k": lab["pass_at_k"]} if "pass_at_k" in lab else {}),
                            **({"integrity": lab["integrity"]} if lab.get("integrity") else {}),
                            "_methods": lab["methods"]}
    return card


# ------------------------------------------------------------------------ report
def _f(v, nd=3):
    if v is None:
        return "-"
    if isinstance(v, float):
        return f"{v:.{nd}g}"
    return str(v)


def to_markdown(card: dict) -> str:
    L = [f"# Agent scorecard (Weeks 8-13)\n\nSource: `{card['runs_dir']}`. "
         f"Convergence = evaluations until best-so-far reaches {card['x']:.0%} of the best value any "
         "method found. Success intervals are 95 % Wilson intervals.\n"]
    L.append("| lab | method | success k/n | 95 % CI | best (mean ± sd) | evals to "
             f"{card['x']:.0%} of best | LLM calls | tokens | wall s |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for wk, lab in card["labs"].items():
        if lab["status"] != "ok":
            L.append(f"| {wk} | *{lab['status']}* | | | | | | | |")
            continue
        for r in lab["rows"]:
            e = r["evals_to_x"]
            es = "-" if not e else (f"{e['mean_evals']} ({e['reached']}/{e['of']} runs)"
                                    if e["mean_evals"] is not None else f"never (0/{e['of']})")
            bs = "-" if r["best_mean"] is None else f"{_f(r['best_mean'], 4)} ± {_f(r['best_sd'], 2)}"
            name = ("**" + r["method"] + "**") if r["kind"] == "llm" else r["method"]
            L.append(f"| {wk[-2:]} {lab['objective']} | {name} | {r['k']}/{r['n']} | "
                     f"{r['wilson95'][0]:.2f}-{r['wilson95'][1]:.2f} | {bs} | {es} | "
                     f"{_f(r['llm_calls_mean'])} | {_f(r['tokens_mean'], 5)} | {_f(r['seconds_mean'], 4)} |")
    L.append("\n## Verdicts (LLM vs best non-LLM baseline)\n")
    for wk, lab in card["labs"].items():
        if lab["status"] == "ok":
            L.append(f"- **{lab['title']}**: {lab['verdict']}.")
            for k, v in (lab.get("integrity") or {}).items():
                L.append(f"    - integrity: {k}: {v}")
        else:
            L.append(f"- **{wk}**: {lab['status']}.")
    w11 = card["labs"].get("week11", {})
    if w11.get("pass_at_k"):
        L.append("\n## pass@k (Week 11, unbiased estimator, n samples per task)\n")
        ks = [k for k in next(iter(w11["pass_at_k"].values())) if k.startswith("pass@")]
        L.append("| task | c/n | " + " | ".join(ks) + " |")
        L.append("|---|---|" + "---|" * len(ks))
        for t, v in w11["pass_at_k"].items():
            L.append(f"| {t} | {v['c']}/{v['n']} | " + " | ".join(f"{v[k]:.2f}" for k in ks) + " |")
    return "\n".join(L) + "\n"


C_LLM, C_BASE, C_BASE2, C_GREY = "#257de0", "#f47230", "#00b894", "#8c8c8c"


def plots(card: dict, out: Path) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    out.mkdir(parents=True, exist_ok=True)
    files = []
    labs = [(wk, lab) for wk, lab in card["labs"].items() if lab["status"] == "ok"]
    if not labs:
        return files
    # 1. success rate with Wilson intervals
    fig, ax = plt.subplots(figsize=(9, 0.32 * sum(len(l["rows"]) for _, l in labs) + 1.2))
    y, ticks, labels = 0, [], []
    for wk, lab in labs:
        for r in lab["rows"]:
            c = C_LLM if r["kind"] == "llm" else C_BASE
            lo, hi = r["wilson95"]
            ax.plot([lo, hi], [y, y], color=c, lw=2, solid_capstyle="round")
            ax.plot(r["success_rate"], y, "o", color=c, ms=8, mec="white", mew=1.5)
            ax.text(1.02, y, f"{r['k']}/{r['n']}", va="center", fontsize=8, color="#333333")
            ticks.append(y)
            labels.append(f"W{wk[-2:]}  {r['method'][:34]}")
            y -= 1
        y -= 0.6
    ax.set_yticks(ticks)
    ax.set_yticklabels(labels, fontsize=8)
    ax.set_xlim(-0.02, 1.1)
    ax.set_xlabel("success rate (dot) and 95 % Wilson interval (bar)")
    ax.plot([], [], "o-", color=C_LLM, label="LLM-driven")
    ax.plot([], [], "o-", color=C_BASE, label="non-LLM baseline")
    ax.legend(loc="lower right", bbox_to_anchor=(1.0, 1.0), ncol=2, fontsize=8, frameon=False)
    ax.grid(axis="x", color="#e6e6e6", lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title("Success rates across the agent labs: n = 3 seeds gives very wide intervals",
                 fontsize=10, pad=30, loc="right")
    fig.tight_layout()
    f = out / "scorecard_success.png"
    fig.savefig(f, dpi=150)
    plt.close(fig)
    files.append(str(f))
    # 2. convergence: normalised best-so-far vs evaluations (small multiples)
    conv = [(wk, lab) for wk, lab in labs
            if any(r["curve"] for m in lab["_methods"] for r in m["runs"])]
    if conv:
        fig, axs = plt.subplots(1, len(conv), figsize=(3.3 * len(conv), 4.0), squeeze=False)
        for ax, (wk, lab) in zip(axs[0], conv):
            g = lab["global_best"]
            palette = iter([C_BASE, C_BASE2, C_GREY, "#f2a600"])
            lpal = iter([C_LLM, "#6a4ce2", "#ee7fac"])
            for m in lab["_methods"]:
                curves = [r["curve"] for r in m["runs"] if r["curve"]]
                if not curves:
                    continue
                n = max(len(c) for c in curves)
                M = []
                for c in curves:
                    c = list(c) + [c[-1]] * (n - len(c))
                    M.append([(v / g if lab["sense"] == "max" else g / v) if _finite(v) and v else float("nan")
                              for v in c])
                import numpy as np
                A = np.array(M, dtype=float)
                with np.errstate(all="ignore"):
                    med = np.nanmean(np.where(np.isnan(A), 0.0, A), axis=0)   # infeasible counts as 0
                col = next(lpal) if m["kind"] == "llm" else next(palette)
                ax.step(range(1, n + 1), med, where="post", color=col, lw=2,
                        label=m["method"][:28])
            ax.axhline(card["x"], color="#999999", lw=0.8, ls="--")
            ax.set_ylim(0, 1.05)
            ax.set_title(lab["title"], fontsize=9)
            ax.set_xlabel("evaluations")
            ax.grid(color="#eeeeee", lw=0.8)
            for s in ("top", "right"):
                ax.spines[s].set_visible(False)
            ax.legend(fontsize=6.5, frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.2))
        axs[0][0].set_ylabel("best-so-far / global best\n(mean over seeds; infeasible = 0)")
        fig.tight_layout()
        f = out / "scorecard_convergence.png"
        fig.savefig(f, dpi=150)
        plt.close(fig)
        files.append(str(f))
    # 3. cost: wall-clock per run, LLM vs baseline (log scale)
    fig, ax = plt.subplots(figsize=(8, 3.2))
    xs, xl = 0, []
    for wk, lab in labs:
        for kind, col in (("llm", C_LLM), ("baseline", C_BASE)):
            vals = [r["seconds_mean"] for r in lab["rows"] if r["kind"] == kind and r["seconds_mean"]]
            if vals:
                v = max(vals) if kind == "llm" else min(vals)
                ax.bar(xs + (0 if kind == "llm" else 0.4), v, 0.38, color=col)
                ax.text(xs + (0 if kind == "llm" else 0.4), v * 1.1, f"{v:.0f}", ha="center", fontsize=7)
        xl.append((xs + 0.2, lab["title"].split(" ", 1)[0]))
        xs += 1.2
    ax.set_yscale("log")
    ax.set_xticks([p for p, _ in xl])
    ax.set_xticklabels([t for _, t in xl])
    ax.set_ylabel("wall-clock s per run (log)")
    from matplotlib.patches import Patch
    ax.legend(handles=[Patch(color=C_LLM, label="slowest LLM method"),
                       Patch(color=C_BASE, label="fastest baseline")], fontsize=8, frameon=False,
              loc="upper left")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.set_title("Wall-clock cost per run (missing bar = not recorded by that lab; shared, loaded LLM server)",
                 fontsize=9)
    fig.tight_layout()
    f = out / "scorecard_cost.png"
    fig.savefig(f, dpi=150)
    plt.close(fig)
    files.append(str(f))
    return files


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--runs", default=str(RUNS), help="runs/ directory to read (default: repo runs/)")
    ap.add_argument("--x", type=float, default=0.95, help="convergence threshold as a fraction of best")
    ap.add_argument("--no-plots", action="store_true")
    ap.add_argument("--out", default=None, help="output dir (default runs/week14)")
    a = ap.parse_args(argv)
    card = build(Path(a.runs), a.x)
    out = Path(a.out) if a.out else run_dir("week14")
    out.mkdir(parents=True, exist_ok=True)
    md = to_markdown(card)
    (out / "scorecard.md").write_text(md)
    if not a.no_plots:
        card["figures"] = plots(card, ASSETS if a.out is None else out)
    slim = {**card, "labs": {k: {kk: vv for kk, vv in v.items() if kk != "_methods"}
                             for k, v in card["labs"].items()}}
    (out / "scorecard.json").write_text(json.dumps(slim, indent=1, default=str))
    print(md)
    print(f"wrote {out / 'scorecard.json'} and scorecard.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
