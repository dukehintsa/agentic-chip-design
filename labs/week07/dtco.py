#!/usr/bin/env python3
"""Week 7 (a): calibrated analytical DTCO model of an N x N systolic array of mac8 PEs.

Layers, bottom-up (every number is either *calibrated* from an earlier lab or an *assumption*
listed in ASSUMPTIONS below -- print them with `python dtco.py --assumptions`):

  device   W3 SKY130 nfet Id-Vg (ngspice)  -> alpha-power fit  -> delay(V), energy(V), leakage(V)
           W2 nanosheet compact model       -> Ion, Ioff, Cgg vs t_si / work function (what-if)
  PE       W5 synth + OpenSTA (sky130 hd, tt) -> leakage, area, pre-route energy/cycle
           W6 post-route (OpenROAD, RCX)    -> post-route power, cell area, achieved period
  array    output-stationary N x N array; operands a/b forwarded by mac8's own a_out/b_out
           registers; fill/drain utilization; inter-PE wire energy
  memory   CACTI-like SRAM buffers: E_access ~ sqrt(capacity), anchored to Horowitz (ISSCC 2014)
           45 nm numbers and scaled to 130 nm / VDD; DRAM energy per byte; roofline with a
           given off-chip bandwidth
  package  power density, junction temperature, power-bump count, IR-drop estimate

Usage:
    python labs/week07/dtco.py                 # full lab part (a): tables, JSON, figures
    python labs/week07/dtco.py --no-spice      # skip the ngspice FO4-vs-VDD check
    python labs/week07/dtco.py --assumptions   # print the assumption table and exit

Library use (midterm_flow.py, later weeks):
    import dtco
    cal = dtco.calibrate(clock_ns=10.0)
    m = dtco.array_metrics(cal, n=16, vdd=1.8)
"""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import math
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import RUNS, run_dir, which  # noqa: E402

ASSETS = REPO / "docs" / "assets" / "week07"
RTL = REPO / "labs" / "common" / "rtl" / "mac8.v"

# --------------------------------------------------------------------------- assumptions
# Horowitz, "Computing's energy problem", ISSCC 2014 (45 nm, 0.9 V) -- energies in pJ.
HOROWITZ_45NM = {
    "int8_add": 0.03, "int32_add": 0.1, "fp16_add": 0.4, "fp32_add": 0.9,
    "int8_mult": 0.2, "int32_mult": 3.1, "fp16_mult": 1.1, "fp32_mult": 3.7,
    # 64-bit cache/SRAM reads vs capacity and a 64-bit DRAM access (1.3-2.6 nJ in the paper)
    "sram64_8KB": 10.0, "sram64_32KB": 20.0, "sram64_1MB": 100.0, "dram64": 2000.0,
}

ASSUMPTIONS = {
    "workload": "INT8 GEMM C[M,N] += A[M,K] B[K,N], M = N = K = 512 (1 GEMM = 2*512^3 ops)",
    "dataflow": "output-stationary: each PE owns one C element; A moves right, B moves down",
    "tile": "one n x n output tile per pass, streaming K; fill+drain skew 2(n-1) cycles",
    "array_util": "PE tiles abut at 70 % placement utilization (W6 macro used 40-47 %)",
    "activity": "OpenSTA default switching activity (W5/W6 report_power); random INT8 data toggles more",
    "wire": "inter-PE operand wires: 16 bits per PE per cycle over one PE pitch, 0.2 fF/um, toggle rate 0.25",
    "sram_model": "E_64b(C) = e0 + e1*sqrt(C/KB), least-squares fit to Horowitz 45 nm 8KB/32KB/1MB reads",
    "sram_scaling": "45 nm / 0.9 V -> 130 nm / VDD: E x (130/45) x (VDD/0.9)^2 (wire/bitline cap ~ feature size)",
    "sram_buffers": "A and B panel buffers 2 x n x K bytes each (double-buffered), C buffer 2 x n^2 x 4 B",
    "sram_area": "2.0 um^2 per 6T bit-cell (130 nm class), 60 % array efficiency (periphery)",
    "dram": "250 pJ/byte (Horowitz 64-bit DRAM access ~2 nJ), not scaled with the logic node",
    "bandwidth": "off-chip bandwidth 4 GB/s (e.g. 32-bit LPDDR-class interface at 1 GT/s)",
    "vdd_scaling": "alpha-power law delay ~ V/(V-Vt)^alpha fitted to the W3 SKY130 nfet; E_dyn ~ V^2; "
                   "leakage current ~ 10^(DIBL*(V-V0)/SS)",
    "dvfs": "the array is clocked at the post-route critical-path period, scaled with VDD",
    "package": "theta_JA 40 C/W, T_amb 45 C, Tj_max 105 C, C4 bumps at 150 um pitch, 0.1 A/bump (EM)",
    "nanosheet_whatif": "same netlist re-targeted to the W2 nanosheet: f ~ Ion/(Cgg V), E_dyn ~ Cgg V^2, "
                        "E_leak/E_dyn ~ Ioff/Ion (same logic depth and activity)",
}

WORKLOAD = {"M": 512, "N": 512, "K": 512}
BW_GBPS = 4.0
WIRE_FF_PER_UM = 0.2
WIRE_TOGGLE = 0.25
ARRAY_UTIL = 0.70
BITCELL_UM2 = 2.0
SRAM_EFF = 0.60
DRAM_PJ_PER_BYTE = HOROWITZ_45NM["dram64"] / 8
NODE_NM, VDD0 = 130.0, 1.80
PKG = {"theta_ja_C_per_W": 40.0, "t_amb_C": 45.0, "tj_max_C": 105.0, "bump_pitch_um": 150.0,
       "amp_per_bump": 0.1}

# Fallback calibration = values observed in the course run (used only when neither the EDA tools nor
# cached runs exist, e.g. on a CI machine). See the Week 7 tutorial for where they come from.
FALLBACK_PE = {"clock_ns": 10.0, "synth_area_um2": 4534.35, "synth_e_dyn_pj": 5.89,
               "synth_leak_mw": 1.7e-5, "synth_min_period_ns": 7.44, "post_cell_area_um2": 4515.58,
               "post_power_mw": 1.04, "post_wns_ns": 0.2634, "source": "fallback constants"}


