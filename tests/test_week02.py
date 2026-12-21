"""Week 2 smoke tests: Poisson-Schroedinger solver, 2-D electrostatics, compact nanosheet model, DEVSIM."""
import importlib
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week02"
_LOCAL = ("ps1d", "device", "devsim_tcad", "w2_plots")


def _load():
    saved = {k: sys.modules.pop(k) for k in _LOCAL if k in sys.modules}
    sys.path.insert(0, str(LAB))
    try:
        mods = {k: importlib.import_module(k) for k in ("ps1d", "device", "devsim_tcad")}
    finally:
        sys.path.remove(str(LAB))
        for k in _LOCAL:
            sys.modules.pop(k, None)
        sys.modules.update(saved)
    return mods


M = _load()
ps1d, dev, dts = M["ps1d"], M["device"], M["devsim_tcad"]
SI = {"m_l": 0.916, "m_t": 0.191, "eps_si": 11.7, "Eg": 1.12, "chi": 4.05, "source": "test"}


def test_schroedinger_infinite_well():
    t, dx = 5.0, 0.02
    n = int(round(t / dx)) - 1
    e, w2 = ps1d.schroedinger(np.zeros(n), dx, 0.916, 3)
    e1 = ps1d.HBAR2_2M0 * np.pi ** 2 / (0.916 * t ** 2)
    assert e[0] == pytest.approx(e1, rel=2e-3)
    assert e[1] == pytest.approx(4 * e1, rel=5e-3)
    assert np.sum(w2[0]) * dx == pytest.approx(1.0, rel=1e-9)


def test_poisson_schroedinger_physics():
    st = ps1d.Stack(t_si=5.0, si=SI)
    vgs = np.round(np.arange(0.0, 0.81, 0.05), 3)
    q = ps1d.PoissonSchroedinger(st, quantum=True).sweep(vgs)
    c = ps1d.PoissonSchroedinger(st, quantum=False).sweep(vgs)
    ns_q = np.array([r["ns_cm2"] for r in q])
    ns_c = np.array([r["ns_cm2"] for r in c])
    assert np.all(np.diff(ns_q) > 0)
    # near-flat band: lowest subband sits E1 above the band edge
    e1 = q[0]["E_unprimed"][0] - q[0]["ec_min"]
    assert e1 == pytest.approx(ps1d.HBAR2_2M0 * np.pi ** 2 / (0.916 * 25), rel=0.05)
    # quantum: less charge, centroid further from the interface, C below Cox
    assert ns_q[-1] < ns_c[-1]
    assert q[-1]["centroid_nm"] > c[-1]["centroid_nm"] + 0.3
    cq = ps1d.cv_from_ns(vgs, ns_q) / 2
    assert 0.5 < cq[-1] / st.cox_per_gate < 0.9
    # subthreshold slope of an ideal double gate ~ 60 mV/dec
    ss = 1e3 * 0.05 / np.log10(ns_q[2] / ns_q[1])
    assert 58 < ss < 64


def test_vt_shift_grows_for_thinner_sheets():
    rows = ps1d.vt_vs_thickness([3.0, 6.0], np.round(np.arange(0.0, 0.7, 0.01), 3), si=SI)
    assert rows[0]["dvt_qm_mV"] > rows[1]["dvt_qm_mV"] > 0


def test_laplace_scale_length_behaviour():
    eot = 0.9
    long = dev.electrostatic_coefficients(40.0, 5.0, eot)
    short = dev.electrostatic_coefficients(12.0, 5.0, eot)
    assert long["alpha_G"] > 0.99 and long["dibl_V_per_V"] < 0.002
    assert short["dibl_V_per_V"] > long["dibl_V_per_V"]
    assert short["n_sc"] > long["n_sc"]


def test_compact_model_and_extraction():
    m = dev.CompactNS(dev.Nanosheet(stack={"si": SI}), vg_table=np.round(np.arange(-0.3, 1.2, 0.02), 3))
    vg = np.round(np.arange(0.0, 0.9001, 0.02), 4)
    il, isat = m.id(vg, 0.05), m.id(vg, 0.7)
    assert np.all(np.diff(isat) > 0) and np.all(isat > il)
    f = dev.extract(vg, il, isat)
    assert 58 < f["ss_mV_dec"] < 75
    assert 10 < f["dibl_mV_V"] < 120
    assert f["ion_ioff"] > 1e4
    # self-consistency of the series-resistance solve
    i = m.id(0.8, 0.7)
    assert m.id_intrinsic(0.8 - i * m.d.rsd, 0.7 - 2 * i * m.d.rsd) == pytest.approx(i, rel=1e-6)
    # transmission: long-channel/low-bias limit recovers drift-diffusion conductance q Ns mu / L
    T = m.transmission(1e-4)
    assert T == pytest.approx(m.mfp_nm / (m.mfp_nm + m.d.lg), rel=0.01)


def test_dit_degrades_slope():
    tab = np.round(np.arange(-0.3, 1.2, 0.05), 3)
    a = dev.CompactNS(dev.Nanosheet(stack={"si": SI}), vg_table=tab)
    b = dev.CompactNS(dev.Nanosheet(dit=1e13, stack={"si": SI}), vg_table=tab)
    assert b.n_tot / a.n_tot == pytest.approx(1 + 1.602176634e-19 * 1e13 / a.st.cox_per_gate, rel=1e-9)


def test_pelgrom_scaling():
    rows = dev.pelgrom_rdf(dev.Nanosheet(stack={"si": SI}), 1e18, [20, 80, 320], [16, 64, 256], n=4000)
    s = [r["sigma_vt_mV"] for r in rows]
    x = [r["inv_sqrt_area_um"] for r in rows]
    assert s[0] > s[1] > s[2]
    assert s[0] / s[2] == pytest.approx(x[0] / x[2], rel=0.15)


def test_devsim_diode_and_moscap():
    pytest.importorskip("devsim")
    d = dts.pn_diode(vmax=0.6, dv=0.1)
    assert 1.0 <= d["n_ideality"] < 1.15
    i = int(np.argmin(abs(d["V"] - 0.5)))
    assert d["J"][i] == pytest.approx(d["J_ideal"][i], rel=0.3)
    m = dts.mos_cv(dv=0.1)
    assert m["C"][0] / m["Cox"] > 0.9 and m["C"].min() / m["Cox"] < 0.15
