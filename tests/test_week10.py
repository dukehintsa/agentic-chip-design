"""Week 10 smoke tests: lookup-table SRAM evaluator, SNM/write margin, Pelgrom, HL-RF beta, importance
sampling, multi-agent tools and orchestrator with scripted fake LLMs. No LLM or ngspice needed.

The ngspice deck builder is checked as text; the real SKY130 runs are in the lab (w10_verify.py)."""
import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import norm

REPO = Path(__file__).resolve().parents[1]
for p in (REPO, REPO / "labs" / "week10", REPO / "labs" / "week09"):
    sys.path.insert(0, str(p))

sr = importlib.import_module("w10_sram")
ma = importlib.import_module("w10_multiagent")
ws = importlib.import_module("w10_spice")
kit = importlib.import_module("w9_agentkit")

CELL = {"w_pd": 0.84, "w_pg": 0.42, "w_pu": 0.42, "wl_ud": 0.0, "nbl": 0.0}


def test_tables_load_and_device_currents():
    t = sr.tables()
    i_on = t.ids("n", 1.0, np.array([1.8]), np.array([1.8]))[0] / 1.0
    assert 350e-6 < i_on < 650e-6               # SKY130 nfet ~470-500 uA/um at 1.8 V
    ip = t.ids("p", 1.0, np.array([1.8]), np.array([1.8]))[0]
    assert 120e-6 < ip < 300e-6
    # terminal swap: reversing drain/source flips the sign
    a = t.nfet(0.42, np.array(1.0), np.array(0.6), np.array(0.0))
    b = t.nfet(0.42, np.array(1.0), np.array(0.0), np.array(0.6))
    assert a > 0 and b < 0
    assert t.ids("n", 0.42, np.array(1.0), np.array(0.0)) == 0.0


def test_snm_batch_matches_week3_reference():
    sys.path.insert(0, str(REPO / "labs" / "week03"))
    spice = importlib.import_module("spice")
    v = np.linspace(0, 1, 101)
    f = 1 / (1 + np.exp((v - 0.5) / 0.04))       # a symmetric inverter VTC
    ref = spice.snm_butterfly(v, f)
    got = sr.snm_batch(v, f[None, :], f[None, :], G=801)[0]
    assert got == pytest.approx(ref, abs=3e-3)
    assert sr.trip_point(v, f[None, :])[0] == pytest.approx(0.5, abs=2e-3)


def test_nominal_cell_margins_close_to_spice():
    m = sr.nominal(CELL)
    # SKY130 ngspice at 0.9 V gives read SNM ~ 0.23 V and a write margin ~ 0.45 V for this sizing
    assert 0.18 < m["read_snm_mV"] / 1e3 < 0.30
    assert 0.35 < m["write_margin_mV"] / 1e3 < 0.55
    assert 5 < m["i_read_uA"] < 30 and 1 < m["leak_pA"] < 30


def test_trends():
    base = sr.nominal(CELL)
    big_pg = sr.nominal({**CELL, "w_pg": 0.84})
    assert big_pg["read_snm_mV"] < base["read_snm_mV"] and big_pg["i_read_uA"] > base["i_read_uA"]
    ud = sr.nominal({**CELL, "wl_ud": 0.15})
    assert ud["read_snm_mV"] > base["read_snm_mV"] and ud["i_read_uA"] < base["i_read_uA"]
    nbl = sr.nominal({**CELL, "nbl": 0.15})
    assert nbl["write_margin_mV"] > base["write_margin_mV"] and nbl["area_um2"] > base["area_um2"]


def test_pelgrom_sigma():
    s = sr.sigmas(CELL)
    assert s[1] == pytest.approx(sr.A_VT_N / np.sqrt(0.42 * 0.15))
    assert s[0] == pytest.approx(s[1] / np.sqrt(2))    # twice the area -> sigma / sqrt(2)
    assert np.allclose(s[:3], s[3:])


def test_hlrf_on_a_linear_limit_state():
    a = np.array([1.0, -2.0, 0.5, 0.0, 0.0, 0.0])
    g = lambda d, Z, vdd=None: 3.0 - np.atleast_2d(Z) @ a / np.linalg.norm(a)  # noqa: E731
    z, beta, gz, _ = sr.mpfp(g, {}, h=0.1)
    assert beta == pytest.approx(3.0, abs=1e-3) and abs(gz) < 1e-6
    r = sr.importance_sampling(g, {}, z, n=4000, seed=0)
    assert r["p_fail"] == pytest.approx(norm.cdf(-3.0), rel=0.15)


