#!/usr/bin/env python3
"""Week 9 part (a), step 1: calibrate the fast nanosheet model against the Week 2 model.

Multi-fidelity in miniature: a handful of expensive evaluations (Week 2 quasi-2-D model, ~4 s each)
fix the nine knobs of the cheap model (~4 ms each) that the optimisers then call hundreds of times.

    python labs/week09/w9_calibrate.py            # evaluate + fit, write runs/week09/calibration.json
    python labs/week09/w9_calibrate.py --update   # also overwrite the shipped labs/week09/data/calibration.json

Without labs/week02 the shipped calibration is used and this script only reports it.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, fields
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from scipy.stats import qmc

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w9_device as dev  # noqa: E402
from acd.eda import run_dir  # noqa: E402

KEYS = ("vt_lin_V", "vt_sat_V", "ss_mV_dec", "ion_A_per_um", "ioff_ch_A_per_um")


def design_points(n: int = 14, seed: int = 0) -> list[dict]:
    u = qmc.LatinHypercube(d=len(dev.NAMES), seed=seed).random(n - 1)
    return [dict(dev.NOMINAL)] + [dev.from_unit(r) for r in u]


def resid_vec(lo: dict, hi: dict) -> np.ndarray:
    return np.array([(lo["vt_lin_V"] - hi["vt_lin_V"]) / 0.01,
                     (lo["vt_sat_V"] - hi["vt_sat_V"]) / 0.01,
                     (lo["ss_mV_dec"] - hi["ss_mV_dec"]) / 1.0,
                     np.log10(lo["ion_A_per_um"] / hi["ion_A_per_um"]) / 0.02,
                     np.log10(lo["ioff_ch_A_per_um"] / hi["ioff_ch_A_per_um"]) / 0.1])


def fit(points, hifi, c0: dev.Calib):
    names = [f.name for f in fields(dev.Calib)]
    lb = dict(K=3.7, c_q=0.0, c_lam=0.5, a_n=0.0, d0=0.0, a_d=0.0, a_r=0.0, f_d=0.0, c_l=0.005)
    ub = dict(K=4.6, c_q=4.0, c_lam=6.0, a_n=20.0, d0=0.2, a_d=20.0, a_r=20.0, f_d=1.0, c_l=2.0)

    def r(x):
        c = dev.Calib(**dict(zip(names, x)))
        return np.concatenate([resid_vec(dev.simulate(p, c), h) for p, h in zip(points, hifi)])

    x0 = np.clip([getattr(c0, n) for n in names], [lb[n] for n in names], [ub[n] for n in names])
    sol = least_squares(r, x0, bounds=([lb[n] for n in names], [ub[n] for n in names]), x_scale="jac")
    return dev.Calib(**dict(zip(names, map(float, sol.x))))


def compare(points, hifi, c):
    rows = []
    for p, h in zip(points, hifi):
        lo = dev.simulate(p, c)
        rows.append({"x": p, **{f"hi_{k}": h[k] for k in KEYS}, **{f"lo_{k}": lo[k] for k in KEYS}})
    err = lambda k, f=lambda a, b: a - b: np.array([f(r[f"lo_{k}"], r[f"hi_{k}"]) for r in rows])  # noqa: E731
    stats = {"vt_sat_rms_mV": float(1e3 * np.sqrt(np.mean(err("vt_sat_V") ** 2))),
             "ss_rms_mV_dec": float(np.sqrt(np.mean(err("ss_mV_dec") ** 2))),
             "ion_rms_pct": float(100 * np.sqrt(np.mean((err("ion_A_per_um", lambda a, b: a / b - 1)) ** 2))),
             "ioff_rms_dec": float(np.sqrt(np.mean(err("ioff_ch_A_per_um", lambda a, b: np.log10(a / b)) ** 2)))}
    return rows, stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=14)
    ap.add_argument("--update", action="store_true", help="overwrite the shipped calibration")
    a = ap.parse_args(argv)
    out = run_dir("week09")
    if not dev.have_week02():
        print(f"[calib] labs/week02 not found: using shipped {dev.CALIB_FILE}")
        return 0
    pts = design_points(a.n)
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=3) as ex:
        hifi = list(ex.map(dev.simulate_hifi, pts))
    t_hi = time.time() - t0
    print(f"[calib] {len(pts)} Week-2 (high-fidelity) evaluations in {t_hi:.1f} s "
          f"({t_hi / len(pts) * 3:.1f} s each, 3 in parallel)")
    _, s_before = compare(pts, hifi, dev.Calib())
    t1 = time.time()
    c = fit(pts, hifi, dev.CAL)
    _, s_after = compare(pts, hifi, c)
    t_lo = time.time() - t1
    # hold-out check on 6 fresh points
    hold = design_points(7, seed=1)[1:]
    with ProcessPoolExecutor(max_workers=3) as ex:
        hifi_h = list(ex.map(dev.simulate_hifi, hold))
    rows_h, s_hold = compare(hold, hifi_h, c)
    rows, _ = compare(pts, hifi, c)
    res = {"calib": asdict(c), "n_points": len(pts), "train_rms": s_after, "uncalibrated_rms": s_before,
           "holdout_rms": s_hold, "hifi_seconds_each": t_hi / len(pts) * 3, "fit_seconds": t_lo,
           "si_params": dev.SI["source"], "rows": rows, "holdout_rows": rows_h}
    (out / "calibration.json").write_text(json.dumps(res, indent=1, default=float))
    print("[calib] knobs: " + ", ".join(f"{k}={v:.4g}" for k, v in asdict(c).items()))
    for lab, s in (("default knobs", s_before), ("calibrated (train)", s_after), ("calibrated (hold-out)", s_hold)):
        print(f"[calib] {lab:22s}: Vt_sat {s['vt_sat_rms_mV']:6.1f} mV rms, SS {s['ss_rms_mV_dec']:5.2f} mV/dec rms, "
              f"Ion {s['ion_rms_pct']:5.1f} % rms, Ioff {s['ioff_rms_dec']:5.2f} dec rms")
    if a.update:
        dev.CALIB_FILE.parent.mkdir(parents=True, exist_ok=True)
        dev.CALIB_FILE.write_text(json.dumps({k: res[k] for k in ("calib", "n_points", "train_rms", "holdout_rms",
                                                                   "si_params")}, indent=1))
        print(f"[calib] updated {dev.CALIB_FILE}")
    ok = s_hold["vt_sat_rms_mV"] < 25 and s_hold["ion_rms_pct"] < 25 and s_hold["ioff_rms_dec"] < 0.5
    print(f"[calib] {'PASS' if ok else 'FAIL'}: hold-out Vt < 25 mV, Ion < 25 %, Ioff < 0.5 dec rms")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
