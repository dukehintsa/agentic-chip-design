"""Week 11 task suite: natural-language specs (visible) + hidden testbenches and references.

Each task has
  specs/<name>.md           the ONLY thing the LLM sees (spec + exact port list)
  hidden/tb_<name>.v        self-checking reference testbench (hidden oracle)
  hidden/<name>_ref.v       reference RTL, module <name>_ref (used for the formal equivalence
                            check and by the tests; never shown to the model)
mac8 reuses Week 4: labs/week04/tb/tb_mac8.v and labs/week04/formal/mac8_props.sv.

`wave` lists the signals shown in the waveform excerpt around the first failure:
(label, VCD leaf name, width, signed). Expected values come from the testbench model.
`mutants` are (old, new) text substitutions on the reference, used to measure the
mutation score of testbenches (the hidden ones, and LLM-written ones).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
W04 = REPO / "labs" / "week04"


@dataclass
class Task:
    name: str
    level: int                       # 1 = easiest
    ports: list                      # (dir, name, width, signed)
    tb: Path
    ref: Path | None                 # reference RTL (module <name>_ref) for formal equivalence
    props: Path | None = None        # hand-written property wrapper (mac8 only)
    clocked: bool = True
    formal_depth: int = 20          # BMC / induction depth for formal_check
    wave: list = field(default_factory=list)
    mutants: list = field(default_factory=list)

    @property
    def top(self) -> str:
        return self.name

    @property
    def spec_path(self) -> Path:
        return HERE / "specs" / f"{self.name}.md"

    def spec(self) -> str:
        return self.spec_path.read_text()

    def inputs(self):
        return [p for p in self.ports if p[0] == "input"]

    def outputs(self):
        return [p for p in self.ports if p[0] == "output"]


def _p(d, n, w=1, s=False):
    return (d, n, w, s)


TASKS: dict[str, Task] = {}


def _add(t: Task):
    TASKS[t.name] = t


H = HERE / "hidden"
_add(Task("counter4", 1,
          [_p("input", "clk"), _p("input", "rst_n"), _p("input", "en"), _p("input", "up"),
           _p("output", "q", 4)],
          H / "tb_counter4.v", H / "counter4_ref.v",
          wave=[("rst_n", "rst_n", 1, False), ("en", "en", 1, False), ("up", "up", 1, False),
                ("q", "q", 4, False), ("exp_q", "exp_q", 4, False)],
          mutants=[("q + 4'd1", "q + 4'd2"),                         # wrong increment
                   ("up ? q + 4'd1 : q - 4'd1", "up ? q - 4'd1 : q + 4'd1"),  # direction swapped
                   ("else if (en)", "else"),                          # enable ignored
                   ("posedge clk or negedge rst_n", "posedge clk")]))  # synchronous reset
_add(Task("shift8", 2,
          [_p("input", "clk"), _p("input", "rst_n"), _p("input", "load"), _p("input", "shift"),
           _p("input", "d", 8), _p("input", "sin"), _p("output", "q", 8), _p("output", "sout")],
          H / "tb_shift8.v", H / "shift8_ref.v",
          wave=[("rst_n", "rst_n", 1, False), ("load", "load", 1, False), ("shift", "shift", 1, False),
                ("d", "d", 8, False), ("sin", "sin", 1, False), ("q", "q", 8, False),
                ("exp_q", "exp_q", 8, False), ("sout", "sout", 1, False)],
          mutants=[("{q[6:0], sin}", "{sin, q[7:1]}"),               # shifts right
                   ("assign sout = q[7];", "assign sout = q[0];"),
                   ("else if (load)  q <= d;\n        else if (shift) q <= {q[6:0], sin};",
                    "else if (shift) q <= {q[6:0], sin};\n        else if (load)  q <= d;"),  # priority
                   ("{q[6:0], sin}", "{q[6:0], 1'b0}")]))
_add(Task("satadd8", 3,
          [_p("input", "a", 8, True), _p("input", "b", 8, True),
           _p("output", "y", 8, True), _p("output", "ovf")],
          H / "tb_satadd8.v", H / "satadd8_ref.v", clocked=False,
          mutants=[("wire signed [8:0] s = a + b;", "wire signed [8:0] s = {1'b0, a} + {1'b0, b};"),  # unsigned
                   ("y = 8'sd127;  ovf = 1'b1;", "y = 8'sd127;  ovf = 1'b0;"),
                   ("s < -9'sd128", "s < -9'sd127"),               # off by one
                   ("y = -8'sd128; ovf = 1'b1;", "y = 8'sd127; ovf = 1'b1;")]))
_add(Task("seqdet", 4,
          [_p("input", "clk"), _p("input", "rst_n"), _p("input", "din"), _p("output", "det")],
          H / "tb_seqdet.v", H / "seqdet_ref.v",
          wave=[("rst_n", "rst_n", 1, False), ("din", "din", 1, False),
                ("det", "det", 1, False), ("exp_det", "exp_det", 1, False)],
          mutants=[("S10:     st <= din ? S1 : S0;", "S10:     st <= S0;"),        # no overlap
                   ("S1:      st <= din ? S1 : S10;", "S1:      st <= din ? S0 : S10;"),
                   ("det <= (st == S10) && din;", "det <= (st == S10);"),
                   ("posedge clk or negedge rst_n", "posedge clk")]))
_add(Task("fifo4", 5,
          [_p("input", "clk"), _p("input", "rst_n"), _p("input", "wr_en"), _p("input", "rd_en"),
           _p("input", "din", 8), _p("output", "dout", 8), _p("output", "full"),
           _p("output", "empty"), _p("output", "count", 3)],
          H / "tb_fifo4.v", H / "fifo4_ref.v", formal_depth=10,
          wave=[("rst_n", "rst_n", 1, False), ("wr_en", "wr_en", 1, False), ("rd_en", "rd_en", 1, False),
                ("din", "din", 8, False), ("dout", "dout", 8, False), ("exp_dout", "exp_dout", 8, False),
                ("count", "count", 3, False), ("exp_count", "exp_count", 3, False)],
          mutants=[("wire do_wr = wr_en && !full;", "wire do_wr = wr_en;"),       # overflow
                   ("wire do_rd = rd_en && !empty;", "wire do_rd = rd_en;"),
                   ("assign full  = (count == 3'd4);", "assign full  = (count == 3'd3);"),
                   ("dout <= mem[rp];", "dout <= mem[wp];")]))
_add(Task("mac8", 6,
          [_p("input", "clk"), _p("input", "rst_n"), _p("input", "en"), _p("input", "clr"),
           _p("input", "a", 8, True), _p("input", "b", 8, True), _p("output", "a_out", 8, True),
           _p("output", "b_out", 8, True), _p("output", "acc", 20, True)],
          W04 / "tb" / "tb_mac8.v", None, props=W04 / "formal" / "mac8_props.sv",
          wave=[("rst_n", "rst_n", 1, False), ("en", "en", 1, False), ("clr", "clr", 1, False),
                ("a", "a", 8, True), ("b", "b", 8, True), ("acc", "acc", 20, True),
                ("exp_acc", "m_acc", 32, True), ("a_out", "a_out", 8, True), ("exp_a_out", "m_a", 32, True)]))

ORDER = ["counter4", "shift8", "satadd8", "seqdet", "fifo4", "mac8"]


def reference_source(task: Task) -> str:
    """Reference RTL renamed to the task's module name (for tests / mutation experiments)."""
    if task.name == "mac8":
        return (REPO / "labs" / "common" / "rtl" / "mac8.v").read_text()
    return task.ref.read_text().replace(f"module {task.name}_ref", f"module {task.name}")


def mutant_sources(task: Task) -> list[str]:
    ref = reference_source(task)
    out = []
    for old, new in task.mutants:
        if old not in ref:
            raise ValueError(f"mutant pattern not found in {task.name}: {old!r}")
        out.append(ref.replace(old, new, 1))
    return out
