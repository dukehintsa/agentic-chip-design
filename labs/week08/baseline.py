#!/usr/bin/env python3
"""Week 8 - deterministic (non-LLM) baselines for the min-clock-period task.

  sweep   : every period on the 0.25 ns grid x every ABC script -> ground truth (truth.json)
  bisect  : binary search on the grid for one ABC script, using the SAME tool the agent uses,
            so its tool-call count is directly comparable with the agent's.

    python labs/week08/baseline.py                 # sweep 5.0..10.0 ns, 3 scripts, + bisection
    python labs/week08/baseline.py --quick         # delay script only

Outputs: runs/week08/sweep.json, runs/week08/truth.json, runs/week08/bisect.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import eda_tools as et  # noqa: E402
from acd.eda import run_dir  # noqa: E402


def grid(lo: float, hi: float, step: float = et.GRID_NS) -> list[float]:
    n = int(round((hi - lo) / step))
    return [round(lo + k * step, 4) for k in range(n + 1)]


def sweep(reg, periods, scripts, workers: int = 4) -> list[dict]:
    jobs = [(p, s) for s in scripts for p in periods]

    def one(job):
        p, s = job
        return json.loads(reg.call("synthesize_and_time", {"top": "mac8", "clock_ns": p, "abc_script": s}))

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(one, jobs))


def truth_from(rows: list[dict], script: str | None = None) -> dict:
    """Smallest grid period that meets setup (optionally for one script)."""
    ok = [r for r in rows if r.get("ok") and r["meets_timing"] and (script is None or r["abc_script"] == script)]
    if not ok:
        return {"min_period_ns": None}
    best = min(ok, key=lambda r: (r["clock_ns"], r["area_um2"]))
    return {"min_period_ns": best["clock_ns"], "abc_script": best["abc_script"],
            "area_um2": best["area_um2"], "power_mw": best["power_mw"],
            "setup_slack_ns": best["setup_slack_ns"]}


def bisect(reg, lo: float, hi: float, script: str = "delay") -> dict:
    """Binary search on the 0.25 ns grid, assuming 'meets' is monotone in the period.
    lo must fail and hi must pass (both are checked, costing two calls)."""
    calls, log = 0, []

    def meets(p):
        nonlocal calls
        calls += 1
        o = json.loads(reg.call("synthesize_and_time", {"top": "mac8", "clock_ns": p, "abc_script": script}))
        log.append({k: o.get(k) for k in ("clock_ns", "meets_timing", "setup_slack_ns", "area_um2", "power_mw")})
        return o["meets_timing"], o

    t0 = time.monotonic()
    ok_hi, o_hi = meets(hi)
    ok_lo, _ = meets(lo)
    if not ok_hi or ok_lo:
        return {"ok": False, "calls": calls, "log": log, "reason": "bracket invalid"}
    best = o_hi
    a, b = 0, int(round((hi - lo) / et.GRID_NS))       # index a fails, index b passes
    while b - a > 1:
        m = (a + b) // 2
        ok, o = meets(round(lo + m * et.GRID_NS, 4))
        if ok:
            b, best = m, o
        else:
            a = m
    return {"ok": True, "calls": calls, "seconds": round(time.monotonic() - t0, 1), "log": log,
            "min_period_ns": best["clock_ns"], "area_um2": best["area_um2"],
            "power_mw": best["power_mw"], "abc_script": script}


def bisect_all(reg, lo: float, hi: float, scripts=("delay", "area", "default")) -> dict:
    """Scripted search over all ABC scripts at a small tool-call budget: bisect the first
    script, then for each other script test only the grid point just below the incumbent
    (monotonicity assumed); if it meets, bisect that script below the incumbent."""
    t0 = time.monotonic()
    best, calls, log = None, 0, []
    for s in scripts:
        if best is None:
            r = bisect(reg, lo, hi, s)
        else:
            probe = round(best["min_period_ns"] - et.GRID_NS, 4)
            o = json.loads(reg.call("synthesize_and_time", {"top": "mac8", "clock_ns": probe, "abc_script": s}))
            calls += 1
            log.append({k: o.get(k) for k in ("clock_ns", "abc_script", "meets_timing", "setup_slack_ns")})
            if not o.get("meets_timing"):
                continue
            r = bisect(reg, lo, probe, s)
            r["min_period_ns"] = r.get("min_period_ns", probe)
        calls += r["calls"]
        log += [{**x, "abc_script": s} for x in r["log"]]
        if r.get("ok") and (best is None or r["min_period_ns"] < best["min_period_ns"]):
            best = r
    out = {"ok": best is not None, "calls": calls, "seconds": round(time.monotonic() - t0, 1), "log": log}
    if best:
        out.update({k: best[k] for k in ("min_period_ns", "area_um2", "power_mw", "abc_script")})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--lo", type=float, default=5.0)
    ap.add_argument("--hi", type=float, default=10.0)
    ap.add_argument("--quick", action="store_true", help="delay script only")
    a = ap.parse_args(argv)
    out = run_dir("week08")
    scripts = ["delay"] if a.quick else ["delay", "area", "default"]
    reg = et.make_registry()
    t0 = time.monotonic()
    rows = sweep(reg, grid(a.lo, a.hi), scripts)
    t_sweep = time.monotonic() - t0
    (out / "sweep.json").write_text(json.dumps(rows, indent=1))
    print(f"sweep: {len(rows)} synth+STA runs in {t_sweep:.0f} s")
    print("period " + " ".join(f"{s:>16s}" for s in scripts))
    for p in grid(a.lo, a.hi):
        cells = []
        for s in scripts:
            r = next(x for x in rows if x["clock_ns"] == p and x["abc_script"] == s)
            cells.append(f"{r['setup_slack_ns']:+7.3f} {'MET ' if r['meets_timing'] else 'viol'}")
        print(f"{p:6.2f} " + " ".join(f"{c:>16s}" for c in cells))
    truth = {"task": "mac8 min clock period at tt, 0.25 ns grid", "grid_ns": et.GRID_NS,
             "range_ns": [a.lo, a.hi], "overall": truth_from(rows),
             "per_script": {s: truth_from(rows, s) for s in scripts}}
    # the agent's default script is 'delay'; the grading truth is the best over all scripts
    truth.update(truth["overall"])
    (out / "truth.json").write_text(json.dumps(truth, indent=1))
    print("ground truth:", json.dumps(truth["overall"]))
    for s in scripts:
        print(f"  {s:8s}:", json.dumps(truth["per_script"][s]))
    res = {"bisect_delay": bisect(et.make_registry(), a.lo, a.hi, "delay")}   # fresh registry: no cache
    if not a.quick:
        res["bisect_all"] = bisect_all(et.make_registry(), a.lo, a.hi, scripts)
    (out / "bisect.json").write_text(json.dumps(res, indent=1))
    for name, b in res.items():
        print(f"{name}: {b.get('min_period_ns')} ns ({b.get('abc_script')}) in {b['calls']} tool calls, "
              f"{b.get('seconds')} s; correct={b.get('min_period_ns') == truth['min_period_ns']}")
    return 0 if truth["min_period_ns"] else 1


if __name__ == "__main__":
    sys.exit(main())
