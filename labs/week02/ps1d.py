"""Week 2, part (a): self-consistent 1-D Poisson-Schroedinger solver for a nanosheet cross-section.

Structure along x (perpendicular to the sheet), symmetric double gate:

    gate | high-k + interfacial oxide | Si sheet (t_si) | interfacial oxide + high-k | gate

Physics included
  * Poisson with position-dependent permittivity (finite differences, nm / eV / V units).
  * Effective-mass Schroedinger equation in the Si only (hard-wall barriers at Si/oxide), solved for the
    (100) Si valleys:  2 'unprimed' valleys (quantisation mass m_l, in-plane DOS mass m_t)
                       4 'primed'   valleys (quantisation mass m_t, DOS mass sqrt(m_l m_t)).
  * 2-D Fermi-Dirac occupation of each subband: n_2D = g_v m_d kT/(pi hbar^2) ln(1 + exp((E_F-E_i)/kT)).
  * Predictor-corrector (Trellakis et al., J. Appl. Phys. 81, 7880 (1997)) outer loop for stability.
  * A classical (Boltzmann, 3-D DOS) mode for comparison.

Not included (state this to students): holes (n-channel, undoped sheet, V_G >= 0), wavefunction penetration
into the oxide, non-parabolicity, strain, exchange-correlation, image charge, gate depletion.

Parameters for Si (m_l, m_t, eps) are read from runs/week01/si_params.json when present (the course's
device thread); otherwise textbook defaults are used. Units: x in nm, energies in eV, potentials in V,
densities in nm^-3 (volume) or nm^-2 (sheet), converted to cm^-2 for reporting.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.linalg import eigh_tridiagonal
from scipy.sparse import diags
from scipy.sparse.linalg import spsolve

HBAR2_2M0 = 0.0380998212     # hbar^2 / (2 m0)  [eV nm^2]
Q_EPS0 = 18.0951             # q / eps0         [V nm]
KB_EV = 8.617333262e-5       # [eV/K]
DOS2D_M0 = 1.0 / (np.pi * 2 * HBAR2_2M0)   # m0/(pi hbar^2) [1/(eV nm^2)] (spin included)

REPO = Path(__file__).resolve().parents[2]


def load_si_params(path: Path | None = None) -> dict:
    """Si parameters from the Week 1 DFT lab if available, else textbook values. Always says which."""
    d = {"m_l": 0.916, "m_t": 0.191, "eps_si": 11.7, "Eg": 1.12, "chi": 4.05, "source": "textbook defaults"}
    p = Path(path) if path else REPO / "runs" / "week01" / "si_params.json"
    if p.exists():
        try:
            w1 = json.loads(p.read_text())
            d.update(m_l=float(w1["m_e_l"]), m_t=float(w1["m_e_t"]), eps_si=float(w1.get("eps", 11.7)),
                     Eg=float(w1.get("Eg_corrected_eV", 1.12)), chi=float(w1.get("chi_eV", 4.05)),
                     source=f"Week 1 DFT ({p.name})")
        except (KeyError, ValueError, json.JSONDecodeError):
            pass
    return d


@dataclass
class Stack:
    t_si: float = 5.0             # Si sheet thickness [nm]
    t_il: float = 0.6             # SiO2 interfacial layer [nm]
    t_hk: float = 1.5             # HfO2 [nm]
    eps_il: float = 3.9
    eps_hk: float = 20.0
    phi_m: float = 4.50           # gate work function [eV]  (TiN-like, near mid-gap for an n-FET)
    n_a: float = 1e15             # residual channel acceptor doping [cm^-3]
    temp: float = 300.0
    dx: float = 0.05              # grid spacing [nm]
    si: dict = field(default_factory=load_si_params)

    @property
    def eot(self) -> float:
        return self.t_il + self.t_hk * 3.9 / self.eps_hk

    @property
    def cox_per_gate(self) -> float:
        """Oxide capacitance per gate [F/cm^2]."""
        return 3.9 * 8.8541878128e-14 / (self.eot * 1e-7)

    def grid(self):
        tox = self.t_il + self.t_hk
        L = 2 * tox + self.t_si
        n = int(round(L / self.dx)) + 1
        x = np.linspace(0, L, n)
        eps = np.empty(n)
        for i, xi in enumerate(x):
            d = min(xi, L - xi)                          # distance from the nearest gate
            if d < self.t_hk - 1e-9:
                eps[i] = self.eps_hk
            elif d < tox - 1e-9:
                eps[i] = self.eps_il
            else:
                eps[i] = self.si["eps_si"]
        si_mask = (x > tox + 1e-9) & (x < L - tox - 1e-9)   # interior Si nodes (hard wall at the faces)
        return x, eps, si_mask


def valleys(si: dict):
    """(degeneracy, quantisation mass, in-plane DOS mass) for (100) Si."""
    ml, mt = si["m_l"], si["m_t"]
    return [(2, ml, mt), (4, mt, float(np.sqrt(ml * mt)))]


def schroedinger(ec_si: np.ndarray, dx: float, mz: float, nstates: int = 6):
    """Lowest eigenpairs of -hbar^2/(2 mz) d2/dx2 + Ec(x) with hard walls. Returns (E [eV], |psi|^2 [1/nm])."""
    t = HBAR2_2M0 / (mz * dx * dx)
    d = ec_si + 2 * t
    e = -t * np.ones(len(ec_si) - 1)
    k = min(nstates, len(ec_si))
    w, v = eigh_tridiagonal(d, e, select="i", select_range=(0, k - 1))
    return w, (v.T ** 2) / dx                                  # normalised: sum |psi|^2 dx = 1


class PoissonSchroedinger:
    def __init__(self, stack: Stack, quantum: bool = True, nstates: int = 6):
        self.s = stack
        self.quantum = quantum
        self.nstates = nstates
        self.x, self.eps, self.si = stack.grid()
        self.kT = KB_EV * stack.temp
        # conduction-band offset at psi = 0:  Ec - E_F = phi_m - chi  when V_G = 0 (flat band)
        self.ec0 = stack.phi_m - stack.si["chi"]
        self.na = stack.n_a * 1e-21                            # cm^-3 -> nm^-3
        mdos = 6 ** (2 / 3) * (stack.si["m_l"] * stack.si["m_t"] ** 2) ** (1 / 3)
        # effective density of states Nc [nm^-3] for the classical mode
        self.nc = 2 * (mdos * self.kT / (4 * np.pi * HBAR2_2M0)) ** 1.5
        self._build_laplacian()
        self.psi = None

    def _build_laplacian(self):
        n, dx = len(self.x), self.s.dx
        eh = 0.5 * (self.eps[1:] + self.eps[:-1])             # permittivity at half nodes
        main = np.zeros(n)
        main[1:-1] = -(eh[:-1] + eh[1:]) / dx ** 2
        lo = np.zeros(n - 1)
        up = np.zeros(n - 1)
        lo[:-1] = eh[:-1] / dx ** 2
        up[1:] = eh[1:] / dx ** 2
        main[0] = main[-1] = 1.0                               # Dirichlet rows (gates)
        self.A = diags([lo, main, up], [-1, 0, 1], format="csr")

    # electron density for a given potential profile
# --8<-- [start:solve]
    def density(self, psi):
        ec = self.ec0 - psi                                    # Ec(x) - E_F  [eV]
        n = np.zeros_like(psi)
        sub = []
        if self.quantum:
            ec_si = ec[self.si]
            for g, mz, md in valleys(self.s.si):
                E, w2 = schroedinger(ec_si, self.s.dx, mz, self.nstates)
                occ = g * md * DOS2D_M0 * self.kT * np.logaddexp(0.0, -E / self.kT)   # nm^-2 per subband
                n[self.si] += (occ[:, None] * w2).sum(0)
                sub.append((g, mz, E, occ))
        else:
            n[self.si] = self.nc * np.exp(np.clip(-ec[self.si] / self.kT, -200, 60))
        return n, sub

    def solve(self, vg: float, tol: float = 1e-7, max_outer: int = 200):
        """Self-consistent solution at gate voltage vg (both gates tied). Returns a result dict."""
        n_nodes = len(self.x)
        psi = np.zeros(n_nodes) if self.psi is None else self.psi.copy()
        psi[0] = psi[-1] = vg
        rhs_scale = Q_EPS0
        for outer in range(max_outer):
            n_old, _ = self.density(psi)
            psi_k = psi.copy()
            # inner Newton: div(eps grad psi) = q/eps0 * (n_old*exp((psi-psi_k)/kT) + Na)
            for _ in range(50):
                nn = n_old * np.exp(np.clip((psi - psi_k) / self.kT, -50, 50))
                F = self.A @ psi - rhs_scale * (nn + self.na * self.si)
                F[0] = psi[0] - vg
                F[-1] = psi[-1] - vg
                J = self.A - diags(rhs_scale * nn / self.kT * np.r_[0, np.ones(n_nodes - 2), 0], 0)
                dpsi = spsolve(J.tocsc(), -F)
                dpsi = np.clip(dpsi, -0.2, 0.2)
                psi += dpsi
                if np.max(np.abs(dpsi)) < 1e-10:
                    break
            if np.max(np.abs(psi - psi_k)) < tol:
                break
        else:
            raise RuntimeError(f"Poisson-Schroedinger did not converge at Vg={vg}")
        self.psi = psi
        n, sub = self.density(psi)
        ns = np.trapezoid(n, self.x)                               # nm^-2
        tox = self.s.t_il + self.s.t_hk
        half = self.x <= self.x[-1] / 2                        # symmetric: centroid from the nearer interface
        nh = np.trapezoid(n[half], self.x[half])
        xc = np.trapezoid(n[half] * self.x[half], self.x[half]) / max(nh, 1e-30)
        out = {"vg": vg, "ns_cm2": ns * 1e14, "psi": psi, "n_cm3": n * 1e21, "outer_iters": outer + 1,
               "centroid_nm": min(abs(xc - tox), 1e9) if ns > 0 else float("nan")}
        if self.quantum:
            ec = self.ec0 - psi
            out["E_unprimed"] = sub[0][2]                      # Ei - E_F  [eV]
            out["E_primed"] = sub[1][2]
            out["occ_unprimed_cm2"] = sub[0][3] * 1e14
            out["occ_primed_cm2"] = sub[1][3] * 1e14
            out["ec_min"] = float(ec[self.si].min())
        return out
# --8<-- [end:solve]

    def sweep(self, vgs):
        self.psi = None
        res = [self.solve(float(v)) for v in vgs]
        return res


def vt_from_ns(vgs, ns_cm2, n_crit=1e11) -> float:
    """Constant-charge threshold: V_G where the sheet density reaches n_crit (log interpolation)."""
    ln = np.log(np.maximum(ns_cm2, 1e-30))
    return float(np.interp(np.log(n_crit), ln, vgs))


def cv_from_ns(vgs, ns_cm2):
    """Total gate capacitance of the double-gate sheet per unit sheet area [F/cm^2]: C = q dNs/dVg."""
    return 1.602176634e-19 * np.gradient(ns_cm2, vgs)


def vt_vs_thickness(t_list, vgs, n_crit=1e11, **stack_kw):
    """Quantum and classical constant-charge V_t for several sheet thicknesses."""
    rows = []
    for t in t_list:
        st = Stack(t_si=t, **stack_kw)
        q = PoissonSchroedinger(st, quantum=True).sweep(vgs)
        c = PoissonSchroedinger(st, quantum=False).sweep(vgs)
        vq = vt_from_ns(vgs, np.array([r["ns_cm2"] for r in q]), n_crit)
        vc = vt_from_ns(vgs, np.array([r["ns_cm2"] for r in c]), n_crit)
        e1 = float(q[0]["E_unprimed"][0] - q[0]["ec_min"])     # confinement energy of lowest subband
        rows.append({"t_si_nm": t, "vt_qm": vq, "vt_cl": vc, "dvt_qm_mV": 1e3 * (vq - vc),
                     "E1_confinement_eV": e1,
                     "E1_hardwall_eV": HBAR2_2M0 * np.pi ** 2 / (st.si["m_l"] * t ** 2)})
    return rows
