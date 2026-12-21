"""Week 2 lab driver: (a) 1-D Poisson-Schroedinger, (b) DEVSIM TCAD, (c) compact nanosheet model.

Writes everything to runs/week02/ and figures to docs/assets/week02/. Exits non-zero on failure.

    python labs/week02/run_lab.py            # full lab (~1 min)
    python labs/week02/run_lab.py --skip-devsim

Output files consumed by Week 3 (compact-model fitting):
    runs/week02/idvg.csv   columns: vg [V], vd [V], id_A_per_um [A per um of W_eff = 2(W+T)]
    runs/week02/idvg.json  metadata: lg_nm, w_nm, t_si_nm, w_eff_um, cinv_F_per_cm2, extracted figures of merit
    runs/week02/cgg.csv    columns: vg [V], vd [V], cgg_fF_per_um [fF per um of W_eff], cgg_F_per_cm2 [F/cm^2 per face]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import asdict, replace
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import device  # noqa: E402
import w2_plots as plots  # noqa: E402
import ps1d  # noqa: E402
from acd.eda import run_dir  # noqa: E402


def part_a(out: Path):
    st = ps1d.Stack()
    print(f"[a] Si parameters from: {st.si['source']}  (m_l={st.si['m_l']:.3f}, m_t={st.si['m_t']:.3f}, "
          f"eps={st.si['eps_si']})")
    print(f"[a] stack: t_si={st.t_si} nm, IL {st.t_il} nm SiO2 + {st.t_hk} nm HfO2 -> EOT = {st.eot:.3f} nm, "
          f"Cox/gate = {st.cox_per_gate*1e6:.2f} uF/cm^2")
    vgs = np.round(np.arange(0.0, 1.001, 0.02), 4)
    qm = ps1d.PoissonSchroedinger(st, quantum=True).sweep(vgs)
    cl = ps1d.PoissonSchroedinger(st, quantum=False).sweep(vgs)
    ns_q = np.array([r["ns_cm2"] for r in qm])
    ns_c = np.array([r["ns_cm2"] for r in cl])
    c_q = ps1d.cv_from_ns(vgs, ns_q) / 2
    c_c = ps1d.cv_from_ns(vgs, ns_c) / 2
    with open(out / "ps1d_sweep.csv", "w") as f:
        f.write("vg_V,ns_qm_cm2,ns_classical_cm2,c_qm_F_per_cm2_per_gate,c_cl_F_per_cm2_per_gate,"
                "E0_unprimed_minus_EF_eV,E1_unprimed_minus_EF_eV,E0_primed_minus_EF_eV,centroid_qm_nm,"
                "centroid_cl_nm,frac_unprimed\n")
        for i, v in enumerate(vgs):
            r = qm[i]
            fu = r["occ_unprimed_cm2"].sum() / max(r["ns_cm2"], 1e-30)
            f.write(f"{v:.3f},{ns_q[i]:.6e},{ns_c[i]:.6e},{c_q[i]:.6e},{c_c[i]:.6e},{r['E_unprimed'][0]:.5f},"
                    f"{r['E_unprimed'][1]:.5f},{r['E_primed'][0]:.5f},{r['centroid_nm']:.4f},"
                    f"{cl[i]['centroid_nm']:.4f},{fu:.4f}\n")
    i8 = int(np.argmin(abs(vgs - 0.8)))
    print(f"[a] Vg=0.8 V: Ns(QM) = {ns_q[i8]:.3e} cm^-2, Ns(classical) = {ns_c[i8]:.3e} cm^-2; "
          f"centroid QM {qm[i8]['centroid_nm']:.2f} nm vs classical {cl[i8]['centroid_nm']:.2f} nm; "
          f"C_QM/Cox = {c_q[i8]/st.cox_per_gate:.3f}")
    vt_rows = ps1d.vt_vs_thickness([3.0, 4.0, 5.0, 6.0, 8.0, 10.0], np.round(np.arange(0.0, 0.8, 0.01), 3))
    with open(out / "vt_vs_tsi.csv", "w") as f:
        f.write("t_si_nm,vt_qm_V,vt_classical_V,dvt_qm_mV,E1_confinement_eV,E1_hardwall_eV\n")
        for r in vt_rows:
            f.write(f"{r['t_si_nm']},{r['vt_qm']:.4f},{r['vt_cl']:.4f},{r['dvt_qm_mV']:.2f},"
                    f"{r['E1_confinement_eV']:.5f},{r['E1_hardwall_eV']:.5f}\n")
    for r in vt_rows:
        print(f"[a] t_si = {r['t_si_nm']:4.1f} nm: Vt(QM) = {r['vt_qm']:.3f} V, Vt(cl) = {r['vt_cl']:.3f} V, "
              f"dVt = {r['dvt_qm_mV']:5.1f} mV, E1 = {1e3*r['E1_confinement_eV']:.1f} meV")
    plots.ps1d_figs(out, st, vgs, qm, cl, ns_q, ns_c, c_q, c_c, vt_rows)
    return {"eot_nm": st.eot, "cox_per_gate_F_per_cm2": st.cox_per_gate, "si_source": st.si["source"],
            "ns_qm_0p8": float(ns_q[i8]), "ns_cl_0p8": float(ns_c[i8]),
            "centroid_qm_0p8_nm": float(qm[i8]["centroid_nm"]), "c_qm_over_cox_0p8": float(c_q[i8] / st.cox_per_gate),
            "vt_vs_tsi": vt_rows}


def part_c(out: Path):
    dev = device.Nanosheet()
    m = device.CompactNS(dev)
    ec = m.ec
    print(f"[c] device: Lg={dev.lg} nm, W={dev.w} nm, T={dev.t_si} nm, W_eff={dev.w_eff_um*1e3:.0f} nm, "
          f"EOT={m.st.eot:.3f} nm, phi_m={dev.phi_m} eV, mu={dev.mu}, Rsd={dev.rsd} Ohm.um")
    print(f"[c] 2-D Laplace: alpha_G={ec['alpha_G']:.3f}, alpha_D={ec['alpha_D']:.4f} -> n_sc={ec['n_sc']:.3f}, "
          f"electrostatic DIBL={1e3*ec['dibl_V_per_V']:.1f} mV/V, roll-off={1e3*ec['rolloff_V']:.1f} mV, "
          f"lambda_DG={ec['lambda_dg_nm']:.2f} nm (Lg/lambda={dev.lg/ec['lambda_dg_nm']:.1f})")
    print(f"[c] transport: v_T={m.v_t:.3e} cm/s (m_t={m.st.si['m_t']:.3f}), mean free path={m.mfp_nm:.1f} nm, "
          f"T(Vd=0.05)={m.transmission(0.05):.2f}, T(Vd=0.7)={m.transmission(0.7):.2f}")
    vg = np.round(np.arange(0.0, 0.9001, 0.02), 4)
    vds = (0.05, 0.7)
    curves = {vd: m.id(vg, vd) for vd in vds}
    with open(out / "idvg.csv", "w") as f:
        f.write("vg,vd,id_A_per_um\n")
        for vd in vds:
            for g, i in zip(vg, curves[vd]):
                f.write(f"{g:.4f},{vd:.4f},{i:.6e}\n")
    fom = device.extract(vg, curves[0.05], curves[0.7])
    print(f"[c] extracted: Vt_lin={fom['vt_lin_V']:.3f} V, Vt_sat={fom['vt_sat_V']:.3f} V (I=100 nA/um), "
          f"SS={fom['ss_mV_dec']:.1f} mV/dec, DIBL={fom['dibl_mV_V']:.1f} mV/V, "
          f"Ion={fom['ion_A_per_um']*1e6:.0f} uA/um, Ioff={fom['ioff_A_per_um']:.2e} A/um, "
          f"Ion/Ioff={fom['ion_ioff']:.2e}")
    # Id-Vd family for the figure
    vd_f = np.round(np.arange(0.0, 0.7001, 0.02), 4)
    idvd = {g: m.id(g, vd_f) for g in (0.3, 0.5, 0.7)}
    with open(out / "idvd.csv", "w") as f:
        f.write("vg,vd,id_A_per_um\n")
        for g, arr in idvd.items():
            for d_, i in zip(vd_f, arr):
                f.write(f"{g:.4f},{d_:.4f},{i:.6e}\n")
    # Cgg-Vg at Vd = 0
    vgc = np.round(np.arange(-0.2, 0.9001, 0.02), 4)
    cgg = m.cgg(vgc)
    c_face = np.interp(vgc, m.vg_tab, ps1d.cv_from_ns(m.vg_tab, m.ns_tab) / 2)
    with open(out / "cgg.csv", "w") as f:
        f.write("vg,vd,cgg_fF_per_um,cgg_F_per_cm2\n")
        for g, c, ca in zip(vgc, cgg, c_face):
            f.write(f"{g:.4f},0.0000,{c:.6e},{ca:.6e}\n")
    cinv = float(np.interp(0.7, vgc, c_face))
    # Dit sweep
    dit_rows = []
    for dit in (0.0, 1e11, 1e12, 3e12, 1e13):
        md = device.CompactNS(replace(dev, dit=dit))
        f_ = device.extract(vg, md.id(vg, 0.05), md.id(vg, 0.7))
        dit_rows.append({"dit": dit, "ss": f_["ss_mV_dec"], "ss_theory": 1e3 * md.kT * np.log(10) * md.n_tot,
                         "ioff": f_["ioff_A_per_um"], "id_sat": md.id(vg, 0.7)})
        print(f"[c] Dit = {dit:.0e} cm^-2 eV^-1: m_it = {md.m_it:.3f}, SS = {f_['ss_mV_dec']:.1f} mV/dec "
              f"(n*60 = {dit_rows[-1]['ss_theory']:.1f}), Ioff = {f_['ioff_A_per_um']:.2e} A/um")
    # Monte Carlo variability
    mc = device.monte_carlo(dev, n=400)
    mc_doped = device.monte_carlo(dev, n=400, n_a_rdf=1e18)
    s = mc["sigma_mV"]
    print(f"[c] MC (400 samples): sigma_Vt RDF={s['rdf']:.2f} mV (Na=1e15, {mc['mean_dopants']:.4f} dopants), "
          f"LER={s['ler']:.1f} mV (dVt/dL={mc['dvt_dL_mV_per_nm']:.1f} mV/nm), "
          f"Tsi={s['tsi']:.1f} mV (dVt/dT={mc['dvt_dtsi_mV_per_nm']:.1f} mV/nm), "
          f"WFV={s['wfv']:.1f} mV ({mc['n_grains']} grains), total={s['total']:.1f} mV")
    print(f"[c] counterfactual Na=1e18 channel: RDF sigma_Vt = {mc_doped['sigma_mV']['rdf']:.1f} mV "
          f"({mc_doped['mean_dopants']:.1f} dopants on average)")
    pel = device.pelgrom_rdf(dev, 1e18, [10, 20, 30, 60, 120, 240], [16, 16, 16, 32, 64, 128])
    a_vt = np.polyfit([r["inv_sqrt_area_um"] for r in pel], [r["sigma_vt_mV"] for r in pel], 1)[0]
    print(f"[c] Pelgrom fit (Na=1e18 RDF only): A_Vt = {a_vt:.2f} mV.um")
    plots.device_figs(out, vg, curves, vd_f, idvd, vgc, cgg, dit_rows, mc, mc_doped, pel, a_vt, fom)

    meta = {"description": "Week 2 quasi-2-D compact-physics GAA nanosheet n-FET (NOT full TCAD); see device.py",
            "columns": {"vg": "gate-source voltage [V]", "vd": "drain-source voltage [V]",
                        "id_A_per_um": "drain current per um of effective width W_eff = 2(W+T) of one sheet [A/um]"},
            "cgg_columns": {"cgg_fF_per_um": "total gate capacitance per um W_eff incl. fringe [fF/um]",
                            "cgg_F_per_cm2": "intrinsic gate capacitance per unit gated area [F/cm^2]"},
            "lg_nm": dev.lg, "w_nm": dev.w, "t_si_nm": dev.t_si, "w_eff_um": dev.w_eff_um,
            "eot_nm": m.st.eot, "cinv_F_per_cm2": cinv, "mu_cm2_per_Vs": dev.mu, "rsd_ohm_um": dev.rsd,
            "phi_m_eV": dev.phi_m, "vdd": dev.vdd, "si_params_source": m.st.si["source"],
            "electrostatics": ec, "v_T_cm_per_s": m.v_t, "mfp_nm": m.mfp_nm, "fom": fom}
    (out / "idvg.json").write_text(json.dumps(meta, indent=2, default=float))
    return {"fom": fom, "electrostatics": ec, "cinv": cinv, "mc_sigma_mV": s,
            "mc_doped_rdf_mV": mc_doped["sigma_mV"]["rdf"], "a_vt_mV_um": float(a_vt),
            "dit": [{k: v for k, v in r.items() if k != "id_sat"} for r in dit_rows]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Week 2 lab")
    ap.add_argument("--skip-devsim", action="store_true")
    a = ap.parse_args(argv)
    out = run_dir("week02")
    t0 = time.time()
    summary = {"a_poisson_schroedinger": part_a(out)}
    print(f"[w2] part (a) done in {time.time()-t0:.1f} s")
    if not a.skip_devsim:
        import devsim_tcad
        summary["b_devsim"] = devsim_tcad.main(["--out", str(out)])
        print(f"[w2] part (b) done in {time.time()-t0:.1f} s")
    summary["c_compact"] = part_c(out)
    summary["runtime_s"] = time.time() - t0
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=float))
    # sanity checks: fail loudly if the physics went off the rails
    f = summary["c_compact"]["fom"]
    checks = {"SS in [58, 90] mV/dec": 58 <= f["ss_mV_dec"] <= 90,
              "DIBL in [5, 150] mV/V": 5 <= f["dibl_mV_V"] <= 150,
              "Ion/Ioff > 1e4": f["ion_ioff"] > 1e4,
              "idvg.csv written": (out / "idvg.csv").exists(), "cgg.csv written": (out / "cgg.csv").exists()}
    for k, v in checks.items():
        print(f"[check] {'PASS' if v else 'FAIL'}  {k}")
    print(f"[w2] all outputs in {out}  (total {summary['runtime_s']:.1f} s)")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