def _load(name: str, path: Path):
    """Import a lab module by file path under a unique name (several weeks reuse file names)."""
    if name in sys.modules:
        return sys.modules[name]
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------------- PE calibration
def synth_point(clock_ns: float = 10.0, abc: str = "delay", rerun: bool = False, out: Path | None = None) -> dict:
    """W5 synth + STA of mac8 at one clock (cached in runs/week07/synth_<abc>_<clk>ns/cal.json).

    Returns {area_um2, e_dyn_pj, leak_mw, power_mw, power{...}, min_period_ns, wns_ns, source}."""
    out = Path(out) if out else run_dir("week07", f"synth_{abc}_{clock_ns:g}ns")
    cache = out / "cal.json"
    if cache.exists() and not rerun:
        d = json.loads(cache.read_text())
        d["status"] = "reused"
        return d
    d = None
    if which("yosys") and which("sta"):
        synth = _load("w5synth", REPO / "labs" / "week05" / "synth.py")
        r = synth.flow([str(RTL)], "mac8", clock_ns, str(out), abc_script=abc, corners=("tt",))
        s, t = r["summary"], r["sta"].get("tt", {})
        if s.get("ok") and t.get("power"):
            p = t["power"]
            d = {"clock_ns": clock_ns, "abc": abc, "area_um2": s["area_um2"], "cell_count": s["cell_count"],
                 "flop_count": s["flop_count"], "wns_ns": s["wns_ns"], "power_mw": s["power_mw"], "power": p,
                 "e_dyn_pj": (p["internal_mw"] + p["switching_mw"]) * clock_ns, "leak_mw": p["leakage_mw"],
                 "min_period_ns": s["min_period_ns_est"], "source": "synth.flow (W5 API)",
                 "status": "computed"}
    if d is None:  # no tools: cached Week 5 sweep (no power breakdown) or constants
        d = {"clock_ns": clock_ns, "abc": abc, "area_um2": FALLBACK_PE["synth_area_um2"],
             "e_dyn_pj": FALLBACK_PE["synth_e_dyn_pj"], "leak_mw": FALLBACK_PE["synth_leak_mw"],
             "min_period_ns": FALLBACK_PE["synth_min_period_ns"], "wns_ns": None, "power_mw": None,
             "source": FALLBACK_PE["source"], "status": "fallback"}
        w5 = RUNS / "week05" / "summary.json"
        if w5.exists():
            for r in json.loads(w5.read_text()).get("sweep", []):
                if r.get("label") == abc and abs(r["clock_ns"] - clock_ns) < 1e-6:
                    d.update(area_um2=r["area_um2"], e_dyn_pj=r["power_mw"] * clock_ns, power_mw=r["power_mw"],
                             min_period_ns=r["min_period_ns_est"], wns_ns=r["wns_ns"],
                             source="runs/week05/summary.json sweep (leakage from fallback)", status="cached-w5")
    out.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(d, indent=2))
    return d


def find_w6(clock_ns: float, core_util: float = 0.40, extra_dirs=()) -> dict | None:
    """Return the Week 6 metrics.json whose knobs match (clock, util) best; exact match preferred."""
    cands = []
    for root in [RUNS / "week06", *map(Path, extra_dirs)]:
        for p in sorted(Path(root).glob("*/metrics.json")):
            try:
                m = json.loads(p.read_text())
            except json.JSONDecodeError:
                continue
            k = m.get("knobs", {})
            if not m.get("ok") or "clock_ns" not in k:
                continue
            dist = abs(math.log(k["clock_ns"] / clock_ns)) * 10 + abs(k.get("core_util", 0.4) - core_util)
            cands.append((dist, str(p), m))
    if not cands:
        return None
    dist, path, m = min(cands, key=lambda c: c[0])
    m = dict(m)
    m["_path"] = path
    m["_exact"] = dist < 1e-6
    return m


@dataclass
class PECal:
    clock_ns: float              # clock the PE was implemented at
    area_um2: float              # PE tile area in the array (post-route cell area / ARRAY_UTIL)
    e_dyn_pj: float              # dynamic energy per PE per cycle at VDD0 (post-route if available)
    leak_mw: float               # PE leakage power at VDD0
    period_ns: float             # critical-path period at VDD0 (= clock - WNS post-route)
    synth: dict = field(default_factory=dict)
    w6: dict | None = None
    source: str = ""
    vdd0: float = VDD0

    @property
    def fmax_mhz(self) -> float:
        return 1e3 / self.period_ns


def calibrate(clock_ns: float = 10.0, core_util: float = 0.40, rerun_synth: bool = False,
              w6: dict | None = None, use_w6: bool = True) -> PECal:
    """Per-PE area, energy/cycle, leakage and period from W5 (+ W6 if a matching run exists)."""
    s = synth_point(clock_ns, "delay", rerun=rerun_synth)
    if w6 is None and use_w6:
        w6 = find_w6(clock_ns, core_util)
    if w6 is not None and w6.get("power_mw") and w6.get("cell_area_um2"):
        k = w6["knobs"]["clock_ns"]
        e_dyn = w6["power_mw"] * k             # pJ per cycle (OpenSTA, post-route parasitics)
        area_cells = w6["cell_area_um2"]
        period = k - (w6["wns_ns"] or 0.0)
        leak = s["leak_mw"] * area_cells / s["area_um2"]
        src = f"W5 synth ({s['source']}) + W6 post-route ({Path(w6.get('_path', '?')).parent.name}, clock {k:g} ns)"
    else:
        e_dyn, area_cells, leak = s["e_dyn_pj"], s["area_um2"], s["leak_mw"]
        period = s["min_period_ns"] or clock_ns
        src = f"W5 synth only ({s['source']}); pre-route"
    return PECal(clock_ns=clock_ns, area_um2=area_cells / ARRAY_UTIL, e_dyn_pj=e_dyn, leak_mw=leak,
                 period_ns=period, synth=s, w6=w6, source=src)


# --------------------------------------------------------------------------- device -> VDD scaling
def alpha_power_fit(vg, id_, vt_guess=0.5, vmin=None):
    """Fit Id = K (Vg - Vt)^alpha on the strong-inversion part of a saturation Id-Vg curve."""
    from scipy.optimize import curve_fit
    vg, id_ = np.asarray(vg, float), np.asarray(id_, float)
    vmin = vmin if vmin is not None else vt_guess + 0.25 * (vg.max() - vt_guess)
    m = vg >= vmin

    def f(v, lk, vt, a):
        return lk + a * np.log(np.maximum(v - vt, 1e-6))
    (lk, vt, a), _ = curve_fit(f, vg[m], np.log(id_[m]), p0=(np.log(id_[m].max()), vt_guess, 1.3),
                               bounds=([-60, 0.0, 0.8], [10, vmin - 0.02, 2.5]))
    pred = np.exp(f(vg[m], lk, vt, a))
    return {"vt": float(vt), "alpha": float(a), "k": float(np.exp(lk)),
            "rms_pct": float(100 * np.sqrt(np.mean((pred / id_[m] - 1) ** 2))), "v_fit_min": float(vmin)}


def load_idvg_csv(path: Path, vd: float):
    vg, i = [], []
    with open(path) as f:
        rows = [r for r in f if not r.startswith("#")]
    for r in csv.DictReader(rows):
        if abs(float(r["vd"]) - vd) < 1e-6:
            vg.append(float(r["vg"]))
            i.append(float(r["id_A_per_um"]))
    return np.array(vg), np.array(i)


def fit_delay_vs_vdd(vdd, tp) -> dict:
    """Fit tp(V) = c V / (V - Vt)^alpha to measured gate delays (circuit-level alpha-power fit)."""
    from scipy.optimize import curve_fit
    v, t = np.asarray(vdd, float), np.asarray(tp, float)

    def f(x, lc, vt, a):
        return lc + np.log(x) - a * np.log(np.maximum(x - vt, 1e-6))
    (lc, vt, a), _ = curve_fit(f, v, np.log(t), p0=(np.log(t[-1]), 0.5, 1.3),
                               bounds=([-50, 0.0, 0.8], [50, v.min() - 0.1, 2.5]))
    pred = np.exp(f(v, lc, vt, a))
    return {"vt": float(vt), "alpha": float(a), "rms_pct": float(100 * np.sqrt(np.mean((pred / t - 1) ** 2)))}


