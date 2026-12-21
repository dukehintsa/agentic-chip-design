"""Week 5 smoke tests: SDC writer, report parsers, and (if tools + PDK exist) a real synth+STA run."""
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week05"))

import synth  # noqa: E402


def _has_pdk():
    try:
        return synth.pdk()["lib_tt"].exists()
    except Exception:
        return False


HAS_FLOW = shutil.which("yosys") is not None and shutil.which("sta") is not None and _has_pdk()

STAT = """
   Number of cells:                  5
     sky130_fd_sc_hd__dfrtp_1        2
     sky130_fd_sc_hd__nand2_1        3

   Chip area for module '\\top': 60.057600
     of which used for sequential elements: 50.048000 (83.33%)
"""

REPORT = """Startpoint: a[2] (input port clocked by clk)
Endpoint: _842_ (rising edge-triggered flip-flop clocked by clk)
Path Group: clk
Path Type: max

Fanout      Cap     Slew    Delay     Time   Description
---------------------------------------------------------------------------------
                            0.400    0.400 ^ input external delay
    11    0.027    0.130    0.088    0.488 ^ a[2] (in)
                   0.130    0.000    0.488 ^ _462_/A (sky130_fd_sc_hd__nand2_1)
     2    0.008    0.073    0.096    0.584 v _462_/Y (sky130_fd_sc_hd__nand2_1)
                   0.073    0.000    0.584 v _464_/B (sky130_fd_sc_hd__xor3_1)
     2    0.007    0.093    0.382    0.966 v _464_/X (sky130_fd_sc_hd__xor3_1)
                                     0.966   data arrival time

                            2.000    2.000   clock clk (rise edge)
                           -0.100    1.900   clock uncertainty
                           -0.120    1.780   library setup time
                                     1.780   data required time
---------------------------------------------------------------------------------
                                     1.780   data required time
                                    -0.966   data arrival time
---------------------------------------------------------------------------------
                                     0.814   slack (MET)
"""


def test_write_sdc(tmp_path):
    p = synth.write_sdc(tmp_path / "x.sdc", 4.0, false_path_from=["rst_n"])
    t = p.read_text()
    assert "create_clock -name clk -period 4 [get_ports clk]" in t
    assert "set_input_delay 0.8 -clock clk" in t
    assert "set_false_path -from [get_ports rst_n]" in t


def test_parsers():
    s = synth._parse_stat(STAT, "top")
    assert s["area_um2"] == pytest.approx(60.0576) and s["cell_count"] == 5 and s["flop_count"] == 2
    (p,) = synth._parse_paths(REPORT)
    assert p["startpoint"] == "a[2]" and "input port" in p["start_desc"]
    assert p["slack_ns"] == pytest.approx(0.814) and p["arrival_ns"] == pytest.approx(0.966)
    assert p["cells"] == ["sky130_fd_sc_hd__nand2_1", "sky130_fd_sc_hd__xor3_1"]


def test_min_period_estimate():
    # input path at P=2: arrival 0.966 incl. 0.4 input delay; margin m = 2 - 1.78 = 0.22
    p = synth._parse_paths(REPORT)[0]
    est = synth._min_period(p, 2.0, synth.DEFAULT_EXTRA)
    assert est == pytest.approx((0.966 - 0.4 + 0.22) / 0.8, abs=1e-4)


def test_unknown_extra_rejected():
    with pytest.raises(ValueError):
        synth._extra({"no_such_knob": 1})


@pytest.mark.skipif(not HAS_FLOW, reason="yosys/sta/SKY130 PDK not available")
def test_synth_and_sta_mac8(tmp_path):
    s = synth.synthesize([REPO / "labs/common/rtl/mac8.v"], "mac8", 10.0, tmp_path, abc_script="area")
    assert s["ok"], s["error"]
    assert s["flop_count"] == 36
    assert 2500 < s["area_um2"] < 6000
    t = synth.sta(s["netlist"], s["sdc"], synth.corner_libs()["tt"], tmp_path)
    assert t["ok"], t["error"]
    assert t["setup_slack_ns"] > 0 and t["hold_slack_ns"] > 0     # 10 ns is easy at tt
    assert t["wns_ns"] == 0.0 and 0 < t["power_mw"] < 10
    assert t["critical_path"]["n_cells"] > 5
