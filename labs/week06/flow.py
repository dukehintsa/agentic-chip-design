#!/usr/bin/env python3
"""Week 6 -- a small, staged, open-source RTL-to-GDSII flow for SKY130 (sky130_fd_sc_hd).

    synth -> floorplan -> pdn -> gpl -> dpl -> cts -> grt -> drt -> finish -> gds -> drc -> lvs -> image
    (yosys)  (------------------------- OpenROAD, one process per stage, .odb hand-off ------------)
                                                                    (magic)  (magic) (magic+netgen) (klayout)

Every knob that a human (Week 6) or an agent (Week 12) may want to tune is a keyword
argument of `run_flow()`, and `run_flow()` always returns a flat, JSON-serialisable dict:

    >>> from flow import run_flow
    >>> m = run_flow("labs/common/rtl/mac8.v", "mac8", clock_ns=10.0, out_dir="runs/week06/demo")
    >>> m["ok"], m["wns_ns"], m["drc_violations"], m["lvs_match"]

On failure `m["ok"] is False`, `m["failed_stage"]` names the stage and `m["error_tail"]`
holds the last log lines. Nothing is raised for tool failures.

Run `python flow.py --help` for the command-line interface.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import grep_float, pdk, run, run_dir  # noqa: E402

LIB = "sky130_fd_sc_hd"
STAGES = ["synth", "floorplan", "pdn", "gpl", "dpl", "cts", "grt", "drt", "finish",
          "gds", "drc", "lvs", "image"]
SIGNOFF_STAGES = {"gds", "drc", "lvs", "image"}

# Knob table: (default, allowed range / choices, one-line description). Week 12 agents read
# this to build their tool schema, so keep it the single source of truth for defaults.
KNOBS: dict[str, tuple] = {
    "clock_ns":       (10.0, (2.0, 50.0), "clock period in ns (SDC create_clock)"),
    "core_util":      (0.40, (0.10, 0.80), "target core utilisation for initialize_floorplan"),
    "aspect":         (1.00, (0.25, 4.0), "core aspect ratio = height / width"),
    "core_margin_um": (12.0, (6.0, 40.0), "die-to-core spacing; holds the met4/met5 PDN ring"),
    "place_density":  (0.60, (0.30, 0.95), "RePlAce target density (global_placement -density)"),
    "timing_driven":  (True, (False, True), "global_placement -timing_driven"),
    "routability_driven": (True, (False, True), "global_placement -routability_driven"),
    "cts_buf":        (f"{LIB}__clkbuf_4", None, "CTS leaf/tree buffer master"),
    "cts_root_buf":   (f"{LIB}__clkbuf_16", None, "CTS root buffer master"),
    "synth_abc":      ("delay", ("delay", "area"), "ABC mapping goal in yosys"),
    "repair_timing":  (True, (False, True), "run repair_timing -setup/-hold after CTS"),
    "grt_adjust":     (0.30, (0.0, 0.9), "global-route capacity reduction on met1..met5"),
    "pdn_pitch_um":   (27.2, (10.0, 80.0), "met4/met5 strap pitch"),
    "tapcell_dist_um": (13.0, (5.0, 14.0), "max distance between well taps (sky130: 2x7.5um rule)"),
    "io_delay_frac":  (0.20, (0.0, 0.6), "input/output delay as a fraction of the clock period"),
    "max_route_layer": ("met3", ("met3", "met4", "met5"), "top signal/clock routing layer "
                        "(met3 default: avoids met2-met3-met4 jogs that leave met3 min-area errors)"),
    "drt_end_iter":   (64, (5, 64), "TritonRoute max search-and-repair iterations"),
}


# ---------------------------------------------------------------- PDK helpers
def tech_tracks(tlef: Path) -> dict[str, tuple[float, float, float, float]]:
    """Parse routing-layer PITCH/OFFSET from the tech LEF -> {layer: (xoff, xpitch, yoff, ypitch)}.

    LEF allows `PITCH p ;` or `PITCH px py ;` (same for OFFSET). sky130 li1 uses the two-value
    form (0.46 x 0.34); the others are isotropic.
    """
    tracks: dict[str, tuple[float, float, float, float]] = {}
    layer, typ, pitch, off = None, None, None, None
    for raw in Path(tlef).read_text().splitlines():
        line = raw.strip()
        m = re.match(r"LAYER\s+(\S+)\s*$", line)
        if m:
            layer, typ, pitch, off = m.group(1), None, None, None
            continue
        if layer is None:
            continue
        if line.startswith("TYPE"):
            typ = line.split()[1]
        elif line.startswith("PITCH"):
            v = [float(x) for x in line.replace(";", "").split()[1:]]
            pitch = (v[0], v[-1])
        elif line.startswith("OFFSET"):
            v = [float(x) for x in line.replace(";", "").split()[1:]]
            off = (v[0], v[-1])
        elif line.startswith(f"END {layer}"):
            if typ == "ROUTING" and pitch:
                off = off or (pitch[0] / 2, pitch[1] / 2)
                tracks[layer] = (off[0], pitch[0], off[1], pitch[1])
            layer = None
    return tracks


def rcx_rules(root: Path) -> Path | None:
    """OpenRCX rule deck shipped with the PDK (LibreLane/OpenLane layout), if any."""
    for sub in ("librelane", "openlane"):
        for name in ("rules.openrcx.sky130A.nom.calibre", "rules.openrcx.sky130A.nom.spef_extractor"):
            p = root / "libs.tech" / sub / name
            if p.exists():
                return p
    return None


# ---------------------------------------------------------------- stage scripts
def _yosys_script(rtl: list[Path], top: str, lib: Path, abc: str, clock_ns: float, out: Path) -> str:
    reads = "\n".join(f"read_verilog -sv {p}" for p in rtl)
    dont = f"-dont_use {LIB}__probe_p_8 -dont_use {LIB}__probec_p_8 -dont_use *lpflow*"
    if abc == "delay":
        abc_cmd = f"abc -D {int(clock_ns * 1000)} -liberty {lib} {dont}"
    elif abc == "area":
        abc_cmd = (f"abc -liberty {lib} {dont} "
                   "-script +strash;dch,-f;map,-a;topo;dnsize;stime,-p")
    else:
        raise ValueError(f"synth_abc must be 'delay' or 'area', got {abc!r}")
    return f"""{reads}
