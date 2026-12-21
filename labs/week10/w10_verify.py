#!/usr/bin/env python3
"""Week 10: verify the final SRAM designs with real SKY130 ngspice (one batched deck).

For every distinct final design in runs/week10/sizing_results.json (all methods, all seeds) the
deck contains seven half-cells, all driven by the single swept input:

  rd   read half, nominal            -> SPICE read SNM (both lobes)
  wr   write half (BL = -nbl), nominal -> V_Q,write ;  rf  right half with full WL -> trip point
  ral/rar   read halves with the surrogate's read MPFP shift  dVt = sigma * z_read*
  wal/war   write halves with the write MPFP shift

At the MPFP the surrogate predicts read SNM (lobe 1) = S_MIN and write margin = 0. SPICE tells us how
far off that is; a linear interpolation along the ray 0 -> z* turns the two SPICE values into a
SPICE-corrected beta:  beta_spice = beta * g(0) / (g(0) - g(z*)).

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


def halves_for(j: int, x: dict, m: dict, vdd: float) -> list:
    d = {k: x[k] for k in ("w_pd", "w_pg", "w_pu")}
    sig = sr.sigmas(x)
    zr, zw = np.array(m["z_read"]) * sig, np.array(m["z_write"]) * sig
    dv = lambda v, o: {"pd": float(v[o]), "pg": float(v[o + 1]), "pu": float(v[o + 2])}  # noqa: E731
    wl_rd = vdd - x["wl_ud"]
    H = ws.Half
    return [H(f"rd{j}", **d, wl=wl_rd, bl=vdd), H(f"wr{j}", **d, wl=vdd, bl=-x["nbl"]),
            H(f"rf{j}", **d, wl=vdd, bl=vdd),
            H(f"ral{j}", **d, wl=wl_rd, bl=vdd, dvt=dv(zr, 0)), H(f"rar{j}", **d, wl=wl_rd, bl=vdd, dvt=dv(zr, 3)),
            H(f"wal{j}", **d, wl=vdd, bl=-x["nbl"], dvt=dv(zw, 0)), H(f"war{j}", **d, wl=vdd, bl=vdd, dvt=dv(zw, 3))]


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
        snm = float(sr.snm_batch(v, f("rd"), f("rd"))[0])
        wm = float(sr.trip_point(v, f("rf"))[0] - r[f"wr{j}"][0])
        snm_mpfp = float(sr.snm_batch(v, f("ral"), f("rar"), lobe=1)[0])
        wm_mpfp = float(sr.trip_point(v, f("war"))[0] - r[f"wal{j}"][0])
        g0r, gzr = snm - sr.S_MIN, snm_mpfp - sr.S_MIN
        b_r = d["m"]["beta_read"] * g0r / (g0r - gzr) if g0r - gzr > 1e-6 else float("inf")
        b_w = d["m"]["beta_write"] * wm / (wm - wm_mpfp) if wm - wm_mpfp > 1e-6 else float("inf")
        rows.append({**d, "spice": {"read_snm_mV": 1e3 * snm, "write_margin_mV": 1e3 * wm,
                                    "read_snm_at_mpfp_mV": 1e3 * snm_mpfp, "write_margin_at_mpfp_mV": 1e3 * wm_mpfp,
                                    "beta_read_spice": b_r, "beta_write_spice": b_w}})
    (out / "verify_results.json").write_text(json.dumps(rows, indent=1, default=float))
    print(f"[verify] {len(ds)} designs, {len(halves)} half-cells in one ngspice run ({r['seconds']:.0f} s)")
    print("[verify] method               seed | read SNM mV  sur / SPICE | WM mV  sur / SPICE | at MPFP: SNM_lobe1 "
          "(target 100) WM (target 0) | beta_r sur/SPICE  beta_w sur/SPICE")
    ok = True
    for x in rows:
        m, s = x["m"], x["spice"]
        print(f"[verify] {x['method']:20s} {x['seed']:4d} | {m['read_snm_mV']:6.1f} / {s['read_snm_mV']:6.1f} | "
              f"{m['write_margin_mV']:6.1f} / {s['write_margin_mV']:6.1f} | {s['read_snm_at_mpfp_mV']:7.1f} "
              f"{s['write_margin_at_mpfp_mV']:7.1f} | {m['beta_read']:5.2f} / {s['beta_read_spice']:5.2f}  "
              f"{m['beta_write']:5.2f} / {s['beta_write_spice']:5.2f}")
        ok &= abs(s["read_snm_mV"] - m["read_snm_mV"]) < 60 and abs(s["write_margin_mV"] - m["write_margin_mV"]) < 80
    print(f"[verify] total {time.time() - t0:.0f} s")
    print(f"[verify] {'PASS' if ok else 'FAIL'}: surrogate within 60 mV (SNM) / 80 mV (WM) of SKY130 ngspice")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
