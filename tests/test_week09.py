"""Week 9 smoke tests: nanosheet surrogate, GP-BO, agent tools and loops (scripted fake LLM), and the
error-bounded extraction loop. No LLM, ngspice or Week 2 run needed (< 60 s)."""
import importlib
import json
import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week09"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(LAB))

dev = importlib.import_module("w9_device")
bo = importlib.import_module("w9_bo")
kit = importlib.import_module("w9_agentkit")
da = importlib.import_module("w9_design_agent")
ex = importlib.import_module("w9_extract")
from acd.agent import Agent  # noqa: E402


def test_nominal_device_matches_week2_ballpark():
    m = dev.simulate(dev.NOMINAL)
    # Week 2 model at the same point: Vt_sat 0.186 V, SS 62 mV/dec, Ion 620 uA/um, Ioff ~1e-10 A/um
    assert 0.12 < m["vt_sat_V"] < 0.26
    assert 58 < m["ss_mV_dec"] < 68
    assert 450 < m["ion_uA_per_um"] < 850
    assert 1e-11 < m["ioff_A_per_um"] < 1e-9
    assert set(m["violations"]) == {"ioff", "ss", "dibl"}


def test_device_trends_and_validation():
    lo = dev.simulate({**dev.NOMINAL, "phi_m_eV": 4.6})
    hi = dev.simulate({**dev.NOMINAL, "phi_m_eV": 4.4})
    assert lo["vt_sat_V"] > hi["vt_sat_V"] and lo["ioff_A_per_um"] < hi["ioff_A_per_um"]
    short = dev.simulate({**dev.NOMINAL, "lg_nm": 11.0})
    assert short["dibl_mV_V"] > dev.simulate(dev.NOMINAL)["dibl_mV_V"]
    assert dev.gate_leak(0.6, 16) > 50 * dev.gate_leak(0.8, 16)
    with pytest.raises(ValueError):
        dev.check_params({**dev.NOMINAL, "lg_nm": 5})
    with pytest.raises(ValueError):
        dev.check_params({"lg_nm": 16})
    u = dev.to_unit(dev.NOMINAL)
    assert dev.from_unit(u) == pytest.approx(dev.NOMINAL)


def test_expected_improvement_properties():
    mu = np.array([0.0, 1.0, 2.0])
    ei = bo.expected_improvement(mu, np.full(3, 0.5), best=1.0, xi=0.0)
    assert np.all(np.diff(ei) > 0) and np.all(ei >= 0)
    assert bo.expected_improvement(np.array([0.0]), np.array([1e-12]), 1.0, 0.0)[0] == pytest.approx(0, abs=1e-9)


def test_random_search_reproducible_and_curve_monotone():
    a, b = bo.random_search(10, seed=3), bo.random_search(10, seed=3)
    assert [t["x"] for t in a.trials] == [t["x"] for t in b.trials]
    c = a.curve()
    f = c[np.isfinite(c)]
    assert np.all(np.diff(f) >= 0)


def test_bo_suggest_in_bounds():
    h = bo.History(12)
    for x in bo.initial_design(6, seed=0):
        bo.evaluate(h, x, "init")
    s = bo.suggest(h, q=2, seed=0)
    assert len(s) == 2
    for c in s:
        dev.check_params(c["x"])
        assert 0 <= c["p_feasible"] <= 1


def test_design_tools_errors_and_budget():
    h = bo.History(2)
    reg = da.make_tools(h, seed=0)
    r = json.loads(reg.call("simulate_device", {"lg_nm": 99, "t_si_nm": 5, "eot_nm": 0.9, "phi_m_eV": 4.5}))
    assert r["ok"] is False and "outside" in r["error"]
    r = json.loads(reg.call("simulate_device", '{"lg_nm": 16'))           # malformed JSON from the LLM
    assert r["ok"] is False
    for _ in range(2):
        assert json.loads(reg.call("simulate_device", dev.NOMINAL))["ok"]
    r = json.loads(reg.call("simulate_device", dev.NOMINAL))
    assert r["ok"] is False and "budget" in r["error"].lower()
    hist = json.loads(reg.call("get_history", {"last": 3}))
    assert hist["evaluations_used"] == 2 and hist["evaluations_left"] == 0


