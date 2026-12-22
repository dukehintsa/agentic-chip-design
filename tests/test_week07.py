"""Week 7 smoke tests: the analytical DTCO model and the midterm-flow helpers (no EDA tools, no LLM)."""
import json
import math
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week07"))

import dtco  # noqa: E402
import midterm_flow as mf  # noqa: E402

DEV = {"vt": 0.9, "alpha": 1.4, "ss_mV_dec": 90.0, "dibl_mV_V": 50.0}


def cal(**kw):
    c = dict(clock_ns=10.0, area_um2=6450.0, e_dyn_pj=10.4, leak_mw=1.8e-6, period_ns=9.74)
    c.update(kw)
    return dtco.PECal(**c)


def test_sram_fit_tracks_horowitz():
    s = dtco.sram_fit()
    for kb, e, f in zip(s["points_kb"], s["points_pj"], s["fit_pj"]):
        assert abs(f / e - 1) < 0.25, (kb, e, f)
    # energy per byte grows with capacity, and with VDD^2
    assert dtco.sram_pj_per_byte(64 * 1024) > dtco.sram_pj_per_byte(8 * 1024)
    r = dtco.sram_pj_per_byte(8192, vdd=0.9) / dtco.sram_pj_per_byte(8192, vdd=1.8)
    assert math.isclose(r, 0.25, rel_tol=1e-9)


def test_utilization_and_intensity():
    assert dtco.utilization(1, 512) == 1.0
    assert dtco.utilization(32, 512) == pytest.approx(512 / (512 + 62))
    wl = {"M": 512, "N": 512, "K": 512}
    # per tile: 2 n^2 K ops over 2 n K + 4 n^2 bytes
    assert dtco.arithmetic_intensity(16, wl) == pytest.approx(2 * 256 * 512 / (2 * 16 * 512 + 4 * 256))
    ai = [dtco.arithmetic_intensity(n, wl) for n in (4, 8, 16, 32)]
    assert all(b > a for a, b in zip(ai, ai[1:]))


def test_vdd_factors():
    f = dtco.vdd_factors(1.8, DEV)
    assert f["delay"] == pytest.approx(1.0) and f["e_dyn"] == pytest.approx(1.0) and f["p_leak"] == pytest.approx(1.0)
    lo = dtco.vdd_factors(1.2, DEV)
    assert lo["delay"] > 1.5 and lo["e_dyn"] == pytest.approx((1.2 / 1.8) ** 2)
    with pytest.raises(ValueError):
        dtco.vdd_factors(0.92, DEV)


def test_alpha_power_fits_recover_parameters():
    vg = np.linspace(0.0, 1.8, 91)
    i = 3e-4 * np.maximum(vg - 0.6, 1e-9) ** 1.3
    fit = dtco.alpha_power_fit(vg, i, vt_guess=0.5, vmin=0.9)
    assert fit["vt"] == pytest.approx(0.6, abs=0.01) and fit["alpha"] == pytest.approx(1.3, abs=0.02)
    v = np.array([1.2, 1.4, 1.6, 1.8, 1.95])
    tp = 50 * v / (v - 0.85) ** 1.45
    c = dtco.fit_delay_vs_vdd(v, tp)
    assert c["vt"] == pytest.approx(0.85, abs=0.02) and c["alpha"] == pytest.approx(1.45, abs=0.05)


def test_array_metrics_scaling():
    c = cal()
    rows = [dtco.array_metrics(c, n, dev=DEV) for n in (4, 8, 16, 32)]
    for a, b in zip(rows, rows[1:]):
        assert b["peak_gops"] == pytest.approx(4 * a["peak_gops"])
        assert b["e_mac_pj"]["sram"] < a["e_mac_pj"]["sram"]          # more reuse in a bigger array
        assert b["e_mac_pj"]["dram"] < a["e_mac_pj"]["dram"]
        assert b["area_mm2"] > a["area_mm2"]
    r = rows[2]
    assert r["f_mhz"] == pytest.approx(1e3 / 9.74)
    assert r["peak_gops"] == pytest.approx(2 * 256 * 1 / 9.74)
    assert r["tops_w_pe"] > r["tops_w_chip"] > r["tops_w_sys"] > 0
    assert r["e_mac_chip_pj"] == pytest.approx(sum(v for k, v in r["e_mac_pj"].items() if k != "dram"))
    # memory bound with a tiny bandwidth: achieved = AI * BW
    m = dtco.array_metrics(c, 32, dev=DEV, bw_gbps=0.5)
    assert m["mem_bound"] and m["gops"] == pytest.approx(m["ai_ops_per_byte"] * 0.5)
    # lowering VDD saves energy per MAC and costs throughput
    lo = dtco.array_metrics(c, 16, vdd=1.4, dev=DEV)
    assert lo["e_mac_chip_pj"] < r["e_mac_chip_pj"] and lo["gops"] < r["gops"]


