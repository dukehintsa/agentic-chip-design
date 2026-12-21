"""Week 1 lab: periodic Kohn-Sham DFT of bulk silicon with PySCF (fully offline).

What it does (default settings, ~4-6 min on 4 CPU threads):
  1. E(a) scan of diamond Si (LDA, GTH pseudopotential, gth-dzvp Gaussian basis, 4x4x4 k-mesh)
     -> equilibrium lattice constant a0 and bulk modulus B0 (Birch-Murnaghan fit).
  2. SCF at the experimental a = 5.431 A on a 4x4x4 k-mesh (symmetry-reduced to 8 k-points).
  3. Non-self-consistent band energies along L-Gamma-X, on an 8x8x8 irreducible mesh (DOS) and on
     small stencils around the band extrema (effective masses).
  4. Writes runs/week01/si_params.json, CSVs and PNG figures (also copied to docs/assets/week01/).

Everything here is a *teaching-scale* calculation. A Gaussian double-zeta basis and a 4x4x4
k-mesh are not converged to research standards; the JSON records the settings and the
tutorial compares every number with experiment.

Usage:
    python si_dft.py                 # full lab
    python si_dft.py --fast          # ~1 min smoke run (coarser everything, numbers are worse)
    python si_dft.py --xc pbe        # PBE instead of LDA (GTH-PBE pseudopotential)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))

HARTREE_EV = 27.211386245988
BOHR_A = 0.529177210903
A_EXP = 5.431          # Si lattice constant at 300 K [A]
EG_EXP = 1.12          # Si indirect gap at 300 K [eV] (1.17 eV at 0 K)
EPS_LIT = 11.7         # Si static dielectric constant (literature)

# High-symmetry points of the fcc Brillouin zone in Cartesian units of 2*pi/a
KPOINTS = {"G": (0.0, 0.0, 0.0), "X": (0.0, 1.0, 0.0), "L": (0.5, 0.5, 0.5),
           "W": (0.5, 1.0, 0.0), "K": (0.75, 0.75, 0.0)}


# ------------------------------------------------------------------ cell / SCF
def si_cell(a: float = A_EXP, basis: str = "gth-dzvp", xc: str = "lda", symmetry: bool = True,
            verbose: int = 0):
    """Two-atom fcc primitive cell of diamond Si (lengths in Angstrom)."""
    from pyscf.pbc import gto
    cell = gto.Cell()
    cell.atom = [["Si", [0.0, 0.0, 0.0]], ["Si", [a / 4, a / 4, a / 4]]]
    cell.a = np.array([[0, a / 2, a / 2], [a / 2, 0, a / 2], [a / 2, a / 2, 0]])
    cell.unit = "A"
    cell.basis = basis
    cell.pseudo = "gth-pbe" if xc.lower() == "pbe" else "gth-pade"   # gth-pade = LDA-consistent
    cell.verbose = verbose
    if symmetry:
        cell.space_group_symmetry = True
        cell.symmorphic = False
    cell.build()
    return cell


# --8<-- [start:scf]
def run_scf(cell, nk: int, xc: str = "lda", dm0=None, conv_tol: float = 1e-8):
    """Symmetry-adapted KRKS with Gaussian density fitting. Returns (mf, kpts_object)."""
    from pyscf.pbc import dft
    kp = cell.make_kpts([nk] * 3, space_group_symmetry=True, time_reversal_symmetry=True)
    mf = dft.KRKS(cell, kp).density_fit()
    mf.xc = xc
    mf.conv_tol = conv_tol
    mf.kernel(dm0)
    if not mf.converged:
        raise RuntimeError(f"SCF did not converge (a={cell.lattice_vectors()[0,1]*2*BOHR_A:.3f} A)")
    return mf, kp


def band_energies(mf, kp, cell, kpts_abs, xc: str = "lda"):
    """Kohn-Sham eigenvalues (eV) at arbitrary k-points (absolute, 1/Bohr) from a converged density.

    The SCF used a symmetry-reduced k-set + density fitting. For extra k-points we unfold the orbitals
    to the full mesh and let a plain FFT-based KRKS object build the potential once and diagonalise
    H(k) at every requested k. This is the 'non-self-consistent (NSCF) band calculation' of plane-wave codes.
    """
    from pyscf.pbc import dft
    kfull = kp.kpts                         # full-BZ k-points of the SCF mesh
    nscf = dft.KRKS(cell, kfull)
    nscf.xc = xc
    nscf.mo_coeff = kp.transform_mo_coeff(mf.mo_coeff)
    nscf.mo_occ = kp.transform_mo_occ(mf.mo_occ)
    e, _ = nscf.get_bands(np.asarray(kpts_abs))
    return np.array(e) * HARTREE_EV
# --8<-- [end:scf]


def to_abs(cell, kcart_2pi_a: np.ndarray, a: float) -> np.ndarray:
    """Cartesian k in units of 2*pi/a  ->  absolute k in 1/Bohr (what PySCF expects)."""
    return np.asarray(kcart_2pi_a, float) * (2 * np.pi / (a / BOHR_A))


# ------------------------------------------------------------------ analysis helpers
def kpath(labels=("L", "G", "X"), n_per_segment: int = 20):
    """Straight-line path through high-symmetry points. Returns (k_cart [2pi/a], x distance, tick x)."""
    pts = [np.array(KPOINTS[s]) for s in labels]
    ks, xs, ticks, x0 = [], [], [0.0], 0.0
    for i in range(len(pts) - 1):
        p, q = pts[i], pts[i + 1]
        seg = np.linalg.norm(q - p)
        for j in range(n_per_segment + (1 if i == len(pts) - 2 else 0)):
            t = j / n_per_segment
            ks.append(p + t * (q - p))
            xs.append(x0 + t * seg)
        x0 += seg
        ticks.append(x0)
    return np.array(ks), np.array(xs), np.array(ticks)


# --8<-- [start:mass]
def parabolic_mass(dk_bohr: np.ndarray, e_ev: np.ndarray) -> float:
    """Fit E = E0 + b*dk + c*dk^2 and return m*/m0 = hbar^2/(2c) in atomic units (sign kept).

    dk in 1/Bohr, E in eV. In Hartree atomic units hbar = m0 = 1, so m*/m0 = 1/(2c) with c in Ha*Bohr^2.
    Positive for an electron-like (upward) band, negative for a hole-like band.
    """
    c = np.polyfit(np.asarray(dk_bohr), np.asarray(e_ev) / HARTREE_EV, 2)[0]
    return float(1.0 / (2.0 * c))
# --8<-- [end:mass]


def birch_murnaghan_fit(a_list, e_list):
    """3rd-order Birch-Murnaghan E(V) fit. a in A, E in Ha (per primitive cell). Returns a0 [A], B0 [GPa], E0."""
    from scipy.optimize import curve_fit
    V = np.asarray(a_list) ** 3 / 4.0                      # fcc primitive-cell volume [A^3]
    E = np.asarray(e_list) * HARTREE_EV                     # eV

    def bm(v, e0, v0, b0, bp):
        x = (v0 / v) ** (2.0 / 3.0)
        return e0 + 9 * v0 * b0 / 16 * ((x - 1) ** 3 * bp + (x - 1) ** 2 * (6 - 4 * x))

    c2 = np.polyfit(V, E, 2)
    v0 = -c2[1] / (2 * c2[0])
    if len(V) < 5 or c2[0] <= 0:                           # too few points for BM: parabola in V
        v0 = float(np.clip(v0, V.min() * 0.8, V.max() * 1.2)) if c2[0] > 0 else float(V[np.argmin(E)])
        a0 = (4 * v0) ** (1 / 3)
        return float(a0), float(max(2 * c2[0], 0) * v0 * 160.21766), float(np.polyval(c2, v0))
    p0 = [E.min(), v0, 2 * c2[0] * v0, 4.0]
    popt, _ = curve_fit(bm, V, E, p0=p0, maxfev=20000)
    e0, v0, b0, bp = popt
    a0 = (4 * v0) ** (1 / 3)
    return float(a0), float(b0 * 160.21766), float(e0)     # eV/A^3 -> GPa


def gaussian_dos(eigs_ev: np.ndarray, weights: np.ndarray, grid: np.ndarray, sigma: float = 0.2):
    """DOS (states/eV/cell, both spins) from band energies on a weighted k-set."""
    w = np.asarray(weights) / np.sum(weights)
    dos = np.zeros_like(grid)
    for ek, wk in zip(eigs_ev, w):
        for e in ek:
            dos += wk * np.exp(-0.5 * ((grid - e) / sigma) ** 2)
    return 2.0 * dos / (sigma * np.sqrt(2 * np.pi))


def scissor(eg_dft: float, eg_target: float = EG_EXP) -> dict:
    """Rigid conduction-band shift that maps the DFT gap onto a reference gap."""
    return {"Eg_corrected_eV": eg_target, "scissor_shift_eV": eg_target - eg_dft}


def penn_eps(n_valence_per_A3: float, penn_gap_ev: float) -> float:
    """Penn model eps_inf ~ 1 + (hbar*omega_p / E_Penn)^2  (rough, order-of-magnitude)."""
    hbar, me, e, eps0 = 1.054571817e-34, 9.1093837e-31, 1.602176634e-19, 8.8541878128e-12
    n = n_valence_per_A3 * 1e30
    wp = np.sqrt(n * e**2 / (eps0 * me))
    return float(1 + (hbar * wp / e / penn_gap_ev) ** 2)


def dos_mass_e(ml: float, mt: float, valleys: int = 6) -> float:
    return float(valleys ** (2 / 3) * (ml * mt * mt) ** (1 / 3))


def cond_mass_e(ml: float, mt: float) -> float:
    return float(3.0 / (1.0 / ml + 2.0 / mt))


# ------------------------------------------------------------------ main lab
def main(argv=None):
    from acd.eda import run_dir
    ap = argparse.ArgumentParser(description="Week 1: Si band structure with PySCF")
    ap.add_argument("--xc", default="lda", choices=["lda", "pbe"])
    ap.add_argument("--basis", default="gth-dzvp")
    ap.add_argument("--nk", type=int, default=4, help="SCF k-mesh n x n x n for the band calculation")
    ap.add_argument("--nk-scan", type=int, default=4, help="k-mesh for the E(a) scan")
    ap.add_argument("--nk-dos", type=int, default=8, help="mesh for the DOS (irreducible points only)")
    ap.add_argument("--fast", action="store_true", help="smoke-test settings (~1 min)")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)
    if a.fast:
        a.nk, a.nk_scan, a.nk_dos = 2, 2, 4
    # --fast and --out runs never overwrite the published figures (see si_plots._publish)
    out = Path(a.out) if a.out else (run_dir("week01", "fast") if a.fast else run_dir("week01"))
    out.mkdir(parents=True, exist_ok=True)
    t_start = time.time()
    log = []

    def say(msg):
        print(msg, flush=True)
        log.append(msg)

    say(f"[w1] PySCF periodic DFT: xc={a.xc} basis={a.basis} pseudo={'gth-pbe' if a.xc=='pbe' else 'gth-pade'} "
        f"OMP_NUM_THREADS={os.environ.get('OMP_NUM_THREADS','unset')}")

    # ---- 1. E(a) scan
    a_scan = [5.36, 5.42, 5.48, 5.54, 5.60]          # brackets the gth-dzvp minimum (~5.53 A)
    if a.fast:
        a_scan = [5.33, 5.43, 5.53]
    e_scan, dm = [], None
    for aa in a_scan:
        t0 = time.time()
        cell = si_cell(aa, a.basis, a.xc)
        mf, _ = run_scf(cell, a.nk_scan, a.xc, dm0=dm, conv_tol=1e-9)
        dm = mf.make_rdm1()
        e_scan.append(float(mf.e_tot))
        say(f"[w1] scan a = {aa:.3f} A   E = {mf.e_tot:.6f} Ha/cell   ({time.time()-t0:.0f} s)")
    a0, b0, _ = birch_murnaghan_fit(a_scan, e_scan)
    say(f"[w1] Birch-Murnaghan: a0 = {a0:.3f} A (exp 5.431), B0 = {b0:.0f} GPa (exp ~98)")

    # ---- 2. SCF at experimental lattice constant
    t0 = time.time()
    cell = si_cell(A_EXP, a.basis, a.xc)
    mf, kp = run_scf(cell, a.nk, a.xc)
    say(f"[w1] SCF at a = {A_EXP} A, {a.nk}x{a.nk}x{a.nk} mesh ({kp.nkpts_ibz} irreducible k): "
        f"E = {mf.e_tot:.6f} Ha ({time.time()-t0:.0f} s)")

    # ---- 3. collect every k-point we need, one NSCF call
    kc_path, xpath, ticks = kpath(("L", "G", "X"), n_per_segment=8 if a.fast else 20)
    kp_dos = cell.make_kpts([a.nk_dos] * 3, space_group_symmetry=True, time_reversal_symmetry=True)
    k_dos_abs, w_dos = kp_dos.kpts_ibz, kp_dos.weights_ibz
    # coarse CBM location along Gamma-X from the path; refine with stencils
    n_path = len(kc_path)
    t0 = time.time()
    e_path = band_energies(mf, kp, cell, to_abs(cell, kc_path, A_EXP), a.xc)
    nocc = cell.nelectron // 2
    gx = np.array([np.linalg.norm(k) if (abs(k[0]) < 1e-9 and abs(k[2]) < 1e-9) else -1 for k in kc_path])
    on_gx = gx >= 0
    i_cbm_path = np.where(on_gx)[0][np.argmin(e_path[on_gx, nocc])]
    # refine CBM along Delta with a parabola through the 3 nearest path points
    j = np.clip(i_cbm_path, 1, n_path - 2)
    k3 = gx[j - 1:j + 2]
    c = np.polyfit(k3, e_path[j - 1:j + 2, nocc], 2)
    kmin = float(np.clip(-c[1] / (2 * c[0]), 0.5, 1.0))           # in 2pi/a along [010]
    h = 0.03                                                       # stencil step [2pi/a]
    st = np.arange(-2, 3) * h
    k_cb_l = np.array([[0, kmin + s, 0] for s in st])              # longitudinal (along Delta)
    k_cb_t = np.array([[s, kmin, 0] for s in st])                  # transverse
    k_vb_100 = np.array([[0, abs(s), 0] for s in st])              # around Gamma along [100]
    k_vb_111 = np.array([[abs(s), abs(s), abs(s)] for s in st]) / np.sqrt(3)
    extra = np.vstack([k_cb_l, k_cb_t, k_vb_100, k_vb_111])
    e_extra = band_energies(mf, kp, cell, to_abs(cell, extra, A_EXP), a.xc)
    e_dos = band_energies(mf, kp, cell, k_dos_abs, a.xc)
    say(f"[w1] NSCF bands at {n_path + len(extra) + len(k_dos_abs)} k-points ({time.time()-t0:.0f} s)")

    # ---- band edges, gaps
    vbm = float(e_path[:, nocc - 1].max())
    e_cb_l = e_extra[0:5, nocc]
    cbm = float(min(e_cb_l.min(), e_path[:, nocc].min()))
    i_g = int(np.argmin(np.linalg.norm(kc_path, axis=1)))
    i_x = int(np.argmin(np.linalg.norm(kc_path - np.array(KPOINTS["X"]), axis=1)))
    i_l = 0
    eg_ind = cbm - vbm
    eg_dir_g = float(e_path[i_g, nocc] - e_path[i_g, nocc - 1])
    say(f"[w1] VBM at Gamma; CBM along Gamma-X at k = {kmin:.2f} (2pi/a)  (exp ~0.85)")
    say(f"[w1] indirect gap Eg = {eg_ind:.3f} eV   direct gap at Gamma = {eg_dir_g:.3f} eV   "
        f"(exp 1.12 / 3.4 eV)")
    say(f"[w1] X1c - VBM = {e_path[i_x, nocc]-vbm:.3f} eV,  L1c - VBM = {e_path[i_l, nocc]-vbm:.3f} eV")

    # ---- effective masses (atomic units: k in 1/Bohr)
    dk = st * 2 * np.pi / (A_EXP / BOHR_A)
    ml = parabolic_mass(dk, e_extra[0:5, nocc])
    mt = parabolic_mass(dk, e_extra[5:10, nocc])
    # valence bands at Gamma are 3-fold degenerate (no spin-orbit): nocc-1 = top (heavy), nocc-3 = light
    vb100 = e_extra[10:15]
    vb111 = e_extra[15:20]
    m_hh100 = -parabolic_mass(dk, vb100[:, nocc - 1])
    m_lh100 = -parabolic_mass(dk, vb100[:, nocc - 3])
    m_hh111 = -parabolic_mass(dk, vb111[:, nocc - 1])
    m_lh111 = -parabolic_mass(dk, vb111[:, nocc - 3])
    m_hh = (m_hh100 + m_hh111) / 2
    m_lh = (m_lh100 + m_lh111) / 2
    m_h_dos = float((m_hh ** 1.5 + m_lh ** 1.5) ** (2 / 3))
    say(f"[w1] electron: m_l = {ml:.3f}, m_t = {mt:.3f}  (exp 0.916 / 0.191);  "
        f"m_dos = {dos_mass_e(ml, mt):.3f} (exp 1.08), m_cond = {cond_mass_e(ml, mt):.3f} (exp 0.26)")
    say(f"[w1] holes: m_hh[100] = {m_hh100:.3f}, m_hh[111] = {m_hh111:.3f}, m_lh[100] = {m_lh100:.3f}, "
        f"m_lh[111] = {m_lh111:.3f};  m_h,dos ~ {m_h_dos:.3f} (exp ~0.55 at 4 K, 0.81 at 300 K)")

    # ---- DOS
    grid = np.linspace(vbm - 13, vbm + 8, 1200)
    dos = gaussian_dos(e_dos - vbm, w_dos, grid - vbm, sigma=0.25)
    nval = 32 / (A_EXP ** 3)        # valence electrons per A^3 (8 atoms x 4 e per cubic cell)
    eps_penn = penn_eps(nval, 4.8)

    sc = scissor(eg_ind)
    params = {
        "material": "Si (diamond)",
        "method": {"code": "PySCF pbc", "xc": a.xc.upper(), "basis": a.basis,
                   "pseudo": "gth-pbe" if a.xc == "pbe" else "gth-pade", "kmesh_scf": [a.nk] * 3,
                   "kmesh_scan": [a.nk_scan] * 3, "kmesh_dos": [a.nk_dos] * 3, "density_fitting": "GDF",
                   "fast_mode": bool(a.fast)},
        "lattice_constant_A": round(a0, 4),
        "lattice_constant_exp_A": A_EXP,
        "bulk_modulus_GPa": round(b0, 1),
        "bands_computed_at_a_A": A_EXP,
        "Eg_dft_eV": round(eg_ind, 4),
        "Eg_direct_Gamma_dft_eV": round(eg_dir_g, 4),
        "Eg_exp_eV": EG_EXP,
        "Eg_corrected_eV": sc["Eg_corrected_eV"],
        "scissor_shift_eV": round(sc["scissor_shift_eV"], 4),
        "Eg_correction_note": ("Scissor operator: conduction bands rigidly shifted so the indirect gap equals the "
                               "experimental 1.12 eV (300 K). Justification: LDA/PBE underestimate gaps by a "
                               "nearly k-independent amount in sp semiconductors; HSE06 (~1.2 eV) or GW (~1.1-1.2 eV) "
                               "would give this without empirical input."),
        "k_cbm_2pi_over_a": round(kmin, 3),
        "m_e_l": round(ml, 4), "m_e_t": round(mt, 4),
        "m_e_dos": round(dos_mass_e(ml, mt), 4), "m_e_cond": round(cond_mass_e(ml, mt), 4),
        "m_e_star": round(cond_mass_e(ml, mt), 4),
        "m_e_star_note": "conductivity mass 3/(1/ml+2/mt); use m_e_t (~0.19) for (100) confinement quantization",
        "m_hh_100": round(m_hh100, 4), "m_hh_111": round(m_hh111, 4),
        "m_lh_100": round(m_lh100, 4), "m_lh_111": round(m_lh111, 4),
        "m_h_star": round(m_h_dos, 4),
        "m_h_star_note": "parabolic DOS mass (m_hh^1.5+m_lh^1.5)^(2/3), direction-averaged, no spin-orbit",
        "eps": EPS_LIT,
        "eps_source": "literature static dielectric constant of Si (NOT computed here)",
        "eps_penn_estimate": round(eps_penn, 2),
        "eps_penn_note": "Penn model 1+(hbar*wp/E_P)^2 with DFT-free inputs: 4 valence e per atom (32 per cubic cell), E_P=4.8 eV",
        "chi_eV": 4.05, "chi_source": "literature electron affinity of Si (needs a slab calculation; exercise)",
        "runtime_s": round(time.time() - t_start, 1),
    }
    (out / "si_params.json").write_text(json.dumps(params, indent=2))
    np.savetxt(out / "si_bands_LGX.csv",
               np.column_stack([xpath, e_path - vbm]), delimiter=",",
               header="k_dist_2pi_over_a," + ",".join(f"band{i}_eV" for i in range(e_path.shape[1])),
               comments="")
    np.savetxt(out / "si_dos.csv", np.column_stack([grid - vbm, dos]), delimiter=",",
               header="E_minus_VBM_eV,dos_states_per_eV_per_cell", comments="")
    np.savetxt(out / "si_mass_stencils.csv",
               np.column_stack([dk, e_extra[0:5, nocc] - vbm, e_extra[5:10, nocc] - vbm,
                                e_extra[10:15, nocc - 1] - vbm, e_extra[10:15, nocc - 3] - vbm,
                                e_extra[15:20, nocc - 1] - vbm, e_extra[15:20, nocc - 3] - vbm]),
               delimiter=",", comments="",
               header="dk_per_bohr,cb_long_eV,cb_trans_eV,hh100_eV,lh100_eV,hh111_eV,lh111_eV")
    np.savetxt(out / "si_eos.csv", np.column_stack([a_scan, e_scan]), delimiter=",",
               header="a_A,E_Ha_per_cell", comments="")
    try:
        import si_plots as plots
        plots.week01_figs(out, xpath, ticks, e_path - vbm, nocc, grid - vbm, dos, a_scan, e_scan, a0,
                          dk, e_extra - vbm, nocc, eg_ind, sc["scissor_shift_eV"])
    except Exception as e:
        say(f"[w1] plotting failed: {e!r}")
        raise
    say(f"[w1] wrote {out/'si_params.json'}  total runtime {time.time()-t_start:.0f} s")
    (out / "si_dft.log").write_text("\n".join(log) + "\n")
    return params


if __name__ == "__main__":
    main()
