"""Week 2, part (b): a real TCAD engine (DEVSIM) solving drift-diffusion / Poisson.

Two classic 1-D structures, both solved by DEVSIM's finite-volume Newton solver:

1. pn diode I-V  - full drift-diffusion (Poisson + electron + hole continuity, Scharfetter-Gummel
   fluxes, SRH recombination). Compared against the ideal (Shockley) diode law.
2. MOS capacitor quasi-static C-V - gate / SiO2 / p-Si / body contact. Poisson in the oxide, Poisson with
   equilibrium (Boltzmann) carriers in the silicon. C = dQ_gate/dV_gate by finite difference.
   Quasi-static (low-frequency) C-V is exactly what an equilibrium solve gives; high-frequency C-V would
   need a small-signal AC solve with frozen minority carriers (an exercise).

Assumptions to state honestly: constant mobilities, no bandgap narrowing, Boltzmann statistics, no
work-function difference (gate potential is referenced to the intrinsic level, so V_FB = -phi_B with
the default contact model), no quantum correction. This is a real TCAD engine but a deliberately
minimal physics deck.

Usage:  python devsim_tcad.py [--out DIR]
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

Q = 1.602176634e-19
KB = 1.380649e-23
EPS0 = 8.8541878128e-14  # F/cm


@contextlib.contextmanager
def quiet():
    """DEVSIM prints a lot (solver iterations); silence it unless ACD_VERBOSE is set."""
    if os.environ.get("ACD_VERBOSE"):
        yield
        return
    with contextlib.redirect_stdout(io.StringIO()):
        yield


def _import_devsim():
    with quiet():
        import devsim  # noqa: F401  (prints BLAS/UMFPACK info on import)
        import devsim.python_packages.simple_physics as sp
        from devsim.python_packages.model_create import CreateNodeModel, CreateSolution
    return devsim, sp, CreateNodeModel, CreateSolution


# ---------------------------------------------------------------- pn diode
def pn_diode(na=1e17, nd=1e17, length_um=2.0, vmax=0.7, dv=0.05, tau=1e-7):
    """Abrupt pn junction (p side at x<L/2). Returns dict with V, J (A/cm^2) and ideal-diode J."""
    ds, sp, CreateNodeModel, CreateSolution = _import_devsim()
    dev, reg = "diode", "si"
    L = length_um * 1e-4
    with quiet():
        ds.create_1d_mesh(mesh="dio")
        ds.add_1d_mesh_line(mesh="dio", pos=0.0, ps=L / 200, tag="anode")
        ds.add_1d_mesh_line(mesh="dio", pos=L / 2, ps=L / 4000, tag="mid")
        ds.add_1d_mesh_line(mesh="dio", pos=L, ps=L / 200, tag="cathode")
        ds.add_1d_contact(mesh="dio", name="anode", tag="anode", material="metal")
        ds.add_1d_contact(mesh="dio", name="cathode", tag="cathode", material="metal")
        ds.add_1d_region(mesh="dio", material="Si", region=reg, tag1="anode", tag2="cathode")
        ds.finalize_mesh(mesh="dio")
        ds.create_device(mesh="dio", device=dev)
        sp.SetSiliconParameters(dev, reg, 300.0)
        ds.set_parameter(device=dev, region=reg, name="taun", value=tau)
        ds.set_parameter(device=dev, region=reg, name="taup", value=tau)
        CreateNodeModel(dev, reg, "Acceptors", f"{na:g}*step({L/2:g}-x)")
        CreateNodeModel(dev, reg, "Donors", f"{nd:g}*step(x-{L/2:g})")
        CreateNodeModel(dev, reg, "NetDoping", "Donors-Acceptors")
        CreateSolution(dev, reg, "Potential")
        sp.CreateSiliconPotentialOnly(dev, reg)
        for c in ("anode", "cathode"):
            ds.set_parameter(device=dev, name=sp.GetContactBiasName(c), value=0.0)
            sp.CreateSiliconPotentialOnlyContact(dev, reg, c)
        ds.solve(type="dc", absolute_error=1.0, relative_error=1e-10, maximum_iterations=40)
        CreateSolution(dev, reg, "Electrons")
        CreateSolution(dev, reg, "Holes")
        ds.set_node_values(device=dev, region=reg, name="Electrons", init_from="IntrinsicElectrons")
        ds.set_node_values(device=dev, region=reg, name="Holes", init_from="IntrinsicHoles")
        sp.CreateSiliconDriftDiffusion(dev, reg)
        for c in ("anode", "cathode"):
            sp.CreateSiliconDriftDiffusionAtContact(dev, reg, c)
        ds.solve(type="dc", absolute_error=1e10, relative_error=1e-10, maximum_iterations=40)

    mu_n = ds.get_parameter(device=dev, region=reg, name="mu_n")
    mu_p = ds.get_parameter(device=dev, region=reg, name="mu_p")
    n_i = ds.get_parameter(device=dev, region=reg, name="n_i")
    vt = KB * 300 / Q
    volts, amps = [], []
    for v in np.arange(0.0, vmax + 1e-9, dv):
        with quiet():
            ds.set_parameter(device=dev, name=sp.GetContactBiasName("anode"), value=float(v))
            ds.solve(type="dc", absolute_error=1e10, relative_error=1e-9, maximum_iterations=40)
        je = ds.get_contact_current(device=dev, contact="anode", equation="ElectronContinuityEquation")
        jh = ds.get_contact_current(device=dev, contact="anode", equation="HoleContinuityEquation")
        volts.append(float(v))
        amps.append(abs(je + jh))  # 1-D device: current per cm^2
    # Shockley ideal diode (short or long base, whichever applies) for comparison
    Wn = Wp = L / 2
    Dn, Dp = vt * mu_n, vt * mu_p
    Ln, Lp = math.sqrt(Dn * tau), math.sqrt(Dp * tau)
    # effective length = min(diffusion length, neutral width) (crude short/long-base interpolation)
    js = Q * n_i**2 * (Dn / (na * min(Ln, Wp)) + Dp / (nd * min(Lp, Wn)))
    V = np.array(volts)
    J_ideal = js * (np.exp(V / vt) - 1)
    J = np.array(amps)
    # ideality factor from the last two decades
    m = (V > 0.35) & (V < 0.65)
    n_ideal = float(1.0 / (vt * np.polyfit(V[m], np.log(J[m]), 1)[0])) if m.sum() >= 2 else float("nan")
    ds.delete_device(device=dev)
    ds.delete_mesh(mesh="dio")
    return {"V": V, "J": J, "J_ideal": J_ideal, "Js_ideal": js, "n_ideality": n_ideal,
            "params": {"Na": na, "Nd": nd, "mu_n": mu_n, "mu_p": mu_p, "n_i": n_i, "tau": tau}}


# ---------------------------------------------------------------- MOS capacitor
# --8<-- [start:moscap]
def mos_cv(na=3e17, tox_nm=2.0, eps_ox=3.9, vmin=-2.0, vmax=2.0, dv=0.05, tsi_nm=300.0):
    """Gate/SiO2/p-Si MOS capacitor, quasi-static C-V. Returns dict with Vg, C (F/cm^2)."""
    ds, sp, CreateNodeModel, CreateSolution = _import_devsim()
    dev = "moscap"
    tox, tsi = tox_nm * 1e-7, tsi_nm * 1e-7
    with quiet():
        ds.create_1d_mesh(mesh="mos")
        ds.add_1d_mesh_line(mesh="mos", pos=-tox, ps=tox / 10, tag="gate")
        ds.add_1d_mesh_line(mesh="mos", pos=0.0, ps=0.02e-7, tag="itf")
        ds.add_1d_mesh_line(mesh="mos", pos=tsi, ps=tsi / 20, tag="body")
        ds.add_1d_contact(mesh="mos", name="gate", tag="gate", material="metal")
        ds.add_1d_contact(mesh="mos", name="body", tag="body", material="metal")
        ds.add_1d_interface(mesh="mos", name="ox_si", tag="itf")
        ds.add_1d_region(mesh="mos", material="Ox", region="ox", tag1="gate", tag2="itf")
        ds.add_1d_region(mesh="mos", material="Si", region="si", tag1="itf", tag2="body")
        ds.finalize_mesh(mesh="mos")
        ds.create_device(mesh="mos", device=dev)
        # oxide
        ds.set_parameter(device=dev, region="ox", name="Permittivity", value=eps_ox * EPS0)
        ds.set_parameter(device=dev, region="ox", name="ElectronCharge", value=Q)
        sp.CreateOxidePotentialOnly(dev, "ox", "log_damp")
        ds.set_parameter(device=dev, name=sp.GetContactBiasName("gate"), value=0.0)
        sp.CreateOxideContact(dev, "ox", "gate")
        # silicon (equilibrium carriers: quasi-static C-V)
        sp.SetSiliconParameters(dev, "si", 300.0)
        CreateNodeModel(dev, "si", "Acceptors", f"{na:g}")
        CreateNodeModel(dev, "si", "Donors", "0.0")
        CreateNodeModel(dev, "si", "NetDoping", "Donors-Acceptors")
        sp.CreateSiliconPotentialOnly(dev, "si")
        ds.set_parameter(device=dev, name=sp.GetContactBiasName("body"), value=0.0)
        sp.CreateSiliconPotentialOnlyContact(dev, "si", "body")
        sp.CreateSiliconOxideInterface(dev, "ox_si")
        ds.solve(type="dc", absolute_error=1.0, relative_error=1e-12, maximum_iterations=60)

    def gate_charge(vg):
        with quiet():
            ds.set_parameter(device=dev, name=sp.GetContactBiasName("gate"), value=float(vg))
            ds.solve(type="dc", absolute_error=1.0, relative_error=1e-12, maximum_iterations=60)
        return ds.get_contact_charge(device=dev, contact="gate", equation="PotentialEquation")

    # ramp from 0 to the ends in small steps (Newton robustness), sweeping up
    for v in np.arange(0.0, vmin - 1e-9, -0.1):
        gate_charge(v)
    vgs = np.round(np.arange(vmin, vmax + 1e-9, dv), 6)
    qg = np.array([gate_charge(v) for v in vgs])
    c = np.gradient(qg, vgs)  # F/cm^2
    cox = eps_ox * EPS0 / tox
    ds.delete_device(device=dev)
    ds.delete_mesh(mesh="mos")
    # analytic reference points
    vt_th = KB * 300 / Q
    ni = 1e10
    phib = vt_th * math.log(na / ni)
    eps_si = 11.7 * EPS0
    wdmax = math.sqrt(2 * eps_si * 2 * phib / (Q * na))
    cmin_analytic = 1 / (1 / cox + wdmax / eps_si)  # high-frequency-like minimum (depletion limit)
    return {"Vg": vgs, "Qg": qg, "C": c, "Cox": cox, "phiB": phib, "Wdmax_cm": wdmax,
            "Cdep_min_analytic": cmin_analytic, "params": {"Na": na, "tox_nm": tox_nm, "eps_ox": eps_ox}}
# --8<-- [end:moscap]


def main(argv=None):
    from acd.eda import run_dir
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    out = Path(a.out) if a.out else run_dir("week02")
    out.mkdir(parents=True, exist_ok=True)

    d = pn_diode()
    with open(out / "devsim_diode_iv.csv", "w") as f:
        f.write("v_V,j_A_per_cm2,j_ideal_A_per_cm2\n")
        for v, j, ji in zip(d["V"], d["J"], d["J_ideal"]):
            f.write(f"{v:.3f},{j:.6e},{ji:.6e}\n")
    i06 = int(np.argmin(abs(d["V"] - 0.6)))
    print(f"[devsim] pn diode Na=Nd=1e17: J(0.6 V) = {d['J'][i06]:.3e} A/cm^2 "
          f"(ideal Shockley {d['J_ideal'][i06]:.3e}), ideality n = {d['n_ideality']:.3f}")

    m = mos_cv()
    with open(out / "devsim_moscap_cv.csv", "w") as f:
        f.write("vg_V,qg_C_per_cm2,c_F_per_cm2\n")
        for v, qq, cc in zip(m["Vg"], m["Qg"], m["C"]):
            f.write(f"{v:.3f},{qq:.6e},{cc:.6e}\n")
    cmin = float(m["C"].min())
    vmin_at = float(m["Vg"][np.argmin(m["C"])])
    print(f"[devsim] MOS-C (QS) Na=3e17, tox=2 nm: Cox = {m['Cox']*1e6:.3f} uF/cm^2, "
          f"C(-2V)/Cox = {m['C'][0]/m['Cox']:.3f}, C(+2V)/Cox = {m['C'][-1]/m['Cox']:.3f}, "
          f"Cmin/Cox = {cmin/m['Cox']:.3f} at Vg = {vmin_at:.2f} V "
          f"(depletion-limit analytic {m['Cdep_min_analytic']/m['Cox']:.3f})")

    summary = {
        "diode": {"J_0p6V_A_per_cm2": float(d["J"][i06]), "J_ideal_0p6V": float(d["J_ideal"][i06]),
                  "ideality": d["n_ideality"], **d["params"]},
        "moscap": {"Cox_F_per_cm2": m["Cox"], "C_acc_over_Cox": float(m["C"][0] / m["Cox"]),
                   "C_inv_over_Cox": float(m["C"][-1] / m["Cox"]), "Cmin_over_Cox": cmin / m["Cox"],
                   "Vg_at_Cmin": vmin_at, "Cdep_min_analytic_over_Cox": m["Cdep_min_analytic"] / m["Cox"],
                   **m["params"]},
    }
    (out / "devsim_summary.json").write_text(json.dumps(summary, indent=2))
    try:
        import w2_plots as plots
        plots.devsim_figs(d, m, out)
    except Exception as e:  # plotting is optional for the numerical result
        print(f"[devsim] plotting skipped: {e}")
    return summary


if __name__ == "__main__":
    main()
