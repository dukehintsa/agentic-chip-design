"""Week 6 smoke tests: flow.py script generation, parsers and knobs (fast, no full P&R).

The EDA-dependent tests only run the cheap front of the flow (synth + floorplan, a few seconds)
and are skipped when yosys/openroad or the SKY130 PDK are not available (e.g. in CI).
"""
import importlib
import inspect
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LAB = REPO / "labs" / "week06"


def _load():
    saved = sys.modules.pop("flow", None)
    sys.path.insert(0, str(LAB))
    try:
        return importlib.import_module("flow")
    finally:
        sys.path.remove(str(LAB))
        sys.modules.pop("flow", None)
        if saved is not None:
            sys.modules["flow"] = saved


flow = _load()


def _pdk_ok():
    try:
        from acd.eda import pdk
        return pdk()["tlef"].exists()
    except Exception:
        return False


HAVE_EDA = all(shutil.which(t) for t in ("yosys", "openroad")) and _pdk_ok()

TLEF_SNIPPET = """
LAYER li1
  TYPE ROUTING ;
  DIRECTION VERTICAL ;
  PITCH 0.46 0.34 ;
  OFFSET 0.23 0.17 ;
END li1
LAYER mcon
  TYPE CUT ;
END mcon
LAYER met1
  TYPE ROUTING ;
  DIRECTION HORIZONTAL ;
  PITCH 0.34 ;
  OFFSET 0.17 ;
END met1
LAYER met5
  TYPE ROUTING ;
  PITCH 3.4 ;
END met5
"""


def test_tech_tracks_parser(tmp_path):
    p = tmp_path / "t.tlef"
    p.write_text(TLEF_SNIPPET)
    tr = flow.tech_tracks(p)
    assert tr["li1"] == (0.23, 0.46, 0.17, 0.34)
    assert tr["met1"] == (0.17, 0.34, 0.17, 0.34)
    assert tr["met5"] == (1.7, 3.4, 1.7, 3.4)      # default offset = pitch/2
    assert "mcon" not in tr                          # cut layers get no tracks


@pytest.mark.skipif(not _pdk_ok(), reason="SKY130 PDK not installed")
def test_sky130_tracks_match_brief():
    from acd.eda import pdk
    tr = flow.tech_tracks(pdk()["tlef"])
    pitches = {k: (v[1], v[3]) for k, v in tr.items()}
    assert pitches == {"li1": (0.46, 0.34), "met1": (0.34, 0.34), "met2": (0.46, 0.46),
                       "met3": (0.68, 0.68), "met4": (0.92, 0.92), "met5": (3.4, 3.4)}


def test_parsers():
    power = ("Group  Internal  Switching  Leakage  Total\n"
             "Total                  5.62e-04   4.75e-04   3.45e-09   1.04e-03 100.0%\n")
    assert flow.parse_power_mw(power) == pytest.approx(1.04)
    drt = ("[INFO DRT-0199]   Number of violations = 3.\n[INFO DRT-0199]   Number of violations = 0.\n"
           "Total wire length = 9409 um.\nTotal number of vias = 3134.\n[INFO ANT-0002] Found 0 net violations.\n")
    d = flow.parse_drt(drt)
    assert d == {"route_wirelength_um": 9409.0, "route_vias": 3134, "drt_violations": 0,
                 "antenna_violations": 0}
    grt = ("Total             8937          1134           12.69%             0 /  0 /  0\n"
           "[INFO GRT-0018] Total wirelength: 14855 um\n")
    assert flow.parse_grt(grt) == {"grt_wirelength_um": 14855.0, "grt_usage_pct": 12.69, "grt_overflow": 0}
    sk = "Latency      CRPR       Skew\n_808_/CLK ^\n   0.27\n_823_/CLK ^\n   0.28      0.00      -0.01\n"
    assert flow.parse_skew(sk) == {"clock_latency_ns": 0.28, "clock_skew_ns": 0.01}
    ir = ("ACD_IR VPWR\n###### IR report ######\nWorstcase IR drop: 6.11e-04 V\n#######\n"
          "ACD_IR VGND\n###### IR report ######\nWorstcase IR drop: 5.83e-04 V\n#######\n")
    assert flow.parse_ir(ir) == {"ir_drop_vpwr_mv": 0.611, "ir_drop_vgnd_mv": 0.583}
    assert flow.parse_lvs("Final result: Circuits match uniquely.\n")["lvs_match"] is True
    assert flow.parse_lvs("Final result: Netlists do not match.\n")["lvs_match"] is False
    assert flow._metrics("ACD_METRIC setup_ws=-0.12\nACD_METRIC parasitics=rcx\n") == \
        {"setup_ws": -0.12, "parasitics": "rcx"}


