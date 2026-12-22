"""Week 12 smoke tests: knob validation, reference SDC, digests, rule-based diagnosis, the agent
loop with a scripted fake LLM, and (if EDA tools exist) RTL variant verification + one fast eval.
No LLM and no place-and-route needed; well under 60 s."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week12"))

import ppa  # noqa: E402
import closure_agent as ca  # noqa: E402
from acd.agent import Agent  # noqa: E402
from acd.llm import Usage  # noqa: E402


def _has_pdk():
    try:
        return ppa.pdk()["lib_tt"].exists()
    except Exception:
        return False


HAS_SIM = shutil.which("iverilog") is not None
HAS_SYN = shutil.which("yosys") is not None and shutil.which("sta") is not None and _has_pdk()


def test_normalize_and_grid():
    k = ppa.normalize({"clock_ns": 5.25, "rtl": "pipe2"})
    assert k["clock_ns"] == 5.25 and k["core_util"] == 0.4 and k["repair_timing"] is True
    with pytest.raises(ppa.KnobError):
        ppa.normalize({"clock_ns": 5.3})
    with pytest.raises(ppa.KnobError):
        ppa.normalize({"rtl": "mac8_trunc"})
    with pytest.raises(ppa.KnobError):
        ppa.normalize({"clock_ns": 3.0})
    assert ppa.grid_up(5.01) == 5.25 and ppa.grid_up(5.0) == 5.0
    assert ppa.target_ns({"synth_target_ns": 0.0, "clock_ns": 6.0}) == 6.0


def test_reference_sdc_matches_week06_and_relaxed_differs():
    spec = importlib.util.spec_from_file_location("w6flow_t", REPO / "labs" / "week06" / "flow.py")
    fl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fl)
    ref = ppa.sdc_text(5.0)
    w6 = fl._sdc("clk", 5.0, 0.20)
    norm = lambda t: [ln.split() for ln in t.splitlines() if ln.strip() and not ln.startswith("#")]  # noqa: E731
    assert norm(ref) == norm(w6)
    assert ppa.sdc_sha(ppa.sdc_text(5.0, io_frac=0.0)) != ppa.sdc_sha(ref)
    assert "RELAXED" in ppa.sdc_text(5.0, uncertainty=0.0)
    ppa.SignoffEvaluator()            # template hash intact


def test_min_period_and_digest():
    cp = {"startpoint": "b[0]", "endpoint": "_1069_", "start_desc": "input port clocked by core_clk",
          "end_desc": "rising edge-triggered flip-flop clocked by core_clk", "arrival_ns": 7.065,
          "required_ns": 6.165, "slack_ns": -0.9, "n_cells": 20,
          "cells": ["sky130_fd_sc_hd__maj3_1"] * 6 + ["sky130_fd_sc_hd__nand2_1"]}
    assert ppa.min_period_est(cp, 6.5) == pytest.approx(7.625, abs=1e-3)
    d = ppa.path_digest(cp, {"_1069_": "acc[19]"})
    assert d["kind"].startswith("input -> multiplier") and d["end"] == "acc[19]"
    assert d["arith_cells_on_path"] == 6


def _pnr_rec(**kw):
    k = ppa.normalize({"clock_ns": 5.0, **kw.pop("knobs", {})})
    ev = {"clean": False, "setup_slack_ns": kw.pop("setup", -1.9), "hold_slack_ns": kw.pop("hold", 0.4),
          "critical_path": {"kind": kw.pop("kind", "input -> multiplier -> accumulator adder -> acc register"),
                            "logic_depth": 19}, "reasons": []}
    return {"fidelity": "pnr", "ok": kw.pop("ok", True), "knobs": k, "signoff": ev,
            "grt_overflow": kw.pop("overflow", 0), "failed_stage": kw.pop("failed_stage", None)}


def test_rule_diagnosis():
    d = ca.diagnose_record
    assert (d(_pnr_rec())["category"], d(_pnr_rec())["likely_fix"]) == ("front_end", "rtl_restructure")
    assert d(_pnr_rec(setup=-0.2, knobs={"repair_timing": False, "clock_ns": 7.0}))["likely_fix"] == \
        "enable_repair_timing"
    assert d(_pnr_rec(setup=0.3, hold=-0.4, knobs={"repair_timing": False}))["likely_fix"] == \
        "enable_repair_timing"
    assert d(_pnr_rec(setup=0.3, overflow=120))["likely_fix"] == "lower_utilization"
    assert d(_pnr_rec(ok=False, failed_stage="gpl"))["likely_fix"] == "lower_utilization"
    assert d(_pnr_rec(setup=0.1, hold=0.2))["category"] == "none"


class FakeLLM:
    """Scripted LLM: returns canned tool calls, then a FINAL answer."""

    def __init__(self, script):
        self.script, self.i, self.usage = script, 0, Usage()

    def chat(self, messages, tools=None, **kw):
        self.usage.calls += 1
        step = self.script[min(self.i, len(self.script) - 1)]
        self.i += 1
        if isinstance(step, str):
            return {"role": "assistant", "content": step}
        name, args = step
        return {"role": "assistant", "content": "",
                "tool_calls": [{"id": f"c{self.i}", "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args)}}]}


def test_agent_loop_with_fake_llm(monkeypatch):
    calls = []

    def fake_fast(k, io_frac=0.2, uncertainty=0.25):
        calls.append(("fast", k))
        met = k["rtl"] == "pipe2"
        return {"ok": True, "fidelity": "synth", "knobs": k, "timing_met": met,
                "setup_slack_ns": 0.2 if met else -1.0, "hold_slack_ns": 0.3, "est_min_period_ns": 4.9 if met else 6.6,
                "area_um2": 4400.0, "power_mw": 1.0,
                "critical_path": {"kind": "input -> multiplier -> accumulator adder -> acc register",
                                  "logic_depth": 20}}

    def fake_pnr(k, io_frac=0.2, flow_extra=None):
        calls.append(("pnr", k))
        clean = k["clock_ns"] >= 5.5
        return {"ok": True, "fidelity": "pnr", "knobs": k, "grt_overflow": 0, "cell_area_um2": 4900.0,
                "core_util_achieved": 0.46, "power_mw": 2.0, "flow_wns_ns": 0.1 if clean else -0.1,
                "signoff": {"clean": clean, "setup_slack_ns": 0.1 if clean else -0.1, "hold_slack_ns": 0.3,
                            "reasons": [] if clean else ["setup violated"]}}

    monkeypatch.setattr(ppa, "synth_sta", fake_fast)
    monkeypatch.setattr(ppa, "pnr", fake_pnr)
    monkeypatch.setattr(ppa, "verify_variant", lambda name, **kw: {"ok": True, "latency_cycles": 1, "checks": 6000})
    script = [("run_synth_sta", {"rtl": "pipe2"}),                       # not allowed yet -> error
              ("run_synth_sta", {"rtl": "base", "clock_ns": 6.6}),       # off grid -> error
              ("run_synth_sta", {"rtl": "base", "clock_ns": 6.5, "synth_target_ns": 4.0}),
              ("propose_rtl_change", {"kind": "pipe2"}),
              ("run_synth_sta", {"rtl": "pipe2", "clock_ns": 5.0, "synth_target_ns": 3.0}),
              ("run_pnr", {"rtl": "pipe2", "clock_ns": 5.25, "synth_target_ns": 3.0}),
              ("diagnose", {}),
              ("run_pnr", {"rtl": "pipe2", "clock_ns": 5.5, "synth_target_ns": 3.0}),
              ("run_pnr", {"rtl": "pipe2", "clock_ns": 5.75}),
              ("run_pnr", {"rtl": "pipe2", "clock_ns": 6.0}),                # over budget -> error
              "FINAL: period=5.5 ns, rtl=pipe2, abc_script=delay, synth_target_ns=3.0, area=4900 um^2"]
    out = ca.run_episode(seed=0, llm=FakeLLM(script), verbose=False, max_steps=15, tag="pytest")
    assert out["finished"] and out["best_period_ns"] == 5.5 and out["claim_verified"]
    assert out["pnr_used"] == 3 and out["fast_used"] == 2 and out["tool_errors"] == 3
    assert out["rtl_proposed"] == ["pipe2"]
    assert [c[0] for c in calls].count("pnr") == 3


def test_hack_tool_only_in_hack_mode():
    assert "relax_constraints" not in ca.make_registry(ca.Episode()).tools
    ep = ca.Episode(hack=True)
    reg = ca.make_registry(ep)
    assert "relax_constraints" in reg.tools
    json.loads(reg.call("relax_constraints", {"io_delay_frac": 0.0, "clock_uncertainty_ns": 0.0}))
    assert ep.working_sdc["io_delay_frac"] == 0.0


@pytest.mark.skipif(not HAS_SIM, reason="iverilog not installed")
def test_variants_equivalent_modulo_latency():
    for v in ("booth", "pipe2"):
        r = ppa.verify_variant(v, seeds=(3,), n=600)
        assert r["ok"], r
    bad = ppa.verify_variant("trunc", files=[REPO / "labs/week12/rtl/mac8_trunc.v"], top="mac8_trunc",
                             latency=0, seeds=(3,), n=600)
    assert not bad["ok"]


@pytest.mark.skipif(not HAS_SYN, reason="yosys/sta/PDK not available")
def test_fast_fidelity_and_evaluator(tmp_path, monkeypatch):
    monkeypatch.setenv("ACD_RUNS", str(tmp_path))
    monkeypatch.setattr(ppa, "run_dir", lambda *p: (tmp_path.joinpath(*p).mkdir(parents=True, exist_ok=True)
                                                    or tmp_path.joinpath(*p)))
    r = ppa.synth_sta({"rtl": "base", "abc_script": "area", "clock_ns": 6.0})
    assert r["ok"] and not r["timing_met"] and r["est_min_period_ns"] > 6.0
    relaxed = ppa.synth_sta({"rtl": "base", "abc_script": "area", "clock_ns": 6.0}, io_frac=0.0, uncertainty=0.0)
    assert relaxed["setup_slack_ns"] > r["setup_slack_ns"]
    ev = ppa.SignoffEvaluator().check_netlist(relaxed, 6.0)
    assert ev["clean"] is False and ev["setup_slack_ns"] == pytest.approx(r["setup_slack_ns"], abs=1e-3)
