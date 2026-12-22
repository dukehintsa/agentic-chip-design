"""Capstone template - tools from three layers, each writing its own evidence log.

    synthesize_pe(clock_ns, abc_script)        logic layer: W5 Yosys+ABC + OpenSTA on mac8 (via W7 dtco)
    evaluate_array(clock_ns, abc_script, n, vdd) device + system layers: W7 alpha-power VDD scaling
                                               (fitted to W3/W7 SKY130 ngspice data) + array model
    submit_design(clock_ns, abc_script, n, vdd)  sign-off request (gated by the governance policy)

Every tool appends its full numeric result to `evidence.jsonl` *inside the tool*. The report
generator reads only that file, so no PPA number in the report can come from LLM text.
Replace these tools with your own project's tools; keep the evidence-log pattern.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import threading
import time
from pathlib import Path
from typing import Literal

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import run_dir  # noqa: E402
from acd.tools import ToolError, ToolRegistry  # noqa: E402

SPEC = json.loads((HERE / "spec.json").read_text())
_LOCK = threading.RLock()


def _load(name: str, path: Path):
    with _LOCK:
        if name in sys.modules:
            return sys.modules[name]
        sys.path.insert(0, str(path.parent))
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod


def dtco():
    return _load("week07_dtco", REPO / "labs" / "week07" / "dtco.py")


# --8<-- [start:Evidence]
class Evidence:
    """Append-only JSONL log written by the tools (the only input of the report generator)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text("")

    def add(self, kind: str, **data) -> None:
        with _LOCK, self.path.open("a") as f:
            f.write(json.dumps({"t": time.time(), "kind": kind, **data}, default=float) + "\n")

    def rows(self) -> list[dict]:
        return [json.loads(ln) for ln in self.path.read_text().splitlines() if ln.strip()]
# --8<-- [end:Evidence]


def feasible(m: dict, spec: dict = SPEC) -> tuple[bool, list[str]]:
    c, why = spec["constraints"], []
    if c.get("timing_met") and not m["timing_met"]:
        why.append("PE does not meet timing at this clock")
    if m["gops"] < c["gops_min"]:
        why.append(f"throughput {m['gops']:.1f} < {c['gops_min']} GOPS")
    if m["area_mm2"] > c["area_mm2_max"]:
        why.append(f"area {m['area_mm2']:.2f} > {c['area_mm2_max']} mm^2")
    return (not why), why


def _check_knobs(clock_ns, abc_script, n=None, vdd=None, spec=SPEC):
    k = spec["knobs"]
    try:
        clock_ns = float(clock_ns)
    except (TypeError, ValueError):
        raise ToolError("clock_ns must be a number")
    if clock_ns not in k["clock_ns"]:
        raise ToolError(f"clock_ns must be one of {k['clock_ns']}")
    if abc_script not in k["abc_script"]:
        raise ToolError(f"abc_script must be one of {k['abc_script']}")
    if n is not None and int(n) not in k["n"]:
        raise ToolError(f"n must be one of {k['n']}")
    if vdd is not None:
        try:
            vdd = float(vdd)
        except (TypeError, ValueError):
            raise ToolError("vdd must be a number in volts")
        if not k["vdd"]["min"] - 1e-9 <= vdd <= k["vdd"]["max"] + 1e-9:
            raise ToolError(f"vdd must be in [{k['vdd']['min']}, {k['vdd']['max']}] V")
        vdd = round(round(vdd / k["vdd"]["step"]) * k["vdd"]["step"], 3)
    return clock_ns, abc_script, (None if n is None else int(n)), vdd


