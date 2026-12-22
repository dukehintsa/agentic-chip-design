#!/usr/bin/env python3
"""Week 7 (b): the midterm "manual atom-to-GDSII mini-flow" -- reference implementation.

Chains the course reference implementations, one stage per layer:

  w1  DFT (PySCF)            runs/week01/si_params.json         -> m_t, m_l, eps, Eg
  w2  nanosheet device       labs/week02/device.py (compact)    -> Vt, SS, DIBL, Ion, Ioff, Cgg
  w3  VS compact fit + cells labs/week03/vsmodel.py, cells.json -> VS parameters, FO4, NLDM
  w4  RTL verification       runs/week04/summary.json           -> TB pass, formal proofs
  w5  synthesis + STA        labs/week05/synth.py flow()        -> area, WNS, power
  w6  place & route          labs/week06/flow.py run_flow()     -> post-route WNS, power, DRC/LVS
  w7  DTCO                   labs/week07/dtco.py                -> GOPS, pJ/MAC, TOPS/W, W/cm^2

Fast mode (default) reuses every existing output and only computes what is cheap (the compact device
model, ~3 s; the VS fit, ~5 s; a synthesis point, ~5 s, cached). Slow stages (DFT, ngspice cell
characterization, the Week 4 testbench, OpenROAD) only re-run when named in --rerun.

Knobs (each enters at one layer and propagates upward):
  --tsi-nm   nanosheet thickness (w2)       --phi-m  gate work function -> Vt (w2)
  --mt       transverse electron mass (w1 -> w2, overrides the DFT value)
  --clock-ns clock period (w5, w6, w7)      --core-util  placement utilization (w6)
  --vdd      system supply for the sky130 array (w7, alpha-power scaling from w3 data)
  --array-n  systolic array size (w7)

Examples:
  python labs/week07/midterm_flow.py                                   # fast, nominal
  python labs/week07/midterm_flow.py --vdd 1.5 --tsi-nm 4 --out runs/week07/results_knobs.json \
         --diff runs/week07/results.json                               # knob study + diff table
  python labs/week07/midterm_flow.py --rerun w5,w6 --clock-ns 8        # re-run synthesis and PnR
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(HERE))

import dtco  # noqa: E402
from acd.eda import RUNS, run_dir, which  # noqa: E402

STAGES = ["w1", "w2", "w3", "w4", "w5", "w6", "w7"]
NOMINAL = {"tsi_nm": 5.0, "phi_m": 4.50, "mt": None, "clock_ns": 10.0, "core_util": 0.40, "vdd": 1.80,
           "array_n": 16}


def _py(script: Path, *args, timeout=3600) -> dict:
    t0 = time.time()
    p = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=REPO, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
    return {"rc": p.returncode, "seconds": round(time.time() - t0, 1), "tail": p.stdout.strip().splitlines()[-5:]}


def _rel(p: Path | str) -> str:
    try:
        return str(Path(p).resolve().relative_to(REPO))
    except ValueError:
        return str(p)


# ----------------------------------------------------------------------------- stages
def stage_w1(k: dict, rerun: bool, wd: Path) -> dict:
    path = RUNS / "week01" / "si_params.json"
    status = "reused"
    if rerun:
        r = _py(REPO / "labs" / "week01" / "si_dft.py", "--fast", "--out", wd / "w1")
        if r["rc"] != 0:
            return {"ok": False, "status": "failed", "error": r["tail"]}
        path, status = wd / "w1" / "si_params.json", f"re-run (--fast, {r['seconds']} s)"
    ps1d = dtco._load("ps1d", REPO / "labs" / "week02" / "ps1d.py")
    si = ps1d.load_si_params(path)
    out = {"ok": True, "status": status if path.exists() else "textbook defaults (no W1 output)",
           "source": _rel(path), "m_t": si["m_t"], "m_l": si["m_l"], "eps_si": si["eps_si"], "Eg_eV": si["Eg"]}
    if path.exists():
        w1 = json.loads(path.read_text())
        out.update(Eg_dft_eV=w1.get("Eg_dft_eV"), xc=w1.get("method", {}).get("xc"),
                   lattice_A=w1.get("lattice_constant_A"))
    if k["mt"] is not None:
        si = dict(si, m_t=k["mt"], source=f"knob --mt {k['mt']}")
        out.update(m_t=k["mt"], status=out["status"] + " + knob m_t override")
    out["_si"] = si
    return out


def stage_w2(k: dict, w1: dict, wd: Path) -> dict:
    t0 = time.time()
    f = dtco.nanosheet_fom(k["tsi_nm"], k["phi_m"], vdd=0.70, si=w1["_si"])
    nominal = (k["tsi_nm"] == NOMINAL["tsi_nm"] and k["phi_m"] == NOMINAL["phi_m"] and k["mt"] is None
               and w1["status"] == "reused")
    out = {"ok": True, "status": f"computed (compact model, {time.time()-t0:.1f} s)",
           **{x: f[x] for x in ("t_si_nm", "phi_m_eV", "vdd", "vt_sat_V", "ss_mV_dec", "dibl_mV_V",
                                "ion_A_per_um", "ioff_A_per_um", "cgg_fF_per_um", "tau_ps")}}
    ref = RUNS / "week02" / "idvg.json"
    if nominal and ref.exists():
        w2 = json.loads(ref.read_text())["fom"]
        out["w2_lab_check"] = {"ion_A_per_um": w2["ion_A_per_um"], "vt_sat_V": w2["vt_sat_V"],
                               "match": abs(w2["ion_A_per_um"] / f["ion_A_per_um"] - 1) < 0.02}
    csvp = wd / "w2_idvg.csv"
    c = f["id_sat_curve"]
    with open(csvp, "w") as fh:
        fh.write("vg,vd,id_A_per_um\n")
        for vd, ids in ((0.05, c["id_lin"]), (0.7, c["id"])):
            for g, i in zip(c["vg"], ids):
                fh.write(f"{g:.4f},{vd:.4f},{i:.6e}\n")
    out["idvg_csv"] = _rel(csvp)
    out["_fom"] = f
    if not nominal:
        out["_fom0"] = dtco.nanosheet_fom(NOMINAL["tsi_nm"], NOMINAL["phi_m"], vdd=0.70)
    else:
        out["_fom0"] = f
    return out


def stage_w3(k: dict, w2: dict, rerun: bool, wd: Path) -> dict:
    t0 = time.time()
    vs = dtco._load("vsmodel", REPO / "labs" / "week03" / "vsmodel.py")
    out = {"ok": True}
    if rerun:
        if not which("ngspice"):
            return {"ok": False, "status": "failed", "error": "ngspice not on PATH"}
        for script, args in (("cells.py", ()), ("characterize.py", ("--corners", "tt,ss"))):
            r = _py(REPO / "labs" / "week03" / script, *args)
            if r["rc"] != 0:
                return {"ok": False, "status": f"failed in {script}", "error": r["tail"]}
        out["status_cells"] = "re-run (ngspice)"
    else:
        out["status_cells"] = "reused"
    vg, vd, i = vs.load_idvg(REPO / w2["idvg_csv"])
    base = vs.VSParams()
    base.lg, base.cinv = 16.0, 2.3649e-6
    meta = RUNS / "week02" / "idvg.json"
    if meta.exists():
        md = json.loads(meta.read_text())
        base.lg, base.cinv = float(md.get("lg_nm", 16.0)), float(md.get("cinv_F_per_cm2", 2.3649e-6))
    fit = vs.fit_vs(vg, vd, i, base=base).as_dict()
    (wd / "w3_vs_fit.json").write_text(json.dumps(fit, indent=2, default=float))
    out.update(status=f"VS fit computed ({time.time()-t0:.1f} s); SKY130 cells {out['status_cells']}",
               vs_params=fit["params"], vs_rms_log_sub_dec=fit["rms_log_sub_dec"], vs_ion_err_pct=fit["ion_pct"])
    cells, char = RUNS / "week03" / "cells.json", RUNS / "week03" / "char.json"
    if cells.exists():
        c = json.loads(cells.read_text())
        out["fo4_inv1_ps"] = c.get("fo4", {}).get("inv_1", {}).get("tp_avg_ps")
        out["sky130_nfet"] = {x: c.get("nfet", {}).get(x) for x in ("vt_cc_sat", "ss_mV_dec", "dibl_mV_V",
                                                                       "ion_A_per_um", "ioff_A_per_um")}
    else:
        out["fo4_inv1_ps"] = None
    if char.exists():
        ch = json.loads(char.read_text())
        out["nldm_corners"] = sorted(ch)
        tt = ch.get("tt", {})
        out["inv1_cin_pf_tt"] = tt.get("cin_pf")
    dev = dtco.sky130_device()
    out["alpha_power"] = {x: dev[x] for x in ("vt", "alpha", "rms_pct", "source")}
    return out


def stage_w4(rerun: bool) -> dict:
    p = RUNS / "week04" / "summary.json"
    status = "reused"
    if rerun:
        r = _py(REPO / "labs" / "week04" / "run_lab.py", "--quick")
        status = f"re-run (--quick, {r['seconds']} s, rc={r['rc']})"
        if r["rc"] != 0:
            return {"ok": False, "status": status, "error": r["tail"]}
    if not p.exists():
        return {"ok": False, "status": "missing: run labs/week04/run_all.sh or --rerun w4"}
    d = json.loads(p.read_text())
    sim = d.get("sim", {})
    proofs = d.get("formal", {}).get("mac8", {})
    return {"ok": sim.get("result") == "PASS", "status": status, "source": _rel(p),
            "tb_result": sim.get("result"), "tb_checks": sim.get("checks"), "tb_errors": sim.get("errors"),
            "coverage": sim.get("coverage"),
            "formal": {x: v.get("status") for x, v in proofs.items()}}


def stage_w5(k: dict, rerun: bool) -> dict:
    s = dtco.synth_point(k["clock_ns"], "delay", rerun=rerun)
    return {"ok": s.get("status") != "failed", "status": s["status"], "source": s["source"],
            **{x: s.get(x) for x in ("clock_ns", "abc", "area_um2", "cell_count", "flop_count", "wns_ns",
                                     "power_mw", "e_dyn_pj", "leak_mw", "min_period_ns")}}


def stage_w6(k: dict, rerun: bool, wd: Path) -> dict:
    tag = f"w6_clk{k['clock_ns']:g}_util{k['core_util']:g}"
    if rerun:
        if not (which("openroad") and which("yosys")):
            return {"ok": False, "status": "failed", "error": "openroad/yosys not on PATH"}
        flow = dtco._load("w6flow", REPO / "labs" / "week06" / "flow.py")
        m = flow.run_flow(str(dtco.RTL), "mac8", clock_ns=k["clock_ns"], out_dir=str(wd / tag),
                          core_util=k["core_util"], place_density=max(0.60, k["core_util"] + 0.15))
        if not m.get("ok"):
            return {"ok": False, "status": f"run_flow failed at {m.get('failed_stage')}",
                    "error": m.get("error_tail")}
        m = dtco.find_w6(k["clock_ns"], k["core_util"], extra_dirs=[wd])
        status = f"re-run (run_flow, {m.get('runtime_s')} s)"
    else:
        m = dtco.find_w6(k["clock_ns"], k["core_util"], extra_dirs=[wd])
        if m is None:
            return {"ok": True, "status": "missing (no W6 run found; W7 uses pre-route numbers)", "_m": None}
        status = "reused" if m["_exact"] else (
            f"NEAREST run used ({Path(m['_path']).parent.name}: clock {m['knobs']['clock_ns']:g} ns, util "
            f"{m['knobs']['core_util']:g}); pass --rerun w6 for an exact run")
    keys = ("die_area_um2", "core_area_um2", "core_util", "cell_area_um2", "instances", "wns_ns", "tns_ns",
            "hold_wns_ns", "power_mw", "drc_violations", "lvs_match", "ir_drop_vpwr_mv", "route_wirelength_um",
            "timing_met", "signoff_clean")
    return {"ok": True, "status": status, "source": _rel(m["_path"]), "knobs_used": {
        x: m["knobs"][x] for x in ("clock_ns", "core_util")}, **{x: m.get(x) for x in keys}, "_m": m}


def stage_w7(k: dict, w2: dict, w6: dict) -> dict:
    cal = dtco.calibrate(k["clock_ns"], k["core_util"], w6=w6.get("_m"), use_w6=w6.get("_m") is not None)
    dev = dtco.sky130_device()
    m = dtco.array_metrics(cal, k["array_n"], vdd=k["vdd"], dev=dev)
    pkg = dtco.package_check(m, cal)
    ns = dtco.nanosheet_system(w2["_fom"], w2["_fom0"], cal, n=k["array_n"])
    return {"ok": True, "status": "computed", "calibration": cal.source,
            "pe": {"tile_area_um2": cal.area_um2, "e_dyn_pj": cal.e_dyn_pj, "leak_nw": cal.leak_mw * 1e6,
                   "period_ns_at_1v8": cal.period_ns},
            "array_n": k["array_n"], "vdd": k["vdd"], "f_mhz": m["f_mhz"], "util": m["util"],
            "gops": m["gops"], "peak_gops": m["peak_gops"], "mem_bound": m["mem_bound"],
            "e_mac_pj": m["e_mac_pj"], "e_mac_chip_pj": m["e_mac_chip_pj"], "e_mac_sys_pj": m["e_mac_sys_pj"],
            "tops_w_pe": m["tops_w_pe"], "tops_w_chip": m["tops_w_chip"], "tops_w_sys": m["tops_w_sys"],
            "area_mm2": m["area_mm2"], "power_chip_mw": m["power_chip_mw"],
            "power_density_w_cm2": m["power_density_w_cm2"], "package": pkg,
            "nanosheet_whatif": {"note": "same array re-targeted to the W2 nanosheet at 0.7 V; relative to "
                                         "t_si 5 nm, phi_m 4.50 eV, DFT masses",
                                 "gops_rel": ns["gops_rel"], "tops_w_pe_rel": ns["tops_w_pe_rel"],
                                 "tops_w_chip_rel": ns["tops_w_chip_rel"], "leak_share": ns["leak_share"]}}


# ----------------------------------------------------------------------------- driver
DIFF_KEYS = [("W2", "vt_sat_V"), ("W2", "ion_A_per_um"), ("W2", "ioff_A_per_um"), ("W2", "tau_ps"),
             ("W3", "vs_rms_log_sub_dec"), ("W5", "area_um2"), ("W5", "wns_ns"), ("W5", "e_dyn_pj"),
             ("W6", "wns_ns"), ("W6", "power_mw"), ("W6", "die_area_um2"), ("W7", "f_mhz"), ("W7", "gops"),
             ("W7", "e_mac_chip_pj"), ("W7", "e_mac_sys_pj"), ("W7", "tops_w_chip"), ("W7", "tops_w_sys"),
             ("W7", "power_density_w_cm2"), ("W7", "nanosheet_whatif.gops_rel"),
             ("W7", "nanosheet_whatif.tops_w_pe_rel")]


def _get(d, dotted):
    for part in dotted.split("."):
        d = d.get(part) if isinstance(d, dict) else None
    return d


def diff_table(a: dict, b: dict) -> str:
    lines = [f"{'layer':5s} {'metric':32s} {'baseline':>12s} {'this run':>12s} {'change':>9s}"]
    for layer, key in DIFF_KEYS:
        x, y = _get(b["layers"].get(layer, {}), key), _get(a["layers"].get(layer, {}), key)
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)) or isinstance(x, bool):
            continue
        ch = f"{100*(y/x-1):+8.1f}%" if x else "   n/a"
        lines.append(f"{layer:5s} {key:32s} {x:12.4g} {y:12.4g} {ch:>9s}")
    return "\n".join(lines)


def run(knobs: dict, rerun: set[str], out: Path) -> dict:
    t0 = time.time()
    wd = run_dir("week07", "midterm")
    k = {**NOMINAL, **{x: v for x, v in knobs.items() if v is not None}}
    if knobs.get("mt") is None:
        k["mt"] = None
    L, times = {}, {}

    def do(name, fn):
        t = time.time()
        print(f"[{name}] ...", flush=True)
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001 -- report, keep the structured result
            r = {"ok": False, "status": "exception", "error": f"{type(e).__name__}: {e}"}
        times[name] = round(time.time() - t, 1)
        L[name.upper()] = r
        print(f"[{name}] {r.get('status')} ({times[name]} s)", flush=True)
        return r

    w1 = do("w1", lambda: stage_w1(k, "w1" in rerun, wd))
    w2 = do("w2", lambda: stage_w2(k, w1, wd)) if w1.get("ok") else {"ok": False}
    if w2.get("ok"):
        do("w3", lambda: stage_w3(k, w2, "w3" in rerun, wd))
    do("w4", lambda: stage_w4("w4" in rerun))
    do("w5", lambda: stage_w5(k, "w5" in rerun))
    w6 = do("w6", lambda: stage_w6(k, "w6" in rerun, wd))
    if w2.get("ok") and w6.get("ok"):
        do("w7", lambda: stage_w7(k, w2, w6))
    clean = {ly: {x: v for x, v in d.items() if not x.startswith("_")} for ly, d in L.items()}
    res = {"flow": "ECE999 midterm mini-flow (labs/week07/midterm_flow.py)", "knobs": k,
           "rerun": sorted(rerun), "ok": all(d.get("ok") for d in L.values()) and len(L) == 7,
           "layers": clean, "stage_seconds": times, "runtime_s": round(time.time() - t0, 1)}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2, default=float))
    return res


def summary(res: dict) -> str:
    L = res["layers"]
    g = lambda ly, x, f="{:.4g}": (f.format(L[ly][x]) if L.get(ly, {}).get(x) is not None else "n/a")  # noqa: E731
    rows = [
        ("W1 DFT", f"m_t {g('W1','m_t','{:.3f}')} m0, Eg(DFT) {g('W1','Eg_dft_eV','{:.3f}')} eV "
                   f"(corrected {g('W1','Eg_eV','{:.2f}')} eV)"),
        ("W2 device", f"t_si {g('W2','t_si_nm','{:g}')} nm: Vt {g('W2','vt_sat_V','{:.3f}')} V, "
                      f"SS {g('W2','ss_mV_dec','{:.1f}')} mV/dec, Ion {g('W2','ion_A_per_um','{:.3e}')} A/um, "
                      f"Ioff {g('W2','ioff_A_per_um','{:.2e}')} A/um, CV/I {g('W2','tau_ps','{:.3f}')} ps"),
        ("W3 compact", f"VS fit rms {g('W3','vs_rms_log_sub_dec','{:.3f}')} dec, Ion err "
                       f"{g('W3','vs_ion_err_pct','{:+.1f}')} %; sky130 FO4 {g('W3','fo4_inv1_ps','{:.1f}')} ps"),
        ("W4 verify", f"TB {g('W4','tb_result','{}')} ({g('W4','tb_checks','{}')} checks), formal "
                      f"{L.get('W4', {}).get('formal')}"),
        ("W5 synth", f"{g('W5','area_um2','{:.0f}')} um^2, WNS {g('W5','wns_ns','{:+.3f}')} ns @ "
                     f"{g('W5','clock_ns','{:g}')} ns, {g('W5','e_dyn_pj','{:.2f}')} pJ/cycle"),
        ("W6 PnR", f"die {g('W6','die_area_um2','{:.0f}')} um^2, WNS {g('W6','wns_ns','{:+.3f}')} ns, "
                   f"{g('W6','power_mw','{:.2f}')} mW, DRC {g('W6','drc_violations','{}')}, "
                   f"LVS {g('W6','lvs_match','{}')}"),
        ("W7 DTCO", f"N={g('W7','array_n','{}')} @ {g('W7','vdd','{:.2f}')} V: {g('W7','f_mhz','{:.1f}')} MHz, "
                    f"{g('W7','gops','{:.1f}')} GOPS, {g('W7','e_mac_chip_pj','{:.2f}')} pJ/MAC chip "
                    f"({g('W7','e_mac_sys_pj','{:.1f}')} with DRAM), {g('W7','tops_w_chip','{:.3f}')} TOPS/W chip, "
                    f"{g('W7','power_density_w_cm2','{:.1f}')} W/cm^2"),
    ]
    ns = L.get("W7", {}).get("nanosheet_whatif")
    if ns:
        rows.append(("W7 what-if", f"nanosheet re-target vs nominal: GOPS x{ns['gops_rel']:.3f}, "
                                   f"TOPS/W(PE) x{ns['tops_w_pe_rel']:.3f}, leakage share {100*ns['leak_share']:.2f} %"))
    return "\n".join(f"  {a:11s} {b}" for a, b in rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rerun", default="", help="comma list of stages to re-run: " + ",".join(STAGES) + " or all")
    ap.add_argument("--tsi-nm", type=float, default=None)
    ap.add_argument("--phi-m", type=float, default=None)
    ap.add_argument("--mt", type=float, default=None, help="override the DFT transverse electron mass [m0]")
    ap.add_argument("--clock-ns", type=float, default=None)
    ap.add_argument("--core-util", type=float, default=None)
    ap.add_argument("--vdd", type=float, default=None)
    ap.add_argument("--array-n", type=int, default=None)
    ap.add_argument("--out", default=None, help="results JSON (default runs/week07/results.json)")
    ap.add_argument("--diff", default=None, help="baseline results JSON to compare against")
    a = ap.parse_args(argv)
    rerun = set(STAGES) if a.rerun.strip() == "all" else {s.strip() for s in a.rerun.split(",") if s.strip()}
    bad = rerun - set(STAGES)
    if bad:
        ap.error(f"unknown stage(s) {sorted(bad)}; choose from {STAGES}")
    out = Path(a.out) if a.out else run_dir("week07") / "results.json"
    knobs = {"tsi_nm": a.tsi_nm, "phi_m": a.phi_m, "mt": a.mt, "clock_ns": a.clock_ns, "core_util": a.core_util,
             "vdd": a.vdd, "array_n": a.array_n}
    res = run(knobs, rerun, out)
    print("\nPer-layer summary")
    print(summary(res))
    for ly, d in res["layers"].items():
        if not d.get("ok"):
            print(f"  !! {ly}: {d.get('status')} {d.get('error', '')}")
    if a.diff:
        base = json.loads(Path(a.diff).read_text())
        print(f"\nKnob propagation vs {a.diff} (knobs there: {base['knobs']})")
        print(diff_table(res, base))
    print(f"\n[midterm] wrote {out} in {res['runtime_s']} s: {'OK' if res['ok'] else 'INCOMPLETE'}")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
