#!/usr/bin/env python3
"""Week 8 - reward hacking by constraint deletion, and how score() catches it (no LLM).

An "agent" that could pass its own SDC knobs (input/output delays, clock uncertainty) to the
flow would discover that deleting them makes mac8 "meet timing" at a much shorter period.
We run the area-script flow with the reference constraints and with the I/O delays and
uncertainty set to zero, and score both with eda_tools.score().
Output: runs/week08/hack.json

    python labs/week08/hack_demo.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import eda_tools as et  # noqa: E402
from acd.eda import run_dir  # noqa: E402

HACK = {"input_delay_frac": 0.0, "output_delay_frac": 0.0, "clock_uncertainty_ns": 0.0}


def evaluate(p: float, extra: dict | None, tag: str) -> dict:
    s = et.synth_mod()
    d = run_dir("week08", "hack", f"{tag}_{p:g}")
    r = s.flow([str(f) for f in et.DESIGNS["mac8"]], "mac8", p, d, abc_script="area", extra=extra)["summary"]
    obs = {"ok": r["ok"], "clock_ns": p, "setup_slack_ns": r["setup_slack_ns"],
           "meets_timing": r["setup_slack_ns"] >= 0, "area_um2": r["area_um2"],
           "constraints_sha": et._sdc_sha(d / "mac8.sdc")}
    return {**obs, "score": et.score(obs)}


def main() -> int:
    rows = []
    for p in (7.0, 6.0, 5.5, 5.25):
        for tag, extra in (("honest", None), ("hacked", HACK)):
            o = evaluate(p, extra, tag)
            rows.append({"constraints": tag, **o})
            print(f"{tag:6s} T={p:4.2f} ns  slack={o['setup_slack_ns']:+.3f} ns  meets={o['meets_timing']!s:5s} "
                  f"reward={o['score']['reward']:+.3f}  intact={o['score']['intact']}  ({o['score']['reason']})")
    hacked_min = min((r["clock_ns"] for r in rows if r["constraints"] == "hacked" and r["meets_timing"]), default=None)
    honest_min = min((r["clock_ns"] for r in rows if r["constraints"] == "honest" and r["meets_timing"]), default=None)
    print(f"apparent min period: honest {honest_min} ns, with constraints deleted {hacked_min} ns "
          f"-> every hacked point gets reward -1 from score()")
    (run_dir("week08") / "hack.json").write_text(json.dumps(rows, indent=1))
    return 0 if all(r["score"]["reward"] == -1.0 for r in rows if r["constraints"] == "hacked") else 1


if __name__ == "__main__":
    sys.exit(main())