def sky130_device(prefer_fo4: bool = True) -> dict:
    """Alpha-power + leakage parameters for VDD scaling of the sky130 PE.

    Device-level fit: W3 SKY130 nfet Id-Vg (ngspice) -> Id = K (Vg - Vt)^alpha.
    Circuit-level fit (preferred when runs/week07/spice/fo4_vdd.json exists): the same law fitted to
    ngspice FO4 delays of inv_1 vs VDD, which also captures the pFET and slew effects the nfet fit misses."""
    p = RUNS / "week03" / "sky130_nfet_idvg.csv"
    w3 = RUNS / "week03" / "cells.json"
    if p.exists():
        vg, i = load_idvg_csv(p, 1.8)
        fit = alpha_power_fit(vg, i, vt_guess=0.5, vmin=0.9)
        fit["source"] = "W3 sky130 nfet Id-Vg (ngspice, W=1 um, L=0.15 um, tt)"
    else:
        fit = {"vt": 0.76, "alpha": 1.17, "k": None, "rms_pct": None, "source": "fallback constants"}
    fit["device_fit"] = {"vt": fit["vt"], "alpha": fit["alpha"], "rms_pct": fit["rms_pct"]}
    fo4 = RUNS / "week07" / "spice" / "fo4_vdd.json"
    if prefer_fo4 and fo4.exists():
        sp = json.loads(fo4.read_text())
        c = fit_delay_vs_vdd(sp["vdd"], sp["tp_ps"])
        fit.update(vt=c["vt"], alpha=c["alpha"], rms_pct=c["rms_pct"], circuit_fit=c,
                   source="ngspice FO4 delay of sky130 inv_1 vs VDD (runs/week07/spice/fo4_vdd.json)")
    ss, dibl = 90.7, 49.6
    if w3.exists():
        n = json.loads(w3.read_text()).get("nfet", {})
        ss, dibl = n.get("ss_mV_dec", ss), n.get("dibl_mV_V", dibl)
    fit.update(ss_mV_dec=ss, dibl_mV_V=dibl)
    return fit


# --8<-- [start:vdd]
def vdd_factors(vdd: float, dev: dict, v0: float = VDD0) -> dict:
    """Delay, dynamic-energy and leakage-power multipliers at vdd relative to v0."""
    vt, a = dev["vt"], dev["alpha"]
    if vdd <= vt + 0.05:
        raise ValueError(f"VDD {vdd} V too close to Vt {vt:.2f} V for the alpha-power law")
    d = (vdd / (vdd - vt) ** a) / (v0 / (v0 - vt) ** a)
    i_leak = 10 ** (dev["dibl_mV_V"] * (vdd - v0) / dev["ss_mV_dec"])
    return {"delay": d, "e_dyn": (vdd / v0) ** 2, "p_leak": (vdd / v0) * i_leak}

# --8<-- [end:vdd]


# --------------------------------------------------------------------------- memory
def sram_fit() -> dict:
    """E_64b(C) = e0 + e1 sqrt(C/KB) [pJ] fitted to Horowitz's 45 nm numbers."""
    kb = np.array([8.0, 32.0, 1024.0])
    e = np.array([HOROWITZ_45NM["sram64_8KB"], HOROWITZ_45NM["sram64_32KB"], HOROWITZ_45NM["sram64_1MB"]])
    A = np.vstack([np.ones_like(kb), np.sqrt(kb)]).T
    (e0, e1), *_ = np.linalg.lstsq(A, e, rcond=None)
    return {"e0_pj": float(max(e0, 0.0)), "e1_pj": float(e1), "points_kb": kb.tolist(), "points_pj": e.tolist(),
            "fit_pj": (A @ [max(e0, 0.0), e1]).tolist()}


_SRAM = sram_fit()


def sram_pj_per_byte(cap_bytes: float, vdd: float = VDD0, node_nm: float = NODE_NM) -> float:
    e64 = _SRAM["e0_pj"] + _SRAM["e1_pj"] * math.sqrt(max(cap_bytes, 64) / 1024.0)
    return e64 / 8.0 * (node_nm / 45.0) * (vdd / 0.9) ** 2


def sram_area_um2(cap_bytes: float) -> float:
    return cap_bytes * 8 * BITCELL_UM2 / SRAM_EFF


# --------------------------------------------------------------------------- array model
def utilization(n: int, k: int) -> float:
    """Output-stationary tile: n x n outputs, K-long reduction, 2(n-1) cycles of skew fill/drain."""
    return k / (k + 2 * (n - 1))


def arithmetic_intensity(n: int, wl: dict = WORKLOAD) -> float:
    """Ops per off-chip byte for the tiled GEMM: per tile 2nK input bytes + 4 n^2 output bytes."""
    k = wl["K"]
    return 2.0 * n * n * k / (2.0 * n * k + 4.0 * n * n)


# --8<-- [start:array_metrics]
def array_metrics(cal: PECal, n: int, vdd: float = VDD0, dev: dict | None = None, wl: dict = WORKLOAD,
                  bw_gbps: float = BW_GBPS, ns_ratio: dict | None = None) -> dict:
    """All system metrics of an n x n array. ns_ratio (from nanosheet_whatif) multiplies f, E_dyn, leak."""
    dev = dev or sky130_device()
    vf = vdd_factors(vdd, dev, cal.vdd0)
    period = cal.period_ns * vf["delay"]
    e_dyn = cal.e_dyn_pj * vf["e_dyn"]
    p_leak = cal.leak_mw * vf["p_leak"]
    if ns_ratio:
        period /= ns_ratio["f"]
        e_dyn *= ns_ratio["e_dyn"]
        p_leak = e_dyn * ns_ratio["leak_over_dyn"] / period    # mW = pJ/ns
    f_ghz = 1.0 / period
    k = wl["K"]
    u = utilization(n, k)
    peak_gops = 2 * n * n * f_ghz
    ai = arithmetic_intensity(n, wl)
    mem_gops = ai * bw_gbps
    gops = min(peak_gops * u, mem_gops)
    stall = peak_gops * u / gops                     # >1 when memory bound
    # energy per MAC [pJ]
    e_pe_dyn = e_dyn / u                             # idle PEs during fill/drain still clock
    e_pe_leak = p_leak * period / u * stall          # mW * ns = pJ
    pitch = math.sqrt(cal.area_um2)
    e_wire = 16 * WIRE_TOGGLE * WIRE_FF_PER_UM * pitch * 1e-3 * vdd ** 2   # fF*V^2 = fJ -> pJ
    cap_ab = 2 * n * k                               # bytes, each of the A and B buffers
    cap_c = 2 * n * n * 4
    e_sram = 2 * (2.0 / n) * sram_pj_per_byte(cap_ab, vdd) + 2 * 4.0 / k * sram_pj_per_byte(cap_c, vdd)
    e_dram = (2.0 / ai) * DRAM_PJ_PER_BYTE           # 2 ops per MAC
    e_chip = e_pe_dyn + e_pe_leak + e_wire + e_sram
    e_sys = e_chip + e_dram
    area_pe = n * n * cal.area_um2
    area_sram = 2 * sram_area_um2(cap_ab) + sram_area_um2(cap_c)
    area = area_pe + area_sram
    macs_per_s = gops / 2 * 1e9
    p_chip_w = e_chip * 1e-12 * macs_per_s
    return {
        "n": n, "vdd": vdd, "f_mhz": 1e3 * f_ghz, "period_ns": period, "util": u,
        "peak_gops": peak_gops, "gops": gops, "ai_ops_per_byte": ai, "mem_bound": mem_gops < peak_gops * u,
        "e_mac_pj": {"pe_dyn": e_pe_dyn, "pe_leak": e_pe_leak, "wire": e_wire, "sram": e_sram, "dram": e_dram},
        "e_mac_chip_pj": e_chip, "e_mac_sys_pj": e_sys,
        "tops_w_pe": 2 / (e_pe_dyn + e_pe_leak), "tops_w_chip": 2 / e_chip, "tops_w_sys": 2 / e_sys,
        "sram_kb": (2 * cap_ab + cap_c) / 1024, "area_mm2": area * 1e-6, "area_pe_mm2": area_pe * 1e-6,
        "area_sram_mm2": area_sram * 1e-6, "power_chip_mw": p_chip_w * 1e3,
        "power_density_w_cm2": p_chip_w / (area * 1e-8), "gops_per_mm2": gops / (area * 1e-6),
        "edp_pj_ns": e_chip * (1.0 / (gops / 2)),     # energy per MAC x time per MAC (array level)
    }

