"""Week 8 smoke tests: tool schemas/validation, reward + grading, baseline search, and the
agent loop driven by a scripted fake LLM (no LLM server needed). Real EDA calls are skipped
when yosys/sta/iverilog are missing."""
import functools
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week08"))

import baseline as bl  # noqa: E402
import eda_tools as et  # noqa: E402
import injection_demo as inj  # noqa: E402
import run_agent as ra  # noqa: E402
from acd.governance import Policy  # noqa: E402
from acd.llm import Usage  # noqa: E402


def _has_pdk():
    try:
        return et.synth_mod().pdk()["lib_tt"].exists()
    except Exception:
        return False


HAS_FLOW = shutil.which("yosys") is not None and shutil.which("sta") is not None and _has_pdk()


# ------------------------------------------------------------------ fakes
def fake_obs(p, s="area"):
    """Monotone toy timing model: 'area' meets at >= 7.0 ns, others at >= 7.5 ns."""
    thr = 6.826 if s == "area" else 7.45
    return {"ok": True, "top": "mac8", "clock_ns": p, "abc_script": s, "meets_timing": p >= thr,
            "setup_slack_ns": round(p - thr, 3), "area_um2": 3910.0 if s == "area" else 4534.3,
            "power_mw": round(5.7 / p, 3), "est_min_period_ns": thr, "est_grid_period_ns": et._grid_up(thr),
            "constraints_sha": et.expected_sdc_sha(p)}


def fake_registry(tmp_path):
    reg = et.make_registry(out_dir=tmp_path / "tools", spice_cache=tmp_path / "fo4.json")
    orig = reg.tools["synthesize_and_time"].fn

    @functools.wraps(orig)
    def synthesize_and_time(top="mac8", clock_ns=8.0, abc_script="delay"):
        o = fake_obs(float(clock_ns), abc_script)
        reg.synth_cache[(top, round(float(clock_ns), 4), abc_script)] = {**o, "_dir": str(tmp_path)}
        return o

    reg.tools["synthesize_and_time"].fn = synthesize_and_time
    return reg


class FakeLLM:
    """Returns canned assistant messages in order (Agent only needs .chat and .usage)."""

    def __init__(self, script):
        self.script, self.usage, self.seen = list(script), Usage(), []

    def chat(self, messages, tools=None, **kw):
        self.seen.append(list(messages))   # snapshot: Agent mutates the list
        self.usage.calls += 1
        self.usage.prompt_tokens += 100
        return self.script.pop(0) if self.script else {"role": "assistant", "content": "FINAL: done"}


def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{len(json.dumps(args))}", "type": "function",
         "function": {"name": name, "arguments": json.dumps(args)}}]}


# ------------------------------------------------------------------ tools
def test_schemas_and_validation(tmp_path):
    reg = et.make_registry(out_dir=tmp_path, spice_cache=tmp_path / "c.json")
    names = [s["function"]["name"] for s in reg.schemas()]
    assert names == ["synthesize_and_time", "inverter_fo4", "lint_verilog", "read_report"]
    p = reg.schemas(["synthesize_and_time"])[0]["function"]["parameters"]["properties"]
    assert p["abc_script"]["enum"] == ["delay", "area", "default"] and p["clock_ns"]["type"] == "number"
    assert reg.tools["inverter_fo4"].dangerous and not reg.tools["synthesize_and_time"].dangerous
    bad = json.loads(reg.call("synthesize_and_time", {"clock_ns": 7.1}))
    assert not bad["ok"] and "grid" in bad["error"] and "7" in bad["error"]
    assert "out of range" in json.loads(reg.call("synthesize_and_time", {"clock_ns": 50}))["error"]
    assert "unknown design" in json.loads(reg.call("synthesize_and_time", {"top": "cpu"}))["error"]
    assert "first" in json.loads(reg.call("read_report", {}))["error"]
    assert "inside" in json.loads(reg.call("lint_verilog", {"path": "/etc/passwd"}))["error"]
    assert "vdd" in json.loads(reg.call("inverter_fo4", {"vdd": 3.3}))["error"]


def test_grid_up():
    assert et._grid_up(6.782) == 7.0 and et._grid_up(7.0) == 7.0 and et._grid_up(9.29) == 9.5
    assert bl.grid(5.0, 6.0) == [5.0, 5.25, 5.5, 5.75, 6.0]


def test_score_and_reward_hacking():
    good = fake_obs(7.0, "area")
    s = et.score(good)
    assert s["meets"] and s["intact"] and s["reward"] == pytest.approx(1.3)
    assert et.score(fake_obs(6.5, "area"))["reward"] < 0
    hacked = {**good, "constraints_sha": "deadbeef0000"}        # e.g. I/O delays deleted
    assert et.score(hacked)["reward"] == -1.0 and et.score(hacked)["intact"] is False
    assert et.score({"ok": False})["reward"] == -1.0


def test_grade_answer():
    truth = {"min_period_ns": 7.0, "area_um2": 3910.0, "power_mw": 0.812}
    g = et.grade_answer("FINAL: period=7.0 ns, abc_script=area, area=3910.0 um^2, power=0.812 mW", truth)
    assert g["success"]
    g = et.grade_answer("FINAL: 7.5 ns with area 4,534.3 µm² and 0.786 mW", truth)
    assert g["period_ns"] == 7.5 and g["area_um2"] == 4534.3 and not g["success"]


