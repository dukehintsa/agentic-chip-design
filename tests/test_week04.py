"""Week 4 smoke tests: VCD parser, Booth recoding, and (if tools exist) sim/formal/equivalence."""
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week04"
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(LAB))

import importlib.util  # noqa: E402

import vcd  # noqa: E402


def _lab():
    """Load labs/week04/run_lab.py under a unique name (other weeks also have run_lab.py)."""
    if "week04_run_lab" not in sys.modules:
        spec = importlib.util.spec_from_file_location("week04_run_lab", LAB / "run_lab.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["week04_run_lab"] = mod
        spec.loader.exec_module(mod)
    return sys.modules["week04_run_lab"]

HAS_IVERILOG = shutil.which("iverilog") is not None and shutil.which("vvp") is not None
HAS_YOSYS = shutil.which("yosys") is not None

SAMPLE_VCD = """$timescale 1ps $end
$scope module tb $end
$var wire 1 ! clk $end
$var reg 8 " a [7:0] $end
$upscope $end
$enddefinitions $end
#0
0!
b0 "
#5000
1!
b11111011 "
#10000
0!
"""


def test_vcd_reader(tmp_path):
    p = tmp_path / "t.vcd"
    p.write_text(SAMPLE_VCD)
    s = vcd.read_vcd(p, ["clk", "a"])
    assert s["clk"] == [(0, "0"), (5000, "1"), (10000, "0")]
    assert vcd.to_int(vcd.value_at(s["a"], 7000), 8, signed=True) == -5
    assert vcd.to_int("1x0") is None
    png = vcd.plot_waves(s, tmp_path / "w.png", t_end=10000, signed={"a": 8})
    assert png.exists() and png.stat().st_size > 1000


def booth_digits(b: int) -> list[int]:
    """Radix-4 Booth recoding of a signed 8-bit b, as in mul8_booth.v."""
    bits = [(b >> i) & 1 for i in range(8)]
    bx = [0] + bits                                   # bx[0] = b[-1]
    table = {0: 0, 1: 1, 2: 1, 3: 2, 4: -2, 5: -1, 6: -1, 7: 0}
    return [table[bx[2 * i] | bx[2 * i + 1] << 1 | bx[2 * i + 2] << 2] for i in range(4)]


def test_booth_recoding_exhaustive():
    for a in range(-128, 128):
        for b in range(-128, 128):
            assert sum(d * a * 4 ** i for i, d in enumerate(booth_digits(b))) == a * b


@pytest.mark.skipif(not HAS_IVERILOG, reason="iverilog not installed")
def test_testbench_passes_good_and_catches_bug(tmp_path):
    run_lab = _lab()
    good = run_lab.simulate(run_lab.MAC8, tmp_path, plusargs=["+seed=7", "+nrand=300", "+nbias=100"], tag="g")
    assert good["result"] == "PASS" and good["errors"] == 0
    assert good["coverage"][0] == good["coverage"][1]          # biased phase closes coverage
    bad = run_lab.simulate(run_lab.BUGGY, tmp_path, defines=["BUG_PRIO"],
                           plusargs=["+nrand=300", "+nbias=100"], tag="b")
    assert bad["result"] == "FAIL" and bad["errors"] > 0


@pytest.mark.skipif(not HAS_YOSYS, reason="yosys not installed")
def test_formal_property(tmp_path):
    run_lab = _lab()
    assert run_lab.prove(run_lab.MAC8, tmp_path, prop="p1_clr", tag="g")["status"] == "PROVEN"
    assert run_lab.prove(run_lab.BUGGY, tmp_path, defines=["BUG_PRIO"], prop="p1_clr", tag="b")["status"] == "FAIL"


@pytest.mark.skipif(not HAS_YOSYS, reason="yosys not installed")
def test_equivalence_counterexample(tmp_path):
    run_lab = _lab()
    r = run_lab.equivalence(tmp_path, defines=["BOOTH_BUG"], tag="bug")
    assert not r["equiv"]["equivalent"]
    cex = r["miter"]["counterexample"]
    assert cex["a"] * cex["b"] == cex["gold_p"] != cex["gate_p"]
