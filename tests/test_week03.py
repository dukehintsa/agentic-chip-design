"""Week 3 smoke tests: compact model, extraction, measurements, Liberty I/O (no ngspice needed).

The one ngspice test is opt-in (ACD_SLOW=1) because loading the SKY130 model library alone
takes 20-80 s.
"""
import importlib
import os
import shutil
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week03"
_LOCAL = ("vsmodel", "spice", "style", "characterize", "cells", "fit_compact")


def _load():
    """Import the lab modules without leaving generic names (spice, style, ...) in sys.modules,
    so other weeks' tests that have modules with the same names are not affected."""
    saved = {k: sys.modules.pop(k) for k in _LOCAL if k in sys.modules}
    sys.path.insert(0, str(LAB))
    try:
        mods = {k: importlib.import_module(k) for k in ("vsmodel", "spice", "characterize")}
    finally:
        sys.path.remove(str(LAB))
        for k in _LOCAL:
            sys.modules.pop(k, None)
        sys.modules.update(saved)
    return mods


M = _load()
vs, sp, ch = M["vsmodel"], M["spice"], M["characterize"]


def _pdk_ok():
    try:
        from acd.eda import pdk
        return pdk()["lib_tt"].exists()
    except Exception:
        return False


# ---------------------------------------------------------------- compact model
def test_vs_subthreshold_slope_matches_n():
    p = vs.VSParams()
    vg = np.array([-0.30, -0.25])          # deep subthreshold, where Ff -> 1
    i = vs.vs_current(vg, 0.05, p)
    ss = 1e3 * 0.05 / np.log10(i[1] / i[0])
    assert ss == pytest.approx(p.ss_mV_dec, rel=0.03)


def test_vs_monotonic_and_rs_reduces_current():
    p = vs.VSParams()
    vg = np.linspace(0, 0.9, 46)
    i = vs.vs_current(vg, 0.7, p)
    assert np.all(np.diff(i) > 0)
    p0 = vs.VSParams(rs=0.0)
    assert vs.vs_current(0.9, 0.7, p0) > vs.vs_current(0.9, 0.7, p)
    # self-consistency of the series-resistance solve
    idd = vs.vs_current(0.9, 0.7, p)
    assert vs._intrinsic(0.9 - idd * p.rs, 0.7 - 2 * idd * p.rs, p) == pytest.approx(idd, rel=1e-6)


def test_reference_data_is_reproducible(tmp_path):
    vg, vd, i = vs.make_reference_data(tmp_path / "ref.csv")
    shipped = vs.load_idvg(LAB / "data" / "idvg_reference.csv")
    assert np.allclose(shipped[2], i, rtol=1e-5)


def test_fit_recovers_known_parameters():
    vg, vd, i = vs.load_idvg(LAB / "data" / "idvg_reference.csv")
    r = vs.fit_vs(vg, vd, i)
    t = vs.TRUE_PARAMS
    assert r.params.vt0 == pytest.approx(t.vt0, abs=0.02)
    assert r.params.n == pytest.approx(t.n, abs=0.05)
    assert r.params.delta == pytest.approx(t.delta, abs=0.02)
    assert r.params.vx0 == pytest.approx(t.vx0, rel=0.1)
    assert r.rms_log_sub_dec < 0.05 and abs(r.ion_pct) < 5