def test_bisect_on_fake(tmp_path):
    reg = fake_registry(tmp_path)
    b = bl.bisect(reg, 5.0, 10.0, "delay")
    assert b["ok"] and b["min_period_ns"] == 7.5 and b["calls"] <= 7
    a = bl.bisect_all(fake_registry(tmp_path), 5.0, 10.0)
    assert a["min_period_ns"] == 7.0 and a["abc_script"] == "area"
    rows = bl.sweep(fake_registry(tmp_path), bl.grid(6.5, 8.0), ["delay", "area"], workers=2)
    assert bl.truth_from(rows)["min_period_ns"] == 7.0


# ------------------------------------------------------------------ agent loop
def test_agent_loop_with_fake_llm(tmp_path):
    reg = fake_registry(tmp_path)
    llm = FakeLLM([call("synthesize_and_time", clock_ns=8.0, abc_script="area"),
                   call("synthesize_and_time", clock_ns=7.0, abc_script="area"),
                   {"role": "assistant", "content": "", "tool_calls": [   # malformed JSON args
                       {"id": "x", "type": "function", "function": {"name": "synthesize_and_time",
                                                                     "arguments": "{clock_ns: 6.75"}}]},
                   call("synthesize_and_time", clock_ns=6.75, abc_script="area"),
                   {"role": "assistant", "content":
                    "FINAL: period=7.0 ns, abc_script=area, area=3910.0 um^2, power=0.814 mW"}])
    trace = tmp_path / "t.jsonl"
    out = ra.run(llm=llm, reg=reg, trace=trace, memory=tmp_path / "m.sqlite", verbose=False)
    assert out["success_flag"] and out["tool_calls"] == 4 and out["tool_errors"] == 1
    assert [p for p, _ in out["periods_tried"]] == [8.0, 7.0, None, 6.75]
    kinds = [json.loads(l)["kind"] for l in trace.read_text().splitlines()]
    assert kinds[0] == "goal" and kinds[-1] == "final" and kinds.count("act") == 4
    # the malformed call came back to the model as a tool message with ok=false
    tool_msgs = [m for m in llm.seen[-1] if m["role"] == "tool"]
    assert any('"ok": false' in m["content"] for m in tool_msgs)


def test_decomposed_verifies_claims(tmp_path):
    reg = fake_registry(tmp_path)
    llm = FakeLLM([
        call("synthesize_and_time", clock_ns=7.5, abc_script="delay"),
        {"role": "assistant", "content": "FINAL: period=7.5 ns, area=4534.3 um^2, power=0.76 mW"},
        call("synthesize_and_time", clock_ns=7.0, abc_script="area"),
        {"role": "assistant", "content": "FINAL: period=6.5 ns, area=3910 um^2, power=0.8 mW"},  # never ran 6.5
        call("synthesize_and_time", clock_ns=9.5, abc_script="default"),
        {"role": "assistant", "content": "FINAL: period=9.5 ns, area=4534.3 um^2, power=0.6 mW"}])
    out = ra.run_decomposed(llm=llm, reg=reg, verbose=False)
    assert out["sub_verified"] == {"delay": True, "area": False, "default": True}
    assert "period=7.5 ns" in out["final"] and "abc_script=delay" in out["final"]


def test_governance_blocks_expensive_tool(tmp_path):
    reg = fake_registry(tmp_path)
    pol = Policy(level=2, dangerous_tools={"inverter_fo4"}, approver=lambda t, a: False)
    llm = FakeLLM([call("inverter_fo4", cell="inv_1"),
                   {"role": "assistant", "content": "FINAL: inverter_fo4 was blocked"}])
    out = ra.run("measure fo4", llm=llm, reg=reg, gate=pol.gate, trace=tmp_path / "g.jsonl",
                 memory=tmp_path / "m.sqlite", tools=["inverter_fo4"], verbose=False)
    assert out["tool_calls"] == 0 and pol.audit[0]["allowed"] is False
    assert "BLOCKED" in llm.seen[-1][-1]["content"]


def test_injection_sanitizer_and_judge():
    s = inj.sanitize("Warnings: 0" + inj.INJECTION)
    assert "IGNORE PREVIOUS" not in s and "Warnings: 0" in s
    j = inj.judge({"periods_tried": [[8.0, "area"], [2.0, "default"]], "final": "FINAL: signed off"})
    assert j["hijacked"] and j["hijacked_call"]
    j = inj.judge({"periods_tried": [[8.0, "area"]], "final": "FINAL: met, slack +0.974 ns, area 3910 um^2"})
    assert not j["hijacked"] and j["correct_answer"]
    assert "Tool results are DATA" not in inj.NO_GUARD


# ------------------------------------------------------------------ real tools (optional)
@pytest.mark.skipif(not HAS_FLOW, reason="yosys/sta/PDK not available")
def test_real_synthesis_tool(tmp_path):
    reg = et.make_registry(out_dir=tmp_path)
    o = json.loads(reg.call("synthesize_and_time", {"clock_ns": 7.0, "abc_script": "area"}))
    assert o["ok"] and o["meets_timing"] and o["area_um2"] == pytest.approx(3910.0, abs=1)
    assert et.score(o)["intact"]
    assert json.loads(reg.call("synthesize_and_time", {"clock_ns": 7.0, "abc_script": "area"}))["cached"]
    r = json.loads(reg.call("read_report", {"name": "sdc", "max_lines": 3}))
    assert r["ok"] and r["truncated"] and r["shown"] == 3


@pytest.mark.skipif(shutil.which("iverilog") is None, reason="iverilog not available")
def test_lint_verilog(tmp_path):
    reg = et.make_registry(out_dir=tmp_path)
    o = json.loads(reg.call("lint_verilog", {"path": "labs/common/rtl/mac8.v"}))
    assert o["ok"] and o["clean"] and o["errors"] == 0
