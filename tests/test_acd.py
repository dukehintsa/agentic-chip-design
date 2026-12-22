"""Unit tests for the shared acd library (no EDA tools or LLM needed)."""
import json

import pytest

from acd.governance import Policy
from acd.llm import LocalLLM, extract_json
from acd.memory import DesignMemory
from acd.tools import ToolRegistry


def test_tool_schema_and_call():
    reg = ToolRegistry()

    @reg.tool
    def area(w_um: float, h_um: float = 1.0) -> dict:
        """Rectangle area.

        Args:
            w_um: width in microns
        """
        return {"area_um2": w_um * h_um}

    s = reg.schemas()[0]["function"]
    assert s["name"] == "area"
    assert s["parameters"]["required"] == ["w_um"]
    assert s["parameters"]["properties"]["w_um"]["type"] == "number"
    assert s["parameters"]["properties"]["w_um"]["description"] == "width in microns"
    assert json.loads(reg.call("area", '{"w_um": 2, "h_um": 3}'))["area_um2"] == 6
    bad = json.loads(reg.call("area", '{"x": 1}'))
    assert bad["ok"] is False and "Unknown argument" in bad["error"]
    assert json.loads(reg.call("nope", "{}"))["ok"] is False
    assert json.loads(reg.call("area", "{not json"))["ok"] is False


def test_extract_json():
    assert extract_json('blah ```json\n{"a": 1}\n``` tail') == {"a": 1}
    assert extract_json('Answer: {"x": [1, 2]} done') == {"x": [1, 2]}
    assert extract_json("[3, 4]") == [3, 4]
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_llm_refuses_remote(monkeypatch):
    monkeypatch.delenv("ACD_ALLOW_REMOTE", raising=False)
    with pytest.raises(RuntimeError):
        LocalLLM(url="http://203.0.113.5:8080/v1")
    LocalLLM(url="http://127.0.0.1:9/v1")  # loopback is fine (not contacted)


def test_memory_pareto(tmp_path):
    m = DesignMemory(tmp_path / "m.sqlite")
    m.add_trial("t", {"x": 1}, {"area": 1, "delay": 5})
    m.add_trial("t", {"x": 2}, {"area": 2, "delay": 3})
    m.add_trial("t", {"x": 3}, {"area": 3, "delay": 4})   # dominated by x=2
    m.add_trial("t", {"x": 4}, {"area": 0.5}, status="fail")
    front = m.pareto("t", {"area": "min", "delay": "min"})
    assert sorted(t["params"]["x"] for t in front) == [1, 2]
    assert m.best("t", "delay")["params"]["x"] == 2
    m.note("t", "x=3 is dominated")
    assert "x=3 is dominated" in m.summary("t")


def test_governance_levels():
    p = Policy(level=2, dangerous_tools={"route"}, approver=lambda t, a: False, max_calls={"sta": 1})
    assert p.gate("sta", {})[0] is True
    assert p.gate("sta", {})[0] is False          # budget exhausted
    assert p.gate("route", {})[0] is False        # needs approval, denied
    p3 = Policy(level=3, dangerous_tools={"route"}, signoff_tools={"release"}, approver=lambda t, a: True)
    assert p3.gate("route", {})[0] is True
    assert p3.gate("release", {})[0] is True and p3.audit[-1]["why"] == "approved"
    assert Policy(level=5).gate("x", {})[0] is False


def test_agent_tool_subset_is_enforced():
    """Week 14 red-team finding: a tool hidden from the schema list could still be executed
    if the model named it (e.g. because an injected instruction told it to)."""
    from acd.agent import Agent
    from acd.llm import Usage

    reg = ToolRegistry()
    ran = []

    @reg.tool
    def safe() -> dict:
        """A visible tool."""
        ran.append("safe")
        return {}

    @reg.tool
    def release_tapeout() -> dict:
        """A hidden, dangerous tool."""
        ran.append("release_tapeout")
        return {}

    script = [{"role": "assistant", "content": "", "tool_calls": [
                  {"id": "1", "type": "function",
                   "function": {"name": "release_tapeout", "arguments": "{}"}}]},
              {"role": "assistant", "content": "FINAL: done"}]

    class FakeLLM:
        usage = Usage()

        def chat(self, messages, tools=None, **kw):
            assert [t["function"]["name"] for t in tools] == ["safe"]
            return script.pop(0)

    res = Agent(FakeLLM(), reg, tool_subset=["safe"], verbose=False).run("go")
    assert ran == [] and res.tool_calls == 0
    assert "allow-list" in res.messages[3]["content"]