def test_package_and_pareto():
    c = cal()
    m = dtco.array_metrics(c, 16, dev=DEV)
    p = dtco.package_check(m, c)
    assert p["tj_C"] > dtco.PKG["t_amb_C"] and p["power_bumps_needed"] >= 2 and p["ir_drop_mv_est"] is None
    pts = [{"x": 1, "y": 3}, {"x": 2, "y": 2}, {"x": 3, "y": 1}, {"x": 1, "y": 1}, {"x": 2, "y": 1.5}]
    front = dtco.pareto_front(pts, "x", "y")
    assert [(p["x"], p["y"]) for p in front] == [(1, 3), (2, 2), (3, 1)]


def test_nanosheet_ratio_identity_and_leakage_transfer():
    f0 = {"tau_ps": 0.66, "cgg_fF_per_um": 0.58, "vdd": 0.7, "ion_A_per_um": 6e-4, "ioff_A_per_um": 1e-10}
    f1 = dict(f0, tau_ps=0.75, ioff_A_per_um=1e-11)
    sky = {"leak_over_dyn": 1e-6, "ioff_over_ion": 4e-9}
    r0 = dtco.nanosheet_ratio(f0, f0, sky)
    assert r0["f"] == 1 and r0["e_dyn"] == 1
    assert r0["leak_over_dyn"] == pytest.approx(1e-6 * (1e-10 / 6e-4) / 4e-9)
    r1 = dtco.nanosheet_ratio(f1, f0, sky)
    assert r1["f"] == pytest.approx(0.66 / 0.75) and r1["leak_over_dyn"] < r0["leak_over_dyn"]


def test_tornado_restores_globals():
    c = cal()
    before = (dtco.BW_GBPS, dtco.DRAM_PJ_PER_BYTE, dtco.WIRE_FF_PER_UM, dict(dtco._SRAM), c.e_dyn_pj)
    rows = dtco.tornado(c, 32, dev=DEV)
    after = (dtco.BW_GBPS, dtco.DRAM_PJ_PER_BYTE, dtco.WIRE_FF_PER_UM, dict(dtco._SRAM), c.e_dyn_pj)
    assert before == after
    names = {r["param"] for r in rows}
    assert {"DRAM energy/byte", "off-chip bandwidth", "PE energy/cycle"} <= names
    bw = next(r for r in rows if r["param"] == "off-chip bandwidth")
    assert bw["gops"][1] > 0       # N=32 is memory bound at 4 GB/s: more bandwidth -> more GOPS


def test_midterm_diff_and_cli(tmp_path):
    a = {"layers": {"W7": {"gops": 50.0, "nanosheet_whatif": {"gops_rel": 0.9}}}}
    b = {"layers": {"W7": {"gops": 40.0, "nanosheet_whatif": {"gops_rel": 1.0}}}}
    t = mf.diff_table(a, b)
    assert "+25.0%" in t and "-10.0%" in t
    assert mf._get({"x": {"y": 3}}, "x.y") == 3
    with pytest.raises(SystemExit):
        mf.main(["--rerun", "w9", "--out", str(tmp_path / "r.json")])


def test_find_w6_matches_knobs(tmp_path, monkeypatch):
    d = tmp_path / "week06"
    for tag, clk, util in (("a", 10.0, 0.4), ("b", 5.0, 0.4)):
        (d / tag).mkdir(parents=True)
        (d / tag / "metrics.json").write_text(json.dumps(
            {"ok": True, "knobs": {"clock_ns": clk, "core_util": util}, "power_mw": 1.0, "cell_area_um2": 4500,
             "wns_ns": 0.1}))
    monkeypatch.setattr(dtco, "RUNS", tmp_path)
    m = dtco.find_w6(5.0, 0.4)
    assert m["_exact"] and m["knobs"]["clock_ns"] == 5.0
    m = dtco.find_w6(8.0, 0.5)
    assert not m["_exact"] and m["knobs"]["clock_ns"] == 10.0