hierarchy -check -top {top}
synth -top {top} -flatten
dfflibmap -liberty {lib}
{abc_cmd}
setundef -zero
splitnets
opt_clean -purge
hilomap -singleton -hicell {LIB}__conb_1 HI -locell {LIB}__conb_1 LO
insbuf -buf {LIB}__buf_2 A X
opt_clean -purge
tee -o {out / 'synth_stat.txt'} stat -liberty {lib}
write_verilog -noattr -noexpr -nohex -nodec {out / 'synth.v'}
"""


def _sdc(clock_port: str, clock_ns: float, io_frac: float) -> str:
    d = io_frac * clock_ns
    return f"""# generated by labs/week06/flow.py
create_clock -name core_clk -period {clock_ns} [get_ports {clock_port}]
set_clock_uncertainty 0.25 [get_clocks core_clk]
set_clock_transition 0.15 [get_clocks core_clk]
set non_clk [delete_from_list [all_inputs] [get_ports {clock_port}]]
set_input_delay  {d:.3f} -clock core_clk $non_clk
set_output_delay {d:.3f} -clock core_clk [all_outputs]
set_driving_cell -lib_cell {LIB}__inv_2 -pin Y $non_clk
set_load 0.0334 [all_outputs]
"""


_TCL_HEADER = """# --- common header (generated) ---
proc acd_metric {key val} { puts "ACD_METRIC $key=$val" }
proc acd_slack {} {
  acd_metric setup_ws [sta::format_time [sta::worst_slack_cmd max] 4]
  acd_metric setup_tns [sta::format_time [sta::total_negative_slack_cmd max] 4]
  acd_metric hold_ws [sta::format_time [sta::worst_slack_cmd min] 4]
}
proc acd_area {} {
  set block [ord::get_db_block]
  set core [$block getCoreArea]
  set die  [$block getDieArea]
  set dbu  [$block getDefUnits]
  acd_metric die_w  [expr {double([$die dx]) / $dbu}]
  acd_metric die_h  [expr {double([$die dy]) / $dbu}]
  acd_metric core_w [expr {double([$core dx]) / $dbu}]
  acd_metric core_h [expr {double([$core dy]) / $dbu}]
  set std 0.0; set n 0
  foreach inst [$block getInsts] {
    set m [$inst getMaster]
    if {[$m isFiller]} { continue }
    set std [expr {$std + double([$m getWidth]) * [$m getHeight] / $dbu / $dbu}]
    incr n
  }
  acd_metric cell_area $std
  acd_metric instances $n
}
proc acd_gc {} {
  # Rules are re-declared in every stage so that cells added later (CTS buffers, diodes,
  # fillers/decaps) also get VPWR/VGND/VPB/VNB tied -- otherwise LVS sees floating supplies.
  add_global_connection -net VPWR -pin_pattern {^VPWR$} -power
  add_global_connection -net VPWR -pin_pattern {^VPB$}
  add_global_connection -net VGND -pin_pattern {^VGND$} -ground
  add_global_connection -net VGND -pin_pattern {^VNB$}
  global_connect
}
set_thread_count {threads}
read_liberty {lib}
"""


def _or_script(stage: str, P: dict, k: dict, w: Path) -> str:
    """Return the OpenROAD Tcl script body for one stage. `w` is the work dir."""
    hdr = _TCL_HEADER.replace("{threads}", str(k["threads"])).replace("{lib}", str(P["lib_tt"]))
    prev = STAGES[STAGES.index(stage) - 1]  # each script reads its predecessor's checkpoint
    load = f"read_db {w / (prev + '.odb')}\nread_sdc {w / 'constraints.sdc'}\n"
    rc = "set_wire_rc -signal -layer met2\nset_wire_rc -clock -layer met5\n"
    save = ("acd_gc\n" if stage not in ("floorplan",) else "") + f"write_db {w / (stage + '.odb')}\n"
    top = k["top"]
    if stage == "floorplan":
        tr = tech_tracks(P["tlef"])
        tracks = "\n".join(f"make_tracks {L} -x_offset {v[0]} -x_pitch {v[1]} -y_offset {v[2]} -y_pitch {v[3]}"
                           for L, v in tr.items())
        m = k["core_margin_um"]
        return hdr + f"""read_lef {P['tlef']}
