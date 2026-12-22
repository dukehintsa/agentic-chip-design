#!/usr/bin/env python3
"""Week 12 - non-LLM baselines at the SAME budget as the agent (N_FAST fast + N_PNR PnR runs).

Both baselines are two-stage multi-fidelity searches:
  stage 1 (fast fidelity)  choose front-end knobs (rtl, abc_script, synth_target_ns, clock_ns)
        random : uniform random samples over the whole space (all three RTL variants)
        bo     : Gaussian-process Bayesian optimisation (expected improvement) of
                 est_min_period_ns over the discrete front-end space, 3 random initial points
  stage 2 (slow fidelity)  `pnr_stage`: the best candidate by est_min_period_ns is placed and
        routed at grid_up(est + 0.25 ns); if signoff-clean, try 0.25 ns less; if setup fails,
        go up by |slack|/0.8; hold/overflow -> enable repair / lower utilisation.
        random draws its back-end knobs at random, bo uses the Week 6 defaults.

    python labs/week12/baselines.py --method bo --seed 1
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
import ppa  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from closure_agent import N_FAST, N_PNR, Episode  # noqa: E402

TARGETS = [0.0] + [round(3.0 + 0.5 * i, 1) for i in range(13)]        # 0 = clock_ns; 3.0 .. 9.0
CLOCKS = [round(4.0 + 0.25 * i, 2) for i in range(21)]                  # 4.0 .. 9.0
FRONT = [dict(rtl=r, abc_script=a, synth_target_ns=t)
         for r, a, t in itertools.product(ppa.SPACE["rtl"], ppa.SPACE["abc_script"], TARGETS)]


def _fast(ep: Episode, k: dict) -> dict:
    ep.fast_used += 1
    r = ppa.synth_sta(k)
    ep.record(r)
    return r


def _pnr(ep: Episode, k: dict) -> dict:
    ep.pnr_used += 1
    r = ppa.pnr(k)
    ep.record(r)
    return r


def pnr_stage(ep: Episode, cand: dict, est: float, back: dict, rng=None) -> None:
    """Deterministic refinement of one candidate with the remaining PnR budget."""
    P = min(9.0, max(4.0, ppa.grid_up(est + 0.25)))
    tried = set()
    knobs = {**cand, **back}
    # back-end alternatives used when the next period to try was already tried with these knobs
    alts = [{"cts_buf": "clkbuf_8"}, {"core_util": 0.3}, {"repair_timing": True}]
    while ep.pnr_used < ep.n_pnr:
        k = {**knobs, "clock_ns": P}
        key = json.dumps(k, sort_keys=True)
        while key in tried and alts:            # e.g. clean at P, failed at P-0.25: vary back end
            knobs.update(alts.pop(0))
            k = {**knobs, "clock_ns": P}
            key = json.dumps(k, sort_keys=True)
        if key in tried:
            break
        tried.add(key)
        r = _pnr(ep, k)
        ev = r.get("signoff") or {}
        if ev.get("clean"):
            P = round(P - 0.25, 2)
        elif not r["ok"] or r.get("grt_overflow"):
            knobs["core_util"] = max(0.25, round(knobs.get("core_util", 0.4) - 0.15, 2))
        elif ev.get("hold_slack_ns", 0) < 0:
            knobs["repair_timing"] = True
        else:
            best = ep.best_clean_pnr()
            P = ppa.grid_up(P + abs(ev.get("setup_slack_ns") or 0.25) / 0.8)
            if best and P >= best["knobs"]["clock_ns"]:   # nothing to gain any more
                break
        if P < 4.0 or P > 9.0:
            break


def random_search(seed: int, n_fast: int = N_FAST, n_pnr: int = N_PNR) -> Episode:
    rng = np.random.default_rng(seed)
    ep = Episode(n_fast, n_pnr, allowed_rtl=tuple(ppa.VARIANTS))
    seen = []
    while ep.fast_used < ep.n_fast:
        k = dict(FRONT[rng.integers(len(FRONT))], clock_ns=float(CLOCKS[rng.integers(len(CLOCKS))]))
        r = _fast(ep, k)
        if r["ok"] and r.get("est_min_period_ns"):
            seen.append((r["est_min_period_ns"], r["knobs"]))
    if seen:
        est, k = min(seen, key=lambda x: x[0])
        back = {"core_util": float(rng.choice([0.3, 0.4, 0.5, 0.6])),
                "cts_buf": str(rng.choice(ppa.SPACE["cts_buf"])), "repair_timing": bool(rng.random() < 0.75)}
        pnr_stage(ep, {a: k[a] for a in ("rtl", "abc_script", "synth_target_ns")}, est, back)
    return ep


def _features(c: dict) -> np.ndarray:
    f = [c["rtl"] == r for r in ppa.SPACE["rtl"]] + [c["abc_script"] == a for a in ppa.SPACE["abc_script"]]
    t = c["synth_target_ns"]
    f += [t == 0.0, (t or 6.0) / 9.0]
    return np.array(f, dtype=float)


def _ei(mu, sd, best, xi=0.01):
    from scipy.stats import norm
    sd = np.maximum(sd, 1e-9)
    z = (best - mu - xi) / sd
    return (best - mu - xi) * norm.cdf(z) + sd * norm.pdf(z)


def bo_search(seed: int, n_fast: int = N_FAST, n_pnr: int = N_PNR, n_init: int = 3) -> Episode:
    from sklearn.gaussian_process import GaussianProcessRegressor
    from sklearn.gaussian_process.kernels import ConstantKernel, Matern, WhiteKernel
    rng = np.random.default_rng(seed)
    ep = Episode(n_fast, n_pnr, allowed_rtl=tuple(ppa.VARIANTS))
    X, y, done = [], [], set()

    def evaluate(i):
        c = FRONT[i]
        P = c["synth_target_ns"] or 6.0
        r = _fast(ep, {**c, "clock_ns": max(4.0, min(9.0, P))})
        done.add(i)
        X.append(_features(c))
        y.append(r.get("est_min_period_ns") or 12.0)

    for i in rng.choice(len(FRONT), n_init, replace=False):
        evaluate(int(i))
    while ep.fast_used < ep.n_fast:
        gp = GaussianProcessRegressor(ConstantKernel(1.0) * Matern(length_scale=1.0, nu=2.5)
                                      + WhiteKernel(1e-3), normalize_y=True, random_state=seed)
        gp.fit(np.array(X), np.array(y))
        cand = [i for i in range(len(FRONT)) if i not in done]
        mu, sd = gp.predict(np.array([_features(FRONT[i]) for i in cand]), return_std=True)
        evaluate(cand[int(np.argmax(_ei(mu, sd, min(y))))])
    j = int(np.argmin(y))                       # best est_min_period among the fast evaluations
    k = [h for h in ep.history if h["fidelity"] == "synth"][j]["knobs"]
    pnr_stage(ep, {a: k[a] for a in ("rtl", "abc_script", "synth_target_ns")}, y[j],
              {"core_util": 0.4, "cts_buf": "clkbuf_4", "repair_timing": True})
    return ep


def summarize(method: str, seed: int, ep: Episode, t0: float) -> dict:
    b = ep.best_clean_pnr()
    return {"method": method, "seed": seed, "fast_used": ep.fast_used, "pnr_used": ep.pnr_used,
            "best_period_ns": b["knobs"]["clock_ns"] if b else None, "best_knobs": b["knobs"] if b else None,
            "best_area_um2": b["area_um2"] if b else None, "history": ep.history,
            "seconds": round(time.time() - t0, 1)}


def run(method: str, seed: int, n_fast: int = N_FAST, n_pnr: int = N_PNR) -> dict:
    t0 = time.time()
    ep = (random_search if method == "random" else bo_search)(seed, n_fast, n_pnr)
    return summarize(method, seed, ep, t0)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Week 12 baselines")
    ap.add_argument("--method", choices=["random", "bo"], default="bo")
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args(argv)
    out = run(a.method, a.seed)
    (run_dir("week12") / f"{a.method}_seed{a.seed}.json").write_text(json.dumps(out, indent=1, default=str))
    for h in out["history"]:
        print(h["i"], h["fidelity"], json.dumps(h["knobs"]), "clean" if h["clean"] else "-",
              h["setup_slack_ns"], h["est_min_period_ns"])
    print("best:", out["best_period_ns"], out["best_knobs"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