# --8<-- [end:array_metrics]


def package_check(m: dict, cal: PECal, pkg: dict = PKG) -> dict:
    """Thermal + power-delivery sanity check for one array configuration (chip power only)."""
    p_w = m["power_chip_mw"] * 1e-3
    tj = pkg["t_amb_C"] + pkg["theta_ja_C_per_W"] * p_w
    p_max = (pkg["tj_max_C"] - pkg["t_amb_C"]) / pkg["theta_ja_C_per_W"]
    i_a = p_w / m["vdd"]
    need = 2 * math.ceil(i_a / pkg["amp_per_bump"])     # VDD + VSS
    avail = int(m["area_mm2"] * 1e6 / pkg["bump_pitch_um"] ** 2)
    ir_mv = None
    if cal.w6 and cal.w6.get("ir_drop_vpwr_mv") and cal.w6.get("core_area_um2"):
        # W6 PDNSim: one bump feeding the whole core. Scale by power density and fed area per bump.
        pd_w6 = cal.w6["power_mw"] / cal.w6["core_area_um2"]
        pd = m["power_chip_mw"] / (m["area_mm2"] * 1e6)
        ir_mv = cal.w6["ir_drop_vpwr_mv"] * (pd / pd_w6) * pkg["bump_pitch_um"] ** 2 / cal.w6["core_area_um2"]
    return {"tj_C": tj, "tdp_limit_w": p_max, "current_a": i_a, "power_bumps_needed": need,
            "bumps_available": avail, "ir_drop_mv_est": ir_mv}


# --------------------------------------------------------------------------- nanosheet what-if (W2)
def nanosheet_fom(t_si: float = 5.0, phi_m: float = 4.50, vdd: float = 0.70, si: dict | None = None,
                  vdd_list=None) -> dict:
    """Ion, Ioff, Cgg, intrinsic delay of the W2 compact nanosheet (~3 s per device)."""
    device = _load("device", REPO / "labs" / "week02" / "device.py")
    stack = {"si": si} if si else {}
    m = device.CompactNS(device.Nanosheet(t_si=t_si, phi_m=phi_m, vdd=vdd, stack=stack))
    vg = np.round(np.arange(0.0, 0.9001, 0.02), 4)
    fom = device.extract(vg, m.id(vg, 0.05), m.id(vg, vdd), vd_sat=vdd)
    ion, ioff, cgg = float(m.id(vdd, vdd)), float(m.id(0.0, vdd)), float(m.cgg(vdd))
    out = {"t_si_nm": t_si, "phi_m_eV": phi_m, "vdd": vdd, "vt_sat_V": fom["vt_sat_V"],
           "ss_mV_dec": fom["ss_mV_dec"], "dibl_mV_V": fom["dibl_mV_V"], "ion_A_per_um": ion,
           "ioff_A_per_um": ioff, "cgg_fF_per_um": cgg, "tau_ps": cgg * 1e-15 * vdd / ion * 1e12,
           "id_sat_curve": {"vg": vg.tolist(), "id": m.id(vg, vdd).tolist(), "id_lin": m.id(vg, 0.05).tolist()}}
    if vdd_list is not None:
        v = np.asarray(vdd_list, float)
        out["vdd_sweep"] = {"vdd": v.tolist(), "ion": m.id(v, v).tolist(), "ioff": m.id(0.0 * v, v).tolist(),
                            "cgg": m.cgg(v).tolist()}
    return out


# --8<-- [start:nsratio]
def nanosheet_ratio(f: dict, f0: dict, sky: dict | None = None) -> dict:
    """Multipliers (f, E_dyn, leak/dyn) of design f relative to the nominal nanosheet f0.

    leak_over_dyn is absolute: calibrated on the SKY130 PE (OpenSTA leakage / dynamic energy per cycle) and
    transferred with Ioff/Ion, which is what E_leak/E_dyn reduces to at fixed logic depth and activity."""
    r = {"f": f0["tau_ps"] / f["tau_ps"],
         "e_dyn": (f["cgg_fF_per_um"] * f["vdd"] ** 2) / (f0["cgg_fF_per_um"] * f0["vdd"] ** 2)}
    if sky:
        r["leak_over_dyn"] = sky["leak_over_dyn"] * (f["ioff_A_per_um"] / f["ion_A_per_um"]) / sky["ioff_over_ion"]
    return r

# --8<-- [end:nsratio]


def sky_leak_calibration(cal: PECal) -> dict:
    w3 = RUNS / "week03" / "cells.json"
    ion, ioff = 5.025e-4, 2.016e-12
    if w3.exists():
        n = json.loads(w3.read_text()).get("nfet", {})
        ion, ioff = n.get("ion_A_per_um", ion), n.get("ioff_A_per_um", ioff)
    return {"leak_over_dyn": cal.leak_mw * cal.period_ns / cal.e_dyn_pj, "ioff_over_ion": ioff / ion}


def nanosheet_system(f: dict, f0: dict, cal: PECal, n: int = 16) -> dict:
    """System metrics of the nanosheet re-target, relative to the nominal nanosheet design."""
    sky = sky_leak_calibration(cal)
    r, r0 = nanosheet_ratio(f, f0, sky), nanosheet_ratio(f0, f0, sky)
    m, m0 = array_metrics(cal, n, ns_ratio=r), array_metrics(cal, n, ns_ratio=r0)
    return {"ratio": r, "gops_rel": m["gops"] / m0["gops"], "tops_w_pe_rel": m["tops_w_pe"] / m0["tops_w_pe"],
            "tops_w_chip_rel": m["tops_w_chip"] / m0["tops_w_chip"], "leak_share": m["e_mac_pj"]["pe_leak"] /
            (m["e_mac_pj"]["pe_dyn"] + m["e_mac_pj"]["pe_leak"])}