def test_knobs_match_signature():
    """Week 12 agents build their tool schema from KNOBS: defaults must equal run_flow's."""
    sig = inspect.signature(flow.run_flow)
    for name, (default, rng, desc) in flow.KNOBS.items():
        assert name in sig.parameters, name
        assert sig.parameters[name].default == default, name
        assert desc
        if isinstance(rng, tuple) and len(rng) == 2 and all(isinstance(v, (int, float)) for v in rng) \
                and not isinstance(default, bool):
            assert rng[0] <= default <= rng[1], name


def test_scripts_contain_key_commands(tmp_path):
    from acd.eda import pdk
    try:
        P = pdk()
    except RuntimeError:
        pytest.skip("SKY130 PDK not installed")
    P["rcx"] = None
    k = dict(top="mac8", clock_ns=10.0, core_util=0.4, aspect=1.0, place_density=0.6,
             cts_buf="sky130_fd_sc_hd__clkbuf_4", cts_root_buf="sky130_fd_sc_hd__clkbuf_16",
             synth_abc="delay", timing_driven=True, routability_driven=True, repair_timing=True,
             grt_adjust=0.3, pdn_pitch_um=27.2, core_margin_um=12.0, tapcell_dist_um=13.0,
             io_delay_frac=0.2, drt_end_iter=64, max_route_layer="met5", threads=2)
    if not P["tlef"].exists():
        pytest.skip("SKY130 PDK not installed")
    fp = flow._or_script("floorplan", P, k, tmp_path)
    assert "initialize_floorplan -site unithd -utilization 40.0 -aspect_ratio 1.0" in fp
    assert "make_tracks met5 -x_offset 1.7 -x_pitch 3.4" in fp
    assert "tapcell" in fp
    assert "pdngen" in flow._or_script("pdn", P, k, tmp_path)
    assert "-density 0.6 -timing_driven -routability_driven" in flow._or_script("gpl", P, k, tmp_path)
    assert "-buf_list {sky130_fd_sc_hd__clkbuf_4}" in flow._or_script("cts", P, k, tmp_path)
    fin = flow._or_script("finish", P, k, tmp_path)
    assert "estimate_parasitics -global_routing" in fin and "acd_gc" in fin   # no RCX deck -> estimate
    assert "-dont_use" in flow._yosys_script([Path("x.v")], "mac8", P["lib_tt"], "area", 10, tmp_path)
    with pytest.raises(ValueError):
        flow._yosys_script([Path("x.v")], "mac8", P["lib_tt"], "turbo", 10, tmp_path)


@pytest.mark.skipif(not HAVE_EDA, reason="yosys/openroad/PDK not available")
def test_front_of_flow_runs(tmp_path):
    m = flow.run_flow(REPO / "labs" / "common" / "rtl" / "mac8.v", "mac8", clock_ns=10.0,
                      out_dir=tmp_path, core_util=0.4, stop_after="floorplan", threads=2)
    assert m["ok"], m["error_tail"]
    assert m["stages"]["synth"]["status"] == "ok" and m["stages"]["floorplan"]["status"] == "ok"
    assert m["stages"]["drt"]["status"] == "skipped"
    assert 8_000 < m["die_area_um2"] < 30_000
    assert 0.3 < m["core_util"] < 0.6


@pytest.mark.skipif(not HAVE_EDA, reason="yosys/openroad/PDK not available")
def test_structured_failure(tmp_path):
    """A broken input must come back as a named failed stage with log lines, not an exception."""
    bad = tmp_path / "bad.v"
    bad.write_text("module mac8(input clk; endmodule\n")
    m = flow.run_flow(bad, "mac8", out_dir=tmp_path / "o", stop_after="floorplan", threads=1)
    assert m["ok"] is False and m["failed_stage"] == "synth"
    assert m["error_tail"]
    assert m["stages"]["floorplan"]["status"] == "skipped"
