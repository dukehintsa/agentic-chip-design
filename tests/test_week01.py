"""Week 1 smoke tests: DFT post-processing helpers + a tiny PySCF periodic SCF (< ~30 s total)."""
import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week01"


def _load():
    saved = sys.modules.pop("si_dft", None)
    sys.path.insert(0, str(LAB))
    try:
        mod = importlib.import_module("si_dft")
    finally:
        sys.path.remove(str(LAB))
        sys.modules.pop("si_dft", None)
        if saved is not None:
            sys.modules["si_dft"] = saved
    return mod


sd = _load()
HA = sd.HARTREE_EV


def test_kpath_endpoints_and_ticks():
    k, x, ticks = sd.kpath(("L", "G", "X"), n_per_segment=10)
    assert np.allclose(k[0], [0.5, 0.5, 0.5]) and np.allclose(k[-1], [0, 1, 0])
    assert len(k) == 21 and len(ticks) == 3
    assert ticks[1] == pytest.approx(np.sqrt(3) / 2) and ticks[2] == pytest.approx(np.sqrt(3) / 2 + 1)
    assert np.all(np.diff(x) > 0)


@pytest.mark.parametrize("m", [0.19, 0.92, -0.29])
def test_parabolic_mass_recovers_mass(m):
    dk = np.linspace(-0.05, 0.05, 5)              # 1/bohr
    e = 0.3 + dk ** 2 / (2 * m) * HA + 0.01 * dk   # eV, with a small linear term
    assert sd.parabolic_mass(dk, e) == pytest.approx(m, rel=1e-6)


def test_birch_murnaghan_fit_on_synthetic_eos():
    a0, b0 = 5.40, 95.0                            # A, GPa
    v0 = a0 ** 3 / 4
    b_ev = b0 / 160.21766
    a = np.array([5.30, 5.36, 5.42, 5.48, 5.54])
    v = a ** 3 / 4
    x = (v0 / v) ** (2 / 3)
    e_ev = -200 + 9 * v0 * b_ev / 16 * ((x - 1) ** 3 * 4.2 + (x - 1) ** 2 * (6 - 4 * x))
    fa0, fb0, _ = sd.birch_murnaghan_fit(a, e_ev / HA)
    assert fa0 == pytest.approx(a0, abs=1e-3)
    assert fb0 == pytest.approx(b0, rel=0.01)


def test_dos_integrates_to_number_of_states():
    eig = np.array([[-5.0, -1.0, 2.0], [-4.0, -0.5, 2.5]])
    grid = np.linspace(-12, 10, 4000)
    dos = sd.gaussian_dos(eig, [1, 3], grid, sigma=0.2)
    assert np.trapezoid(dos, grid) == pytest.approx(2 * 3, rel=1e-3)   # 3 bands x 2 spins


def test_scissor_and_mass_combinations():
    s = sd.scissor(0.45)
    assert s["scissor_shift_eV"] == pytest.approx(0.67) and s["Eg_corrected_eV"] == 1.12
    assert sd.dos_mass_e(0.916, 0.191) == pytest.approx(1.06, abs=0.02)
    assert sd.cond_mass_e(0.916, 0.191) == pytest.approx(0.26, abs=0.01)
    assert 8 < sd.penn_eps(32 / 5.431 ** 3, 4.8) < 16


def test_tiny_periodic_scf():
    """Minimal-basis Si at the Gamma point only: checks PySCF + GTH data are present (offline)."""
    pytest.importorskip("pyscf")
    from pyscf.pbc import dft
    cell = sd.si_cell(5.431, basis="gth-szv", symmetry=False)
    mf = dft.RKS(cell)
    mf.xc = "lda"
    e = mf.kernel()
    assert mf.converged
    assert -8.0 < e < -6.0                          # Ha per 2-atom cell (valence only, Gamma-only)
    assert cell.nelectron == 8


def test_si_params_json_schema_if_present():
    p = REPO / "runs" / "week01" / "si_params.json"
    if not p.exists():
        pytest.skip("run labs/week01/run_all.sh first")
    d = json.loads(p.read_text())
    for k in ("Eg_dft_eV", "Eg_corrected_eV", "m_e_l", "m_e_t", "m_e_star", "m_h_star", "eps",
              "lattice_constant_A"):
        assert k in d
    assert 0.0 < d["Eg_dft_eV"] < 1.12 < d["Eg_dft_eV"] + d["scissor_shift_eV"] + 1e-6
    assert 0.5 < d["m_e_l"] < 1.5 and 0.1 < d["m_e_t"] < 0.4