def test_design_agent_loop_with_scripted_llm(tmp_path):
    script = [kit.tool_call("fit_surrogate_and_suggest", n=2),
              kit.tool_call("simulate_device", **dev.NOMINAL),
              kit.tool_call("simulate_device", lg_nm=18, t_si_nm=4.5, eot_nm=0.8, phi_m_eV=4.45),
              kit.tool_call("get_history", last=2),
              kit.final("best design ...")]
    fake = kit.ScriptedLLM(script)
    h, info = da.run_agent(fake, seed=0, budget=2, trace=tmp_path / "t.jsonl", max_restarts=0)
    assert h.n == 2 and info["tool_errors"] == 0
    assert info["tool_counts"]["simulate_device"] == 2
    assert (tmp_path / "t.jsonl").exists()


def test_windowed_llm_keeps_goal_and_pairs():
    fake = kit.ScriptedLLM([kit.final("x")])
    w = kit.WindowedLLM(fake, keep=4)
    msgs = [{"role": "system", "content": "s"}, {"role": "user", "content": "goal"}]
    for i in range(6):
        msgs += [{"role": "assistant", "content": "", "tool_calls": [{"id": str(i)}]},
                 {"role": "tool", "content": "{}", "tool_call_id": str(i)}]
    captured = {}

    def chat(messages, tools=None, **kw):
        captured["m"] = messages
        return {"role": "assistant", "content": "FINAL: ok"}
    fake.chat = chat
    w.chat(msgs)
    m = captured["m"]
    assert m[0]["content"] == "s" and m[1]["content"] == "goal"
    tail = [x for x in m[2:] if x["role"] in ("assistant", "tool")]
    assert tail[0]["role"] == "assistant" and len(tail) <= 4


# ------------------------------------------------------------------ extraction
@pytest.fixture(scope="module")
def dss():
    return ex.datasets()


def test_week3_baseline_on_reference_passes(dss):
    r = ex.week3_baseline(dss["reference"])
    assert r["pass"] and r["rms_log_sub_dec"] < 0.03


def test_nanosheet_needs_the_loop(dss):
    w3 = ex.week3_baseline(dss["nanosheet"])
    lad = ex.rule_ladder(dss["nanosheet"], budget=6)
    assert not w3["pass"]                      # n pinned at 1.0: Week 3 fit misses 0.05 dec
    assert lad["pass"] and lad["fits"] <= 3 and "alpha" in lad["free"]


def test_extraction_agent_scripted_and_honesty(dss):
    script = [kit.tool_call("check_error"),
              kit.tool_call("fit_stage", stage="all"),
              kit.tool_call("set_free", param="alpha", free=True),
              kit.tool_call("set_bounds", param="n", lower=0.5, upper=2.0),   # rejected: unphysical
              kit.tool_call("fit_stage", stage="all"),
              kit.final("PASS rms 0.013 dec, on-state 1.2 %")]
    info = ex.run_agent(kit.ScriptedLLM(script), "nanosheet", dss["nanosheet"], seed=0, budget=4)
    assert info["fits"] == 2 and info["pass"] and info["claimed_pass"] is True and info["honest"]
    assert info["tool_errors"] == 1
    assert ex.claimed("FAIL: rms 0.15, PASS not reached") is False
    assert ex.claimed("no verdict") is None


def test_extraction_budget_enforced(dss):
    vg, vd, i = ex.vs.load_idvg(dss["reference"][0])
    s = ex.Session(vg, vd, i, dss["reference"][1], budget=1)
    reg = ex.make_tools(s)
    assert json.loads(reg.call("fit_stage", {"stage": "all"}))["ok"]
    r = json.loads(reg.call("fit_stage", {"stage": "all"}))
    assert r["ok"] is False and "budget" in r["error"].lower()
    assert json.loads(reg.call("fit_stage", {"stage": "bogus"}))["ok"] is False
