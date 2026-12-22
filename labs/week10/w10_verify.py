#!/usr/bin/env python3
"""Week 10: verify the final SRAM designs with real SKY130 ngspice (one batched deck).

For every distinct final design in runs/week10/sizing_results.json (all methods, all seeds) the
deck contains seven half-cells, all driven by the single swept input:

  rd   read half, nominal            -> SPICE read SNM (both lobes)
  wr   write half (BL = -nbl), nominal -> V_Q,write ;  rf  right half with full WL -> trip point
  ral/rar   read halves with the shift t * sigma * z_read*  (t in RAY: a scan along the ray 0 -> z*)
  wal/war   write halves with the shift t * sigma * z_write*

At t = 1 the surrogate predicts read SNM (lobe 1) = S_MIN and write margin = 0. SPICE tells us where
along the ray the failure boundary really is: beta_spice = t0 * beta, with t0 the first SPICE zero
crossing of the limit state on the scan (linear interpolation between scan points). The write
limit state is a high-gain node (pull-up fighting the pass gate), so its value in mV near the
boundary is very sensitive; the crossing position (in sigma) is the robust quantity to compare.

    python labs/week10/w10_verify.py     # ~1-2 min (one SKY130 library load)
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w10_spice as ws  # noqa: E402
import w10_sram as sr  # noqa: E402
from acd.eda import run_dir  # noqa: E402


def designs_from_results(path: Path) -> list[dict]:
    res = json.loads(path.read_text())
    seen, out = set(), []
    for method, rows in res["methods"].items():
        for r in rows:
            if not r.get("best_x"):
                continue
            key = tuple(round(r["best_x"][k], 4) for k in sr.NAMES)
            if key in seen:
                continue
            seen.add(key)
            out.append({"method": method, "seed": r["seed"], "x": r["best_x"], "m": r["best"]})
    return out


RAY = (0.7, 0.8, 0.9, 1.0, 1.1, 1.25, 1.5)
CAP = 11.9          # beta at the HL-RF cap (12 sigma) is reported as '>= 12', no ray scan


def halves_for(j: int, x: dict, m: dict, vdd: float) -> list:
    d = {k: x[k] for k in ("w_pd", "w_pg", "w_pu")}
    sig = sr.sigmas(x)
    zr, zw = np.array(m["z_read"]) * sig, np.array(m["z_write"]) * sig
    dv = lambda v, o: {"pd": float(v[o]), "pg": float(v[o + 1]), "pu": float(v[o + 2])}  # noqa: E731
    wl_rd = vdd - x["wl_ud"]
    H = ws.Half
    out = [H(f"rd{j}", **d, wl=wl_rd, bl=vdd), H(f"wr{j}", **d, wl=vdd, bl=-x["nbl"]),
           H(f"rf{j}", **d, wl=vdd, bl=vdd)]
    for k, t in enumerate(RAY):
        if m["beta_read"] < CAP:
            out += [H(f"ral{j}t{k}", **d, wl=wl_rd, bl=vdd, dvt=dv(t * zr, 0)),
                    H(f"rar{j}t{k}", **d, wl=wl_rd, bl=vdd, dvt=dv(t * zr, 3))]
        if m["beta_write"] < CAP:
            out += [H(f"wal{j}t{k}", **d, wl=vdd, bl=-x["nbl"], dvt=dv(t * zw, 0)),
                    H(f"war{j}t{k}", **d, wl=vdd, bl=vdd, dvt=dv(t * zw, 3))]
    return out


def crossing_beta(beta: float, g: list) -> float:
    """First zero crossing of g(t) on the RAY scan, times beta (inf if none; already failing at RAY[0] -> beta*RAY[0])."""
    if g[0] <= 0:
        return beta * RAY[0]
    for (t0, g0), (t1, g1) in zip(zip(RAY, g), zip(RAY[1:], g[1:])):
        if g1 <= 0 < g0:
            return beta * (t0 + (t1 - t0) * g0 / (g0 - g1))
    return float("inf")


def main(argv=None):
    out = run_dir("week10")
    src = out / "sizing_results.json"
    if not src.exists():
        print("[verify] run w10_multiagent.py first")
        return 2
    if not ws.spice.have_ngspice():
        print("[verify] ngspice not found: skipping SPICE verification")
        return 0
    vdd = sr.VDD
    ds = designs_from_results(src)
    halves = [h for j, d in enumerate(ds) for h in halves_for(j, d["x"], d["m"], vdd)]
    t0 = time.time()
    r = ws.run(vdd, halves, run_dir("week10", "verify"), "verify")
    v = r["vin"]
    rows = []
    for j, d in enumerate(ds):
        f = lambda t: r[f"{t}{j}"][None, :]  # noqa: E731
        m = d["m"]
        snm = float(sr.snm_batch(v, f("rd"), f("rd"))[0])
        wm = float(sr.trip_point(v, f("rf"))[0] - r[f"wr{j}"][0])
        sp = {"read_snm_mV": 1e3 * snm, "write_margin_mV": 1e3 * wm}
        if m["beta_read"] < CAP:
            g = [float(sr.snm_batch(v, r[f"ral{j}t{k}"][None, :], r[f"rar{j}t{k}"][None, :], lobe=1)[0]) - sr.S_MIN
                 for k in range(len(RAY))]
            sp["read_g_ray_mV"] = [round(1e3 * x, 1) for x in g]
            sp["beta_read_spice"] = crossing_beta(m["beta_read"], g)
        else:
            sp["beta_read_spice"] = None
        if m["beta_write"] < CAP:
            g = [float(sr.trip_point(v, r[f"war{j}t{k}"][None, :])[0] - r[f"wal{j}t{k}"][0]) for k in range(len(RAY))]
            sp["write_g_ray_mV"] = [round(1e3 * x, 1) for x in g]
            sp["beta_write_spice"] = crossing_beta(m["beta_write"], g)
        else:
            sp["beta_write_spice"] = None
        rows.append({**d, "spice": sp})
    (out / "verify_results.json").write_text(json.dumps(rows, indent=1, default=float))
    print(f"[verify] {len(ds)} designs, {len(halves)} half-cells in one ngspice run ({r['seconds']:.0f} s)")
    print("[verify] method                        seed | read SNM [mV] eval / SPICE | write margin [mV] eval / SPICE |"
          " beta_read eval / SPICE | beta_write eval / SPICE")
    ok = True
    def fmt(b):
        if b is None:
            return "  n/a"
        if b == float("inf"):
            return " >1.5b"
        return " >=12" if b >= CAP else f"{b:5.2f}"
    for x in rows:
        m, s_ = x["m"], x["spice"]
        print(f"[verify] {x['method']:29s} {x['seed']:4d} | {m['read_snm_mV']:6.1f} / {s_['read_snm_mV']:6.1f}"
              f"             | {m['write_margin_mV']:6.1f} / {s_['write_margin_mV']:6.1f}                | "
              f"{fmt(m['beta_read'])} / {fmt(s_['beta_read_spice'])} | {fmt(m['beta_write'])} / {fmt(s_['beta_write_spice'])}")
        ok &= abs(s_["read_snm_mV"] - m["read_snm_mV"]) < 60 and abs(s_["write_margin_mV"] - m["write_margin_mV"]) < 80
    print(f"[verify] total {time.time() - t0:.0f} s")
    print(f"[verify] {'PASS' if ok else 'FAIL'}: surrogate within 60 mV (SNM) / 80 mV (WM) of SKY130 ngspice")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