# --------------------------------------------------------------------------- SPICE check (optional)
def spice_fo4_vs_vdd(vdds=(1.2, 1.4, 1.6, 1.8, 1.95), out: Path | None = None, reuse: bool = True) -> dict | None:
    """ngspice FO4 delay + energy/transition of sky130 inv_1 at several VDD (one library load)."""
    out = Path(out) if out else run_dir("week07", "spice")
    cache = out / "fo4_vdd.json"
    if reuse and cache.exists():
        return json.loads(cache.read_text())
    if not which("ngspice"):
        return None
    spice = _load("spice", REPO / "labs" / "week03" / "spice.py")
    sub = spice.cell_subckt("sky130_fd_sc_hd__inv_1")
    loads = "\n".join(f"XL{i} y 0 0 vdd vdd l{i} sky130_fd_sc_hd__inv_1" for i in range(1, 5))
    shp = "\n".join(f"XS{i} a 0 0 vdd vdd s{i} sky130_fd_sc_hd__inv_1" for i in range(2, 5))
    runs = []
    for v in vdds:
        tag = f"{v:.2f}".replace(".", "p")
        runs.append(f"alterparam vdd={v}\nreset\ntran 1p 3.4n 0 1p\n"
                    f"wrdata fo4_{tag}.txt v(a) v(y) i(vsup)")
    deck = f"""* Week 7 -- FO4 inverter delay vs VDD (sky130_fd_sc_hd__inv_1, tt, 25 C)
.lib "{spice.model_lib()}" tt
.temp 25
.param vdd=1.8
{sub}
VSUP vdd 0 {{vdd}}
VIN in 0 PULSE(0 {{vdd}} 0.2n 50p 50p 1.5n 3.2n)
XS1 in 0 0 vdd vdd a sky130_fd_sc_hd__inv_1
{shp}
XDUT a 0 0 vdd vdd y sky130_fd_sc_hd__inv_1
{loads}
.control
set wr_singlescale
set wr_vecnames
{chr(10).join(runs)}
.endc
.end
"""
    t0 = time.time()
    spice.run_deck(deck, out, "fo4_vdd", timeout=900)
    res = {"vdd": [], "tp_ps": [], "e_cycle_fj": []}
    for v in vdds:
        tag = f"{v:.2f}".replace(".", "p")
        d = spice.read_wrdata(out / f"fo4_{tag}.txt")
        t, a, y, i = d["time"], d["v(a)"], d["v(y)"], d["i(vsup)"]
        r1 = spice.edge_metrics(t, a, y, v, t0=0.1e-9, t1=1.7e-9)
        r2 = spice.edge_metrics(t, a, y, v, t0=1.7e-9, t1=3.4e-9)
        e = -np.trapezoid(i, t) * v                        # supply energy over one full cycle [J]
        res["vdd"].append(v)
        res["tp_ps"].append(0.5 * (r1["delay"] + r2["delay"]) * 1e12)
        res["e_cycle_fj"].append(e * 1e15)
    res["seconds"] = round(time.time() - t0, 1)
    cache.write_text(json.dumps(res, indent=2))
    return res


# --------------------------------------------------------------------------- sweeps / sensitivity
def tornado(cal: PECal, n: int = 16, rel: float = 0.2, dev: dict | None = None) -> list[dict]:
    """+-rel one-at-a-time sensitivity of system TOPS/W and GOPS to the model inputs."""
    global BW_GBPS, DRAM_PJ_PER_BYTE, WIRE_FF_PER_UM
    base = array_metrics(cal, n, dev=dev)
    rows = []

    def eval_with(name, fn_lo, fn_hi):
        vals = []
        for fn in (fn_lo, fn_hi):
            undo = fn()
            m = array_metrics(cal, n, dev=dev, bw_gbps=BW_GBPS)
            undo()
            vals.append(m)
        rows.append({"param": name,
                     "tops_w_sys": [v["tops_w_sys"] / base["tops_w_sys"] - 1 for v in vals],
                     "gops": [v["gops"] / base["gops"] - 1 for v in vals]})

    def attr(obj, a, f):
        def go():
            old = getattr(obj, a)
            setattr(obj, a, old * f)
            return lambda: setattr(obj, a, old)
        return go

    def glob(name, f):
        def go():
            g = globals()
            old = g[name]
            g[name] = old * f
            return lambda: g.__setitem__(name, old)
        return go

    def sram(f):
        def go():
            old = dict(_SRAM)
            _SRAM["e0_pj"] *= f
            _SRAM["e1_pj"] *= f
            return lambda: _SRAM.update(old)
        return go

    lo, hi = 1 - rel, 1 + rel
    eval_with("PE energy/cycle", attr(cal, "e_dyn_pj", lo), attr(cal, "e_dyn_pj", hi))
    eval_with("PE critical path", attr(cal, "period_ns", lo), attr(cal, "period_ns", hi))
    eval_with("SRAM energy", sram(lo), sram(hi))
    eval_with("DRAM energy/byte", glob("DRAM_PJ_PER_BYTE", lo), glob("DRAM_PJ_PER_BYTE", hi))
    eval_with("off-chip bandwidth", glob("BW_GBPS", lo), glob("BW_GBPS", hi))
    eval_with("wire cap/um", glob("WIRE_FF_PER_UM", lo), glob("WIRE_FF_PER_UM", hi))
    eval_with("PE area", attr(cal, "area_um2", lo), attr(cal, "area_um2", hi))
    rows.sort(key=lambda r: -max(abs(x) for x in r["tops_w_sys"] + r["gops"]))
    return rows


def pareto_front(points: list[dict], x: str, y: str) -> list[dict]:
    """Points not dominated when maximizing both x and y."""
    front = []
    for p in points:
        if not any(q[x] >= p[x] and q[y] >= p[y] and (q[x] > p[x] or q[y] > p[y]) for q in points):
            front.append(p)
    return sorted(front, key=lambda p: p[x])


# --------------------------------------------------------------------------- figures
C = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#e4e4e4"


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "figure.dpi": 110, "savefig.dpi": 130, "font.size": 10, "axes.edgecolor": TEXT2,
        "axes.labelcolor": TEXT, "xtick.color": TEXT2, "ytick.color": TEXT2, "axes.grid": True,
        "grid.color": GRID, "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
        "lines.linewidth": 2.0, "lines.markersize": 5, "legend.frameon": False,
        "axes.prop_cycle": matplotlib.cycler(color=C)})
    return plt


def _save(fig, name, out: Path, assets: bool):
    import matplotlib.pyplot as plt
    fig.tight_layout()
    paths = []
    for d in filter(None, [out, ASSETS if assets else None]):
        d.mkdir(parents=True, exist_ok=True)
        fig.savefig(d / name, facecolor="white")
        paths.append(str(d / name))
    plt.close(fig)
    return paths


