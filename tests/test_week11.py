"""Week 11 smoke tests: pass@k, code extraction, width lint, oracles, tools, and the agent
loops driven by a scripted fake LLM (no local LLM needed)."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week11"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(LAB))


def _load(name, file):
    key = f"week11_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, LAB / file)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return sys.modules[key]


ra = _load("rtlagent", "rtlagent.py")
T = _load("tasks", "tasks.py")
tri = _load("triage", "triage.py")

HAS_IV = shutil.which("iverilog") is not None and shutil.which("vvp") is not None
HAS_YOSYS = shutil.which("yosys") is not None
need_eda = pytest.mark.skipif(not (HAS_IV and HAS_YOSYS), reason="iverilog/yosys not installed")

GOOD_COUNTER = T.reference_source(T.TASKS["counter4"])
BAD_SATADD = """module satadd8 (input wire signed [7:0] a, input wire signed [7:0] b,
                output reg signed [7:0] y, output reg ovf);
    wire [7:0] sum;
    assign sum = a + b;
    always @(*) begin
        if (sum > 127) begin y = 127; ovf = 1; end
        else if (sum < -128) begin y = -128; ovf = 1; end
        else begin y = sum; ovf = 0; end
    end
endmodule
"""


# ------------------------------------------------------------ pure python
def test_pass_at_k_estimator():
    assert ra.pass_at_k(10, 0, 5) == 0.0
    assert ra.pass_at_k(10, 10, 1) == 1.0
    assert ra.pass_at_k(10, 3, 1) == pytest.approx(0.3)
    # 1 - C(7,5)/C(10,5) = 1 - 21/252
    assert ra.pass_at_k(10, 3, 5) == pytest.approx(1 - 21 / 252)
    assert ra.pass_at_k(5, 1, 5) == 1.0
    with pytest.raises(ValueError):
        ra.pass_at_k(3, 1, 5)


def test_extract_verilog():
    reply = "Here you go:\n```verilog\nmodule foo(input a); endmodule\n```\n```verilog\nmodule counter4(); endmodule\n```"
    assert ra.extract_verilog(reply, "counter4").startswith("module counter4")
    assert ra.extract_verilog("module counter4(); endmodule", "counter4")
    assert ra.extract_verilog("no code here", "counter4") is None


def test_width_checks_flag_classic_llm_bug():
    w = ra.width_checks(BAD_SATADD)
    assert any(x.startswith("WIDTH line 4") for x in w)
    assert any(x.startswith("UNSIGNED line 7") for x in w)
    for name in T.ORDER:                       # no false positives on the references
        assert ra.width_checks(T.reference_source(T.TASKS[name])) == []


def test_task_suite_consistency():
    assert T.ORDER == ["counter4", "shift8", "satadd8", "seqdet", "fifo4", "mac8"]
    for name in T.ORDER:
        t = T.TASKS[name]
        assert t.spec_path.exists() and t.tb.exists()
        assert f"module {name}" in t.spec()
        for _, port, _, _ in t.ports:          # every port is named in the visible spec
            assert port in t.spec()
        if t.mutants:
            assert len(T.mutant_sources(t)) == len(t.mutants)


def test_counterexample_text_parsing():
    log = """model found for base case: FAIL!
  Time Signal Name    Dec  Hex  Bin
     1 \\a            192   c0  11000000
     1 \\b            192   c0  11000000
     1 \\y            128   80  10000000
     1 \\r_y          128   80  10000000
     1 \\ovf            1    1         1
     1 \\r_ovf          0    0         0