read_lef {P['lef']}
read_verilog {w / 'synth.v'}
link_design {top}
read_sdc {w / 'constraints.sdc'}
initialize_floorplan -site unithd -utilization {k['core_util'] * 100:.1f} -aspect_ratio {k['aspect']} -core_space {m}
{tracks}
tapcell -distance {k['tapcell_dist_um']} -tapcell_master {LIB}__tapvpwrvgnd_1 -endcap_master {LIB}__decap_3
remove_buffers
place_pins -hor_layers met3 -ver_layers met2 -random -random_seed 1
acd_area
report_design_area
{save}"""
    if stage == "pdn":
        p = k["pdn_pitch_um"]
        return hdr + load + f"""acd_gc
set_voltage_domain -name CORE -power VPWR -ground VGND
define_pdn_grid -name stdcell -voltage_domains CORE
add_pdn_ring   -grid stdcell -layers {{met4 met5}} -widths {{1.6 1.6}} -spacings {{1.7 1.7}} -core_offsets {{2 2}}
add_pdn_stripe -grid stdcell -layer met1 -width 0.48 -followpins
add_pdn_stripe -grid stdcell -layer met4 -width 1.6 -pitch {p} -offset {p / 2:.2f} -extend_to_core_ring
add_pdn_stripe -grid stdcell -layer met5 -width 1.6 -pitch {p} -offset {p / 2:.2f} -extend_to_core_ring
add_pdn_connect -grid stdcell -layers {{met1 met4}}
add_pdn_connect -grid stdcell -layers {{met4 met5}}
pdngen
check_power_grid -net VPWR
check_power_grid -net VGND
{save}"""
    if stage == "gpl":
        flags = (" -timing_driven" if k["timing_driven"] else "") + \
                (" -routability_driven" if k["routability_driven"] else "")
        return hdr + load + rc + f"""set_dont_use [get_lib_cells {{*/{LIB}__probe* */{LIB}__lpflow*}}]
global_placement -skip_io -density {k['place_density']}
place_pins -hor_layers met3 -ver_layers met2
global_placement -density {k['place_density']}{flags}
estimate_parasitics -placement
acd_slack
{save}"""
    if stage == "dpl":
        return hdr + load + rc + f"""set_dont_use [get_lib_cells {{*/{LIB}__probe* */{LIB}__lpflow*}}]
estimate_parasitics -placement
repair_design -max_utilization 90
repair_tie_fanout -separation 5 {LIB}__conb_1/HI
repair_tie_fanout -separation 5 {LIB}__conb_1/LO
detailed_placement
optimize_mirroring
check_placement -verbose
estimate_parasitics -placement
acd_slack
acd_area
{save}"""
    if stage == "cts":
        rt = ""
        if k["repair_timing"]:
            rt = """repair_timing -setup -max_utilization 90
repair_timing -hold -hold_margin 0.05 -max_utilization 90
"""
        return hdr + load + rc + f"""set_dont_use [get_lib_cells {{*/{LIB}__probe* */{LIB}__lpflow*}}]
