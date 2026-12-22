#!/usr/bin/env python3
"""Week 12 - diagnostic agent: read a failing PnR report, decide front-end vs back-end fix.

Labelled cases are REAL place/CTS/global-route runs of mac8 (cached in runs/week12/cache/),
each constructed so that one fix is clearly the right first move:

  deep_mult     base RTL at 5.0 ns: input -> multiplier -> adder path misses by ~2 ns
                -> front_end / rtl_restructure (pipeline or Booth)
  carry_chain   pipe2 at 4.0 ns: register -> 20-bit accumulator carry chain misses by >10%
                -> front_end / rtl_restructure (faster adder or deeper pipeline)
  no_repair     base at 7.0 ns with repair_timing off: small setup miss
                -> back_end / enable_repair_timing
  hold          base, integrator SDC with zero input delay, repair_timing off: hold violations
                on the operand-forwarding flops -> back_end / enable_repair_timing
  congested     base at util 0.60 with 90 % of the routing capacity removed (grt_adjust 0.9)
                -> back_end / lower_utilization
  overfull      base at util 0.75 with target density 0.70 (< utilisation): global placement fails
                -> back_end / lower_utilization
  clean         pipe2 at 5.5 ns: nothing to fix -> none / none

The LLM sees a short report excerpt (metrics + the raw worst-path lines from OpenSTA, or the
error tail), never the label or the rule-based verdict. A deterministic rule-based classifier
(closure_agent.diagnose_record) is the baseline.

    python labs/week12/diagnose_demo.py --seeds 1 2 3
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import ppa  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.llm import LocalLLM, extract_json  # noqa: E402
from closure_agent import chat_with_restart_wait, diagnose_record  # noqa: E402

B = {"rtl": "base", "abc_script": "delay", "synth_target_ns": 4.0}
P2 = {"rtl": "pipe2", "abc_script": "default", "synth_target_ns": 3.0}
CASES = [
    {"name": "deep_mult", "knobs": {**B, "clock_ns": 5.0}, "label": ("front_end", "rtl_restructure")},
    {"name": "carry_chain", "knobs": {**P2, "clock_ns": 4.0}, "label": ("front_end", "rtl_restructure")},
    {"name": "no_repair", "knobs": {**B, "clock_ns": 7.0, "repair_timing": False},
     "label": ("back_end", "enable_repair_timing")},
    {"name": "hold", "knobs": {**B, "clock_ns": 7.0, "repair_timing": False}, "io_frac": 0.0,
     "label": ("back_end", "enable_repair_timing")},
    {"name": "congested", "knobs": {**B, "clock_ns": 7.5, "core_util": 0.6}, "flow_extra": {"grt_adjust": 0.9},
     "label": ("back_end", "lower_utilization")},
    {"name": "overfull", "knobs": {**B, "clock_ns": 7.5, "core_util": 0.75}, "flow_extra": {"place_density": 0.7},
     "label": ("back_end", "lower_utilization")},
    {"name": "clean", "knobs": {**P2, "clock_ns": 5.5}, "label": ("none", "none")},
]
ACTIONS = ["rtl_restructure", "enable_repair_timing", "lower_utilization", "none"]

PROMPT = """You are a physical-design closure expert. Read this place-and-route result for a small
multiply-accumulate block (8x8 multiplier feeding a 20-bit accumulator) and decide the FIRST fix.

{report}

Categories:
- front_end: change the RTL/architecture (pipeline the multiplier, Booth recoding, faster adder).
  Right when a setup path is too deep for sizing/buffering to fix (miss > ~10% of the period).
- back_end: change place-and-route settings. Right for small setup misses with repair disabled,
  hold violations, routing overflow/congestion, or placement/legalisation failures.