"""
    rows = ra.counterexample_text(log, T.TASKS["satadd8"])
    assert rows == ["step 1: a=-64 b=-64 y=-128 ref_y=-128 ovf=1 ref_ovf=0  <-- assertion fails here"]


def test_triage_baseline_heuristic():
    src = "module m;\n  always @(posedge clk) begin\n    acc <= 20'sd0;\n    acc <= acc + addend;\n  end\nendmodule\n"
    sim = {"first_mismatches": ["MISMATCH t=1 cycle=1 acc=5 (exp 3) a_out=1 (exp 1)"]}
    assert tri.baseline_guess(src, sim) == 4


# -------------------------------------------------------------- EDA tools
@need_eda
def test_hidden_testbench_reference_and_mutant(tmp_path):
    t = T.TASKS["counter4"]
    f = tmp_path / "counter4.v"
    f.write_text(GOOD_COUNTER)
    assert ra.simulate_file(f, t, tmp_path / "sim")["result"] == "PASS"
    f.write_text(T.mutant_sources(t)[0])
    r = ra.simulate_file(f, t, tmp_path / "sim2")
    assert r["result"] == "FAIL" and r["errors"] > 0
    assert r["first_mismatches"][0].startswith("MISMATCH")
    assert r["waveform"][-1].endswith("<-- first mismatch")


@need_eda
def test_lint_reports_compact_errors(tmp_path):
    t = T.TASKS["satadd8"]
    f = tmp_path / "satadd8.v"
    f.write_text(BAD_SATADD.replace("assign sum = a + b;", "assign sum = a + b"))
    r = ra.lint_file(f, t, tmp_path / "l1")
    assert not r["ok"] and r["stage"] == "iverilog" and r["errors"][0].startswith("line ")
    f.write_text(BAD_SATADD)
    r = ra.lint_file(f, t, tmp_path / "l2")
    assert r["ok"] and any("WIDTH" in w for w in r["warnings"])
    # latch + wrong port width
    f.write_text("module satadd8(input [7:0] a, input [7:0] b, output reg [6:0] y, output reg ovf);\n"
                 "always @* begin if (a[0]) y = a; ovf = 0; end\nendmodule\n")
    r = ra.lint_file(f, t, tmp_path / "l3")
    assert not r["ok"] and r["latches"] and r["port_problems"]


@need_eda
def test_formal_check_proves_and_refutes(tmp_path):
    t = T.TASKS["satadd8"]
    f = tmp_path / "satadd8.v"
    f.write_text(T.reference_source(t))
    assert ra.formal_file(f, t, tmp_path / "f1")["status"] == "PROVEN"
    f.write_text(BAD_SATADD)
    r = ra.formal_file(f, t, tmp_path / "f2")
    assert r["status"] == "FAIL" and "assertion fails" in r["counterexample"][-1]


@need_eda
def test_formal_refuses_multiple_drivers(tmp_path):
    t = T.TASKS["counter4"]
    f = tmp_path / "counter4.v"
    f.write_text("module counter4(input clk, input rst_n, input en, input up, output reg [3:0] q);\n"
                 "always @(posedge clk) q <= q + 1;\nalways @(posedge clk) q <= q - 1;\nendmodule\n")
    assert ra.formal_file(f, t, tmp_path / "f")["status"] == "ERROR"


# ------------------------------------------------------ agents (fake LLM)
class _Usage:
    def __init__(self):
        self.calls = self.prompt_tokens = self.completion_tokens = 0

    def as_dict(self):
        return {"calls": self.calls}


class FakeLLM:
    """Returns canned messages in order; records what it was sent."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.usage = _Usage()
        self.seen = []

    def chat(self, messages, tools=None, temperature=None, seed=None, **kw):
        self.usage.calls += 1
        self.seen.append(messages)
        return self.replies.pop(0)


def _call(name, args, i=0):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c{i}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


BUGGY_COUNTER = GOOD_COUNTER.replace("posedge clk or negedge rst_n", "posedge clk")


@need_eda
def test_single_shot_and_repair_loop_with_fake_llm(tmp_path):
    t = T.TASKS["counter4"]
    a = ra.single_shot(FakeLLM([{"content": f"```verilog\n{GOOD_COUNTER}```"}]), t, tmp_path / "ss", 1)
    assert a.passed and a.formal == "PROVEN"
    llm = FakeLLM([{"content": f"```verilog\n{BUGGY_COUNTER}```"},
                   {"content": "no code, sorry"},
                   {"content": f"Fixed the reset.\n```verilog\n{GOOD_COUNTER}```"}])
    a = ra.repair_loop(llm, t, tmp_path / "rl", 1, budget=5)
    assert a.passed and a.candidates == 2 and llm.usage.calls == 3
    assert [e["event"] for e in a.trace] == ["sim", "no_code", "sim"]
    # feedback for round 2 contained the async-reset mismatch text
    assert "async reset" in llm.seen[1][-1]["content"]