clock_tree_synthesis -root_buf {k['cts_root_buf']} -buf_list {{{k['cts_buf']}}} -sink_clustering_enable
set_propagated_clock [all_clocks]
repair_clock_nets
estimate_parasitics -placement
{rt}detailed_placement
check_placement
estimate_parasitics -placement
report_cts
report_clock_skew -setup
acd_slack
acd_area
{save}"""
    if stage == "grt":
        return hdr + load + rc + f"""set_propagated_clock [all_clocks]
set_routing_layers -signal met1-{k['max_route_layer']} -clock met1-{k['max_route_layer']}
set_global_routing_layer_adjustment met1-{k['max_route_layer']} {k['grt_adjust']}
global_route -guide_file {w / 'route.guide'} -congestion_iterations 50 -verbose
repair_antennas {LIB}__diode_2 -iterations 3
detailed_placement
check_placement
global_route -start_incremental
global_route -end_incremental
write_guides {w / 'route.guide'}
estimate_parasitics -global_routing
acd_slack
{save}"""
    if stage == "drt":
        return hdr + load + f"""read_guides {w / 'route.guide'}
set_propagated_clock [all_clocks]
detailed_route -output_drc {w / 'drt_drc.rpt'} -bottom_routing_layer met1 -top_routing_layer {k['max_route_layer']} \\
  -droute_end_iter {k['drt_end_iter']} -verbose 1
check_antennas
{save}"""
    if stage == "finish":
        rcx = P.get("rcx")
        if rcx:
            par = f"""define_process_corner -ext_model_index 0 X
extract_parasitics -ext_model_file {rcx}
write_spef {w / (top + '.spef')}
read_spef {w / (top + '.spef')}
acd_metric parasitics rcx
"""
        else:  # no rule deck available: fall back to layer-RC estimates from the global-route guides
            par = rc + f"read_guides {w / 'route.guide'}\nestimate_parasitics -global_routing\nacd_metric parasitics estimate\n"
        return hdr + load + f"""filler_placement {{{LIB}__decap_* {LIB}__fill_*}}
check_placement
set_propagated_clock [all_clocks]
{par}report_checks -path_delay max -format full_clock_expanded -digits 3 > {w / 'sta_max.rpt'}
report_checks -path_delay min -format full_clock_expanded -digits 3 > {w / 'sta_min.rpt'}
report_wns
report_tns
report_worst_slack -max
report_worst_slack -min
report_check_types -max_slew -max_capacitance -max_fanout -violators
report_power
report_clock_skew -setup
# static IR drop (PDNSim). No bump file -> PDNSim puts one supply bump at the die centre.
set_pdnsim_net_voltage -net VPWR -voltage 1.8
set_pdnsim_net_voltage -net VGND -voltage 0.0
puts "ACD_IR VPWR"
analyze_power_grid -net VPWR
puts "ACD_IR VGND"
analyze_power_grid -net VGND
acd_slack
acd_area
acd_gc
write_def {w / (top + '.def')}
write_verilog {w / (top + '.v')}
write_verilog -include_pwr_gnd -remove_cells {{{LIB}__fill_* {LIB}__tapvpwrvgnd_*}} {w / (top + '_pwr.v')}
{save}"""
    raise KeyError(stage)


def _magic_gds_script(P: dict, top: str, w: Path) -> str:
    """DEF -> GDS with magic, reading full cell layouts from the PDK GDS (not abstracts)."""
    return f"""drc off
gds readonly true
gds rescale false
gds read {P['gds']}
lef read {P['tlef']}
def read {w / (top + '.def')}
load {top}
select top cell
gds write {w / (top + '.gds')}
# extraction for LVS (same session, so ports come straight from the DEF pins)
extract do local
extract no capacitance
extract no coupling
extract all
ext2spice lvs
ext2spice -o {w / (top + '_layout.spice')}
puts "ACD_METRIC gds_ok=1"
quit -noprompt
"""


def _magic_drc_script(P: dict, top: str, w: Path) -> str:
    return f"""gds readonly true
gds rescale false
gds read {w / (top + '.gds')}
load {top}
select top cell
drc euclidean on
drc style drc(full)
drc check
drc catchup
set n [drc list count total]
if {{$n eq ""}} {{ set n 0 }}
puts "ACD_METRIC magic_drc=$n"
set fp [open {w / 'magic_drc.rpt'} w]
foreach {{why boxes}} [drc listall why] {{
  puts $fp "[llength $boxes]\t$why"
  foreach b $boxes {{ puts $fp "    $b" }}
}}
close $fp
quit -noprompt
"""


def _netgen_script(P: dict, top: str, w: Path) -> str:
    return f"""set l [readnet spice {w / (top + '_layout.spice')}]
