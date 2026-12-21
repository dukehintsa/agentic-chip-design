#!/usr/bin/env python3
"""Week 3 part (c): mini NLDM characterization of sky130_fd_sc_hd__inv_1 in ngspice.

For each PVT corner one ngspice deck simulates N_slew x N_load copies of the PDK inv_1 subcircuit
in parallel, each driven by an ideal ramp (Liberty 'ramp' driver waveform) with its own 20-80 %
slew and loaded by its own capacitor. From the waveforms we measure

    cell_fall / fall_transition  (input rising edge)
    cell_rise / rise_transition  (input falling edge)

with Liberty conventions: delay 50 % -> 50 %, transition 20 % -> 80 % (slew_derate = 1.0).
The tables are written as a valid Liberty fragment (runs/week03/inv_char.lib, plus one file per
corner) and compared point-by-point with the PDK Liberty at identical index values.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spice  # noqa: E402
import style  # noqa: E402
from acd.eda import pdk, run, run_dir, which  # noqa: E402

_trapz = getattr(np, "trapezoid", None) or np.trapz
CELL = "sky130_fd_sc_hd__inv_1"
# a 4x4 subset of the PDK's 7x7 index grid -> we can compare without interpolation
SLEWS_NS = [0.0100000, 0.0531329, 0.2823110, 0.6507430]      # input_net_transition (20-80 %)
LOADS_PF = [0.0005000, 0.0035653, 0.0254232, 0.0678883]      # total_output_net_capacitance
T_EDGE = 4.0e-9          # time reserved per edge
T0 = 0.2e-9              # first edge start


# ----------------------------------------------------------------- deck
def deck(corner: str, slews=SLEWS_NS, loads=LOADS_PF) -> str:
    sec, vdd, temp, _ = spice.CORNERS[corner]
    lines = [f"* Week 3 NLDM characterization of {CELL}, corner {corner}: VDD={vdd} V, T={temp} C",
             f'.lib "{spice.model_lib()}" {sec}', f".temp {temp}", spice.cell_subckt(CELL),
             f"VDD vdd 0 {vdd}"]
    for i, s in enumerate(slews):
        full = s * 1e-9 / 0.6                       # 0-100 % ramp time for a 20-80 % slew of s
        t1 = T0 + T_EDGE
        for j, c in enumerate(loads):
            k = f"{i}{j}"
            lines += [f"VIN{k} a{k} 0 PWL(0 0 {T0:.4e} 0 {T0+full:.4e} {vdd} {t1:.4e} {vdd} {t1+full:.4e} 0)",
                      f"X{k} a{k} 0 0 vdd vdd y{k} {CELL}",
                      f"CL{k} y{k} 0 {c}p"]
    vecs = " ".join(f"v(a{i}{j}) v(y{i}{j})" for i in range(len(slews)) for j in range(len(loads)))
    ivecs = " ".join(f"i(VIN{i}0)" for i in range(len(slews)))
    lines += [".control", "set wr_singlescale", "set wr_vecnames",
              f"tran 2p {T0 + 2*T_EDGE:.4e} 0 2p",
              f"wrdata char_{corner}.txt {vecs}",
              f"wrdata char_{corner}_iin.txt {ivecs}",
              ".endc", ".end"]
    return "\n".join(lines) + "\n"


def measure(data: dict, corner: str, slews=SLEWS_NS, loads=LOADS_PF):
    """Return tables (ns) indexed [slew][load] plus the input pin capacitance (pF)."""
    vdd = spice.CORNERS[corner][1]
    t = data["time"]
    tabs = {k: np.zeros((len(slews), len(loads))) for k in
            ("cell_rise", "cell_fall", "rise_transition", "fall_transition")}
    for i in range(len(slews)):
        for j in range(len(loads)):
            a, y = data[f"v(a{i}{j})"], data[f"v(y{i}{j})"]
            e_f = spice.edge_metrics(t, a, y, vdd, 0.0, T0 + T_EDGE - 1e-12)        # input rises
            e_r = spice.edge_metrics(t, a, y, vdd, T0 + T_EDGE - 1e-12, t[-1])     # input falls
            assert e_f["dir"] == "fall" and e_r["dir"] == "rise", (i, j, e_f, e_r)
            tabs["cell_fall"][i, j], tabs["fall_transition"][i, j] = e_f["delay"] * 1e9, e_f["transition"] * 1e9
            tabs["cell_rise"][i, j], tabs["rise_transition"][i, j] = e_r["delay"] * 1e9, e_r["transition"] * 1e9
    return tabs


def input_cap(idata: dict, corner: str, nslew: int) -> float:
    """Average input capacitance (pF) = charge drawn from the input source during the rising edge / VDD
    (includes the Miller contribution, as Liberty's rise_capacitance does)."""
    vdd = spice.CORNERS[corner][1]
    t = idata["time"]
    m = t < T0 + T_EDGE
    qs = [abs(_trapz(idata[f"i(vin{i}0)"][m], t[m])) for i in range(nslew)]
    return float(np.mean(qs) / vdd * 1e12)


# --------------------------------------------------------------- Liberty I/O
def _fmt_row(r):
    return '"' + ", ".join(f"{x:.6f}" for x in r) + '"'


def write_liberty(path: Path, corner: str, tabs: dict, cin_pf: float, slews=SLEWS_NS, loads=LOADS_PF,
                  libname: str | None = None, cellname: str = "inv_1_w03"):
    _, vdd, temp, _ = spice.CORNERS[corner]
    libname = libname or f"week03_{corner}_{temp:g}C_{vdd:.2f}v".replace(".", "p").replace("-", "n")
    idx1 = ", ".join(f"{s:.7f}" for s in slews)
    idx2 = ", ".join(f"{c:.7f}" for c in loads)

    def table(name):
        rows = ", \\\n          ".join(_fmt_row(r) for r in tabs[name])
        return (f"        {name} (\"del_{len(slews)}x{len(loads)}\") {{\n"
                f"          index_1 (\"{idx1}\");\n          index_2 (\"{idx2}\");\n"
                f"          values ({rows});\n        }}\n")

    txt = f"""/* Week 3 mini-characterization of {CELL} (ngspice + sky130 '{corner}' models).
   Generated by labs/week03/characterize.py. Teaching artifact -- not for signoff:
   no power tables, no input-cap per edge, ideal ramp driver, 4x4 grid only. */
library ({libname}) {{
  technology (cmos);
  delay_model : table_lookup;
  time_unit : "1ns";
  voltage_unit : "1V";
  current_unit : "1mA";
  pulling_resistance_unit : "1kohm";
  leakage_power_unit : "1nW";
  capacitive_load_unit (1, pf);
  nom_process : 1.0;
  nom_temperature : {temp:g};
  nom_voltage : {vdd:g};
  input_threshold_pct_rise : 50;
  input_threshold_pct_fall : 50;
  output_threshold_pct_rise : 50;
  output_threshold_pct_fall : 50;
  slew_lower_threshold_pct_rise : 20;
  slew_upper_threshold_pct_rise : 80;
  slew_lower_threshold_pct_fall : 20;
  slew_upper_threshold_pct_fall : 80;
  slew_derate_from_library : 1.0;
  default_max_transition : 1.5;
  operating_conditions ({corner}) {{
    process : 1.0;
    temperature : {temp:g};
    voltage : {vdd:g};
  }}
  default_operating_conditions : {corner};
  lu_table_template (del_{len(slews)}x{len(loads)}) {{
    variable_1 : input_net_transition;
    variable_2 : total_output_net_capacitance;
    index_1 ("{idx1}");
    index_2 ("{idx2}");
  }}
  cell ({cellname}) {{
    area : 3.7536;
    pin (A) {{
      direction : input;
      capacitance : {cin_pf:.6f};
    }}
    pin (Y) {{
      direction : output;
      function : "(!A)";
      max_capacitance : {max(loads):.6f};
      timing () {{
        related_pin : "A";
        timing_sense : negative_unate;
        timing_type : combinational;
{table("cell_rise")}{table("rise_transition")}{table("cell_fall")}{table("fall_transition")}      }}
    }}
  }}
}}
"""
    path.write_text(txt)
    return txt


def _floats(s):
    return [float(x) for x in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", s)]


def read_liberty_cell(lib: Path, cell: str) -> dict:
    """Minimal Liberty reader: return {table_name: (index_1, index_2, values 2-D)} for the first
    timing() group of `cell`. Good enough for sky130_fd_sc_hd; not a general Liberty parser."""
    txt = lib.read_text()
    k = txt.find(f'cell ("{cell}")')
    if k < 0:
        k = txt.find(f"cell ({cell})")
    if k < 0:
        raise KeyError(cell)
    # find the matching closing brace of the cell group
    depth, i = 0, txt.index("{", k)
    for i in range(i, len(txt)):
        if txt[i] == "{":
            depth += 1
        elif txt[i] == "}":
            depth -= 1
            if depth == 0:
                break
    body = txt[k:i]
    out = {}
    for name in ("cell_rise", "cell_fall", "rise_transition", "fall_transition"):
        m = re.search(name + r'\s*\(\s*"?[\w]+"?\s*\)\s*\{(.*?)\}', body, flags=re.S)
        if not m:
            continue
        g = m.group(1)
        i1 = _floats(re.search(r"index_1\s*\((.*?)\)", g, re.S).group(1))
        i2 = _floats(re.search(r"index_2\s*\((.*?)\)", g, re.S).group(1))
        v = np.array(_floats(re.search(r"values\s*\((.*?)\)\s*;", g, re.S).group(1))).reshape(len(i1), len(i2))
        out[name] = (np.array(i1), np.array(i2), v)
    cap = re.search(r'pin \("?A"?\)\s*\{[^}]*?\bcapacitance\s*:\s*([\d.eE+-]+)', body, re.S)
    out["cin_pf"] = float(cap.group(1)) if cap else float("nan")
    return out


def lookup(table, slew, load):
    """Bilinear interpolation in a Liberty table (exact at grid points)."""
    i1, i2, v = table
    rows = np.array([np.interp(load, i2, r) for r in v])
    return float(np.interp(slew, i1, rows))


def compare(tabs: dict, ref: dict, slews=SLEWS_NS, loads=LOADS_PF):
    cmp = {}
    for name in tabs:
        r = np.array([[lookup(ref[name], s, c) for c in loads] for s in slews])
        cmp[name] = {"pdk": r, "err_pct": 100 * (tabs[name] / r - 1)}
    return cmp


def check_with_sta(lib: Path) -> str:
    """Parse the generated Liberty with OpenSTA (if installed). Returns 'ok', 'skipped' or the error."""
    if which("sta") is None:
        return "skipped"
    tcl = lib.with_suffix(".sta.tcl")
    tcl.write_text(f"read_liberty {lib}\nputs \"LIBCELLS [llength [get_lib_cells */*]]\"\n")
    r = run(["sta", "-no_init", "-no_splash", "-exit", str(tcl)], timeout=60)
    return "ok" if ("LIBCELLS 1" in r.stdout and "Error" not in r.stdout) else r.tail(10)


# ----------------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corners", default="tt,ss", help="comma list from tt,ss,ff (default tt,ss)")
    ap.add_argument("--reuse", action="store_true", help="re-analyse existing ngspice output")
    a = ap.parse_args(argv)
    corners = a.corners.split(",")
    out = run_dir("week03")
    wd = run_dir("week03", "char")
    if not a.reuse:
        if not spice.have_ngspice():
            print("ngspice not found"); return 2
        with ThreadPoolExecutor(max_workers=len(corners)) as ex:
            futs = {c: ex.submit(spice.run_deck, deck(c), wd, f"char_{c}") for c in corners}
            for c, f in futs.items():
                print(f"[char] ngspice corner {c}: {f.result().seconds:.1f} s")

    summary, all_tabs = {}, {}
    for c in corners:
        tabs = measure(spice.read_wrdata(wd / f"char_{c}.txt"), c)
        cin = input_cap(spice.read_wrdata(wd / f"char_{c}_iin.txt"), c, len(SLEWS_NS))
        lib = out / f"inv_char_{c}.lib"
        write_liberty(lib, c, tabs, cin)
        ref = read_liberty_cell(pdk()[spice.CORNERS[c][3]], CELL)
        cmp = compare(tabs, ref)
        all_tabs[c] = (tabs, cmp)
        sta = check_with_sta(lib)
        summary[c] = {
            "vdd": spice.CORNERS[c][1], "temp_C": spice.CORNERS[c][2], "cin_pf": cin, "pdk_cin_pf": ref["cin_pf"],
            "sta_parse": sta,
            "tables_ns": {k: v.tolist() for k, v in tabs.items()},
            "pdk_ns": {k: v["pdk"].tolist() for k, v in cmp.items()},
            "err_pct": {k: v["err_pct"].tolist() for k, v in cmp.items()},
            "mean_abs_err_pct": {k: float(np.mean(np.abs(v["err_pct"]))) for k, v in cmp.items()},
            "max_abs_err_pct": {k: float(np.max(np.abs(v["err_pct"]))) for k, v in cmp.items()},
        }
        print(f"\n[char] corner {c} (VDD={spice.CORNERS[c][1]} V, T={spice.CORNERS[c][2]} C)  "
              f"Cin = {cin*1e3:.2f} fF (PDK {ref['cin_pf']*1e3:.2f} fF)  OpenSTA read_liberty: {sta}")
        for name in ("cell_rise", "cell_fall", "rise_transition", "fall_transition"):
            print(f"[char]   {name:16s} ours/PDK [ps], rows = slew {SLEWS_NS} ns, cols = load {LOADS_PF} pF")
            for i in range(len(SLEWS_NS)):
                print("[char]     " + "  ".join(f"{tabs[name][i, j]*1e3:6.1f}/{cmp[name]['pdk'][i, j]*1e3:6.1f}"
                                                for j in range(len(LOADS_PF))))
            print(f"[char]     mean |err| = {summary[c]['mean_abs_err_pct'][name]:.1f} %, "
                  f"max |err| = {summary[c]['max_abs_err_pct'][name]:.1f} %")

    # the canonical deliverable: tt as inv_char.lib (+ all corners concatenated as separate libraries
    # would not be valid Liberty, so they stay in separate files)
    (out / "inv_char.lib").write_text((out / f"inv_char_{corners[0]}.lib").read_text())
    (out / "char.json").write_text(json.dumps(summary, indent=2))
    plot(all_tabs, out)

    ok = all(summary[c]["sta_parse"] in ("ok", "skipped") for c in corners) and \
        all(summary[c]["mean_abs_err_pct"][k] < 35 for c in corners for k in ("cell_rise", "cell_fall"))
    print(f"\n[char] wrote {out/'inv_char.lib'}; {'PASS' if ok else 'FAIL'} "
          "(Liberty parses, mean |delay err| vs PDK < 35 %)")
    return 0 if ok else 1


def plot(all_tabs, out):
    import matplotlib.pyplot as plt
    style.setup()
    corners = list(all_tabs)
    fig, axs = plt.subplots(len(corners), 2, figsize=(9.5, 3.4 * len(corners)), squeeze=False)
    load_ff = np.array(LOADS_PF) * 1e3
    for r, c in enumerate(corners):
        tabs, cmp = all_tabs[c]
        for col, name in enumerate(("cell_rise", "cell_fall")):
            ax = axs[r, col]
            for i, s in enumerate(SLEWS_NS):
                ax.plot(load_ff, cmp[name]["pdk"][i] * 1e3, "-", color=style.C[i], lw=1.4,
                        label=f"PDK, slew {s*1e3:.0f} ps")
                ax.plot(load_ff, tabs[name][i] * 1e3, "o", color=style.C[i], ms=5, mfc="none",
                        label=f"ours, slew {s*1e3:.0f} ps")
            ax.set_xscale("log"); ax.set_yscale("log")
            ax.set_xlabel("load [fF]"); ax.set_ylabel(f"{name} [ps]")
            ax.set_title(f"{c} ({spice.CORNERS[c][1]} V, {spice.CORNERS[c][2]:g} C): {name}", fontsize=9)
    axs[0, 0].legend(fontsize=7, ncol=2)
    style.save(fig, "fig_nldm_inv1.png", out)


if __name__ == "__main__":
    sys.exit(main())