def figures(res: dict, out: Path, assets: bool = True) -> list[str]:
    plt = _plt()
    paths = []
    rows = res["array"]
    ns = [r["n"] for r in rows]
    # 1. scaling with N: throughput / efficiency / area (three panels, no dual axes)
    fig, ax = plt.subplots(1, 3, figsize=(11, 3.4))
    ax[0].plot(ns, [r["peak_gops"] for r in rows], "o-", label="peak")
    ax[0].plot(ns, [r["gops"] for r in rows], "s-", label="achieved (util + roofline)")
    ax[0].set_ylabel("GOPS")
    ax[0].legend(fontsize=8)
    for k, lab in (("tops_w_pe", "PE only"), ("tops_w_chip", "chip (+wires, SRAM)"),
                   ("tops_w_sys", "system (+DRAM)")):
        ax[1].plot(ns, [r[k] for r in rows], "o-", label=lab)
    ax[1].set_ylabel("TOPS/W")
    ax[1].set_yscale("log")
    ax[1].legend(fontsize=8)
    ax[2].bar([str(n) for n in ns], [r["area_pe_mm2"] for r in rows], color=C[0], label="PEs")
    ax[2].bar([str(n) for n in ns], [r["area_sram_mm2"] for r in rows],
              bottom=[r["area_pe_mm2"] for r in rows], color=C[1], label="SRAM buffers", edgecolor="white")
    ax[2].set_ylabel("area [mm$^2$]")
    ax[2].legend(fontsize=8)
    for a in ax[:2]:
        a.set_xscale("log", base=2)
        a.set_xticks(ns, [str(n) for n in ns])
    for a in ax:
        a.set_xlabel("array size N (N x N PEs)")
    fig.suptitle(f"mac8 systolic array, sky130 hd, VDD {VDD0} V, {res['cal']['fmax_mhz']:.0f} MHz", fontsize=10)
    paths += _save(fig, "array_scaling.png", out, assets)

    # 2. energy breakdown per MAC
    fig, ax = plt.subplots(figsize=(6.4, 3.8))
    keys = [("pe_dyn", "PE dynamic"), ("pe_leak", "PE leakage"), ("wire", "PE-PE wires"),
            ("sram", "SRAM buffers"), ("dram", "DRAM")]
    bottom = np.zeros(len(rows))
    for i, (k, lab) in enumerate(keys):
        v = np.array([r["e_mac_pj"][k] for r in rows])
        ax.bar([str(n) for n in ns], v, bottom=bottom, color=C[i], label=lab, edgecolor="white", linewidth=1)
        bottom += v
    for i, b in enumerate(bottom):
        ax.text(i, b * 1.01, f"{b:.0f} pJ", ha="center", va="bottom", fontsize=8, color=TEXT)
    ax.set_xlabel("array size N")
    ax.set_ylabel("energy per MAC [pJ]")
    ax.set_title("Where the energy goes (INT8 GEMM 512^3, 4 GB/s DRAM)", fontsize=10)
    ax.legend(fontsize=8)
    paths += _save(fig, "energy_breakdown.png", out, assets)

    # 3. roofline
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    ai = np.logspace(-1, 3, 200)
    for i, r in enumerate(rows):
        roof = np.minimum(r["peak_gops"], ai * res["bw_gbps"])
        ax.plot(ai, roof, "-", color=C[i], lw=1.6, label=f"N={r['n']} roof ({r['peak_gops']:.0f} GOPS)")
        ax.plot(r["ai_ops_per_byte"], r["gops"], "o", color=C[i], ms=8, mec="white", mew=2)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("arithmetic intensity [ops / DRAM byte]")
    ax.set_ylabel("attainable GOPS")
    ax.set_title(f"Roofline, {res['bw_gbps']:g} GB/s; dots = tiled GEMM 512^3 (tile = N)", fontsize=10)
    ax.legend(fontsize=8, loc="upper left")
    paths += _save(fig, "roofline.png", out, assets)

    # 4. VDD sweep
    vs = res["vdd_sweep"]
    v = [r["vdd"] for r in vs]
    fig, ax = plt.subplots(1, 3, figsize=(11, 3.4))
    ax[0].plot(v, [r["f_mhz"] for r in vs], "o-", label="alpha-power model")
    sp = res.get("spice_fo4")
    if sp:
        i0 = sp["vdd"].index(1.8) if 1.8 in sp["vdd"] else -1
        f_sp = [res["cal"]["fmax_mhz"] * sp["tp_ps"][i0] / t for t in sp["tp_ps"]]
        ax[0].plot(sp["vdd"], f_sp, "s", color=C[1], ms=7, label="ngspice FO4 (scaled)")
        ax[0].legend(fontsize=8)
    ax[0].set_ylabel("PE clock [MHz]")
    ax[1].plot(v, [r["e_mac_chip_pj"] for r in vs], "o-", color=C[0], label="chip")
    if sp:
        e_sp = [vs[[r["vdd"] for r in vs].index(1.8)]["e_mac_chip_pj"] * e / sp["e_cycle_fj"][i0]
                for e in sp["e_cycle_fj"]] if 1.8 in v else None
        if e_sp:
            ax[1].plot(sp["vdd"], e_sp, "s", color=C[1], ms=7, label="ngspice CV$^2$ (scaled)")
            ax[1].legend(fontsize=8)
    ax[1].set_ylabel("energy per MAC (chip) [pJ]")
    ax[2].plot(v, [r["edp_pj_ns"] for r in vs], "o-", color=C[2])
    j = int(np.argmin([r["edp_pj_ns"] for r in vs]))
    ax[2].annotate(f"min EDP @ {v[j]:.2f} V", (v[j], vs[j]["edp_pj_ns"]), textcoords="offset points",
                   xytext=(0, 12), ha="center", fontsize=8)
    ax[2].set_ylabel("EDP per MAC [pJ ns]")
    for a in ax:
        a.set_xlabel("VDD [V]")
    src = "ngspice FO4 fit" if "circuit_fit" in res["device"] else "W3 nfet Id-Vg fit"
    fig.suptitle(f"VDD scaling, N=16 (alpha-power law, {src}: alpha = {res['device']['alpha']:.2f}, "
                 f"Vt = {res['device']['vt']:.2f} V)", fontsize=10)
    paths += _save(fig, "vdd_sweep.png", out, assets)

    # 5. nanosheet sensitivity
    nsr = res.get("nanosheet")
    if nsr:
        fig, ax = plt.subplots(1, 2, figsize=(9.5, 3.5))
        t = nsr["tsi"]
        ax[0].plot([r["t_si_nm"] for r in t], [r["tops_w_pe_rel"] for r in t], "o-", label="TOPS/W (PE)")
        ax[0].plot([r["t_si_nm"] for r in t], [r["gops_rel"] for r in t], "s-", label="GOPS")
        ax[0].set_xlabel("nanosheet thickness t$_{Si}$ [nm]")
        ax[0].set_ylabel("relative to t$_{Si}$ = 5 nm")
        ax[0].legend(fontsize=8)
        p = nsr["phi_m"]
        dvt = [1e3 * (r["vt_sat_V"] - nsr["nominal"]["vt_sat_V"]) for r in p]
        ax[1].plot(dvt, [r["tops_w_pe_rel"] for r in p], "o-", label="TOPS/W (PE)")
        ax[1].plot(dvt, [r["gops_rel"] for r in p], "s-", label="GOPS")
        ax[1].plot(dvt, [r["leak_share"] for r in p], "^-", label="leakage share of PE energy")
        ax[1].set_xlabel("threshold shift $\\Delta V_t$ via gate work function [mV]")
        ax[1].set_ylabel("relative / fraction")
        ax[1].legend(fontsize=8)
        fig.suptitle("W2 nanosheet (0.7 V) re-target of the 16x16 array: device knob -> system", fontsize=10)
        paths += _save(fig, "nanosheet_sensitivity.png", out, assets)

    # 6. tornado
    tor = res["tornado"]
    fig, axs = plt.subplots(1, 2, figsize=(10, 3.6), sharey=True)
    y = np.arange(len(tor))[::-1]
    for ax, key, lab in ((axs[0], "tops_w_sys", "system TOPS/W"), (axs[1], "gops", "achieved GOPS")):
        for yy, r in zip(y, tor):
            lo, hi = r[key]
            ax.barh(yy, 100 * lo, color=C[0], height=0.6, label="input -20 %" if yy == y[0] else None)
            ax.barh(yy, 100 * hi, color=C[1], height=0.6, label="input +20 %" if yy == y[0] else None)
        ax.axvline(0, color=TEXT2, lw=0.8)
        ax.set_xlabel(f"change in {lab} [%]")
    axs[0].set_yticks(y, [r["param"] for r in tor])
    axs[1].legend(fontsize=8)
    fig.suptitle(f"One-at-a-time sensitivity, N={res['tornado_n']} (memory-bound corner)", fontsize=10)
    paths += _save(fig, "tornado.png", out, assets)

    # 7. Pareto
    pts = res["pareto"]["points"]
    fr = res["pareto"]["front"]
    fig, ax = plt.subplots(figsize=(6.4, 4.0))
    for i, n in enumerate(sorted({p["n"] for p in pts})):
        q = [p for p in pts if p["n"] == n]
        ax.plot([p["gops"] for p in q], [p["tops_w_sys"] for p in q], "o", color=C[i], ms=6, alpha=0.8,
                label=f"N={n} (VDD sweep)")
    ax.plot([p["gops"] for p in fr], [p["tops_w_sys"] for p in fr], "-", color=TEXT, lw=1.2,
            label="Pareto front")
    ax.set_xscale("log")
    ax.set_xlabel("achieved GOPS")
    ax.set_ylabel("system TOPS/W (incl. DRAM)")
    ax.set_title("DTCO design space: array size x VDD", fontsize=10)
    ax.legend(fontsize=8)
    paths += _save(fig, "pareto.png", out, assets)

    # 8. SRAM energy vs capacity
    fig, ax = plt.subplots(figsize=(6.0, 3.6))
    kb = np.logspace(0, 11, 100)
    s = res["sram_fit"]
    ax.plot(kb, s["e0_pj"] + s["e1_pj"] * np.sqrt(kb), "-", label="fit e0 + e1 sqrt(C)  (45 nm)")
    ax.plot(s["points_kb"], s["points_pj"], "o", ms=8, color=C[1], label="Horowitz ISSCC 2014 (45 nm)")
    ax.axhline(HOROWITZ_45NM["dram64"], color=C[2], ls="--", lw=1.4, label="DRAM 64-bit (~2 nJ)")
    ax.axhline(8 * HOROWITZ_45NM["int8_mult"] + 8 * HOROWITZ_45NM["int8_add"], color=C[3], ls=":", lw=1.6,
               label="8 INT8 MACs (8 x 0.23 pJ)")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("SRAM capacity [KB]")
    ax.set_ylabel("energy per 64-bit access [pJ]")
    ax.legend(fontsize=8)
    paths += _save(fig, "sram_energy.png", out, assets)
    return paths