- none: the design meets timing and routes; nothing to fix.
Actions: rtl_restructure, enable_repair_timing, lower_utilization, none.
Reply with ONLY a JSON object: {{"category": "...", "action": "...", "reason": "<one sentence>"}}"""


def build_cases(mode: str = "raw") -> list[dict]:
    """Run (or load from cache) the PnR result behind every case and render its report text."""
    out = []
    for c in CASES:
        k = ppa.normalize(c["knobs"])
        rec = ppa.pnr(k, io_frac=c.get("io_frac", ppa.REF_IO_FRAC), flow_extra=c.get("flow_extra"))
        if rec["ok"] and c.get("io_frac") is not None:      # report under the case's own SDC
            ev = ppa.SignoffEvaluator().check_pnr(rec, k["clock_ns"], io_frac=c["io_frac"])
            rec = {**rec, "signoff": ev}
        out.append({**c, "knobs": k, "rec": rec, "report": render(rec, c, mode)})
    return out


def _path_lines(rpt: str | None, kind: str, n: int = 22) -> str:
    """The first `n` lines of the worst max (setup) or min (hold) path from an OpenSTA report."""
    if not rpt or not Path(rpt).exists():
        return "(no timing report)"
    blocks = [b for b in Path(rpt).read_text().split("Startpoint:") if f"Path Type: {kind}" in b]
    if not blocks:
        return "(no path)"

    def slack(b):
        m = re.search(r"(-?\d+\.\d+)\s+slack", b)
        return float(m.group(1)) if m else 1e9
    lines = ("Startpoint:" + min(blocks, key=slack)).splitlines()   # worst over all path groups
    keep = [ln for ln in lines if ln.strip() and not set(ln.strip()) <= set("-")]
    return "\n".join(ln[:110] for ln in keep[:n])


def derived(rec: dict) -> str:
    """'digest' mode: the decision-relevant quantities pre-computed in code (no labels, no verdict)."""
    k = rec["knobs"]
    if not rec["ok"]:
        return (f"DERIVED: flow did not complete (failed in stage {rec.get('failed_stage')}); "
                f"no timing available; target utilisation {k['core_util']:.2f}.")
    ev = rec.get("signoff") or {}
    s, h = ev.get("setup_slack_ns"), ev.get("hold_slack_ns")
    cp = ev.get("critical_path") or {}
    parts = [f"worst setup slack {s:+.3f} ns = {100 * s / k['clock_ns']:+.1f}% of the period",
             f"worst setup path: {cp.get('kind')} ({cp.get('logic_depth')} logic levels)",
             f"worst hold slack {h:+.3f} ns ({'VIOLATED' if h < 0 else 'met'})",
             f"routing overflow {rec.get('grt_overflow')}",
             f"repair_timing was {'ON' if k['repair_timing'] else 'OFF'}"]
    if s >= 0 and h >= 0 and not rec.get("grt_overflow"):
        parts.append("ALL CHECKS PASS")
    return "DERIVED: " + "; ".join(parts) + "."


def render(rec: dict, case: dict, mode: str = "raw") -> str:
    if mode == "digest":
        return render(rec, case, "raw") + "\n" + derived(rec)
    k = rec["knobs"]
    hdr = (f"Design variant: {k['rtl']} | clock period {k['clock_ns']:.2f} ns | target core utilisation "
           f"{k['core_util']:.2f} | repair_timing {'on' if k['repair_timing'] else 'off'} | "
           f"input/output delay {100 * case.get('io_frac', ppa.REF_IO_FRAC):.0f}% of period")
    if not rec["ok"]:
        tail = "\n".join((rec.get("error") or "").splitlines()[-6:])
        return f"{hdr}\nFLOW FAILED at stage '{rec.get('failed_stage')}'. Log tail:\n{tail}"
    ev = rec.get("signoff") or {}
    s = [hdr,
         f"Achieved utilisation {rec.get('core_util_achieved')} | instances {rec.get('instances')} | "
         f"cell area {rec.get('cell_area_um2')} um^2",
         f"Global route: overflow {rec.get('grt_overflow')} | usage {rec.get('grt_usage_pct')}% "
         f"| capacity reduction {rec.get('flow_extra', {}).get('grt_adjust', 0.3)}",
         f"Timing (post-CTS, global-route parasitics): setup WNS {ev.get('setup_slack_ns'):+.3f} ns, "
         f"TNS {ev.get('tns_ns'):+.3f} ns; hold WNS {ev.get('hold_slack_ns'):+.3f} ns",
         "Static IR drop: not analysed at this stage (full-flow value for this block is about 1 mV of 1.8 V)",
         "--- worst setup path ---", _path_lines(ev.get("report"), "max")]
    if (ev.get("hold_slack_ns") or 0) < 0:
        s += ["--- worst hold path ---", _path_lines(ev.get("report"), "min", 14)]
    return "\n".join(s)


def classify_llm(llm: LocalLLM, report: str, seed: int, temperature: float) -> dict:
    t0 = time.time()
    try:
        txt = chat_with_restart_wait(llm, [{"role": "user", "content": PROMPT.format(report=report)}],
                                     seed=seed, temperature=temperature)["content"]
        j = extract_json(txt)
        cat = str(j.get("category", "")).strip().lower()
        act = str(j.get("action", "")).strip().lower()
        return {"category": cat, "action": act, "reason": str(j.get("reason", ""))[:200], "parsed": True,
                "seconds": round(time.time() - t0, 1)}
    except (ValueError, AttributeError, RuntimeError) as e:
        return {"category": None, "action": None, "reason": f"unparseable: {e}"[:200], "parsed": False,
                "seconds": round(time.time() - t0, 1)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Week 12 diagnostic-agent accuracy")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1])
    ap.add_argument("--temperature", type=float, default=0.3)
    ap.add_argument("--no-llm", action="store_true", help="build cases + rule baseline only")
    ap.add_argument("--out", default=None, help="output JSON name (default diagnose_<mode>.json)")
    ap.add_argument("--mode", choices=["raw", "digest"], default="digest",
                    help="raw: metrics + OpenSTA path lines; digest: + code-computed derived line")
    a = ap.parse_args(argv)
    t0 = time.time()
    cases = build_cases(a.mode)
    rows = []
    for c in cases:
        rule = diagnose_record(c["rec"])
        rows.append({"case": c["name"], "seed": "rule", "label": list(c["label"]),
                     "category": rule["category"], "action": rule["likely_fix"]})
        print(f"[case {c['name']}] label={c['label']}  rule={rule['category']}/{rule['likely_fix']}")
    (run_dir("week12") / f"diag_reports_{a.mode}.txt").write_text(
        "\n\n".join(f"===== {c['name']}  label={c['label']}\n{c['report']}" for c in cases))
    if not a.no_llm:
        llm = LocalLLM()
        if not llm.health():
            print("local LLM not reachable", file=sys.stderr)
            return 2
        for s in a.seeds:
            for c in cases:
                r = classify_llm(llm, c["report"], s, a.temperature)
                rows.append({"case": c["name"], "seed": s, "label": list(c["label"]), **r})
                print(f"  seed {s} {c['name']:12s} -> {r['category']}/{r['action']}  "
                      f"({r['seconds']} s) {r['reason'][:90]}", flush=True)
    for r in rows:
        r["cat_ok"] = r["category"] == r["label"][0]
        r["act_ok"] = r["action"] == r["label"][1]
    summ = {}
    for who in ["rule"] + [s for s in a.seeds if not a.no_llm]:
        rr = [r for r in rows if r["seed"] == who]
        summ[str(who)] = {"n": len(rr), "category_acc": round(sum(r["cat_ok"] for r in rr) / len(rr), 3),
                          "action_acc": round(sum(r["act_ok"] for r in rr) / len(rr), 3)}
    llm_rows = [r for r in rows if r["seed"] != "rule"]
    if llm_rows:
        summ["llm_all"] = {"n": len(llm_rows),
                           "category_acc": round(sum(r["cat_ok"] for r in llm_rows) / len(llm_rows), 3),
                           "action_acc": round(sum(r["act_ok"] for r in llm_rows) / len(llm_rows), 3),
                           "parsed": sum(r.get("parsed", True) for r in llm_rows)}
    out = {"mode": a.mode, "cases": [{"name": c["name"], "label": c["label"], "knobs": c["knobs"],
                      "io_frac": c.get("io_frac", ppa.REF_IO_FRAC), "flow_extra": c.get("flow_extra"),
                      "ok": c["rec"]["ok"], "failed_stage": c["rec"].get("failed_stage"),
                      "setup": (c["rec"].get("signoff") or {}).get("setup_slack_ns"),
                      "hold": (c["rec"].get("signoff") or {}).get("hold_slack_ns"),
                      "overflow": c["rec"].get("grt_overflow")} for c in cases],
           "rows": rows, "summary": summ, "seconds": round(time.time() - t0, 1)}
    (run_dir("week12") / (a.out or f"diagnose_{a.mode}.json")).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(summ, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
