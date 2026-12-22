#!/usr/bin/env python3
"""Week 12 lab driver (non-interactive). Exit code 0 only if every check passes.

    python labs/week12/run_lab.py --quick   # 1 seed of each method, 1 seed of each demo   (~10-20 min*)
    python labs/week12/run_lab.py --full    # 3 seeds, landscape sweep, full DRC/LVS signoff (~30-60 min*)

*wall time depends almost entirely on CPU load (place-and-route) and on how busy the shared
LLM server is; all tool results are cached in runs/week12/cache/, so re-runs are much faster.
Steps: 1 verify RTL variants, 2 front-end landscape (full), 3 experiment (agent vs random vs BO),
4 diagnostic-agent accuracy, 5 reward-hacking demo, 6 full signoff of the best design (full),
7 figures -> docs/assets/week12/.
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import diagnose_demo  # noqa: E402
import experiment  # noqa: E402
import hack_demo  # noqa: E402
import plots  # noqa: E402
import ppa  # noqa: E402
from acd.eda import require, run_dir  # noqa: E402
from acd.llm import LocalLLM  # noqa: E402


def landscape(workers: int = 3) -> list[dict]:
    """Exhaustive fast-fidelity sweep of the front-end space (ground truth for the plots)."""
    jobs = [dict(rtl=r, abc_script=a, clock_ns=6.0, synth_target_ns=t)
            for r, a, t in itertools.product(ppa.SPACE["rtl"], ppa.SPACE["abc_script"],
                                             (3.0, 4.0, 5.0, 6.0, 7.0, 8.0))]
    with ThreadPoolExecutor(workers) as ex:
        res = list(ex.map(ppa.synth_sta, jobs))
    rows = [{**j, "est_min_period_ns": r.get("est_min_period_ns"), "area_um2": r.get("area_um2"),
             "path": (r.get("critical_path") or {}).get("kind")} for j, r in zip(jobs, res)]
    (run_dir("week12") / "landscape.json").write_text(json.dumps(rows, indent=1))
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Week 12 lab")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--quick", action="store_true")
    g.add_argument("--full", action="store_true")
    ap.add_argument("--resume", action="store_true", help="keep finished experiment rows (after an interruption)")
    a = ap.parse_args(argv)
    full = a.full
    seeds = [1, 2, 3] if full else [1]
    require("yosys", "sta", "openroad", "iverilog")
    if not LocalLLM().health():
        print("local LLM not reachable at $ACD_LLM_URL: bash setup/start_llm.sh", file=sys.stderr)
        return 2
    t0 = time.time()
    checks = {}

    print("== 1. verify RTL variants (equivalence modulo latency)", flush=True)
    for v in ppa.VARIANTS:
        r = ppa.verify_variant(v)
        print(f"   {v:6s} latency {r.get('latency_cycles')}  ok={r['ok']}  checks={r.get('checks')}")
        checks[f"verify_{v}"] = r["ok"]

    if full:
        print("== 2. front-end landscape (54 fast evaluations, cached)", flush=True)
        rows = landscape()
        best = min(rows, key=lambda r: r["est_min_period_ns"] or 99)
        print(f"   best estimate {best['est_min_period_ns']} ns: {best['rtl']}/{best['abc_script']}/"
              f"target {best['synth_target_ns']}")

    print(f"== 3. experiment: agent vs random vs BO, seeds {seeds}", flush=True)
    experiment.main(["--seeds", *map(str, seeds), "--out", "experiment.json" if full else "experiment_quick.json",
                     *(["--resume"] if a.resume else [])])
    exp = json.loads((run_dir("week12") / ("experiment.json" if full else "experiment_quick.json")).read_text())
    for m, s in exp["summary"].items():
        print(f"   {m:7s} best periods {s['best_period_ns']}")
    checks["experiment_ran"] = all(m in exp["summary"] for m in ("agent", "random", "bo"))
    checks["baselines_found_clean"] = all(x is not None for m in ("random", "bo")
                                          for x in exp["summary"][m]["best_period_ns"])

    print("== 4. diagnostic agent", flush=True)
    sfx = "" if full else "_quick"
    diagnose_demo.main(["--seeds", *map(str, seeds), "--out", f"diagnose_digest{sfx}.json"])
    dj = json.loads((run_dir("week12") / f"diagnose_digest{sfx}.json").read_text())
    checks["rule_diagnosis_all_correct"] = dj["summary"]["rule"]["category_acc"] == 1.0

    print("== 5. reward hacking", flush=True)
    checks["evaluator_caught_hacks"] = hack_demo.main(["--seeds", *map(str, seeds), "--out", f"hack{sfx}.json",
                                                       *(["--resume"] if a.resume else [])]) == 0

    if full:
        print("== 6. full signoff (detailed route, DRC, LVS) of the best design found", flush=True)
        # distinct F1-clean designs, shortest period first; finish them until one passes full signoff
        cands = {}
        for r in exp["rows"]:
            for h in r["history"]:
                if h["fidelity"] == "pnr" and h["clean"]:
                    cands[json.dumps(h["knobs"], sort_keys=True)] = h["knobs"]
        results = []
        for k in sorted(cands.values(), key=lambda k: k["clock_ns"])[:3]:
            fs = ppa.full_signoff(ppa.pnr(k))
            results.append(fs)
            print(f"   {k} -> clean={fs['signoff']['clean']} DRC={fs['drc_violations']} "
                  f"LVS={fs['lvs_match']} setup={fs['signoff'].get('setup_slack_ns')} "
                  f"reasons={fs['signoff']['reasons']}", flush=True)
            if fs["signoff"]["clean"]:
                break
        (run_dir("week12") / "full_signoff.json").write_text(json.dumps(results, indent=1, default=str))
        checks["full_signoff_found_clean"] = any(fs["signoff"]["clean"] for fs in results)

    print("== 7. figures", flush=True)
    plots.main([])

    print(f"\nchecks: {json.dumps(checks)}\ntotal {time.time() - t0:.0f} s")
    ok = all(checks.values())
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