set s [readnet spice {P['cell_spice']}]
readnet verilog {w / (top + '_pwr.v')} $s
lvs "$l {top}" "$s {top}" {P['netgen_setup']} {w / 'lvs.rpt'} -json
"""


_KLAYOUT_IMG = r"""
# run as: klayout -zz -r render.py -rd gds=... -rd lyp=... -rd png=... -rd width=1600
import pya
w = int(width)  # noqa: F821  (gds, lyp, png, width are injected by klayout -rd)
lv = pya.LayoutView()
lv.load_layout(gds, 0)
lv.load_layer_props(lyp)
lv.max_hier()
lv.set_config("background-color", "#ffffff")
lv.set_config("grid-visible", "false")
lv.set_config("text-visible", "false")
lv.zoom_fit()
try:  # optional -rd box=x0,y0,x1,y1 (um) for a zoomed view
    lv.zoom_box(pya.DBox(*[float(v) for v in box.split(",")]))  # noqa: F821
except NameError:
    pass
lv.save_image(png, w, w)
"""


def render_gds(gds: str | Path, png: str | Path, width: int = 1600, box=None) -> bool:
    """Render a GDS to PNG with KLayout in batch mode (no GUI/X server needed)."""
    scr = Path(png).with_suffix(".render.py")
    scr.write_text(_KLAYOUT_IMG)
    lyp = pdk()["klayout_tech"] / "tech" / "sky130A.lyp"
    cmd = ["klayout", "-zz", "-r", str(scr), "-rd", f"gds={gds}", "-rd", f"lyp={lyp}",
           "-rd", f"png={png}", "-rd", f"width={width}"]
    if box:
        cmd += ["-rd", "box=" + ",".join(str(v) for v in box)]
    run(cmd, timeout=300)
    scr.unlink(missing_ok=True)
    return Path(png).exists()


# ---------------------------------------------------------------- parsing
def _metrics(text: str) -> dict:
    out = {}
    for k, v in re.findall(r"^ACD_METRIC (\w+)=(\S+)", text, flags=re.M):
        try:
            out[k] = float(v)
        except ValueError:
            out[k] = v
    return out


def parse_power_mw(text: str) -> float | None:
    """`report_power` -> total power in mW (last 'Total' row, 4th numeric column is watts)."""
    m = re.findall(r"^Total\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", text, flags=re.M)
    if not m:
        return None
    return round(float(m[-1][3]) * 1e3, 4)


def parse_skew(text: str) -> dict:
    """`report_clock_skew` -> {"clock_latency_ns": max sink latency, "clock_skew_ns": |skew|}."""
    m = re.findall(r"^\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*$", text, flags=re.M)
    if not m:
        return {}
    lat, _crpr, skew = (float(x) for x in m[-1])
    return {"clock_latency_ns": lat, "clock_skew_ns": abs(skew)}


def parse_ir(text: str) -> dict:
    """PDNSim `analyze_power_grid` -> worst static IR drop per net in mV."""
    d = {}
    for chunk in text.split("ACD_IR ")[1:]:
        net = chunk.split()[0]
        v = grep_float(r"Worstcase IR drop:\s*(\S+) V", chunk.split("ACD_IR")[0])
        if v is not None:
            d[f"ir_drop_{net.lower()}_mv"] = round(v * 1e3, 4)
    return d


def parse_drt(text: str) -> dict:
    d = {}
    wl = grep_float(r"Total wire length = ([\d.]+) um", text)
    if wl is not None:
        d["route_wirelength_um"] = wl
    vias = grep_float(r"Total number of vias = (\d+)", text)
    if vias is not None:
        d["route_vias"] = int(vias)
    v = grep_float(r"Number of violations = (\d+)", text)
    if v is not None:
        d["drt_violations"] = int(v)
    a = grep_float(r"Found (\d+) net violations", text)
    if a is not None:
        d["antenna_violations"] = int(a)
    return d


def parse_grt(text: str) -> dict:
    d = {}
    wl = grep_float(r"Total wirelength:\s*([\d.]+)\s*um", text)
    if wl is not None:
        d["grt_wirelength_um"] = wl
    m = re.findall(r"^Total\s+\d+\s+\d+\s+([\d.]+)%\s+(\d+)\s*/\s*(\d+)\s*/\s*(\d+)", text, flags=re.M)
    if m:
        d["grt_usage_pct"] = float(m[-1][0])
        d["grt_overflow"] = int(m[-1][3])
    return d


def parse_lvs(text: str) -> dict:
    """netgen report text -> {"lvs_match": bool, "lvs_summary": str}."""
    if re.search(r"Netlists do not match|Final result:\s*Netlists do not match", text):
        ok = False
    else:
        ok = bool(re.search(r"Circuits match uniquely|Netlists match uniquely", text))
    fin = re.findall(r"^Final result:.*$", text, flags=re.M)
    return {"lvs_match": ok, "lvs_summary": fin[-1].strip() if fin else None}


# ---------------------------------------------------------------- driver
def _tail(text: str, n: int = 25) -> str:
    return "\n".join(text.strip().splitlines()[-n:])


def run_flow(rtl: str | Path | list, top: str, clock_ns: float = 10.0,
             out_dir: str | Path | None = None, *,
             core_util: float = 0.40, aspect: float = 1.0, place_density: float = 0.60,
             cts_buf: str = f"{LIB}__clkbuf_4", cts_root_buf: str = f"{LIB}__clkbuf_16",
             synth_abc: str = "delay", timing_driven: bool = True, routability_driven: bool = True,
             repair_timing: bool = True, grt_adjust: float = 0.30, pdn_pitch_um: float = 27.2,
             core_margin_um: float = 12.0, tapcell_dist_um: float = 13.0, io_delay_frac: float = 0.20,
             drt_end_iter: int = 64, max_route_layer: str = "met3", clock_port: str = "clk",
             signoff: bool = True, start_from: str | None = None, stop_after: str | None = None,
             threads: int | None = None,
             stage_timeout_s: float = 900, verbose: bool = False) -> dict:
    """Run the RTL->GDS flow and return a flat metrics dict (never raises on tool failure).

    Returned keys (None if the stage that produces them did not run):
      ok, failed_stage, error_tail, stages{name: {status, seconds}}, runtime_s, out_dir,
      die_area_um2, core_area_um2, core_util (achieved, std-cell area / core area),
      cell_area_um2, instances, wns_ns (signed worst setup slack, >0 = met), tns_ns,
      hold_wns_ns (signed worst hold slack), power_mw, route_wirelength_um, grt_overflow,
      drt_violations (TritonRoute), drc_violations (magic, full sky130 deck), antenna_violations,
      ir_drop_vpwr_mv, ir_drop_vgnd_mv (PDNSim static, one centre bump),
      lvs_match, lvs_summary, parasitics ("rcx" | "estimate"), clock_skew_ns, timing_met,
      signoff_clean (ok and timing met and DRC==0 and LVS match and no antenna violations),
      files{gds, def, spef, png, ...}, knobs{...}
    """
    t_start = time.time()
    rtl_list = [Path(p).resolve() for p in (rtl if isinstance(rtl, (list, tuple)) else [rtl])]
    w = Path(out_dir) if out_dir else run_dir("week06", top)
    w = w.resolve()
    w.mkdir(parents=True, exist_ok=True)
    threads = threads or int(os.environ.get("OMP_NUM_THREADS", "4"))
    P = pdk()
    P["rcx"] = rcx_rules(P["root"])
    k = dict(top=top, clock_ns=clock_ns, core_util=core_util, aspect=aspect, place_density=place_density,
             cts_buf=cts_buf, cts_root_buf=cts_root_buf, synth_abc=synth_abc, timing_driven=timing_driven,
             routability_driven=routability_driven, repair_timing=repair_timing, grt_adjust=grt_adjust,
             pdn_pitch_um=pdn_pitch_um, core_margin_um=core_margin_um, tapcell_dist_um=tapcell_dist_um,
             io_delay_frac=io_delay_frac, drt_end_iter=drt_end_iter, max_route_layer=max_route_layer,
             threads=threads)
    res: dict = {"ok": True, "failed_stage": None, "error_tail": None, "stages": {},
                 "out_dir": str(w), "files": {}, "knobs": {x: k[x] for x in k if x not in ("top", "threads")}}
    for key in ("die_area_um2", "core_area_um2", "core_util", "cell_area_um2", "instances", "wns_ns",
                "tns_ns", "hold_wns_ns", "power_mw", "route_wirelength_um", "grt_overflow",
                "drt_violations", "drc_violations", "antenna_violations", "lvs_match", "parasitics"):
        res[key] = None
    (w / "constraints.sdc").write_text(_sdc(clock_port, clock_ns, io_delay_frac))
    (w / "scripts").mkdir(exist_ok=True)
    (w / "logs").mkdir(exist_ok=True)
    stages = [s for s in STAGES if signoff or s not in SIGNOFF_STAGES]
    if stop_after:
        stages = stages[:stages.index(stop_after) + 1]
    first = stages.index(start_from) if start_from else 0
    if first and not (w / f"{stages[first - 1]}.odb").exists() and stages[first - 1] in STAGES[1:9]:
        raise FileNotFoundError(f"start_from={start_from!r} needs {stages[first - 1]}.odb in {w}")
    if first and (w / "metrics.json").exists():  # carry over metrics of the reused stages
        old = json.loads((w / "metrics.json").read_text())
        for key, val in old.items():
            if key not in ("ok", "failed_stage", "error_tail", "stages", "knobs", "runtime_s", "out_dir"):
                res[key] = val

    def fail(stage, text, why=""):
        res["ok"] = False
        res["failed_stage"] = stage
        res["error_tail"] = (why + "\n" if why else "") + _tail(text)
        res["stages"][stage]["status"] = "fail"

    for i, st in enumerate(stages):
        t0 = time.time()
        if i < first:  # resume: earlier stages are reused from a previous run in the same out_dir
            res["stages"][st] = {"status": "reused", "seconds": 0.0}
            continue
        res["stages"][st] = {"status": "running", "seconds": None}
        log = w / "logs" / f"{i:02d}_{st}.log"
        if verbose:
            print(f"[flow] {st} ...", flush=True)
        if st == "synth":
            scr = w / "scripts" / "synth.ys"
            scr.write_text(_yosys_script(rtl_list, top, P["lib_tt"], synth_abc, clock_ns, w))
            r = run(["yosys", "-q", "-l", str(log), "-s", str(scr)], timeout=stage_timeout_s)
            text = log.read_text() if log.exists() else r.stdout
            if not r.ok or not (w / "synth.v").exists():
                fail(st, text + r.stdout)
                break
            res["synth_cells"] = grep_float(r"Number of cells:\s+(\d+)", text)
            res["synth_area_um2"] = grep_float(r"Chip area for (?:top )?module.*:\s+([\d.]+)", text)
        elif st in ("floorplan", "pdn", "gpl", "dpl", "cts", "grt", "drt", "finish"):
            scr = w / "scripts" / f"{st}.tcl"
            scr.write_text(_or_script(st, P, k, w))
            r = run(["openroad", "-no_init", "-no_splash", "-exit", str(scr)], log=log, cwd=w,
                    timeout=stage_timeout_s)
            text = r.stdout
            errs = re.findall(r"^\[ERROR [^\]]+\].*$", text, flags=re.M)
            if not r.ok or errs or not (w / f"{st}.odb").exists():
                fail(st, text, errs[0] if errs else f"openroad exit code {r.returncode}")
                break
            m = _metrics(text)
            if "die_w" in m:
                res["die_area_um2"] = round(m["die_w"] * m["die_h"], 2)
                res["core_area_um2"] = round(m["core_w"] * m["core_h"], 2)
                res["die_w_um"], res["die_h_um"] = m["die_w"], m["die_h"]
            if "cell_area" in m:
                res["cell_area_um2"] = round(m["cell_area"], 2)
                res["instances"] = int(m["instances"])
                if res["core_area_um2"]:
                    res["core_util"] = round(m["cell_area"] / res["core_area_um2"], 4)
            if "setup_ws" in m:
                res["wns_ns"], res["tns_ns"], res["hold_wns_ns"] = m["setup_ws"], m["setup_tns"], m["hold_ws"]
                res[f"wns_ns_{st}"] = m["setup_ws"]
            if st == "grt":
                res.update(parse_grt(text))
            if st == "drt":
                res.update(parse_drt(text))
            if st == "finish":
                res["power_mw"] = parse_power_mw(text)
                res["parasitics"] = m.get("parasitics")
                res.update(parse_skew(text))
                res.update(parse_ir(text))
                for f in ("def", "v", "spef"):
                    p = w / f"{top}.{f}"
                    if p.exists():
                        res["files"][f] = str(p)
                res["files"]["odb"] = str(w / "finish.odb")
        elif st == "gds":
            scr = w / "scripts" / "gds.tcl"
            scr.write_text(_magic_gds_script(P, top, w))
            (w / "magic").mkdir(exist_ok=True)  # magic drops one .ext per cell into its cwd
            r = run(["magic", "-dnull", "-noconsole", "-rcfile", str(P["magicrc"]), str(scr)],
                    log=log, cwd=w / "magic", timeout=stage_timeout_s)
            if "gds_ok=1" not in r.stdout or not (w / f"{top}.gds").exists():
                fail(st, r.stdout)
                break
            res["files"]["gds"] = str(w / f"{top}.gds")
        elif st == "drc":
            scr = w / "scripts" / "drc.tcl"
            scr.write_text(_magic_drc_script(P, top, w))
            r = run(["magic", "-dnull", "-noconsole", "-rcfile", str(P["magicrc"]), str(scr)],
                    log=log, cwd=w / "magic", timeout=stage_timeout_s)
            m = _metrics(r.stdout)
            if "magic_drc" not in m:
                fail(st, r.stdout)
                break
            res["drc_violations"] = int(m["magic_drc"])
            res["files"]["drc_report"] = str(w / "magic_drc.rpt")
        elif st == "lvs":
            scr = w / "scripts" / "lvs.tcl"
            scr.write_text(_netgen_script(P, top, w))
            r = run(["netgen", "-batch", "source", str(scr)], log=log, cwd=w, timeout=stage_timeout_s)
            rpt = (w / "lvs.rpt").read_text() if (w / "lvs.rpt").exists() else ""
            if not (w / "lvs.rpt").exists():
                fail(st, r.stdout)
                break
            res.update(parse_lvs(rpt + "\n" + r.stdout))
            res["files"]["lvs_report"] = str(w / "lvs.rpt")
        elif st == "image":
            scr = w / "scripts" / "render.py"
            scr.write_text(_KLAYOUT_IMG)
            png = w / f"{top}.png"
            lyp = P["klayout_tech"] / "tech" / "sky130A.lyp"
            r = run(["klayout", "-zz", "-r", str(scr), "-rd", f"gds={w / (top + '.gds')}", "-rd", f"lyp={lyp}",
                     "-rd", f"png={png}", "-rd", "width=1600"], log=log, cwd=w, timeout=stage_timeout_s)
            if not png.exists():
                # not fatal for the design itself; mark and continue
                res["stages"][st] = {"status": "warn", "seconds": round(time.time() - t0, 2),
                                     "note": _tail(r.stdout, 8)}
                continue
            res["files"]["png"] = str(png)
        res["stages"][st] = {"status": "ok", "seconds": round(time.time() - t0, 2)}
    for st in res["stages"]:
        if res["stages"][st]["seconds"] is None:
            res["stages"][st]["seconds"] = round(time.time() - t0, 2)
    for st in STAGES:
        res["stages"].setdefault(st, {"status": "skipped", "seconds": 0.0})
    res["timing_met"] = (None if res["wns_ns"] is None
                         else bool(res["wns_ns"] >= 0 and (res["hold_wns_ns"] or 0) >= 0))
    res["signoff_clean"] = bool(res["ok"] and res["timing_met"] and res["drc_violations"] == 0
                                and res["lvs_match"] is True and not res["antenna_violations"])
    res["runtime_s"] = round(time.time() - t_start, 2)
    (w / "metrics.json").write_text(json.dumps(res, indent=2, default=str))
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--rtl", default=str(REPO / "labs" / "common" / "rtl" / "mac8.v"))
    ap.add_argument("--top", default="mac8")
    ap.add_argument("--out", default=None, help="output dir (default runs/week06/<top>)")
    ap.add_argument("--no-signoff", action="store_true", help="skip GDS/DRC/LVS/image")
    ap.add_argument("--stop-after", choices=STAGES)
    ap.add_argument("--start-from", choices=STAGES, help="resume using checkpoints already in --out")
    for name, (default, _rng, desc) in KNOBS.items():
        if isinstance(default, bool):
            ap.add_argument(f"--{name.replace('_', '-')}", type=lambda s: s.lower() in ("1", "true", "yes"),
                            default=default, help=f"{desc} (default {default})")
        else:
            ap.add_argument(f"--{name.replace('_', '-')}", type=type(default), default=default,
                            help=f"{desc} (default {default})")
    a = ap.parse_args(argv)
    knobs = {n: getattr(a, n) for n in KNOBS}
    m = run_flow(a.rtl, a.top, out_dir=a.out, signoff=not a.no_signoff, stop_after=a.stop_after,
                 start_from=a.start_from,
                 verbose=True, **knobs)
    keys = ["ok", "failed_stage", "die_area_um2", "core_util", "instances", "wns_ns", "tns_ns",
            "hold_wns_ns", "power_mw", "route_wirelength_um", "drt_violations", "drc_violations",
            "antenna_violations", "lvs_match", "parasitics", "runtime_s"]
    print(json.dumps({x: m.get(x) for x in keys}, indent=2))
    print("stages:", {s: (v["status"], v["seconds"]) for s, v in m["stages"].items()})
    if not m["ok"]:
        print(f"FAILED at stage {m['failed_stage']}:\n{m['error_tail']}", file=sys.stderr)
    return 0 if m["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