def test_hlrf_does_not_oscillate_on_the_write_cliff():
    # plain HL-RF jumped between ~0 and 12 sigma here and returned beta = 0.06 at NBL = 50 mV
    betas = [sr.mpfp(sr.g_write, {**CELL, "nbl": nbl})[1] for nbl in (0.0, 0.05, 0.1)]
    assert betas[0] < betas[1] < betas[2] and betas[1] > 6.0
    z, beta, gz, _ = sr.mpfp(sr.g_write, {**CELL, "nbl": 0.05})
    assert abs(gz) < 5e-3                       # the returned point is on the boundary


def test_is_matches_mc_on_sram_write_moderate_sigma():
    z, beta, _, _ = sr.mpfp(sr.g_write, CELL, vdd=0.8)
    assert 2.0 < beta < 4.0
    is_ = sr.importance_sampling(sr.g_write, CELL, z, n=600, seed=1, vdd=0.8)
    assert 5e-4 < is_["p_fail"] < 6e-3
    assert is_["std_err"] / is_["p_fail"] < 0.2


def test_evaluate_and_validation():
    m = sr.evaluate(CELL)
    assert set(m["violations"]) == {"beta_read", "beta_write", "i_read", "leak"}
    assert m["beta_write"] > 4 and m["beta_read"] > m["beta_write"]
    with pytest.raises(ValueError):
        sr.check_design({**CELL, "w_pg": 2.0})


def test_spice_deck_text():
    h = ws.Half("ra0", 0.84, 0.42, 0.42, wl=1.0, bl=1.0, dvt={"pd": 0.01, "pg": -0.02, "pu": 0.0})
    try:
        d = ws.deck(1.0, [h], {"n": [0.42], "p": [0.42]})
    except Exception as e:  # no SKY130 PDK on this machine (CI)
        pytest.skip(f"PDK not available: {e}")
    assert "VSPD_ra0 in gpd_ra0 0.010000" in d and "XPG_ra0 q_ra0 gpg_ra0 bl_ra0 0" in d
    assert "dc VIN 0 1.0" in d and "wrdata vtc.txt v(in) v(q_ra0)" in d
    assert sum(ln.startswith(".lib") for ln in d.splitlines()) == 1


def test_history_budget_and_curve():
    h = ma.History(2)
    h.evaluate(CELL, "t")
    h.evaluate({**CELL, "w_pg": 0.6}, "t")
    with pytest.raises(Exception):
        h.evaluate(CELL, "t")
    assert len(h.curve()) == 2


def test_agent_tool_subsets_are_separate():
    h, box = ma.History(10), {}
    st = ma.make_stability_tools(h, box)
    ar = ma.make_area_tools(h, box)
    assert set(st.tools) == {"evaluate_stability", "propose"}
    assert set(ar.tools) == {"evaluate_cost", "propose"}
    r = json.loads(st.call("evaluate_stability", CELL))
    assert "beta_read" in r and "area_um2" not in r
    r = json.loads(ar.call("evaluate_cost", CELL))
    assert "area_um2" in r and "beta_read" not in r
    assert json.loads(ar.call("evaluate_cost", CELL))["ok"]
    r = json.loads(ar.call("evaluate_cost", CELL))          # third call this turn: refused
    assert r["ok"] is False
    assert json.loads(st.call("propose", {**CELL, "w_pd": 9.0}))["ok"] is False


class _Factory:
    """Returns scripted LLMs in the order the orchestrator creates them (stability, area, arbiter)."""

    def __init__(self):
        self.round = 0
        self.k = 0

    def __call__(self):
        role = self.k % 3
        self.k += 1
        x = {**CELL, "w_pg": 0.6, "w_pd": 1.0}
        if role == 0:
            return kit.ScriptedLLM([kit.tool_call("evaluate_stability", **x),
                                    kit.tool_call("propose", **x, rationale="raise pd"), kit.final("done")])
        if role == 1:
            y = {**CELL, "w_pg": 0.6}
            return kit.ScriptedLLM([kit.tool_call("propose", **y, rationale="small"), kit.final("done")])
        return kit.ScriptedLLM([kit.tool_call("accept", label="stability", reason="feasible"), kit.final("ok")])


def test_multi_agent_orchestrator_with_scripted_llms(tmp_path):
    h, log = ma.multi_agent(_Factory(), budget=5, seed=0, trace_dir=tmp_path)
    assert len(h.trials) <= 5 and log["rounds"]
    assert log["rounds"][0]["accepted"] in ("stability", "incumbent")
    assert {"start", "stability"} <= {t["source"] for t in h.trials}
    assert (tmp_path / "trace_arbiter_s0.jsonl").exists()