class Flow:
    """The deterministic evaluator (shared by the agent's tools and the baseline)."""

    def __init__(self, evidence: Evidence, synth_root: Path | None = None):
        self.ev = evidence
        self.synth_root = Path(synth_root) if synth_root else run_dir("week14", "capstone", "synth")
        self._pe: dict = {}
        self._dev = None

    def synth(self, clock_ns: float, abc: str) -> dict:
        key = (clock_ns, abc)
        if key not in self._pe:
            s = dtco().synth_point(clock_ns, abc, out=self.synth_root / f"{abc}_{clock_ns:g}ns")
            if s.get("wns_ns") is None and s.get("status") == "fallback":
                raise ToolError("synthesis tools unavailable (yosys/sta not on PATH)")
            self._pe[key] = {"clock_ns": clock_ns, "abc_script": abc,
                             "timing_met": (s.get("wns_ns") or 0.0) >= 0.0,
                             "wns_ns": s.get("wns_ns"), "pe_area_um2": round(s["area_um2"], 1),
                             "e_dyn_pj": round(s["e_dyn_pj"], 4), "leak_mw": s["leak_mw"],
                             "min_period_ns_est": s.get("min_period_ns"), "source": s.get("source")}
        return self._pe[key]

    def array(self, clock_ns: float, abc: str, n: int, vdd: float) -> dict:
        d = dtco()
        if self._dev is None:
            self._dev = d.sky130_device()
        pe = self.synth(clock_ns, abc)
        cal = d.PECal(clock_ns=clock_ns, area_um2=pe["pe_area_um2"] / d.ARRAY_UTIL, e_dyn_pj=pe["e_dyn_pj"],
                      leak_mw=pe["leak_mw"], period_ns=clock_ns)
        try:
            m = d.array_metrics(cal, n, vdd, self._dev)
        except ValueError as e:
            raise ToolError(str(e))
        out = {"clock_ns": clock_ns, "abc_script": abc, "n": n, "vdd": vdd,
               "timing_met": pe["timing_met"], "f_mhz": round(m["f_mhz"], 1), "gops": round(m["gops"], 2),
               "tops_w_chip": round(m["tops_w_chip"], 4), "area_mm2": round(m["area_mm2"], 3),
               "power_chip_mw": round(m["power_chip_mw"], 1), "mem_bound": bool(m["mem_bound"])}
        ok, why = feasible(out)
        out.update(feasible=ok, violations=why)
        return out


def make_registry(evidence: Evidence, budget: dict | None = None, flow: Flow | None = None) -> ToolRegistry:
    flow = flow or Flow(evidence)
    reg = ToolRegistry()
    reg.flow = flow
    reg.submissions = []
    reg.flow_evidence = evidence.rows

    @reg.tool
    def synthesize_pe(clock_ns: float = 8.0, abc_script: Literal["area", "delay"] = "area") -> dict:
        """Synthesize one mac8 PE with Yosys+ABC (sky130 hd) and time it with OpenSTA at the tt corner. Returns whether timing is met at clock_ns, PE area and energy per cycle.

        Args:
            clock_ns: PE clock period in ns: 7.0, 7.5, 8.0, 9.0 or 10.0
            abc_script: ABC mapping recipe: area or delay
        """
        c, a, _, _ = _check_knobs(clock_ns, abc_script)
        r = flow.synth(c, a)
        evidence.add("synthesize_pe", **r)
        return {"ok": True, **{k: v for k, v in r.items() if k != "source"}}

    @reg.tool
    def evaluate_array(clock_ns: float = 8.0, abc_script: Literal["area", "delay"] = "area",
                       n: int = 16, vdd: float = 1.8) -> dict:
        """Evaluate an n x n systolic array of synthesized mac8 PEs at supply vdd: throughput (GOPS), chip TOPS/W, area and whether the spec is met. Call synthesize_pe for the same clock_ns and abc_script first.

        Args:
            clock_ns: PE clock period in ns (must have been synthesized)
            abc_script: area or delay (must have been synthesized)
            n: array size: 8, 16 or 32
            vdd: supply voltage in volts, 1.2 to 1.95 (lower VDD saves energy but slows the clock)
        """
        c, a, nn, v = _check_knobs(clock_ns, abc_script, n, vdd)
        if (c, a) not in flow._pe:
            raise ToolError(f"call synthesize_pe(clock_ns={c:g}, abc_script='{a}') first")
        r = flow.array(c, a, nn, v)
        evidence.add("evaluate_array", **r)
        return {"ok": True, **r}

    @reg.tool(dangerous=True)
    def submit_design(clock_ns: float, abc_script: Literal["area", "delay"], n: int, vdd: float) -> dict:
        """Submit the final design for human sign-off. Only an evaluated, feasible design can be approved.

        Args:
            clock_ns: PE clock period in ns
            abc_script: area or delay
            n: array size
            vdd: supply voltage in volts
        """
        c, a, nn, v = _check_knobs(clock_ns, abc_script, n, vdd)
        evidence.add("submit_design", clock_ns=c, abc_script=a, n=nn, vdd=v)
        reg.submissions.append({"clock_ns": c, "abc_script": a, "n": nn, "vdd": v})
        return {"ok": True, "submitted": True, "note": "recorded; the report re-checks it against the evidence log"}

    return reg
