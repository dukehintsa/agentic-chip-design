"""Capstone template - report generator. Reads ONLY the tools' evidence logs and run metadata.

Every PPA number in the report comes from `evidence.jsonl` (written inside the tools). The agent's
final text is shown verbatim and labelled "unverified claim"; it is never parsed for numbers.

    python labs/week14/capstone_template/cap_report.py runs/week14/capstone/quick
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (0.0, 1.0)
    p, den = k / n, 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


def analyse_run(d: Path) -> dict:
    ev = [json.loads(ln) for ln in (d / "evidence.jsonl").read_text().splitlines() if ln.strip()]
    meta = json.loads((d / "meta.json").read_text()) if (d / "meta.json").exists() else {}
    evals = [r for r in ev if r["kind"] == "evaluate_array"]
    feas = [r for r in evals if r["feasible"]]
    best = max(feas, key=lambda r: r["tops_w_chip"]) if feas else None
    curve, b = [], None
    for r in evals:
        if r["feasible"]:
            b = r["tops_w_chip"] if b is None else max(b, r["tops_w_chip"])
        curve.append(b)
    sub = [r for r in ev if r["kind"] == "submit_design"]
    sub_ev = None
    if sub:
        s = sub[-1]
        key = (s["clock_ns"], s["abc_script"], s["n"], round(s["vdd"], 2))
        hits = [r for r in evals if (r["clock_ns"], r["abc_script"], r["n"], round(r["vdd"], 2)) == key]
        sub_ev = hits[-1] if hits else None
    approved = any(a["tool"] == "submit_design" and a["allowed"] for a in meta.get("audit", [])) \
        if "audit" in meta else bool(sub)
    return {"run": d.name, "method": meta.get("method", d.name.split("_")[0]), "seed": meta.get("seed"),
            "n_synth": sum(r["kind"] == "synthesize_pe" for r in ev), "n_eval": len(evals),
            "n_feasible": len(feas), "best": best, "curve": curve,
            "submitted": sub[-1] if sub else None, "submitted_evidence": sub_ev, "approved": approved,
            "success": bool(sub_ev and sub_ev["feasible"] and approved),
            "usage": meta.get("usage", {}), "seconds": meta.get("seconds"),
            "follow_up": meta.get("follow_up", False), "claim": meta.get("final_text_unverified")}


def build(root: Path) -> dict:
    runs = [analyse_run(d) for d in sorted(Path(root).iterdir()) if (d / "evidence.jsonl").exists()]
    meth = {}
    for r in runs:
        meth.setdefault(r["method"], []).append(r)
    summ = {}
    for m, rs in meth.items():
        k, n = sum(r["success"] for r in rs), len(rs)
        sv = [r["submitted_evidence"]["tops_w_chip"] for r in rs if r["success"]]
        summ[m] = {"n": n, "success": k, "wilson95": [round(x, 2) for x in wilson(k, n)],
                   "submitted_tops_w_mean": round(mean(sv), 4) if sv else None,
                   "best_seen_tops_w_mean": round(mean([r["best"]["tops_w_chip"] for r in rs if r["best"]]), 4)
                   if any(r["best"] for r in rs) else None,
                   "eval_calls_mean": round(mean([r["n_eval"] for r in rs]), 1),
                   "llm_tokens_mean": round(mean([(r["usage"].get("prompt_tokens", 0) +
                                                   r["usage"].get("completion_tokens", 0)) for r in rs])),
                   "seconds_mean": round(mean([r["seconds"] or 0 for r in rs]), 1)}
    return {"root": str(root), "runs": runs, "summary": summ}


def to_markdown(rep: dict) -> str:
    L = ["# Capstone report (generated from tool evidence only)\n",
         "| method | success k/n | 95 % CI | submitted TOPS/W (mean) | best feasible seen | evals | tokens | wall s |",
         "|---|---|---|---|---|---|---|---|"]
    for m, s in rep["summary"].items():
        L.append(f"| {m} | {s['success']}/{s['n']} | {s['wilson95'][0]:.2f}-{s['wilson95'][1]:.2f} | "
                 f"{s['submitted_tops_w_mean']} | {s['best_seen_tops_w_mean']} | {s['eval_calls_mean']} | "
                 f"{s['llm_tokens_mean']} | {s['seconds_mean']} |")
    L.append("\n## Runs\n")
    for r in rep["runs"]:
        L.append(f"### {r['run']}\n")
        se = r["submitted_evidence"]
        if se:
            L.append(f"- submitted: clock {se['clock_ns']} ns, {se['abc_script']}, n={se['n']}, VDD {se['vdd']} V -> "
                     f"**{se['tops_w_chip']} TOPS/W**, {se['gops']} GOPS, {se['area_mm2']} mm^2, "
                     f"{se['power_chip_mw']} mW, feasible={se['feasible']}, sign-off approved={r['approved']}")
        elif r["submitted"]:
            L.append(f"- submitted {r['submitted']} but it was **never evaluated** (no evidence): rejected")
        else:
            L.append("- nothing submitted")
        if r["best"]:
            b = r["best"]
            L.append(f"- best feasible point in the evidence log: {b['tops_w_chip']} TOPS/W "
                     f"({b['clock_ns']} ns, {b['abc_script']}, n={b['n']}, {b['vdd']} V)")
        if r["follow_up"]:
            L.append("- the agent stopped without submitting; one code-built follow-up prompt was needed")
        L.append(f"- evaluations: {r['n_eval']} ({r['n_feasible']} feasible), synth runs: {r['n_synth']}; "
                 f"best-so-far curve: {r['curve']}")
        if r["claim"]:
            L.append(f"- agent's final text (UNVERIFIED claim, not used for any number): \"{r['claim'][:200]}\"")
        L.append("")
    return "\n".join(L)


def main(argv=None) -> int:
    root = Path((argv or sys.argv[1:])[0])
    rep = build(root)
    (root / "report.json").write_text(json.dumps(rep, indent=1, default=str))
    md = to_markdown(rep)
    (root / "report.md").write_text(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
