#!/usr/bin/env python3
"""Week 3 part (a): fit the MIT virtual-source model to Id-Vg data and emit Verilog-A.

Data source (auto-detected, in this order):
  1. --csv PATH (explicit)
  2. runs/week02/idvg.csv  (produced by the Week 2 TCAD lab, if you ran it)
  3. labs/week03/data/idvg_reference.csv (shipped synthetic dataset with known parameters)

Outputs in runs/week03/: fit_<label>.json, vs_nfet.va, fig_vs_fit.png
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import style  # noqa: E402
import vsmodel as vs  # noqa: E402
from acd.eda import RUNS, run_dir  # noqa: E402

REF = HERE / "data" / "idvg_reference.csv"


def pick_dataset(explicit: str | None):
    if explicit:
        return Path(explicit), "user"
    w2 = RUNS / "week02" / "idvg.csv"   # do not create the dir as a side effect
    if w2.exists():
        return w2, "week02"
    if not REF.exists():
        vs.make_reference_data(REF)
    return REF, "reference"


def plot_fit(vg, vd, id_, res: vs.FitResult, title: str, out: Path, name: str, assets: bool = True):
    import matplotlib.pyplot as plt
    style.setup()
    fig, ax = plt.subplots(1, 2, figsize=(9.5, 3.8))
    g = np.linspace(vg.min(), vg.max(), 200)
    for k, v in enumerate(np.unique(vd)):
        m = vd == v
        c = style.C[k % len(style.C)]
        im = vs.vs_current(g, v, res.params)
        for a in ax:
            a.plot(vg[m], id_[m] * 1e6, "o", color=c, ms=4, mfc="none", label=f"data, Vd = {v:g} V")
            a.plot(g, im * 1e6, "-", color=c, lw=1.8, label=f"VS fit, Vd = {v:g} V")
    ax[0].set_yscale("log")
    ax[0].set_ylabel("Id [uA/um]  (log)")
    ax[1].set_ylabel("Id [uA/um]  (linear)")
    for a in ax:
        a.set_xlabel("Vg [V]")
    ax[0].legend(fontsize=8)
    ax[0].set_title(f"{title}: RMS log err (sub-Vt) = {res.rms_log_sub_dec:.3f} dec", fontsize=9)
    ax[1].set_title(f"mean |err| on-state = {res.mean_pct_on:.1f} %,  Ion err = {res.ion_pct:+.1f} %",
                    fontsize=9)
    return style.save(fig, name, out, assets=assets)


def fit_file(path: Path, label: str, base: vs.VSParams, out: Path, fig_name: str, title: str,
             assets: bool = True):
    vg, vd, id_ = vs.load_idvg(path)
    res = vs.fit_vs(vg, vd, id_, base=base)
    d = res.as_dict()
    d.update(source=str(path), label=label, n_points=int(vg.size), vd_values=sorted(set(map(float, vd))))
    (out / f"fit_{label}.json").write_text(json.dumps(d, indent=2, default=float))
    plot_fit(vg, vd, id_, res, title, out, fig_name, assets)
    return res, d


def report(res: vs.FitResult, label: str, truth: vs.VSParams | None = None):
    m = res.metrics
    print(f"[{label}] textbook extraction: Vt_cc(lin)={m['vt_cc_lin']:.3f} V  Vt_cc(sat)={m['vt_cc_sat']:.3f} V  "
          f"Vt_gm(lin)={m['vt_gm_lin']:.3f} V  SS={m['ss_mV_dec']:.1f} mV/dec  DIBL={m['dibl_mV_V']:.0f} mV/V  "
          f"Ion={m['ion_A_per_um']*1e6:.1f} uA/um  Ioff={m['ioff_A_per_um']:.2e} A/um")
    print(f"[{label}] {'param':6s} {'init':>11s} {'fitted':>11s}" + (f" {'true':>11s}" if truth else ""))
    for nm in vs.FIT_NAMES:
        row = f"[{label}] {nm:6s} {getattr(res.init, nm):11.4g} {getattr(res.params, nm):11.4g}"
        if truth:
            row += f" {getattr(truth, nm):11.4g}"
        print(row)
    print(f"[{label}] fit error: RMS log10 (sub-Vt) = {res.rms_log_sub_dec:.4f} dec, "
          f"mean |err| on-state = {res.mean_pct_on:.2f} %, Ion err = {res.ion_pct:+.2f} %, nfev = {res.nfev}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", help="explicit Id-Vg CSV (columns vg, vd, id_A_per_um)")
    ap.add_argument("--lg", type=float, default=None, help="gate length in nm (default 30 for reference data)")
    ap.add_argument("--cinv", type=float, default=None, help="Cinv in F/cm^2 (default 1.8e-6)")
    a = ap.parse_args(argv)

    out = run_dir("week03")
    path, label = pick_dataset(a.csv)
    print(f"[fit] dataset: {path}  ({label})")
    base = vs.VSParams()
    if label == "week02":
        meta = path.with_suffix(".json")          # optional Week 2 metadata
        if meta.exists():
            try:
                md = json.loads(meta.read_text())
                for k_src, k_dst, f in (("lg_nm", "lg", 1.0), ("Lg_nm", "lg", 1.0), ("cinv_F_per_cm2", "cinv", 1.0)):
                    if k_src in md:
                        setattr(base, k_dst, float(md[k_src]) * f)
            except Exception as e:  # metadata is optional
                print(f"[fit] ignoring {meta}: {e}")
    if a.lg:
        base.lg = a.lg
    if a.cinv:
        base.cinv = a.cinv
    # only the default run (no --csv) refreshes the published figure
    res, d = fit_file(path, label, base, out, "fig_vs_fit.png", f"VS fit ({label} data)", assets=a.csv is None)
    report(res, label, vs.TRUE_PARAMS if label == "reference" else None)

    # always also fit the shipped reference set so the parameter-recovery check is reproducible
    if label != "reference":
        if not REF.exists():
            vs.make_reference_data(REF)
        r2, _ = fit_file(REF, "reference", vs.VSParams(), out, "fig_vs_fit_reference.png", "VS fit (reference)",
                         assets=False)
        report(r2, "reference", vs.TRUE_PARAMS)

    va = vs.verilog_a(res.params)
    (out / "vs_nfet.va").write_text(va)
    print(f"[fit] wrote {out/'vs_nfet.va'} ({len(va.splitlines())} lines), {out/('fit_'+label+'.json')}")
    ok = res.rms_log_sub_dec < 0.2 and abs(res.ion_pct) < 15
    print(f"[fit] {'PASS' if ok else 'FAIL'}: RMS log err < 0.2 dec and |Ion err| < 15 %")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
