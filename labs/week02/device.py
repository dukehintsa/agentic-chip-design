"""Week 2, part (c): quasi-2-D compact-physics model of a GAA nanosheet n-FET.

This is NOT a full 2-D drift-diffusion or NEGF simulation. It chains four simple, inspectable pieces,
each of which you can check by hand:

1. 2-D electrostatics (Laplace in the gate-length x thickness plane, sparse finite differences) for a
   fully depleted double-gate slice: gives the gate and drain coupling of the source barrier
   (alpha_G, alpha_D) -> subthreshold degradation factor n_sc = 1/alpha_G, DIBL = alpha_D/alpha_G and
   V_t roll-off. In subthreshold the undoped channel has negligible charge, so Laplace is the right
   equation there (this is exactly the logic of the scale-length theory).
2. Gate charge vs V_G from the self-consistent 1-D Poisson-Schroedinger solver (ps1d.py): quantum
   confinement, finite inversion-layer capacitance and the threshold shift come from here.
3. Interface traps: C_it = q D_it adds to the depletion side -> slope factor m_it = 1 + C_it / C_ox.
4. Transport: Lundstrom's top-of-barrier scattering model,
       I/W = q N_s v_T T (1 - e^{-u}) / ((2 - T) + T e^{-u}),   u = q V_DS / kT,
   with v_T = sqrt(2 kT / (pi m_t)) (non-degenerate unidirectional thermal velocity, m_t from Week 1),
   transmission T = lambda / (lambda + l), mean free path lambda = 2 mu kT/(q v_T), and the critical
   length l shrinking from L_g (V_DS -> 0, recovers drift-diffusion) to a 'kT layer' at high V_DS.
   Source/drain series resistance is included by a monotone bisection solve.

Monte-Carlo variability: random dopant fluctuation (Pelgrom-style, from the residual doping), line-edge
roughness (gate-length samples -> 2-D roll-off), sheet-thickness variation (-> quantum V_t shift) and
metal-gate work-function granularity.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np
from functools import lru_cache

from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve

import ps1d

Q = 1.602176634e-19
KB_EV = 8.617333262e-5
M0 = 9.1093837e-31
KB = 1.380649e-23


# ------------------------------------------------------------------ 1. 2-D Laplace
# --8<-- [start:laplace]
def laplace_2d(lg: float, t_si: float, eot: float, vg: float, vd: float, vbi: float = 0.56,
               eps_si: float = 11.7, eps_ox: float = 3.9, lsd: float = 6.0, h: float = 0.25):
    """Potential in a double-gate slice (x along channel, y across the sheet).

    Domain: Si from y=0..t_si with oxide of thickness EOT (eps_ox) above and below, x from -lsd to lg+lsd.
    Gates (Dirichlet V_G') on the outer oxide faces for 0 <= x <= lg; source/drain n+ regions are Dirichlet
    (V_bi and V_bi + V_D) at the far x ends of the Si; other boundaries Neumann. vg is the *effective*
    gate potential (V_G - V_FB referenced to mid-gap). Returns (x, y, psi[ny, nx]).
    """
    x = np.arange(-lsd, lg + lsd + 1e-9, h)
    y = np.arange(-eot, t_si + eot + 1e-9, h / 2)
    nx, ny = len(x), len(y)
    eps = np.where((y[:, None] >= -1e-9) & (y[:, None] <= t_si + 1e-9), eps_si, eps_ox) * np.ones((1, nx))
    N = nx * ny
    rows, cols, vals = [], [], []
    b = np.zeros(N)
    gate = (x >= 0) & (x <= lg)
    in_si = (y >= -1e-9) & (y <= t_si + 1e-9)
    for j in range(ny):
        for i in range(nx):
            k = j * nx + i
            if (j == 0 or j == ny - 1) and gate[i]:          # gate contact (Dirichlet)
                rows.append(k); cols.append(k); vals.append(1.0)
                b[k] = vg
                continue
            if (i == 0 or i == nx - 1) and in_si[j]:         # source / drain (Dirichlet)
                rows.append(k); cols.append(k); vals.append(1.0)
                b[k] = vbi if i == 0 else vbi + vd
                continue
            diag = 0.0                                       # div(eps grad psi) = 0, Neumann elsewhere
            for (jj, ii, d) in ((j, i - 1, h), (j, i + 1, h), (j - 1, i, h / 2), (j + 1, i, h / 2)):
                if 0 <= jj < ny and 0 <= ii < nx:
                    w = 0.5 * (eps[j, i] + eps[jj, ii]) / d ** 2
                    rows.append(k); cols.append(jj * nx + ii); vals.append(w)
                    diag -= w
            rows.append(k); cols.append(k); vals.append(diag if diag != 0 else 1.0)
    A = coo_matrix((vals, (rows, cols)), shape=(N, N))
    psi = spsolve(A.tocsr(), b).reshape(ny, nx)
    return x, y, psi


def barrier(lg, t_si, eot, vg, vd, **kw) -> float:
    """Height of the electron barrier: minimum potential along the sheet centre (the leakiest path in a DG)."""
    x, y, psi = laplace_2d(lg, t_si, eot, vg, vd, **kw)
    jc = int(np.argmin(np.abs(y - t_si / 2)))
    m = (x >= 0) & (x <= lg)
    return float(psi[jc, m].min())
# --8<-- [end:laplace]


def electrostatic_coefficients(lg: float, t_si: float, eot: float, eps_si: float = 11.7) -> dict:
    """alpha_G, alpha_D, roll-off of the barrier relative to a long channel. All dimensionless/V."""
    return dict(_electrostatic_coefficients(float(lg), float(t_si), float(eot), float(eps_si)))


@lru_cache(maxsize=128)
def _electrostatic_coefficients(lg, t_si, eot, eps_si):
    vg0, vd0 = -0.3, 0.05                    # subthreshold reference bias (effective gate potential)
    b00 = barrier(lg, t_si, eot, vg0, vd0, eps_si=eps_si)
    bg = barrier(lg, t_si, eot, vg0 + 0.1, vd0, eps_si=eps_si)
    bd = barrier(lg, t_si, eot, vg0, vd0 + 0.65, eps_si=eps_si)
    lam = float(np.sqrt(eps_si * t_si * eot / (2 * 3.9)))
    long = barrier(lg + 30 * lam, t_si, eot, vg0, vd0, eps_si=eps_si)   # L >> lambda: no 2-D effects
    ag = (bg - b00) / 0.1
    ad = (bd - b00) / 0.65
    return {"alpha_G": ag, "alpha_D": ad, "n_sc": 1.0 / ag, "dibl_V_per_V": ad / ag,
            "rolloff_V": (b00 - long) / ag,                    # equivalent V_t lowering at V_D = 50 mV
            "lambda_dg_nm": lam}


# ------------------------------------------------------------------ device definition
@dataclass
class Nanosheet:
    lg: float = 16.0            # gate length [nm]
    w: float = 30.0             # sheet width [nm]
    t_si: float = 5.0           # sheet thickness [nm]
    mu: float = 250.0           # effective low-field mobility [cm^2/Vs]
    rsd: float = 60.0           # source = drain series resistance [Ohm um] (per um of W_eff)
    dit: float = 0.0            # interface-trap density [cm^-2 eV^-1] (each Si/oxide interface)
    vdd: float = 0.7
    phi_m: float = 4.50         # gate work function [eV]
    cf_fF_per_um: float = 0.20  # fringe/overlap capacitance per um W_eff (both sides) [fF/um]
    stack: dict = field(default_factory=dict)  # extra ps1d.Stack keywords

    @property
    def w_eff_um(self) -> float:
        """GAA effective width (perimeter) of one sheet [um]."""
        return 2 * (self.w + self.t_si) * 1e-3


class CompactNS:
    """Pre-computes the electrostatics, then evaluates Id(Vg, Vd) and Cgg(Vg) quickly."""

    def __init__(self, dev: Nanosheet, vg_table=None):
        self.d = dev
        self.st = ps1d.Stack(t_si=dev.t_si, phi_m=dev.phi_m, **dev.stack)
        si = self.st.si
        self.kT = KB_EV * self.st.temp
        self.vg_tab = np.arange(-0.3, 1.201, 0.01) if vg_table is None else vg_table
        res = ps1d.PoissonSchroedinger(self.st, quantum=True).sweep(self.vg_tab)
        self.ns_tab = np.array([r["ns_cm2"] for r in res])     # electrons per cm^2 of sheet (both faces)
        self.log_ns = np.log(np.maximum(self.ns_tab, 1e-30))
        self.vt_1d = ps1d.vt_from_ns(self.vg_tab, self.ns_tab, 1e11)
        self.ec = electrostatic_coefficients(dev.lg, dev.t_si, self.st.eot, si["eps_si"])
        cox = self.st.cox_per_gate
        self.m_it = 1.0 + Q * dev.dit / cox
        self.n_tot = self.ec["n_sc"] * self.m_it
        self.v_t = np.sqrt(2 * KB * self.st.temp / (np.pi * si["m_t"] * M0)) * 100   # cm/s
        self.mfp_nm = 2 * dev.mu * self.kT / self.v_t * 1e7                         # nm

    # -- top-of-barrier sheet density (electrons per cm^2 of sheet footprint, both faces)
    def ns_top(self, vg, vd):
        vg = np.asarray(vg, float)
        x = vg - self.vt_1d + self.ec["rolloff_V"] + self.ec["dibl_V_per_V"] * (vd - 0.05)
        s = 2 * self.kT
        n = self.n_tot
        # subthreshold (x<0): gate efficiency 1/n ; strong inversion (x>0): full 1-D charge control
        g = x / n + (1 - 1 / n) * s * np.logaddexp(0.0, x / s)
        return np.exp(np.interp(self.vt_1d + g, self.vg_tab, self.log_ns))

# --8<-- [start:transport]
    def transmission(self, vd):
        l_crit = self.d.lg * (self.kT / (self.kT + np.maximum(vd, 0.0))) ** 0.75
        return self.mfp_nm / (self.mfp_nm + l_crit)

    def id_intrinsic(self, vg, vd):
        """Current per um of W_eff [A/um]. Ns is per cm^2 of sheet footprint (both faces), W_eff counts both faces."""
        ns_per_face = self.ns_top(vg, vd) / 2.0                 # electrons per cm^2 of gated surface
        u = np.maximum(vd, 0.0) / self.kT
        T = self.transmission(vd)
        j = Q * ns_per_face * self.v_t * T * (1 - np.exp(-u)) / ((2 - T) + T * np.exp(-u))  # A/cm
        return j * 1e-4                                         # A/um
# --8<-- [end:transport]

    def id(self, vg, vd, iters=60):
        vg, vd = np.broadcast_arrays(np.asarray(vg, float), np.asarray(vd, float))
        rs = self.d.rsd
        hi = self.id_intrinsic(vg, vd)
        lo = np.zeros_like(hi)
        for _ in range(iters):
            mid = 0.5 * (lo + hi)
            f = mid - self.id_intrinsic(vg - mid * rs, vd - 2 * mid * rs)
            hi = np.where(f > 0, mid, hi)
            lo = np.where(f > 0, lo, mid)
        return 0.5 * (lo + hi)

    def cgg(self, vg):
        """Gate capacitance per um of W_eff at V_D = 0 [fF/um]: intrinsic (from Poisson-Schroedinger) + fringe."""
        c_area = ps1d.cv_from_ns(self.vg_tab, self.ns_tab) / 2  # F/cm^2 per gated face
        c_area = c_area / self.m_it if self.d.dit else c_area   # traps add a series-like depletion term
        c_int = np.interp(vg, self.vg_tab, c_area) * (self.d.lg * 1e-7) * 1e-4 * 1e15   # fF per um width
        return c_int + self.d.cf_fF_per_um


# ------------------------------------------------------------------ extraction
def extract(vg, id_lin, id_sat, vd_lin=0.05, vd_sat=0.7, i_cc=1e-7):
    """Textbook extraction: constant-current Vt (I = i_cc A/um), SS, DIBL, Ion, Ioff (at Vg=0)."""
    def vt_cc(i):
        return float(np.interp(np.log(i_cc), np.log(i), vg))
    vtl, vts = vt_cc(id_lin), vt_cc(id_sat)
    lg = np.log10(id_sat)
    sub = id_sat < i_cc / 10                                   # at least a decade below the Vt criterion
    ss = 1e3 / np.max(np.gradient(lg, vg)[sub]) if sub.sum() >= 2 else float("nan")
    ion = float(np.interp(vd_sat, vg, id_sat))
    ioff = float(np.interp(0.0, vg, id_sat))
    return {"vt_lin_V": vtl, "vt_sat_V": vts, "ss_mV_dec": float(ss),
            "dibl_mV_V": 1e3 * (vtl - vts) / (vd_sat - vd_lin), "ion_A_per_um": ion,
            "ioff_A_per_um": ioff, "ion_ioff": ion / ioff}


# ------------------------------------------------------------------ variability
def monte_carlo(dev: Nanosheet, n: int = 300, sigma_ler_nm: float = 0.6, sigma_tsi_nm: float = 0.25,
                n_a_rdf: float | None = None, seed: int = 7, grain_nm: float = 5.0,
                wf_levels=(4.60, 4.40), wf_prob: float = 0.6):
    """Vt variability from LER (gate length), sheet thickness, RDF and metal-gate work-function
    granularity (WFV). Returns dict of samples (V).

    WFV: the gate area is tiled by ~A_gate/grain^2 grains, each with work function wf_levels[0] with
    probability wf_prob, else wf_levels[1] (TiN-like (200)/(111) orientations). Vt follows the mean."""
    rng = np.random.default_rng(seed)
    st = ps1d.Stack(t_si=dev.t_si, **dev.stack)
    eot = st.eot
    # sensitivities by finite differences of the physical models (cheaper than re-running everything)
    roll = lambda L: electrostatic_coefficients(L, dev.t_si, eot, st.si["eps_si"])["rolloff_V"]  # noqa: E731
    dL = 1.0
    dvt_dL = -(roll(dev.lg + dL) - roll(dev.lg - dL)) / (2 * dL)   # V/nm (positive: longer -> higher Vt)
    vgs = np.arange(0.0, 0.8, 0.01)
    vt_t = []
    for t in (dev.t_si - 0.5, dev.t_si + 0.5):
        r = ps1d.PoissonSchroedinger(ps1d.Stack(t_si=t, **dev.stack)).sweep(vgs)
        vt_t.append(ps1d.vt_from_ns(vgs, np.array([x["ns_cm2"] for x in r])))
    dvt_dt = (vt_t[1] - vt_t[0]) / 1.0                             # V/nm (negative)
    # RDF: dopants in the sheet volume, Poisson count; Delta Q spread over both gates
    na = st.n_a if n_a_rdf is None else n_a_rdf
    vol_cm3 = dev.lg * dev.w * dev.t_si * 1e-21
    mean_n = na * vol_cm3
    area_cm2 = dev.lg * 1e-7 * 2 * (dev.w + dev.t_si) * 1e-7
    cox = st.cox_per_gate
    n_dop = rng.poisson(mean_n, n)
    dvt_rdf = Q * (n_dop - mean_n) / (cox * area_cm2)
    # LER: correlation length ~ 20 nm, effective gate-length variation averages over W
    corr = 20.0
    sig_L = sigma_ler_nm * np.sqrt(min(1.0, corr / dev.w)) * np.sqrt(2)  # two edges
    dvt_ler = dvt_dL * rng.normal(0, sig_L, n)
    dvt_tsi = dvt_dt * rng.normal(0, sigma_tsi_nm, n)
    n_grains = max(1, int(round(dev.lg * 2 * (dev.w + dev.t_si) / grain_nm ** 2)))
    k = rng.binomial(n_grains, wf_prob, n)
    phi = (k * wf_levels[0] + (n_grains - k) * wf_levels[1]) / n_grains
    dvt_wfv = phi - phi.mean()
    tot = dvt_rdf + dvt_ler + dvt_tsi + dvt_wfv
    return {"dvt_rdf": dvt_rdf, "dvt_ler": dvt_ler, "dvt_tsi": dvt_tsi, "dvt_wfv": dvt_wfv, "dvt_total": tot,
            "n_grains": n_grains,
            "dvt_dL_mV_per_nm": 1e3 * dvt_dL, "dvt_dtsi_mV_per_nm": 1e3 * dvt_dt, "mean_dopants": mean_n,
            "sigma_mV": {k: float(1e3 * np.std(v)) for k, v in
                         (("rdf", dvt_rdf), ("ler", dvt_ler), ("tsi", dvt_tsi), ("wfv", dvt_wfv),
                          ("total", tot))}}


def pelgrom_rdf(dev: Nanosheet, n_a: float, widths_nm, lengths_nm=None, n: int = 2000, seed: int = 11):
    """sigma(Vt) from RDF for a set of device areas -> demonstrates sigma ~ A_vt / sqrt(W L)."""
    rng = np.random.default_rng(seed)
    st = ps1d.Stack(t_si=dev.t_si, **dev.stack)
    cox = st.cox_per_gate
    rows = []
    lengths_nm = lengths_nm or [dev.lg] * len(widths_nm)
    for w, L in zip(widths_nm, lengths_nm):
        mean_n = n_a * L * w * dev.t_si * 1e-21
        area = L * 1e-7 * 2 * (w + dev.t_si) * 1e-7
        s = np.std(Q * (rng.poisson(mean_n, n) - mean_n) / (cox * area))
        rows.append({"w_nm": w, "l_nm": L, "inv_sqrt_area_um": 1.0 / np.sqrt(L * 1e-3 * 2 * (w + dev.t_si) * 1e-3),
                     "sigma_vt_mV": 1e3 * float(s)})
    return rows
