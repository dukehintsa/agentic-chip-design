"""Capstone template - non-LLM baseline at the SAME tool budget: random search over the knobs.

It calls the very same tools as the agent (through the registry), so it writes the same evidence
log and is scored by the same report generator.
"""
from __future__ import annotations

import json
import random

from cap_tools import SPEC


def random_search(reg, budget: dict, seed: int = 0) -> dict:
    rng = random.Random(seed)
    k = SPEC["knobs"]
    vdds = [round(k["vdd"]["min"] + i * k["vdd"]["step"], 3)
            for i in range(int(round((k["vdd"]["max"] - k["vdd"]["min"]) / k["vdd"]["step"])) + 1)]
    best = None
    n_syn = n_eval = 0
    while n_eval < budget["evaluate_array"]:
        c, a = rng.choice(k["clock_ns"]), rng.choice(k["abc_script"])
        if (c, a) not in reg.flow._pe:
            if n_syn >= budget["synthesize_pe"]:
                c, a = rng.choice(sorted(reg.flow._pe))     # out of synthesis budget: reuse a PE
            else:
                json.loads(reg.call("synthesize_pe", {"clock_ns": c, "abc_script": a}))
                n_syn += 1
        r = json.loads(reg.call("evaluate_array", {"clock_ns": c, "abc_script": a,
                                                    "n": rng.choice(k["n"]), "vdd": rng.choice(vdds)}))
        n_eval += 1
        if r.get("ok") and r["feasible"] and (best is None or r["tops_w_chip"] > best["tops_w_chip"]):
            best = r
    if best:
        reg.call("submit_design", {x: best[x] for x in ("clock_ns", "abc_script", "n", "vdd")})
    return {"best": best, "synth_calls": n_syn, "eval_calls": n_eval}
