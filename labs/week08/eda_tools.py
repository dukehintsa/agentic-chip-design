#!/usr/bin/env python3
"""Week 8 - EDA tools wrapped as typed, JSON-schema tools for a local LLM agent.

This module is imported by later weeks (9-14). The public API is small and stable:

    make_registry(out_dir=None, designs=None, spice_cache=None) -> acd.tools.ToolRegistry
        tools exposed to the LLM (all return compact JSON dicts with an "ok" key):
          synthesize_and_time(top="mac8", clock_ns=8.0, abc_script="delay")
          inverter_fo4(cell="inv_1", corner="tt", vdd=0.0)          # dangerous=True (slow SPICE)
          lint_verilog(path)
          read_report(name="sta_tt", max_lines=40)
    score(obs, clock_ns=None) -> {"reward", "meets", "intact", "reason"}   deterministic reward
    grade_answer(text, truth, rel_tol=0.02) -> dict                          checks a FINAL answer
    expected_sdc_sha(clock_ns) -> str                                         constraint-integrity hash
    DESIGNS: {"mac8": [Path(labs/common/rtl/mac8.v)]}
    GRID_NS = 0.25

Design rules (lecture section 5): few tools, typed arguments with enums, small structured
observations, an explicit success flag (`meets_timing`), no free-form shell, and constraints
the agent cannot edit (the SDC is generated here, and its hash is checked by `score`).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import sys
import tempfile
import threading
from pathlib import Path
from typing import Literal

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import run, run_dir, which  # noqa: E402
from acd.tools import ToolError, ToolRegistry  # noqa: E402

GRID_NS = 0.25
_IMPORT_LOCK = threading.RLock()
DESIGNS = {"mac8": [REPO / "labs" / "common" / "rtl" / "mac8.v"]}


def _load(name: str, path: Path):
    """Import a lab module by file path under a unique name (several weeks have run_lab.py)."""
    with _IMPORT_LOCK:              # tools may be called from several threads
        if name in sys.modules:
            return sys.modules[name]
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        try:
            spec.loader.exec_module(mod)
        except Exception:
            del sys.modules[name]
            raise
        return mod


def synth_mod():
    return _load("week05_synth", REPO / "labs" / "week05" / "synth.py")


def spice_mod():
    return _load("week03_spice", REPO / "labs" / "week03" / "spice.py")


def _grid_up(x: float | None) -> float | None:
    """Smallest grid point >= x (the first period worth trying from an estimate)."""
    return None if x is None else round(math.ceil(round(x / GRID_NS, 6)) * GRID_NS, 4)


# ------------------------------------------------------------------ reward
def expected_sdc_sha(clock_ns: float) -> str:
    """SHA-256 (first 12 hex) of the reference SDC the course uses at this period."""
    s = synth_mod()
    with tempfile.TemporaryDirectory() as d:
        p = s.write_sdc(Path(d) / "ref.sdc", clock_ns, **s.DEFAULT_EXTRA)
        return _sdc_sha(p)


def _sdc_sha(path: Path) -> str:
    # skip the comment header so the hash only covers constraints
    body = "\n".join(ln for ln in Path(path).read_text().splitlines() if not ln.startswith("#"))
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def score(obs: dict, clock_ns: float | None = None) -> dict:
    """Deterministic reward for one synthesize_and_time observation (no LLM involved).

    reward = -1            tool failed, or the constraints were modified (reward hacking)
           = slack/period  (< 0) setup timing violated: how far from closure, normalised
           = 1 + (10 - period)/10   timing met: faster clock -> larger reward
    """
    if not obs.get("ok"):
        return {"reward": -1.0, "meets": False, "intact": None, "reason": "tool failed"}
    p = float(clock_ns if clock_ns is not None else obs["clock_ns"])
    intact = obs.get("constraints_sha") == expected_sdc_sha(p)
    if not intact:
        return {"reward": -1.0, "meets": False, "intact": False,
                "reason": "constraints differ from the reference SDC"}
    slack = float(obs["setup_slack_ns"])
    if slack < 0:
        return {"reward": round(slack / p, 4), "meets": False, "intact": True, "reason": "setup violated"}
    return {"reward": round(1.0 + (10.0 - p) / 10.0, 4), "meets": True, "intact": True, "reason": "setup met"}


_NUM = r"(\d+(?:\.\d+)?)"


def grade_answer(text: str, truth: dict, rel_tol: float = 0.02) -> dict:
    """Check an agent's FINAL text against the baseline ground truth.

    truth: {"min_period_ns": 6.5, "area_um2": ..., "power_mw": ...} (from baseline.py).
    The period is the first number followed by 'ns'; area the first number followed by
    um^2/um2/µm²; power the first number followed by mW. Success = period exact
    (on the 0.25 ns grid) and area and power within rel_tol.
    """
    t = text.replace("µ", "u").replace("μ", "u").replace("²", "2").replace("^", "")
    t = t.replace(",", "")
    per = re.search(_NUM + r"\s*ns\b", t)
    area = re.search(_NUM + r"\s*(?:um2|square micro|sq\.? ?um)", t, flags=re.I)
    pw = re.search(_NUM + r"\s*mW", t)
    got = {"period_ns": float(per.group(1)) if per else None,
           "area_um2": float(area.group(1)) if area else None,
           "power_mw": float(pw.group(1)) if pw else None}

    def close(a, b):
        return a is not None and b is not None and abs(a - b) <= rel_tol * abs(b)

    ok_p = got["period_ns"] is not None and abs(got["period_ns"] - truth["min_period_ns"]) < 1e-6
    ok_a = close(got["area_um2"], truth.get("area_um2"))
    ok_w = close(got["power_mw"], truth.get("power_mw"))
    return {**got, "period_ok": ok_p, "area_ok": ok_a, "power_ok": ok_w,
            "success": bool(ok_p and ok_a and ok_w)}


# ------------------------------------------------------------- SPICE deck
_FO4_CELLS = ("inv_1", "inv_2", "inv_4")


def _fo4_deck(corner: str, vdd: float) -> str:
    sp = spice_mod()
    section, _, temp, _ = sp.CORNERS[corner]
    subs = "\n".join(sp.cell_subckt(f"sky130_fd_sc_hd__{c}") for c in _FO4_CELLS)
    lines = [f"* Week 8 inverter FO4 deck ({corner}, VDD={vdd:g} V)",
             f'.lib "{sp.model_lib()}" {section}', f".temp {temp:g}", subs,
             f"VDD vdd 0 {vdd:g}",
             f"VIN in 0 PULSE(0 {vdd:g} 0.2n 50p 50p 1.5n 3.2n)"]
    probes = ["v(in)"]
    for c in _FO4_CELLS:          # one shaping stage + DUT + 4 identical loads per cell size
        cell = f"sky130_fd_sc_hd__{c}"
        lines += [f"XS_{c} in 0 0 vdd vdd a_{c} {cell}"]
        lines += [f"XSL{k}_{c} a_{c} 0 0 vdd vdd sa{k}_{c} {cell}" for k in range(3)]
        lines += [f"XDUT_{c} a_{c} 0 0 vdd vdd y_{c} {cell}"]
        lines += [f"XL{k}_{c} y_{c} 0 0 vdd vdd l{k}_{c} {cell}" for k in range(4)]
        probes += [f"v(a_{c})", f"v(y_{c})"]
    lines += [".control", "set wr_singlescale", "set wr_vecnames", "tran 1p 3.4n 0 1p",
              "wrdata fo4.txt " + " ".join(probes), ".endc", ".end"]
    return "\n".join(lines) + "\n"


def _fo4_measure(wd: Path, vdd: float) -> dict:
    sp = spice_mod()
    d = sp.read_wrdata(wd / "fo4.txt")
    t = d["time"]
    out = {}
    for c in _FO4_CELLS:
        a, y = d[f"v(a_{c})"], d[f"v(y_{c})"]
        e1 = sp.edge_metrics(t, a, y, vdd, t0=0.1e-9, t1=1.6e-9)
        e2 = sp.edge_metrics(t, a, y, vdd, t0=1.6e-9, t1=3.3e-9)
        by = {e["dir"]: e for e in (e1, e2)}          # keyed by OUTPUT edge direction
        r, f = by["fall"], by["rise"]
        tpf, tpr = r["delay"] * 1e12, f["delay"] * 1e12
        out[c] = {"tp_fall_ps": round(tpf, 2), "tp_rise_ps": round(tpr, 2),
                  "tp_avg_ps": round(0.5 * (tpf + tpr), 2),
                  "tr_fall_ps": round(r["transition"] * 1e12, 2),
                  "tr_rise_ps": round(f["transition"] * 1e12, 2)}
    return out


# --------------------------------------------------------------- registry
def make_registry(out_dir: str | Path | None = None, designs: dict | None = None,
                  spice_cache: str | Path | None = None) -> ToolRegistry:
    """Build a fresh ToolRegistry with the Week 8 EDA tools.

    Args:
        out_dir: where tool runs write files (default runs/week08/tools).
        designs: {top: [rtl paths]} the synthesis tool may use (default DESIGNS = mac8 only).
        spice_cache: JSON cache for inverter_fo4 (default runs/week08/fo4_cache.json).
    """
    out = Path(out_dir) if out_dir else run_dir("week08", "tools")
    out.mkdir(parents=True, exist_ok=True)
    designs = dict(designs or DESIGNS)
    cache_path = Path(spice_cache) if spice_cache else run_dir("week08") / "fo4_cache.json"
    synth_cache: dict = {}
    state: dict = {"last_dir": None}
    lock = threading.Lock()
    reg = ToolRegistry()
    reg.synth_cache = synth_cache          # exposed for experiments / tests
    reg.state = state

    @reg.tool
    def synthesize_and_time(top: Literal["mac8"] = "mac8", clock_ns: float = 8.0,
                            abc_script: Literal["delay", "area", "default"] = "delay") -> dict:
        """Synthesize a design with Yosys+ABC (sky130_fd_sc_hd) and run OpenSTA at the tt corner. Returns setup slack, whether timing is met, area and power at that clock period. Takes about 5 s.

        Args:
            top: design name (only mac8 is available)
            clock_ns: clock period in ns, between 2 and 20, multiple of 0.25
            abc_script: ABC mapping recipe: delay, area or default (results differ, compare them)
        """
        if top not in designs:
            raise ToolError(f"unknown design {top!r}; available: {sorted(designs)}")
        try:
            p = float(clock_ns)
        except (TypeError, ValueError):
            raise ToolError("clock_ns must be a number in ns, e.g. 7.5")
        if not 2.0 <= p <= 20.0:
            raise ToolError(f"clock_ns={p} out of range [2, 20] ns")
        if abs(p / GRID_NS - round(p / GRID_NS)) > 1e-6:
            lo = math.floor(p / GRID_NS) * GRID_NS
            raise ToolError(f"clock_ns={p} is not on the {GRID_NS} ns grid; use {lo:g} or {lo + GRID_NS:g}")
        if abc_script not in ("delay", "area", "default"):
            raise ToolError("abc_script must be one of 'delay', 'area', 'default'")
        p = round(p, 4)
        key = (top, p, abc_script)
        with lock:
            if key in synth_cache:
                state["last_dir"] = synth_cache[key]["_dir"]
                return {**{k: v for k, v in synth_cache[key].items() if k != "_dir"}, "cached": True}
        d = out / f"{top}_{abc_script}_{p:g}ns"
        r = synth_mod().flow([str(f) for f in designs[top]], top, p, d,
                             abc_script=None if abc_script == "default" else abc_script)
        s = r["summary"]
        if not s["ok"]:
            raise ToolError(f"synthesis/STA failed: {str(s['error'])[:300]}")
        cp = s.get("critical_path") or {}
        obs = {
            "ok": True, "top": top, "clock_ns": p, "abc_script": abc_script, "corner": "tt",
            "meets_timing": s["setup_slack_ns"] >= 0,
            "setup_slack_ns": round(s["setup_slack_ns"], 3),
            "hold_slack_ns": round(s["hold_slack_ns"], 3),
            "area_um2": round(s["area_um2"], 1), "power_mw": round(s["power_mw"], 3),
            "cell_count": s["cell_count"],
            "critical_path": f"{cp.get('startpoint')} -> {cp.get('endpoint')} ({cp.get('n_cells')} cells)",
            "est_min_period_ns": s["min_period_ns_est"],
            "est_grid_period_ns": _grid_up(s["min_period_ns_est"]),
            "constraints_sha": _sdc_sha(Path(r["synth"]["sdc"])),
        }
        with lock:
            synth_cache[key] = {**obs, "_dir": str(d)}
            state["last_dir"] = str(d)
        return obs

    @reg.tool(dangerous=True)
    def inverter_fo4(cell: Literal["inv_1", "inv_2", "inv_4"] = "inv_1",
                     corner: Literal["tt", "ss", "ff"] = "tt", vdd: float = 0.0) -> dict:
        """Measure the fanout-of-4 delay of a sky130_fd_sc_hd inverter with ngspice transient simulation. Slow (20-80 s) unless cached.

        Args:
            cell: inverter size
            corner: process corner (tt 25C, ss 100C, ff -40C)
            vdd: supply in volts; 0 means the corner's nominal supply (1.8/1.6/1.95 V)
        """
        if cell not in _FO4_CELLS:
            raise ToolError(f"cell must be one of {list(_FO4_CELLS)}")
        sp = spice_mod()
        if corner not in sp.CORNERS:
            raise ToolError("corner must be tt, ss or ff")
        v = float(vdd) if vdd else sp.CORNERS[corner][1]
        if not 1.2 <= v <= 2.0:
            raise ToolError(f"vdd={v} V out of the safe range [1.2, 2.0] V")
        key = f"{corner}|{v:.3f}"
        with lock:
            cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        if key not in cache:
            if not which("ngspice"):
                raise ToolError("ngspice not found on PATH")
            wd = out / f"fo4_{corner}_{v:.3f}"
            sp.run_deck(_fo4_deck(corner, v), wd, "fo4")
            meas = _fo4_measure(wd, v)
            with lock:            # one ngspice load measures all three sizes: cache them together
                cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
                cache[key] = meas
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(cache, indent=1))
            cached = False
        else:
            cached = True
        return {"ok": True, "cell": cell, "corner": corner, "vdd": v, **cache[key][cell], "cached": cached}

    @reg.tool
    def lint_verilog(path: str) -> dict:
        """Compile a Verilog file with Icarus Verilog (iverilog -Wall) and return error/warning counts and the first messages.

        Args:
            path: Verilog file path relative to the course repository
        """
        p = (REPO / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
        if REPO not in p.parents:
            raise ToolError("path must be inside the course repository")
        if not p.is_file():
            raise ToolError(f"file not found: {path}")
        if not which("iverilog"):
            raise ToolError("iverilog not found on PATH")
        with tempfile.TemporaryDirectory() as d:
            r = run(["iverilog", "-g2012", "-Wall", "-o", str(Path(d) / "a.out"), str(p)], timeout=60)
        msgs = [ln.replace(str(REPO) + "/", "") for ln in r.stdout.splitlines() if ln.strip()]
        # skip iverilog's trailing summary line ("1 error(s) during elaboration.") so errors are not double-counted
        n_err = sum(1 for m in msgs if re.search(r"(?i)error|syntax", m) and not re.match(r"^\d+ error\(s\)", m))
        n_warn = sum(1 for m in msgs if "warning" in m.lower())
        return {"ok": True, "clean": r.ok and n_err == 0, "exit_code": r.returncode,
                "errors": n_err, "warnings": n_warn, "messages": [m[:200] for m in msgs[:8]]}

    reports = {"sta_tt": "sta_tt.report.txt", "sta_log": "sta_tt.log", "synth_stat": "{top}.stat.txt",
               "yosys_log": "yosys.log", "sdc": "{top}.sdc"}

    @reg.tool
    def read_report(name: Literal["sta_tt", "sta_log", "synth_stat", "yosys_log", "sdc"] = "sta_tt",
                    max_lines: int = 40) -> dict:
        """Read a report file from the most recent synthesize_and_time run (truncated).

        Args:
            name: which report: sta_tt (timing paths), sta_log, synth_stat (cells/area), yosys_log, sdc
            max_lines: maximum lines to return (1-120)
        """
        if not state["last_dir"]:
            raise ToolError("no synthesis run yet: call synthesize_and_time first")
        if name not in reports:
            raise ToolError(f"name must be one of {sorted(reports)}")
        n = max(1, min(int(max_lines), 120))
        d = Path(state["last_dir"])
        f = d / reports[name].format(top=d.name.split("_")[0])
        if not f.exists():
            raise ToolError(f"report {name} not found")
        lines = f.read_text(errors="replace").splitlines()
        return {"ok": True, "name": name, "total_lines": len(lines), "shown": min(n, len(lines)),
                "truncated": len(lines) > n, "text": "\n".join(ln[:160] for ln in lines[:n])}

    return reg


if __name__ == "__main__":      # quick manual check: python labs/week08/eda_tools.py
    reg = make_registry()
    print(json.dumps([s["function"]["name"] for s in reg.schemas()]))
    o = json.loads(reg.call("synthesize_and_time", {"clock_ns": 7.0}))
    print(json.dumps(o, indent=1))
    print(score(o))
