"""Week 9 part (a): a fast, calibrated GAA nanosheet n-FET model for design-space search.

Two fidelities of the *same* device (W = 30 nm sheet, V_DD = 0.7 V, R_sd = 60 Ohm um):

* **low fidelity (this file, ~5 ms/eval)**: scale-length electrostatics + quantum-confinement V_t
  shift + Lundstrom-style injection velocity, fed into the Week 3 MIT virtual-source model
  (`labs/week03/vsmodel.py`). Nine knobs are calibrated against the high-fidelity model.
* **high fidelity (Week 2, ~4-5 s/eval)**: `labs/week02/device.py` (2-D Laplace electrostatics +
  1-D Poisson-Schroedinger charge + top-of-barrier transport). Used for calibration and to
  *verify* the final designs, exactly like DFT/TCAD would be used in a real multi-fidelity loop.

Both share two model inputs that are assumptions of this lab (disclosed in the tutorial):
  mobility vs sheet thickness  mu(t) = 1 / (1/mu0 + 1/(mu_tf (t/4 nm)^6))   (thickness-fluctuation
  scattering, Uchida et al. IEDM 2002 scaling), and a one-exponential gate-tunnelling leakage
  J_g = 10 A/cm^2 * 10^-((EOT - 0.6 nm)/0.1 nm) at |V| = 0.7 V that is added to I_off.

Design vector (all floats): lg_nm, t_si_nm, eot_nm, phi_m_eV.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "labs" / "week03"))
import vsmodel as vs  # noqa: E402

HBAR, M0, Q, KB = 1.054571817e-34, 9.1093837e-31, 1.602176634e-19, 1.380649e-23
EPS0 = 8.8541878128e-14  # F/cm
VDD, W_NM, RSD, TEMP = 0.7, 30.0, 60.0, 300.0
MU0, MU_TF = 300.0, 600.0          # cm^2/Vs: phonon/Coulomb-limited, thickness-fluctuation at 4 nm
ICC = 1e-7                         # constant-current Vt criterion [A/um], same as Week 2

# --8<-- [start:space]
SPACE = {                          # name: (low, high, unit)
    "lg_nm": (10.0, 24.0, "nm"),
    "t_si_nm": (3.0, 8.0, "nm"),
    "eot_nm": (0.6, 1.2, "nm"),
    "phi_m_eV": (4.35, 4.75, "eV"),
}
NAMES = list(SPACE)
SPEC = {                           # constraints at VDD = 0.7 V; objective: maximise Ion
    "ioff_max_A_per_um": 1e-10,    # 100 pA/um (channel + gate leakage)
    "ss_max_mV_dec": 68.0,
    "dibl_max_mV_V": 60.0,
}
# --8<-- [end:space]


def si_params() -> dict:
    """Effective masses from the Week 1 DFT lab if present, else textbook (as in Week 2)."""
    d = {"m_l": 0.916, "m_t": 0.191, "eps_si": 11.7, "source": "textbook"}
    p = REPO / "runs" / "week01" / "si_params.json"
    if p.exists():
        try:
            w1 = json.loads(p.read_text())
            d.update(m_l=float(w1["m_e_l"]), m_t=float(w1["m_e_t"]), source="week01 DFT")
        except (KeyError, ValueError, json.JSONDecodeError):
            pass
    return d


SI = si_params()


@dataclass
class Calib:
    """Knobs of the low-fidelity model, fitted to the Week 2 model by w9_calibrate.py."""
    K: float = 4.05        # phi_m -> Vt offset (~ chi_Si) [V]
    c_q: float = 1.0       # multiplier on the ground-state confinement energy
    c_lam: float = 2.2     # SCE e-folding length = c_lam * lambda_DG
    a_n: float = 1.0       # n = 1 + a_n * s
    d0: float = 0.035      # Vd-dependent (non-electrostatic) DIBL floor [V/V]
    a_d: float = 0.4       # DIBL = d0 + a_d * s
    a_r: float = 0.8       # Vt roll-off = a_r * s  [V]
    f_d: float = 0.34      # inversion 'dark space' = f_d * t_si
    c_l: float = 0.25      # critical (kT) length = c_l * Lg


CALIB_FILE = HERE / "data" / "calibration.json"


def load_calib(path: Path | None = None) -> Calib:
    p = Path(path) if path else CALIB_FILE
    if p.exists():
        d = json.loads(p.read_text())
        return Calib(**{k: float(v) for k, v in d["calib"].items() if k in Calib.__dataclass_fields__})
    return Calib()


def mobility(t_si_nm: float) -> float:
    return 1.0 / (1.0 / MU0 + 1.0 / (MU_TF * (t_si_nm / 4.0) ** 6))


def gate_leak(eot_nm: float, lg_nm: float) -> float:
    """Off-state gate tunnelling current per um of width [A/um] (toy single-exponential law)."""
    j = 10.0 * 10 ** (-(eot_nm - 0.6) / 0.1)           # A/cm^2
    return j * (lg_nm * 1e-7) * 1e-4


def check_params(x: dict) -> dict:
    """Validate and clip a design dict; raises ValueError with an actionable message."""
    missing = [k for k in NAMES if k not in x]
    if missing:
        raise ValueError(f"missing {missing}; need all of {NAMES}")
    out = {}
    for k in NAMES:
        lo, hi, u = SPACE[k]
        v = float(x[k])
        if not np.isfinite(v):
            raise ValueError(f"{k} is not finite")
        if v < lo - 1e-9 or v > hi + 1e-9:
            raise ValueError(f"{k}={v} outside [{lo}, {hi}] {u}")
        out[k] = v
    return out


# --8<-- [start:vsparams]
def vs_params(x: dict, c: Calib) -> "vs.VSParams":
    """Physics -> compact-model parameters (the 'TCAD-to-SPICE' bridge of Weeks 2-3, in closed form)."""
    lg, t, eot, phi = x["lg_nm"], x["t_si_nm"], x["eot_nm"], x["phi_m_eV"]
    lam = np.sqrt(SI["eps_si"] * t * eot / (2 * 3.9))                 # DG natural length [nm]
    s = np.exp(-lg / (c.c_lam * lam))                                 # short-channel factor
    e1 = c.c_q * (HBAR * np.pi) ** 2 / (2 * SI["m_l"] * M0 * (t * 1e-9) ** 2) / Q   # eV
    vt0 = phi - c.K + e1 - c.a_r * s
    cinv = 1.0 / (eot * 1e-7 / (3.9 * EPS0) + c.f_d * t * 1e-7 / (SI["eps_si"] * EPS0))
    mu = mobility(t)
    kT = KB * TEMP
    v_t = np.sqrt(2 * kT / (np.pi * SI["m_t"] * M0)) * 100            # cm/s
    mfp = 2 * mu * (kT / Q) / v_t * 1e7                               # nm
    vx0 = v_t * mfp / (mfp + 2 * c.c_l * lg)                          # ballistic-ratio injection velocity
    return vs.VSParams(vt0=vt0, n=1 + c.a_n * s, delta=c.d0 + c.a_d * s, vx0=vx0, mu=mu, rs=RSD,
                       cinv=cinv, lg=lg, temp=TEMP)
# --8<-- [end:vsparams]


VSParams = vs.VSParams
VG = np.round(np.arange(0.0, VDD + 1e-9, 0.01), 4)


def fom(vg, id_lin, id_sat, vd_lin=0.05, vd_sat=VDD, icc=ICC) -> dict:
    """Same definitions as labs/week02/device.extract: Vt_cc at icc, max-slope SS, DIBL, Ion, Ioff."""
    vt = lambda i: float(np.interp(np.log(icc), np.log(i), vg))  # noqa: E731
    vtl, vts = vt(id_lin), vt(id_sat)
    lg = np.log10(id_sat)
    sub = id_sat < icc / 10
    if sub.sum() < 3:                      # Vt below the sweep: use the first points (flagged by Ioff anyway)
        sub = np.arange(vg.size) < 3
    ss = 1e3 / np.max(np.gradient(lg, vg)[sub]) if sub.sum() >= 2 else float("nan")
    return {"vt_lin_V": vtl, "vt_sat_V": vts, "ss_mV_dec": float(ss),
            "dibl_mV_V": 1e3 * (vtl - vts) / (vd_sat - vd_lin),
            "ion_A_per_um": float(id_sat[-1]), "ioff_ch_A_per_um": float(id_sat[0])}


def finish(m: dict, x: dict) -> dict:
    """Add gate leakage, the spec check and a scalar score."""
    ig = gate_leak(x["eot_nm"], x["lg_nm"])
    m["ig_A_per_um"] = ig
    m["ioff_A_per_um"] = m["ioff_ch_A_per_um"] + ig
    m["ion_uA_per_um"] = 1e6 * m["ion_A_per_um"]
    v = violations(m)
    m["violations"] = v
    m["feasible"] = not any(val > 0 for val in v.values())
    m["score"] = score(m)
    return m


# --8<-- [start:objective]
def violations(m: dict) -> dict:
    """Normalised constraint violations (<= 0 means satisfied)."""
    return {"ioff": float(np.log10(m["ioff_A_per_um"] / SPEC["ioff_max_A_per_um"])),   # decades
            "ss": float((m["ss_mV_dec"] - SPEC["ss_max_mV_dec"]) / 5.0),                # per 5 mV/dec
            "dibl": float((m["dibl_mV_V"] - SPEC["dibl_max_mV_V"]) / 20.0)}             # per 20 mV/V


def score(m: dict) -> float:
    """Penalised objective (to maximise): Ion in uA/um minus 300 uA/um per unit violation."""
    pen = sum(max(0.0, v) for v in m["violations"].values())
    return float(m["ion_uA_per_um"] - 300.0 * pen)
# --8<-- [end:objective]


def simulate(x: dict, calib: Calib | None = None) -> dict:
    """Low-fidelity evaluation (~5 ms). Returns figures of merit + spec check."""
    x = check_params(x)
    p = vs_params(x, calib or CAL)
    m = fom(VG, vs.vs_current(VG, 0.05, p), vs.vs_current(VG, VDD, p))
    return finish(m, x)


def simulate_hifi(x: dict) -> dict:
    """High-fidelity evaluation with the Week 2 quasi-2-D model (~4-5 s). Same mobility law and gate leakage."""
    x = check_params(x)
    sys.path.insert(0, str(REPO / "labs" / "week02"))
    import device  # noqa: E402  (Week 2)
    dev = device.Nanosheet(lg=x["lg_nm"], w=W_NM, t_si=x["t_si_nm"], mu=mobility(x["t_si_nm"]),
                           rsd=RSD, vdd=VDD, phi_m=x["phi_m_eV"],
                           stack={"t_il": 0.5, "t_hk": (x["eot_nm"] - 0.5) * 20.0 / 3.9})
    md = device.CompactNS(dev)
    m = fom(VG, md.id(VG, 0.05), md.id(VG, VDD))
    return finish(m, x)


def have_week02() -> bool:
    return (REPO / "labs" / "week02" / "device.py").exists()


CAL = load_calib()


def to_unit(x: dict) -> np.ndarray:
    return np.array([(x[k] - SPACE[k][0]) / (SPACE[k][1] - SPACE[k][0]) for k in NAMES])


def from_unit(u) -> dict:
    u = np.clip(np.asarray(u, float), 0, 1)
    return {k: float(SPACE[k][0] + ui * (SPACE[k][1] - SPACE[k][0])) for k, ui in zip(NAMES, u)}


NOMINAL = {"lg_nm": 16.0, "t_si_nm": 5.0, "eot_nm": 0.8925, "phi_m_eV": 4.5}

if __name__ == "__main__":
    print(json.dumps({"calib": asdict(CAL), "si": SI, "nominal": simulate(NOMINAL)}, indent=1, default=float))