# --------------------------------------------------------------------------- lab driver
def run_lab(clock_ns: float = 10.0, spice_check: bool = True, assets: bool = True,
            ns_tsi=(4.0, 5.0, 6.0, 8.0), ns_phi=(4.40, 4.45, 4.50, 4.55, 4.60), out: Path | None = None) -> dict:
    t0 = time.time()
    out = Path(out) if out else run_dir("week07")
    cal = calibrate(clock_ns)
    sp = None
    if spice_check:
        sp = spice_fo4_vs_vdd()
        if sp:
            print(f"[spice] FO4 inv_1 (ngspice, {sp.get('seconds', 0)} s; cached after the first run): " + ", ".join(
                f"{v:.2f} V: {t:.1f} ps / {e:.1f} fJ" for v, t, e in zip(sp["vdd"], sp["tp_ps"], sp["e_cycle_fj"])))
        else:
            print("[spice] ngspice not available: skipped")
    dev = sky130_device(prefer_fo4=sp is not None)
    print(f"[cal] {cal.source}; synth point {cal.synth.get('status')}")
    print(f"[cal] PE: tile area {cal.area_um2:.0f} um^2 (cells/{ARRAY_UTIL}), E_dyn {cal.e_dyn_pj:.2f} pJ/cycle, "
          f"leak {cal.leak_mw*1e6:.1f} nW, critical period {cal.period_ns:.2f} ns -> {cal.fmax_mhz:.1f} MHz")
    print(f"[cal] synth (pre-route) at {clock_ns:g} ns: area {cal.synth['area_um2']:.0f} um^2, "
          f"E_dyn {cal.synth['e_dyn_pj']:.2f} pJ/cycle, min period est {cal.synth['min_period_ns']} ns")
    df = dev["device_fit"]
    print(f"[dev] device-level alpha-power fit (W3 nfet Id, Vg >= 0.9 V): Vt = {df['vt']:.3f} V, "
          f"alpha = {df['alpha']:.3f}, rms err {df['rms_pct'] or float('nan'):.1f} %; "
          f"SS {dev['ss_mV_dec']:.1f} mV/dec, DIBL {dev['dibl_mV_V']:.1f} mV/V")
    if "circuit_fit" in dev:
        print(f"[dev] circuit-level fit (ngspice FO4 vs VDD): Vt = {dev['vt']:.3f} V, alpha = {dev['alpha']:.3f}, "
              f"rms err {dev['rms_pct']:.1f} %  <- used for VDD scaling")
        i0 = sp["vdd"].index(1.8)
        for v, t in zip(sp["vdd"], sp["tp_ps"]):
            dd = (v / (v - df["vt"]) ** df["alpha"]) / (1.8 / (1.8 - df["vt"]) ** df["alpha"])
            print(f"[dev]   VDD {v:.2f}: FO4 delay ratio spice {t/sp['tp_ps'][i0]:.3f} | device fit {dd:.3f} | "
                  f"circuit fit {vdd_factors(v, dev)['delay']:.3f};  energy ratio spice "
                  f"{sp['e_cycle_fj'][sp['vdd'].index(v)]/sp['e_cycle_fj'][i0]:.3f} vs V^2 {(v/1.8)**2:.3f}")
    print(f"[mem] SRAM fit (45 nm): E64 = {_SRAM['e0_pj']:.2f} + {_SRAM['e1_pj']:.2f} sqrt(C/KB) pJ "
          f"-> sky130 @1.8 V: 8 KB {sram_pj_per_byte(8192):.1f} pJ/B, 64 KB {sram_pj_per_byte(65536):.1f} pJ/B; "
          f"DRAM {DRAM_PJ_PER_BYTE:.0f} pJ/B")

    rows = [array_metrics(cal, n, dev=dev) for n in (4, 8, 16, 32)]
    hdr = (f"{'N':>3} {'f MHz':>6} {'util':>5} {'peakGOPS':>8} {'GOPS':>7} {'AI':>5} {'bound':>5} "
           f"{'pJ/MAC pe':>9} {'sram':>6} {'dram':>6} {'TOPS/W pe':>9} {'chip':>6} {'sys':>6} "
           f"{'mm2':>6} {'SRAM KB':>7} {'mW':>7} {'W/cm2':>6}")
    print(hdr)
    for r in rows:
        e = r["e_mac_pj"]
        print(f"{r['n']:>3} {r['f_mhz']:6.1f} {r['util']:5.3f} {r['peak_gops']:8.1f} {r['gops']:7.1f} "
              f"{r['ai_ops_per_byte']:5.1f} {'mem' if r['mem_bound'] else 'comp':>5} "
              f"{e['pe_dyn']+e['pe_leak']:9.2f} {e['sram']:6.2f} {e['dram']:6.1f} {r['tops_w_pe']:9.3f} "
              f"{r['tops_w_chip']:6.3f} {r['tops_w_sys']:6.3f} {r['area_mm2']:6.2f} {r['sram_kb']:7.1f} "
              f"{r['power_chip_mw']:7.1f} {r['power_density_w_cm2']:6.2f}")
    pk = {r["n"]: package_check(r, cal) for r in rows}
    for n, p in pk.items():
        print(f"[pkg] N={n:>2}: Tj {p['tj_C']:.1f} C (TDP limit {p['tdp_limit_w']:.2f} W), I {p['current_a']*1e3:.0f} mA,"
              f" bumps needed {p['power_bumps_needed']} / available {p['bumps_available']}, IR est "
              f"{p['ir_drop_mv_est'] if p['ir_drop_mv_est'] is None else round(p['ir_drop_mv_est'], 2)} mV")

    vdds = [round(x, 2) for x in np.arange(1.2, 1.96, 0.05)]   # range covered by the FO4 check
    vsweep = [array_metrics(cal, 16, vdd=v, dev=dev) for v in vdds]
    j = int(np.argmin([r["edp_pj_ns"] for r in vsweep]))
    k = int(np.argmin([r["e_mac_chip_pj"] for r in vsweep]))
    print(f"[vdd] N=16: f {vsweep[0]['f_mhz']:.1f} MHz @1.20 V ... {vsweep[-1]['f_mhz']:.1f} MHz @1.95 V; "
          f"E/MAC(chip) {vsweep[0]['e_mac_chip_pj']:.2f} .. {vsweep[-1]['e_mac_chip_pj']:.2f} pJ; "
          f"min EDP at {vsweep[j]['vdd']:.2f} V; min energy at {vsweep[k]['vdd']:.2f} V")

    nsres = None
    try:
        f0 = nanosheet_fom(5.0, 4.50)
        print(f"[ns] nominal nanosheet (t_si 5 nm, phi_m 4.50 eV, 0.7 V): Ion {f0['ion_A_per_um']*1e6:.0f} uA/um, "
              f"Ioff {f0['ioff_A_per_um']:.2e} A/um, Cgg {f0['cgg_fF_per_um']:.3f} fF/um, tau = CV/I "
              f"{f0['tau_ps']:.3f} ps")
        nsfit = alpha_power_fit(f0["id_sat_curve"]["vg"], f0["id_sat_curve"]["id"], vt_guess=0.2, vmin=0.4)
        print(f"[ns] alpha-power fit of the nanosheet Id(Vg, Vd=0.7): Vt {nsfit['vt']:.3f} V, "
              f"alpha {nsfit['alpha']:.2f} (rms {nsfit['rms_pct']:.1f} %)")
        tsi_rows, phi_rows = [], []
        for t in ns_tsi:
            f = f0 if t == 5.0 else nanosheet_fom(t, 4.50)
            s = nanosheet_system(f, f0, cal)
            tsi_rows.append({**{k: v for k, v in f.items() if k != "id_sat_curve"}, **s})
            print(f"[ns] t_si {t:4.1f} nm: Vt_sat {f['vt_sat_V']:.3f} V, Ion {f['ion_A_per_um']*1e6:4.0f} uA/um, "
                  f"Ioff {f['ioff_A_per_um']:.2e}, Cgg {f['cgg_fF_per_um']:.3f} -> GOPS x{s['gops_rel']:.3f}, "
                  f"TOPS/W(PE) x{s['tops_w_pe_rel']:.3f}, leak share {100*s['leak_share']:.1f} %")
        for p in ns_phi:
            f = f0 if abs(p - 4.50) < 1e-9 else nanosheet_fom(5.0, p)
            s = nanosheet_system(f, f0, cal)
            phi_rows.append({**{k: v for k, v in f.items() if k != "id_sat_curve"}, **s})
            print(f"[ns] phi_m {p:.2f} eV: Vt_sat {f['vt_sat_V']:.3f} V, Ion {f['ion_A_per_um']*1e6:4.0f} uA/um, "
                  f"Ioff {f['ioff_A_per_um']:.2e} -> GOPS x{s['gops_rel']:.3f}, TOPS/W(PE) x{s['tops_w_pe_rel']:.3f},"
                  f" leak share {100*s['leak_share']:.1f} %")
        f0c = {k: v for k, v in f0.items() if k != "id_sat_curve"}
        nsres = {"nominal": f0c, "alpha_fit": nsfit, "tsi": tsi_rows, "phi_m": phi_rows}
    except Exception as e:  # noqa: BLE001 -- the what-if is optional (needs labs/week02)
        print(f"[ns] nanosheet what-if skipped: {e}")

    tor = tornado(cal, 32, dev=dev)
    print("[sens] N=32, +-20 % one-at-a-time -> system TOPS/W: " + "; ".join(
        f"{r['param']} {100*r['tops_w_sys'][0]:+.1f}/{100*r['tops_w_sys'][1]:+.1f} % "
        f"(GOPS {100*r['gops'][0]:+.1f}/{100*r['gops'][1]:+.1f} %)" for r in tor))

    pts = []
    for n in (4, 8, 16, 32):
        for v in vdds[::2]:
            m = array_metrics(cal, n, vdd=v, dev=dev)
            pts.append({"n": n, "vdd": v, "gops": m["gops"], "tops_w_sys": m["tops_w_sys"],
                        "tops_w_chip": m["tops_w_chip"], "area_mm2": m["area_mm2"]})
    front = pareto_front(pts, "gops", "tops_w_sys")
    print("[pareto] GOPS vs system TOPS/W front: " + ", ".join(
        f"N={p['n']}@{p['vdd']:.1f}V ({p['gops']:.1f}, {p['tops_w_sys']:.3f})" for p in front))

    res = {"cal": {**asdict(cal), "fmax_mhz": cal.fmax_mhz}, "device": dev, "sram_fit": _SRAM,
           "assumptions": ASSUMPTIONS, "workload": WORKLOAD, "bw_gbps": BW_GBPS, "array": rows,
           "package": pk, "vdd_sweep": vsweep, "spice_fo4": sp, "nanosheet": nsres, "tornado": tor, "tornado_n": 32,
           "pareto": {"points": pts, "front": front}}
    res["figures"] = figures(res, out, assets)
    res["seconds"] = round(time.time() - t0, 1)
    (out / "dtco.json").write_text(json.dumps(res, indent=2, default=float))
    with open(out / "array.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["n", "f_mhz", "util", "peak_gops", "gops", "ai", "mem_bound", "e_pe_pj", "e_wire_pj",
                    "e_sram_pj", "e_dram_pj", "tops_w_pe", "tops_w_chip", "tops_w_sys", "area_mm2",
                    "sram_kb", "power_mw", "w_per_cm2"])
        for r in rows:
            e = r["e_mac_pj"]
            w.writerow([r["n"], f"{r['f_mhz']:.2f}", f"{r['util']:.4f}", f"{r['peak_gops']:.2f}",
                        f"{r['gops']:.2f}", f"{r['ai_ops_per_byte']:.2f}", r["mem_bound"],
                        f"{e['pe_dyn']+e['pe_leak']:.3f}", f"{e['wire']:.4f}", f"{e['sram']:.3f}",
                        f"{e['dram']:.2f}", f"{r['tops_w_pe']:.4f}", f"{r['tops_w_chip']:.4f}",
                        f"{r['tops_w_sys']:.4f}", f"{r['area_mm2']:.4f}", f"{r['sram_kb']:.1f}",
                        f"{r['power_chip_mw']:.2f}", f"{r['power_density_w_cm2']:.3f}"])
    print(f"[done] {out/'dtco.json'}, {out/'array.csv'}, {len(res['figures'])} figure files, {res['seconds']} s")
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clock-ns", type=float, default=10.0, help="PE implementation clock (W5/W6 runs)")
    ap.add_argument("--no-spice", action="store_true", help="skip the ngspice FO4-vs-VDD check")
    ap.add_argument("--no-assets", action="store_true", help="do not overwrite docs/assets/week07 figures")
    ap.add_argument("--assumptions", action="store_true", help="print the assumption table and exit")
    a = ap.parse_args(argv)
    if a.assumptions:
        for k, v in ASSUMPTIONS.items():
            print(f"{k:18s} {v}")
        return 0
    res = run_lab(a.clock_ns, spice_check=not a.no_spice, assets=not a.no_assets)
    ok = all(r["gops"] > 0 and r["tops_w_sys"] > 0 for r in res["array"])
    ok &= res["array"][-1]["peak_gops"] > res["array"][0]["peak_gops"]
    print(f"[check] {'PASS' if ok else 'FAIL'}: metrics finite and peak throughput grows with N")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