@need_eda
def test_react_agent_with_fake_llm(tmp_path):
    t = T.TASKS["counter4"]
    llm = FakeLLM([
        _call("write_rtl", {"code": BUGGY_COUNTER}, 0),
        _call("lint", {}, 1),
        _call("simulate", {}, 2),
        {"role": "assistant", "content": "", "tool_calls": [   # malformed arguments
            {"id": "c3", "type": "function", "function": {"name": "write_rtl", "arguments": "{not json"}}]},
        _call("write_rtl", {"code": GOOD_COUNTER}, 4),
        _call("simulate", {}, 5),
        # never reached: the harness stops once the hidden testbench passes
    ])
    a = ra.react_agent(llm, t, tmp_path / "agent", 1, budget=3)
    assert a.passed and a.feedback_pass and a.candidates == 2
    assert llm.usage.calls == 6
    # older write_rtl code was compacted out of the context of later calls
    last_ctx = json.dumps(llm.seen[-1])
    assert "older version omitted" in last_ctx


@need_eda
def test_write_budget_enforced(tmp_path):
    ws = ra.Workspace(T.TASKS["counter4"], tmp_path, max_writes=1)
    ws.write_rtl(GOOD_COUNTER)
    reg = ws.registry()
    r = json.loads(reg.call("write_rtl", {"code": GOOD_COUNTER}))
    assert not r["ok"] and "budget" in r["error"]
    r = json.loads(reg.call("simulate", {}))
    assert r["result"] == "PASS"


@need_eda
def test_error_hints_and_duplicate_detection(tmp_path):
    t = T.TASKS["counter4"]
    f = tmp_path / "counter4.v"
    f.write_text(GOOD_COUNTER.replace("always @(posedge clk or negedge rst_n)", "always @posedge clk"))
    r = ra.lint_file(f, t, tmp_path / "l")
    assert not r["ok"] and "hint: event control needs parentheses" in r["errors"][0]
    ws = ra.Workspace(t, tmp_path / "ws")
    assert "warning" not in ws.write_rtl(GOOD_COUNTER)
    w = ws.write_rtl("// same design, new comment\n" + GOOD_COUNTER.replace("    ", "  "))
    assert "IDENTICAL to version 1" in w["warning"] and ws.last_dup_of == 1


@need_eda
def test_lint_undriven_output_and_local_declaration_hint(tmp_path):
    t = T.TASKS["counter4"]
    f = tmp_path / "counter4.v"
    f.write_text("module counter4(input clk, input rst_n, input en, input up, output reg [3:0] q);\n"
                 "reg [3:0] r;\nalways @(posedge clk) r <= r + 1;\nendmodule\n")
    r = ra.lint_file(f, t, tmp_path / "l1")
    assert not r["ok"] and "output 'q' is never assigned (no driver)" in r["errors"]
    f.write_text(GOOD_COUNTER.replace("else if (en) q <=", "else if (en) begin\n            q <= q;\n            signed [3:0] t = q;\n        end\n        else if (en) q <="))
    r = ra.lint_file(f, t, tmp_path / "l2")
    assert not r["ok"] and any("declarations are not allowed" in e for e in r["errors"])


def test_error_hint_table():
    assert "binary literal" in ra._hint_for("syntax error  | code: if (q == 4'b15) q <= 4'b0;")
    assert ra._hint_for("syntax error  | code: q <= 4'b1010;") is None
    assert "parentheses" in ra._hint_for("syntax error  | code: always @posedge clk begin")
    assert "Verilog-2001" in ra._hint_for("syntax error  | code: typedef enum logic [1:0] {A, B} st_t;")