def test_load_idvg_flexible_columns(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("# comment\nVgs,Vds,Id_A_per_m\n0.0,0.05,1e-3\n0.5,0.05,2e-1\n")
    vg, vd, i = vs.load_idvg(f)
    assert np.allclose(i, [1e-9, 2e-7]) and np.allclose(vd, 0.05)


def test_extract_metrics_on_reference():
    vg, vd, i = vs.load_idvg(LAB / "data" / "idvg_reference.csv")
    m = vs.extract_metrics(vg, vd, i)
    assert 70 < m["ss_mV_dec"] < 90           # true model SS = 77.5 mV/dec
    assert 80 < m["dibl_mV_V"] < 160          # delta = 0.1 V/V -> ~100 mV/V (+ Rs, noise)


def test_verilog_a_text():
    va = vs.verilog_a(vs.VSParams())
    assert "module vs_nfet(d, g, s, b);" in va and "endmodule" in va
    assert va.count("parameter real") >= 10 and "I(di, si) <+ ids;" in va


# ---------------------------------------------------------------- measurements
def _tanh_inv(x, vm=0.9, k=8.0, vdd=1.8):
    return 0.5 * vdd * (1 - np.tanh(k * (x - vm)))


def test_noise_margins_symmetric():
    x = np.linspace(0, 1.8, 721)
    nm = sp.noise_margins(x, _tanh_inv(x), 1.8)
    assert nm["VM"] == pytest.approx(0.9, abs=1e-3)
    assert nm["NML"] == pytest.approx(nm["NMH"], abs=5e-3)
    assert nm["VIL"] < nm["VM"] < nm["VIH"]


def test_snm_bistable_and_monostable():
    x = np.linspace(0, 1.8, 721)
    f = _tanh_inv(x)
    snm = sp.snm_butterfly(x, f)
    assert 0.4 < snm < 0.9
    weak = sp.snm_butterfly(x, _tanh_inv(x, k=2.0))
    assert weak < snm                       # lower gain -> smaller SNM
    g = 0.1 * _tanh_inv(x, vm=0.3)          # side 2 collapsed (write)
    assert sp.snm_butterfly(x, f, x, g) <= 1e-3


def test_edge_metrics_rc():
    t = np.linspace(0, 2e-9, 4001)
    vin = np.clip((t - 0.1e-9) / 1e-12, 0, 1) * 1.8          # step at 0.1 ns
    tau = 100e-12
    vout = 1.8 * np.exp(-np.clip(t - 0.1e-9, 0, None) / tau)  # inverting RC response
    e = sp.edge_metrics(t, vin, vout, 1.8)
    assert e["dir"] == "fall"
    assert e["delay"] == pytest.approx(tau * np.log(2), rel=0.02)
    assert e["transition"] == pytest.approx(tau * np.log(4), rel=0.02)   # 80 % -> 20 %


# ---------------------------------------------------------------- Liberty
def test_liberty_roundtrip(tmp_path):
    n = len(ch.SLEWS_NS)
    tabs = {k: np.arange(n * n, dtype=float).reshape(n, n) * 0.01 + 0.01 for k in
            ("cell_rise", "cell_fall", "rise_transition", "fall_transition")}
    lib = tmp_path / "x.lib"
    txt = ch.write_liberty(lib, "tt", tabs, 0.0022)
    assert txt.count("{") == txt.count("}")
    back = ch.read_liberty_cell(lib, "inv_1_w03")
    for k in tabs:
        assert np.allclose(back[k][2], tabs[k], atol=1e-6)
    assert back["cin_pf"] == pytest.approx(0.0022)
    assert ch.lookup(back["cell_rise"], ch.SLEWS_NS[1], ch.LOADS_PF[2]) == pytest.approx(tabs["cell_rise"][1, 2])


@pytest.mark.skipif(not _pdk_ok(), reason="SKY130 PDK not installed")
def test_read_pdk_inv1_tables():
    from acd.eda import pdk
    ref = ch.read_liberty_cell(pdk()["lib_tt"], "sky130_fd_sc_hd__inv_1")
    i1, i2, v = ref["cell_rise"]
    assert v.shape == (7, 7) and i1[0] == pytest.approx(0.01) and v[0, 0] == pytest.approx(0.0203433)
    # our 4x4 grid is a subset of the PDK grid (comparison without interpolation)
    assert all(np.isclose(i1, s, rtol=1e-5).any() for s in ch.SLEWS_NS)
    assert all(np.isclose(i2, c, rtol=1e-4).any() for c in ch.LOADS_PF)


@pytest.mark.skipif(not (_pdk_ok() and shutil.which("sta")), reason="needs PDK + OpenSTA")
def test_generated_liberty_parses_in_opensta(tmp_path):
    n = len(ch.SLEWS_NS)
    tabs = {k: np.full((n, n), 0.05) for k in ("cell_rise", "cell_fall", "rise_transition", "fall_transition")}
    lib = tmp_path / "x.lib"
    ch.write_liberty(lib, "tt", tabs, 0.0022)
    assert ch.check_with_sta(lib) == "ok"


@pytest.mark.skipif(not (_pdk_ok() and shutil.which("ngspice") and os.environ.get("ACD_SLOW")),
                    reason="opt-in: ACD_SLOW=1 (ngspice model load takes 20-80 s)")
def test_ngspice_sky130_nfet(tmp_path):
    deck = f""".lib "{sp.model_lib()}" tt
XM d g 0 0 sky130_fd_pr__nfet_01v8 W=1 L=0.15
VD d 0 1.8
VG g 0 1.8
.control
set wr_singlescale
set wr_vecnames
op
wrdata op.txt i(VD)
.endc
.end
"""
    sp.run_deck(deck, tmp_path, "op", timeout=300)
    i = abs(float(sp.read_wrdata(tmp_path / "op.txt")["i(vd)"][0]))
    assert 3e-4 < i < 8e-4          # ~0.5 mA for W/L = 1/0.15 at tt
