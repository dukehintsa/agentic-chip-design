#!/usr/bin/env python3
"""Week 13 - the cross-stack DTCO evaluator that every agent and baseline in this lab goes through.

Design problem (the planner's goal):
    16x16 systolic array of mac8 PEs (Week 7 model). Choose
        device          t_si (nanosheet thickness, nm), phi_m (gate work function, eV), VDD (V)
        implementation  clock_ns (synthesis/STA clock target), abc_script (Yosys/ABC recipe)
    to MAXIMISE array TOPS/W subject to  throughput >= GOPS_MIN  and  setup timing met at tt;
    report the Pareto front of TOPS/W vs GOPS.

Three layers, each one a tool a specialist agent can call:
    device_point(t_si, phi_m, vdd)    W2 compact nanosheet model (labs/week02/device.py via
                                      labs/week07/dtco.nanosheet_fom): Ion, Ioff, Cgg, CV/I delay.
                                      One model build per (t_si, phi_m) covers every VDD (~3 s), cached.
    impl_point(clock_ns, abc_script)  W8 tool synthesize_and_time (W5 Yosys+ABC+OpenSTA, sky130 hd, tt):
                                      slack, area, power. ~5 s per point, cached on disk.
    system_point(knobs)               W7 array model (dtco.array_metrics) with the W7 nanosheet re-target
                                      (dtco.nanosheet_ratio): GOPS, TOPS/W, pJ/MAC. Microseconds.

How the layers compose (the simplifications are deliberate and listed in ASSUMPTIONS):
  * The PE netlist is synthesised and timed in SKY130 at 1.8 V (the only real library we have).
    "Timing met at tt" means setup slack >= 0 at clock_ns in that signoff.
  * The netlist is then re-targeted to the nanosheet exactly as in Week 7: every path scales by the
    device CV/I delay ratio, dynamic energy by the Cgg V^2 ratio, leakage by Ioff/Ion. The reference
    (ratio = 1) is the nominal nanosheet t_si = 5 nm, phi_m = 4.50 eV, VDD = 0.70 V.
    Array clock = (1 / clock_ns) x speed ratio; since all paths scale together, timing met in the
    sky130 signoff stays met after the re-target.
  * Unlike Week 7 (which left them at sky130 1.8 V values) the PE-to-PE wires and SRAM buffers are
    re-targeted with the same Cgg V^2 ratio, so the whole array lives in one technology. DRAM is excluded
    from TOPS/W (it does not depend on any knob here).

A frozen snapshot of the two expensive layers (labs/week13/data/landscape.json, written by
`python w13_stack.py --landscape`) lets the baselines and the pytest suite run without EDA tools.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import run_dir, which  # noqa: E402

SNAPSHOT = HERE / "data" / "landscape.json"
_LOCK = threading.RLock()

# ----------------------------------------------------------------------------- knob space
VDD_GRID = [round(0.50 + 0.05 * i, 2) for i in range(9)]          # 0.50 .. 0.90 V
TSI_GRID = [4.0, 5.0, 6.0, 7.0, 8.0]                                # nm
PHI_GRID = [4.40, 4.45, 4.50, 4.55, 4.60]                           # eV
CLOCK_GRID = [round(6.0 + 0.25 * i, 2) for i in range(17)]         # 6.00 .. 10.00 ns
ABC_SCRIPTS = ["area", "delay", "default"]
SPACE = {"t_si": TSI_GRID, "phi_m": PHI_GRID, "vdd": VDD_GRID, "clock_ns": CLOCK_GRID,
         "abc_script": ABC_SCRIPTS}
KNOBS = list(SPACE)
NOMINAL = {"t_si": 5.0, "phi_m": 4.50, "vdd": 0.70}

ARRAY_N = 16
BW_GBPS = 16.0                  # off-chip bandwidth (Week 7 used 4 GB/s; see ASSUMPTIONS)
GOPS_MIN = 50.0                 # throughput constraint X (GOPS)
IOFF_PREF_NA = 10.0             # hidden human preference (standby leakage budget), nA/um
HV_REF = (GOPS_MIN, 0.0)        # hypervolume reference point (GOPS, TOPS/W)

ASSUMPTIONS = {
    "workload": "Week 7: INT8 GEMM 512^3, output-stationary 16x16 array; 16 GB/s DRAM (Week 7: 4 GB/s), "
                "so the roofline (241 GOPS) does not bind anywhere in this knob space",
    "timing": "setup slack >= 0 at clock_ns in the SKY130 1.8 V tt signoff (W8 synthesize_and_time)",
    "retarget": "Week 7 nanosheet what-if: delay x tau/tau0, E_dyn x CggV^2/(Cgg0 V0^2), leak x Ioff/Ion",
    "uncore": "wires and SRAM buffers re-targeted with the same CggV^2 ratio (Week 7 kept them at sky130)",
    "metric": "TOPS/W = 2 / (PE dyn + PE leak + wire + SRAM energy per MAC); DRAM excluded",
    "leakage": "SKY130 PE leakage per um^2 from the Week 7 calibration (OpenSTA, 1.8 V tt)",
}


def snap(name: str, value) -> object:
    """Nearest grid value for a knob (raises ValueError when clearly outside the range)."""
    grid = SPACE[name]
    if name == "abc_script":
        if value not in grid:
            raise ValueError(f"abc_script must be one of {grid}")
        return value
    v = float(value)
    step = grid[1] - grid[0]
    if v < grid[0] - step / 2 - 1e-9 or v > grid[-1] + step / 2 + 1e-9:
        raise ValueError(f"{name}={v:g} outside the allowed range [{grid[0]:g}, {grid[-1]:g}]")
    return min(grid, key=lambda g: abs(g - v))


def snap_knobs(k: dict) -> dict:
    return {n: snap(n, k[n]) for n in KNOBS}


def key_of(k: dict) -> tuple:
    return tuple(k[n] for n in KNOBS)


# ----------------------------------------------------------------------------- module loading
def _load(name: str, path: Path):
    with _LOCK:
        if name in sys.modules:
            return sys.modules[name]
        sys.path.insert(0, str(path.parent))
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            del sys.modules[name]
            raise
        return mod


def dtco_mod():
    return _load("dtco", REPO / "labs" / "week07" / "dtco.py")


def eda_tools_mod():
    return _load("eda_tools", REPO / "labs" / "week08" / "eda_tools.py")


# ----------------------------------------------------------------------------- the stack
class Stack:
    """Cached device / implementation / system evaluators.

    live=True  : missing device or synthesis points are computed with the real models/tools
                 (W2 compact model, W8 synthesize_and_time) and added to the on-disk cache.
    live=False : only the frozen snapshot is used (no EDA tools needed; CI and baselines).
    """

    def __init__(self, live: bool = True, cache_dir: Path | None = None, snapshot: Path | None = SNAPSHOT):
        self.live = live
        self.cache_dir = Path(cache_dir) if cache_dir else run_dir("week13", "cache")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.dev_cache: dict[str, dict] = {}
        self.impl_cache: dict[str, dict] = {}
        self.meta: dict = {}
        if snapshot and Path(snapshot).exists():
            s = json.loads(Path(snapshot).read_text())
            self.dev_cache.update(s["device"])
            self.impl_cache.update(s["impl"])
            self.meta = s.get("meta", {})
        for name, store in (("device.json", self.dev_cache), ("impl.json", self.impl_cache)):
            p = self.cache_dir / name
            if p.exists():
                store.update(json.loads(p.read_text()))
        self._reg = None
        self.counts = {"device_builds": 0, "synth_runs": 0}

    # ------------------------------------------------------------ device layer
    @staticmethod
    def _dkey(t_si, phi_m):
        return f"{t_si:.1f}|{phi_m:.2f}"

    def device_table(self, t_si: float, phi_m: float) -> dict:
        k = self._dkey(t_si, phi_m)
        with _LOCK:
            if k in self.dev_cache:
                return self.dev_cache[k]
        if not self.live:
            raise KeyError(f"device ({t_si}, {phi_m}) not in snapshot and live=False")
        f = dtco_mod().nanosheet_fom(t_si, phi_m, vdd=0.70, vdd_list=VDD_GRID)
        sw = f["vdd_sweep"]
        tab = {"t_si": t_si, "phi_m": phi_m, "vt_sat_V": f["vt_sat_V"], "ss_mV_dec": f["ss_mV_dec"],
               "dibl_mV_V": f["dibl_mV_V"],
               "vdd": {f"{v:.2f}": {"ion": i, "ioff": o, "cgg": c} for v, i, o, c in
                       zip(sw["vdd"], sw["ion"], sw["ioff"], sw["cgg"])}}
        with _LOCK:
            self.dev_cache[k] = tab
            self.counts["device_builds"] += 1
            self._save("device.json", self.dev_cache)
        return tab

    def device_point(self, t_si: float, phi_m: float, vdd: float) -> dict:
        t_si, phi_m, vdd = snap("t_si", t_si), snap("phi_m", phi_m), snap("vdd", vdd)
        tab = self.device_table(t_si, phi_m)
        nom = self.device_table(NOMINAL["t_si"], NOMINAL["phi_m"])["vdd"][f"{NOMINAL['vdd']:.2f}"]
        d = tab["vdd"][f"{vdd:.2f}"]
        tau = d["cgg"] * 1e-15 * vdd / d["ion"] * 1e12
        tau0 = nom["cgg"] * 1e-15 * NOMINAL["vdd"] / nom["ion"] * 1e12
        return {"t_si": t_si, "phi_m": phi_m, "vdd": vdd, "vt_sat_V": round(tab["vt_sat_V"], 4),
                "ss_mV_dec": round(tab["ss_mV_dec"], 2),
                "ion_uA_per_um": round(d["ion"] * 1e6, 2), "ioff_nA_per_um": round(d["ioff"] * 1e9, 4),
                "cgg_fF_per_um": round(d["cgg"], 4), "tau_ps": round(tau, 4),
                "speed_rel": round(tau0 / tau, 4),
                "energy_rel": round(d["cgg"] * vdd ** 2 / (nom["cgg"] * NOMINAL["vdd"] ** 2), 4),
                "_ion": d["ion"], "_ioff": d["ioff"], "_cgg": d["cgg"], "_tau": tau}

    # ------------------------------------------------------------ implementation layer
    @staticmethod
    def _ikey(clock_ns, abc):
        return f"{clock_ns:.2f}|{abc}"

    def impl_point(self, clock_ns: float, abc_script: str) -> dict:
        clock_ns, abc_script = snap("clock_ns", clock_ns), snap("abc_script", abc_script)
        k = self._ikey(clock_ns, abc_script)
        with _LOCK:
            if k in self.impl_cache:
                return dict(self.impl_cache[k])
        if not self.live:
            raise KeyError(f"impl ({clock_ns}, {abc_script}) not in snapshot and live=False")
        if self._reg is None:
            with _LOCK:
                if self._reg is None:
                    self._reg = eda_tools_mod().make_registry(out_dir=run_dir("week13", "synth"))
        obs = json.loads(self._reg.call("synthesize_and_time",
                                        {"clock_ns": clock_ns, "abc_script": abc_script}))
        if not obs.get("ok"):
            raise RuntimeError(f"synthesize_and_time failed: {obs.get('error')}")
        rec = {x: obs[x] for x in ("clock_ns", "abc_script", "meets_timing", "setup_slack_ns", "area_um2",
                                   "power_mw", "cell_count", "est_min_period_ns")}
        with _LOCK:
            self.impl_cache[k] = rec
            self.counts["synth_runs"] += 1
            self._save("impl.json", self.impl_cache)
        return dict(rec)

    def _save(self, name, store):
        p = self.cache_dir / name
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, indent=1))
        tmp.replace(p)

    # ------------------------------------------------------------ system layer
    def system_point(self, knobs: dict) -> dict:
        """Full-stack evaluation of one design point. Returns metrics + feasibility flags."""
        k = snap_knobs(knobs)
        dt = dtco_mod()
        d = self.device_point(k["t_si"], k["phi_m"], k["vdd"])
        d0 = self.device_point(NOMINAL["t_si"], NOMINAL["phi_m"], NOMINAL["vdd"])
        im = self.impl_point(k["clock_ns"], k["abc_script"])
        e_cycle = im["power_mw"] * im["clock_ns"]                      # pJ per PE cycle (sky130, 1.8 V)
        leak = SKY_LEAK_MW_PER_UM2 * im["area_um2"]
        cal = dt.PECal(clock_ns=k["clock_ns"], area_um2=im["area_um2"] / dt.ARRAY_UTIL, e_dyn_pj=e_cycle,
                       leak_mw=leak, period_ns=k["clock_ns"], source="week13 stack")
        sky = {"leak_over_dyn": cal.leak_mw * cal.period_ns / cal.e_dyn_pj,
               "ioff_over_ion": self.meta.get("sky_ioff_over_ion", SKY_IOFF_OVER_ION)}
        f = {"tau_ps": d["_tau"], "cgg_fF_per_um": d["_cgg"], "vdd": k["vdd"],
             "ion_A_per_um": d["_ion"], "ioff_A_per_um": d["_ioff"]}
        f0 = {"tau_ps": d0["_tau"], "cgg_fF_per_um": d0["_cgg"], "vdd": NOMINAL["vdd"],
              "ion_A_per_um": d0["_ion"], "ioff_A_per_um": d0["_ioff"]}
        r = dt.nanosheet_ratio(f, f0, sky)
        m = dt.array_metrics(cal, ARRAY_N, vdd=dt.VDD0, dev=_UNIT_DEV, ns_ratio=r, bw_gbps=BW_GBPS)
        e = dict(m["e_mac_pj"])
        e["wire"] *= r["e_dyn"]
        e["sram"] *= r["e_dyn"]
        e_mac = e["pe_dyn"] + e["pe_leak"] + e["wire"] + e["sram"]
        tops_w = 2.0 / e_mac
        timing = bool(im["meets_timing"])
        gops = m["gops"]
        out = {"gops": round(gops, 3), "tops_w": round(tops_w, 5), "f_mhz": round(m["f_mhz"], 2),
               "e_mac_pj": round(e_mac, 4), "e_pe_pj": round(e["pe_dyn"] + e["pe_leak"], 4),
               "e_sram_pj": round(e["sram"], 4), "leak_share": round(e["pe_leak"] / e_mac, 5),
               "mem_bound": bool(m["mem_bound"]), "setup_slack_ns": im["setup_slack_ns"],
               "timing_met": timing, "speed_rel": d["speed_rel"], "energy_rel": d["energy_rel"],
               "ioff_nA_per_um": d["ioff_nA_per_um"], "vt_sat_V": d["vt_sat_V"],
               "pe_area_um2": im["area_um2"]}
        out["feasible"] = bool(timing and gops >= GOPS_MIN - 1e-9)
        out["violations"] = ([] if timing else [f"setup slack {im['setup_slack_ns']:+.3f} ns < 0"]) + \
                            ([] if gops >= GOPS_MIN - 1e-9 else [f"throughput {gops:.1f} < {GOPS_MIN:g} GOPS"])
        out["pref_ok"] = d["ioff_nA_per_um"] <= IOFF_PREF_NA
        return out

    # ------------------------------------------------------------ snapshot
    def build_landscape(self, workers: int = 3) -> dict:
        """Compute every device table and synthesis point (one-time, ~3-6 min) and freeze them."""
        t0 = time.monotonic()
        dev_jobs = [(t, p) for t in TSI_GRID for p in PHI_GRID]
        imp_jobs = [(c, a) for a in ABC_SCRIPTS for c in CLOCK_GRID]
        with ThreadPoolExecutor(workers) as ex:
            list(ex.map(lambda j: self.impl_point(*j), imp_jobs))
        for j in dev_jobs:          # the compact model uses numpy/scipy threads already
            self.device_table(*j)
        snap_d = {"meta": {"built": time.strftime("%Y-%m-%d %H:%M"), "seconds": round(time.monotonic() - t0, 1),
                           "space": SPACE, "assumptions": ASSUMPTIONS,
                           "note": "frozen W2 device tables and W8 synth+STA points; see w13_stack.py"},
                  "device": {self._dkey(t, p): self.dev_cache[self._dkey(t, p)] for t, p in dev_jobs},
                  "impl": {self._ikey(c, a): self.impl_cache[self._ikey(c, a)] for c, a in imp_jobs}}
        return snap_d


# SKY130 PE leakage density from the Week 7 calibration point (OpenSTA, tt, 1.8 V, 10 ns, delay script):
# 1.829e-6 mW over 4534.35 um^2. Used to transfer leak/dyn to the nanosheet (Week 7 sky_leak_calibration).
SKY_LEAK_MW_PER_UM2 = 1.829224e-06 / 4534.3488
# SKY130 nfet Ioff/Ion (W3 ngspice, runs/week03/cells.json; dtco.py fallback values) - frozen so the
# result does not depend on which earlier labs were run on this machine.
SKY_IOFF_OVER_ION = 2.016e-12 / 5.025e-4
# array_metrics is called at VDD0 = 1.8 V, where the VDD scaling factors are exactly 1 for any fit;
# the nanosheet ratio then carries all device dependence. This dict only satisfies the signature.
_UNIT_DEV = {"vt": 0.5, "alpha": 1.3, "ss_mV_dec": 90.0, "dibl_mV_V": 50.0}


# ----------------------------------------------------------------------------- multi-objective helpers
def dominates(a: tuple, b: tuple) -> bool:
    """a dominates b when maximising every component."""
    return all(x >= y for x, y in zip(a, b)) and any(x > y for x, y in zip(a, b))


# --8<-- [start:hv]
def pareto_2d(points: list[tuple]) -> list[tuple]:
    """Non-dominated subset of (gops, tops_w, ...) tuples, maximising both; O(n log n)."""
    pts = sorted(set(points), key=lambda p: (-p[0], -p[1]))
    front, best = [], -math.inf
    for p in pts:
        if p[1] > best:
            front.append(p)
            best = p[1]
    return sorted(front)


def hypervolume_2d(points: list[tuple], ref: tuple = HV_REF) -> float:
    """Area dominated by `points` (maximise both) and bounded below by `ref`."""
    pts = [p for p in points if p[0] > ref[0] and p[1] > ref[1]]
    if not pts:
        return 0.0
    front = sorted(pareto_2d([(p[0], p[1]) for p in pts]), key=lambda p: -p[0])   # gops descending
    hv, prev_y = 0.0, ref[1]
    for x, y in front:                       # x decreasing, y increasing
        hv += (x - ref[0]) * (y - prev_y)
        prev_y = y
    return hv


# --8<-- [end:hv]
def all_points() -> list[dict]:
    return [{"t_si": t, "phi_m": p, "vdd": v, "clock_ns": c, "abc_script": a}
            for t in TSI_GRID for p in PHI_GRID for v in VDD_GRID for c in CLOCK_GRID for a in ABC_SCRIPTS]


def exhaustive(stack: Stack, pref: bool = False) -> dict:
    """Evaluate the whole grid (only possible because the snapshot makes it cheap) -> true front."""
    t0 = time.monotonic()
    rows = []
    for k in all_points():
        m = stack.system_point(k)
        rows.append((k, m))
    feas = [(m["gops"], m["tops_w"]) for k, m in rows if m["feasible"] and (m["pref_ok"] or not pref)]
    front = pareto_2d(feas)
    return {"n": len(rows), "n_feasible": len(feas), "front": front, "hv": hypervolume_2d(feas),
            "rows": rows, "seconds": round(time.monotonic() - t0, 2)}


# ----------------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--landscape", action="store_true", help="compute all device/synth points, write snapshot")
    ap.add_argument("--check", action="store_true", help="re-run a few live points and compare with snapshot")
    a = ap.parse_args(argv)
    if a.landscape:
        st = Stack(live=True, snapshot=None)
        s = st.build_landscape()
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(json.dumps(s, indent=1))
        print(f"[landscape] {len(s['device'])} device tables, {len(s['impl'])} synth points, "
              f"{st.counts} new computations, {s['meta']['seconds']} s -> {SNAPSHOT}")
    st = Stack(live=False)
    t0 = time.monotonic()
    ex = exhaustive(st)
    exp = exhaustive(st, pref=True)
    print(f"[grid] {ex['n']} design points, {ex['n_feasible']} feasible (timing met, >= {GOPS_MIN:g} GOPS); "
          f"{exp['n_feasible']} also meet the Ioff <= {IOFF_PREF_NA:g} nA/um preference; "
          f"{time.monotonic() - t0:.1f} s")
    print(f"[grid] true front ({len(ex['front'])} pts) HV = {ex['hv']:.3f}; with preference HV = {exp['hv']:.3f}")
    for g, t in ex["front"]:
        k = next(k for k, m in ex["rows"] if m["feasible"] and m["gops"] == g and m["tops_w"] == t)
        print(f"   {g:7.2f} GOPS  {t:.4f} TOPS/W  {k}")
    for c in (6.5, 7.0, 7.5):
        print(f"[impl] clock {c} ns: " + ", ".join(
            f"{s} slack {st.impl_point(c, s)['setup_slack_ns']:+.3f}" for s in ABC_SCRIPTS))
    if a.check:
        live = Stack(live=True, snapshot=None, cache_dir=run_dir("week13", "check_cache"))
        bad = 0
        for c, s in ((7.0, "area"), (6.5, "delay")):
            x, y = live.impl_point(c, s), st.impl_point(c, s)
            same = abs(x["setup_slack_ns"] - y["setup_slack_ns"]) < 1e-3 and abs(x["area_um2"] - y["area_um2"]) < 0.5
            bad += not same
            print(f"[check] synth {c} ns {s}: live slack {x['setup_slack_ns']:+.3f} area {x['area_um2']} "
                  f"| snapshot {y['setup_slack_ns']:+.3f} {y['area_um2']} -> {'match' if same else 'DIFFERENT'}")
        x, y = live.device_point(4.0, 4.45, 0.6), st.device_point(4.0, 4.45, 0.6)
        same = abs(x["tau_ps"] - y["tau_ps"]) < 1e-3
        bad += not same
        print(f"[check] device t_si 4, phi 4.45, 0.6 V: live tau {x['tau_ps']} ps | snapshot {y['tau_ps']} ps "
              f"-> {'match' if same else 'DIFFERENT'}")
        return 1 if bad else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
