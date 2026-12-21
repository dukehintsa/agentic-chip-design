#!/usr/bin/env python3
"""Week 10: Monte Carlo vs mean-shift importance sampling for SRAM failure probabilities.

Case A  write failure of the Week 3 cell (PD/PG/PU = 0.84/0.42/0.42 um) at VDD = 0.8 V: Pf ~ 2e-3,
        moderate enough that brute-force MC can check IS.
Case B  read failure (SNM < 160 mV) of an aggressive cell (0.42/0.84/0.42) at VDD = 1.0 V: two
        symmetric failure regions -> IS with a two-component mixture.
Case C  the same write failure at the lab's operating point VDD = 0.9 V: Pf ~ 1e-6, which brute-force MC
        would need ~1e8 samples to resolve; IS only.

    python labs/week10/w10_yield.py           # ~2-3 min
    python labs/week10/w10_yield.py --quick   # fewer MC samples (for a fast check)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
from scipy.stats import norm

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w10_sram as sr  # noqa: E402
import w10_style as style  # noqa: E402
from acd.eda import run_dir  # noqa: E402

CELL = {"w_pd": 0.84, "w_pg": 0.42, "w_pu": 0.42, "wl_ud": 0.0, "nbl": 0.0}
AGGR = {"w_pd": 0.42, "w_pg": 0.84, "w_pu": 0.42, "wl_ud": 0.0, "nbl": 0.0}


def running_is(g, d, shifts, n, seed, vdd):
    """IS samples with weights, for running-estimate plots."""
    rng = np.random.default_rng(seed)
    S = np.atleast_2d(shifts)
    k = rng.integers(0, len(S), n)
    Z = rng.standard_normal((n, S.shape[1])) + S[k]
    fail = g(d, Z, vdd) <= 0
    lq = np.logaddexp.reduce(-0.5 * ((Z[:, None, :] - S[None]) ** 2).sum(-1), axis=1) - np.log(len(S))
    w = np.exp(-0.5 * (Z ** 2).sum(1) - lq)
    return fail * w


def case(name, g, d, vdd, n_mc, n_is, shifts_fn, out_rows, seed=1):
    t = time.time()
    z, beta, gz, nev = sr.mpfp(sr.g_read1 if g is sr.g_read else g, d, vdd=vdd)
    shifts = shifts_fn(z)
    form = len(shifts) * norm.cdf(-beta)
    t_mpfp = time.time() - t
    t = time.time()
    x = running_is(g, d, shifts, n_is, seed, vdd)
    t_is = time.time() - t
    p_is, se_is = float(x.mean()), float(x.std(ddof=1) / np.sqrt(n_is))
    row = {"case": name, "vdd": vdd, "design": d, "beta": beta, "z_star": z.tolist(), "mpfp_evals": nev,
           "form_p": form, "is_p": p_is, "is_se": se_is, "is_n": n_is, "is_seconds": t_is + t_mpfp,
           "is_running": np.cumsum(x) / np.arange(1, n_is + 1)}
    if n_mc:
        t = time.time()
        mc = sr.monte_carlo(g, d, n=n_mc, seed=seed + 1, vdd=vdd)
        row.update(mc_p=mc["p_fail"], mc_se=mc["std_err"], mc_n=n_mc, mc_fails=mc["n_fail_samples"],
                   mc_seconds=time.time() - t)
        # samples MC would need for the same relative error as IS
        rel = se_is / p_is if p_is > 0 else np.inf
        row["mc_n_equiv"] = float((1 - p_is) / (p_is * rel ** 2)) if p_is > 0 else None
    else:
        rel = se_is / p_is if p_is > 0 else np.inf
        row["mc_n_equiv"] = float((1 - p_is) / (p_is * rel ** 2)) if p_is > 0 else None
    out_rows.append(row)
    s = (f"[yield] {name}: beta={beta:.2f} (MPFP {nev} evals)  FORM {form:.3e}  IS {p_is:.3e} +- {se_is:.1e} "
         f"(n={n_is}, {row['is_seconds']:.1f} s)")
    if n_mc:
        s += f"  MC {row['mc_p']:.3e} +- {row['mc_se']:.1e} (n={n_mc}, {row['mc_fails']} fails, {row['mc_seconds']:.0f} s)"
    s += f"  | MC samples for IS-level accuracy: {row['mc_n_equiv']:.2e}"
    print(s)
    return row


def plot(rows, out):
    import matplotlib.pyplot as plt
    style.setup()
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.8))
    for ax, r in zip(axs, rows[:2]):
        n = np.arange(1, r["is_n"] + 1)
        ax.semilogx(n, r["is_running"], color=style.C[0], label=f"IS running estimate (n={r['is_n']})")
        ax.axhline(r["mc_p"], color=style.C[1], lw=1.5, label=f"brute-force MC, n={r['mc_n']}")
        ax.axhspan(r["mc_p"] - 2 * r["mc_se"], r["mc_p"] + 2 * r["mc_se"], color=style.C[1], alpha=0.15,
                   label="MC +- 2 s.e.")
        ax.axhline(r["form_p"], color=style.TEXT2, lw=1, ls="--", label="FORM  k*Phi(-beta)")
        ax.set_xlabel("IS samples")
        ax.set_ylabel("failure probability")
        ax.set_ylim(0, 2.2 * max(r["mc_p"], r["is_p"]))
        ax.set_title(f"{r['case']}: beta = {r['beta']:.2f}", fontsize=9)
        ax.legend(fontsize=7)
    style.save(fig, "w10_is_vs_mc.png", out)

    # distribution picture for case A: write margin under MC vs under the shifted IS density
    r = rows[0]
    rng = np.random.default_rng(5)
    zs = np.array(r["z_star"])
    wm_mc = sr.write_margin(r["design"], rng.standard_normal((3000, 6)), r["vdd"]) * 1e3
    wm_is = sr.write_margin(r["design"], rng.standard_normal((3000, 6)) + zs, r["vdd"]) * 1e3
    fig, ax = plt.subplots(figsize=(6.5, 3.4))
    bins = np.linspace(min(wm_is.min(), wm_mc.min()), max(wm_mc.max(), wm_is.max()), 60)
    ax.hist(wm_mc, bins=bins, color=style.C[1], alpha=0.6, label="MC: z ~ N(0, I)")
    ax.hist(wm_is, bins=bins, color=style.C[0], alpha=0.6, label="IS: z ~ N(z*, I)")
    ax.axvline(0, color=style.TEXT, lw=1)
    ax.text(2, ax.get_ylim()[1] * 0.85, "write fails\n(WM < 0) <-", ha="right", fontsize=8)
    ax.set_xlabel("write margin [mV]")
    ax.set_ylabel("samples")
    ax.set_title(f"{r['case']}: shifting the sampling density to the MPFP puts ~half the samples in the "
                 f"failure region", fontsize=8.5)
    ax.legend(fontsize=8)
    style.save(fig, "w10_is_shift.png", out)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args(argv)
    out = run_dir("week10")
    n_mc_a, n_mc_b = (8000, 4000) if a.quick else (40000, 16000)
    rows = []
    t0 = time.time()
    s_min = sr.S_MIN
    case("A: write, Week-3 cell, VDD=0.8 V", sr.g_write, CELL, 0.8, n_mc_a, 2000, lambda z: [z], rows)
    sr.S_MIN = 0.16      # raise the read criterion so that brute-force MC sees enough failures
    case("B: read SNM<160 mV, aggressive cell, 1.0 V", sr.g_read, AGGR, 1.0, n_mc_b, 2000,
         lambda z: [z, z[sr.MIRROR]], rows)
    sr.S_MIN = s_min
    case(f"C: write, Week-3 cell, VDD={sr.VDD} V", sr.g_write, CELL, sr.VDD, 0, 2000, lambda z: [z], rows)
    plot(rows, out)
    keep = [{k: v for k, v in r.items() if k != "is_running"} for r in rows]
    (out / "yield_results.json").write_text(json.dumps(keep, indent=1, default=float))
    ok = True
    for r in rows[:2]:
        z = abs(r["is_p"] - r["mc_p"]) / np.hypot(r["is_se"], r["mc_se"])
        print(f"[yield] {r['case'][:2]} IS vs MC: |difference| = {z:.2f} combined standard errors")
        ok &= z < 3
    print(f"[yield] figures docs/assets/week10/w10_is_vs_mc.png, w10_is_shift.png; total {time.time() - t0:.0f} s")
    print(f"[yield] {'PASS' if ok else 'FAIL'}: IS agrees with brute-force MC within 3 standard errors")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
