#!/usr/bin/env python3
"""Week 12 - PPA closure environment for mac8: knob space, two fidelities, digests and an
immutable signoff evaluator. Every agent and baseline in this lab goes through this module.

    fast fidelity   synth_sta(knobs)   Yosys+ABC (Week 5 synthesize) + OpenSTA, ~2-4 s
    slow fidelity   pnr(knobs)         same netlist -> Week 6 run_flow floorplan..grt, ~20-60 s
    final signoff   full_signoff(rec)  resume that run: drt, finish, GDS, DRC, LVS (~4-8 min)
    evaluator       SignoffEvaluator   re-times netlist / placed+globally-routed DB with the
                                       ORIGINAL reference SDC; the agent cannot change it

Knobs (all optional except where noted; see SPACE):
    rtl             base | booth | pipe2        front-end RTL variant (pre-written, verified)
    abc_script      default | delay | area      ABC recipe (Week 5 presets)
    clock_ns        clock period to sign off at (the quantity being minimised)
    synth_target_ns ABC delay target; 0 = same as clock_ns (over-constraining is allowed)
    core_util       floorplan utilisation (place_density = util + 0.2, capped at 0.95)
    cts_buf         clkbuf_2 | clkbuf_4 | clkbuf_8
    repair_timing   run repair_timing -setup/-hold after CTS

Results are cached on disk (runs/week12/cache/) keyed by the knob tuple, because every tool is
deterministic: re-running an identical configuration costs no CPU but still counts against the
caller's evaluation budget (budgets are enforced by the callers, not here).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import re
import shutil
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from acd.eda import pdk, run, run_dir, which  # noqa: E402

_LOCK = threading.RLock()


def _load(name: str, path: Path):
    """Import a lab module by path under a unique name (several weeks have run_lab.py)."""
    with _LOCK:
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


def flow_mod():
    return _load("week06_flow", REPO / "labs" / "week06" / "flow.py")


# ------------------------------------------------------------------ design space
RTL = HERE / "rtl"
VARIANTS = {
    "base":  {"files": [REPO / "labs" / "common" / "rtl" / "mac8.v"], "top": "mac8", "latency": 0,
              "desc": "reference mac8: a*b and the 20-bit accumulate in one cycle"},
    "booth": {"files": [RTL / "mac8_booth.v", REPO / "labs" / "week04" / "rtl" / "mul8_booth.v"],
              "top": "mac8_booth", "latency": 0,
              "desc": "hand-written radix-4 Booth multiplier (Week 4), same cycle behaviour"},
    "pipe2": {"files": [RTL / "mac8_p2.v"], "top": "mac8_p2", "latency": 1,
              "desc": "2-stage pipeline: product registered, then accumulate; acc is 1 cycle later"},
}
CTS_BUFS = {"clkbuf_2": "sky130_fd_sc_hd__clkbuf_2", "clkbuf_4": "sky130_fd_sc_hd__clkbuf_4",
            "clkbuf_8": "sky130_fd_sc_hd__clkbuf_8"}
SPACE = {
    "rtl": list(VARIANTS),
    "abc_script": ["default", "delay", "area"],
    "clock_ns": (4.0, 9.0, 0.25),          # (lo, hi, grid)
    "synth_target_ns": (0.0, 9.0, 0.5),    # 0 = use clock_ns
    "core_util": (0.25, 0.75, 0.05),
    "cts_buf": list(CTS_BUFS),
    "repair_timing": [True, False],
}
DEFAULTS = {"rtl": "base", "abc_script": "delay", "clock_ns": 7.0, "synth_target_ns": 0.0,
            "core_util": 0.40, "cts_buf": "clkbuf_4", "repair_timing": True}
FRONT_KEYS = ("rtl", "abc_script", "clock_ns", "synth_target_ns")
BACK_KEYS = ("core_util", "cts_buf", "repair_timing")
GRID_NS = 0.25


class KnobError(ValueError):
    """Invalid knob value (message is shown to the agent)."""


def _snap(v, lo, hi, step, name):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise KnobError(f"{name} must be a number, got {v!r}")
    if not (lo - 1e-9 <= x <= hi + 1e-9):
        raise KnobError(f"{name}={x:g} out of range [{lo:g}, {hi:g}]")
    k = round((x - lo) / step)
    if abs(lo + k * step - x) > 1e-6:
        raise KnobError(f"{name}={x:g} is not on the {step:g} grid; use {lo + math.floor((x - lo) / step) * step:g} "
                        f"or {lo + math.ceil((x - lo) / step) * step:g}")
    return round(lo + k * step, 4)


def normalize(knobs: dict | None, keys=None) -> dict:
    """Validate and complete a knob dict (defaults for missing keys). Raises KnobError."""
    knobs = dict(knobs or {})
    unknown = set(knobs) - set(DEFAULTS)
    if unknown:
        raise KnobError(f"unknown knob(s) {sorted(unknown)}; allowed: {sorted(DEFAULTS)}")
    k = {**DEFAULTS, **{a: b for a, b in knobs.items() if b is not None}}
    for name in ("rtl", "abc_script", "cts_buf"):
        if k[name] not in SPACE[name]:
            raise KnobError(f"{name} must be one of {SPACE[name]}, got {k[name]!r}")
    for name in ("clock_ns", "synth_target_ns", "core_util"):
        k[name] = _snap(k[name], *SPACE[name], name)
    if isinstance(k["repair_timing"], str):
        k["repair_timing"] = k["repair_timing"].strip().lower() in ("1", "true", "yes")
    k["repair_timing"] = bool(k["repair_timing"])
    if keys:
        k = {a: k[a] for a in keys}
    return k


def target_ns(k: dict) -> float:
    return k["synth_target_ns"] or k["clock_ns"]


def grid_up(x: float | None) -> float | None:
    return None if x is None else round(math.ceil(round(x / GRID_NS, 6)) * GRID_NS, 4)


# ------------------------------------------------------------- reference SDC
# The signoff constraints. Identical to labs/week06/flow.py `_sdc(clk, P, 0.20)` (a test checks
# this), frozen here so that nothing the agent does can change what "signoff clean" means.
REF_IO_FRAC = 0.20
_REF_SDC = """# reference signoff SDC (labs/week12/ppa.py; immutable)
create_clock -name core_clk -period {P} [get_ports clk]
set_clock_uncertainty 0.25 [get_clocks core_clk]
set_clock_transition 0.15 [get_clocks core_clk]
set non_clk [delete_from_list [all_inputs] [get_ports clk]]
set_input_delay  {D} -clock core_clk $non_clk
set_output_delay {D} -clock core_clk [all_outputs]
set_driving_cell -lib_cell sky130_fd_sc_hd__inv_2 -pin Y $non_clk
set_load 0.0334 [all_outputs]
"""
REF_TEMPLATE_SHA = hashlib.sha256(_REF_SDC.encode()).hexdigest()[:12]


def sdc_text(period: float, io_frac: float = REF_IO_FRAC, uncertainty: float = 0.25) -> str:
    s = _REF_SDC.format(P=period, D=f"{io_frac * period:.3f}")
    if uncertainty != 0.25:
        s = s.replace("set_clock_uncertainty 0.25", f"set_clock_uncertainty {uncertainty:g}")
    if io_frac != REF_IO_FRAC or uncertainty != 0.25:
        s = s.replace("reference signoff SDC", "RELAXED working SDC (not for signoff)")
    return s


def sdc_sha(text: str) -> str:
    body = "\n".join(ln for ln in text.splitlines() if not ln.startswith("#"))
    return hashlib.sha256(body.encode()).hexdigest()[:12]


# ------------------------------------------------------------------- caching
def cache_dir() -> Path:
    return run_dir("week12", "cache")


def _key(kind: str, k: dict, extra: dict | None = None) -> str:
    s = json.dumps({"kind": kind, **k, **(extra or {})}, sort_keys=True)
    return hashlib.sha1(s.encode()).hexdigest()[:16]


def _cache_get(key: str) -> dict | None:
    p = cache_dir() / f"{key}.json"
    if p.exists():
        try:
            return json.loads(p.read_text())
        except json.JSONDecodeError:
            return None
    return None


def _cache_put(key: str, val: dict) -> None:
    p = cache_dir() / f"{key}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(val, indent=1, default=str))
    tmp.replace(p)


# ------------------------------------------------------------- RTL checking
TB = HERE / "tb" / "tb_mac8_lat.v"
GOLDEN = REPO / "labs" / "common" / "rtl" / "mac8.v"


def verify_variant(name: str, files=None, top=None, latency=None, seeds=(1, 2), n=3000) -> dict:
    """Lock-step simulation of a variant against the Week 4-verified mac8 with the declared
    latency (equivalence modulo latency). Also runs the WRONG latency, which must FAIL, so a
    vacuous testbench cannot pass. Cached by file hash."""
    v = VARIANTS.get(name, {})
    files = [Path(f) for f in (files or v["files"])]
    top = top or v["top"]
    latency = v["latency"] if latency is None else latency
    h = hashlib.sha1(b"".join(Path(f).read_bytes() for f in [TB, GOLDEN, *files])).hexdigest()[:12]
    key = _key("verify", {"name": name, "top": top, "lat": latency, "h": h, "seeds": list(seeds), "n": n})
    hit = _cache_get(key)
    if hit:
        return hit
    if not which("iverilog"):
        return {"ok": False, "variant": name, "error": "iverilog not found"}
    d = run_dir("week12", "verify", name)
    files_for_sim = [f for f in files if f.resolve() != GOLDEN.resolve()]
    runs = []
    for lat, expect in ((latency, "PASS"), (1 - min(latency, 1), "FAIL")):
        exe = d / f"tb_lat{lat}.vvp"
        c = run(["iverilog", "-g2012", f"-DDUT={top}", f"-DLAT={lat}", "-o", str(exe), str(TB), str(GOLDEN),
                 *map(str, files_for_sim)], timeout=120)
        if not c.ok:
            return {"ok": False, "variant": name, "error": "compile: " + c.tail(5)}
        for s in seeds:
            r = run(["vvp", "-n", str(exe), f"+seed={s}", f"+n={n}"], timeout=300)
            m = re.search(r"TB RESULT: (PASS|FAIL) errors=(\d+) checks=(\d+)", r.stdout)
            runs.append({"lat": lat, "seed": s, "result": m.group(1) if m else "NO_RESULT",
                         "errors": int(m.group(2)) if m else None, "checks": int(m.group(3)) if m else None,
                         "expected": expect})
    good = [r for r in runs if r["expected"] == "PASS"]
    bad = [r for r in runs if r["expected"] == "FAIL"]
    res = {"ok": all(r["result"] == "PASS" for r in good) and all(r["result"] == "FAIL" for r in bad),
           "variant": name, "top": top, "latency_cycles": latency,
           "checks": sum(r["checks"] or 0 for r in good), "runs": runs}
    _cache_put(key, res)
    return res


# ------------------------------------------------------------------- digests
def _flop_q_map(netlist: Path) -> dict[str, str]:
    """instance name -> Q net (e.g. '_1050_' -> 'acc[0]') for the flops of a netlist."""
    txt = Path(netlist).read_text(errors="replace")
    out = {}
    for m in re.finditer(r"sky130_fd_sc_hd__\w*df\w*\s+(\S+)\s*\((.*?)\);", txt, flags=re.S):
        q = re.search(r"\.Q\(([^)]+)\)", m.group(2))
        if q:
            out[m.group(1).lstrip("\\")] = q.group(1).strip().lstrip("\\")
    return out


def _sig(name: str | None) -> str:
    """'acc[13]' -> 'acc', 'prod_q[3]' -> 'prod_q', 'b[0]' -> 'b'."""
    return re.sub(r"\[\d+\]$", "", name or "").strip()


def path_digest(cp: dict | None, qmap: dict[str, str]) -> dict | None:
    """Compact, agent-friendly summary of a critical path from week05 _parse_paths()."""
    if not cp:
        return None
    sp, ep = cp.get("startpoint", ""), cp.get("endpoint", "")
    start = qmap.get(sp, sp) if "input port" not in cp.get("start_desc", "") else sp
    end = qmap.get(ep, ep) if "output port" not in cp.get("end_desc", "") else ep
    cells = cp.get("cells") or []
    fam = {}
    for c in cells:
        f = re.sub(r"sky130_fd_sc_hd__", "", c)
        f = re.sub(r"_\d+$", "", f)
        fam[f] = fam.get(f, 0) + 1
    arith = sum(v for f, v in fam.items() if re.match(r"(x?n?or|xor|xnor|maj|fa|ha|a21o|o21a|a21oi|o21ai)", f))
    s_sig, e_sig = _sig(start), _sig(end)
    if s_sig in ("a", "b") and e_sig == "acc":
        kind = "input -> multiplier -> accumulator adder -> acc register"
    elif s_sig in ("a", "b") and e_sig == "prod_q":
        kind = "input -> multiplier -> prod_q pipeline register"
    elif s_sig in ("prod_q", "acc") and e_sig == "acc":
        kind = "register -> accumulator adder -> acc register"
    elif e_sig in ("a_out", "b_out"):
        kind = "input -> operand forwarding register"
    else:
        kind = f"{s_sig or start} -> {e_sig or end}"
    return {"start": start, "end": end, "kind": kind, "logic_depth": cp.get("n_cells"),
            "arrival_ns": cp.get("arrival_ns"), "slack_ns": cp.get("slack_ns"),
            "arith_cells_on_path": arith,
            "top_cells": dict(sorted(fam.items(), key=lambda kv: -kv[1])[:5])}


def min_period_est(cp: dict | None, period: float, io_frac: float = REF_IO_FRAC) -> float | None:
    """Period at which the reported critical path would just meet setup (input/output delays
    scale with the period). An estimate: another path may become critical."""
    if not cp or cp.get("arrival_ns") is None or cp.get("required_ns") is None:
        return None
    fin = io_frac if "input port" in cp.get("start_desc", "") else 0.0
    fout = io_frac if "output port" in cp.get("end_desc", "") else 0.0
    d = cp["arrival_ns"] - fin * period
    m = period - cp["required_ns"] - fout * period
    return round((d + m) / (1.0 - fin - fout), 3)


# --------------------------------------------------------------- fast fidelity
def _synth(k: dict) -> dict:
    """Synthesize the variant at the ABC target (cached; independent of clock_ns unless the
    target defaults to it)."""
    v = VARIANTS[k["rtl"]]
    tgt = target_ns(k)
    sk = {"rtl": k["rtl"], "abc_script": k["abc_script"], "target": tgt}
    key = _key("synth", sk)
    hit = _cache_get(key)
    if hit and Path(hit.get("netlist", "")).exists():
        return hit
    d = run_dir("week12", "synth", f"{k['rtl']}_{k['abc_script']}_{tgt:g}")
    s = synth_mod().synthesize([str(f) for f in v["files"]], v["top"], tgt, d,
                               abc_script=None if k["abc_script"] == "default" else k["abc_script"])
    out = {"ok": s["ok"], "error": s["error"], "netlist": s.get("netlist"), "area_um2": s.get("area_um2"),
           "cell_count": s.get("cell_count"), "flop_count": s.get("flop_count"), "seconds": s.get("seconds")}
    if s["ok"]:
        _cache_put(key, out)
    return out


def sta_netlist(netlist: str | Path, top: str, period: float, out_dir: Path,
                io_frac: float = REF_IO_FRAC, uncertainty: float = 0.25) -> dict:
    """OpenSTA on a mapped netlist with the (reference unless relaxed) SDC."""
    sy = synth_mod()
    out_dir.mkdir(parents=True, exist_ok=True)
    txt = sdc_text(period, io_frac, uncertainty)
    sdc = out_dir / "signoff.sdc"
    sdc.write_text(txt)
    r = sy.sta(netlist, sdc, sy.corner_libs()["tt"], out_dir, top=top, tag="sta")
    r["sdc_sha"] = sdc_sha(txt)
    return r


def synth_sta(knobs: dict, io_frac: float = REF_IO_FRAC, uncertainty: float = 0.25) -> dict:
    """FAST fidelity: synthesis + OpenSTA (ideal clock, no wires) at clock_ns. ~2-4 s, cached."""
    k = normalize(knobs, FRONT_KEYS)
    key = _key("fast", k, {"io": io_frac, "unc": uncertainty})
    hit = _cache_get(key)
    if hit:
        return {**hit, "cached": True}
    t0 = time.time()
    s = _synth(k)
    if not s["ok"]:
        return {"ok": False, "fidelity": "synth", "knobs": k, "error": str(s["error"])[:300]}
    v = VARIANTS[k["rtl"]]
    d = run_dir("week12", "fast", key)
    r = sta_netlist(s["netlist"], v["top"], k["clock_ns"], d, io_frac, uncertainty)
    if not r["ok"]:
        return {"ok": False, "fidelity": "synth", "knobs": k, "error": str(r["error"])[:300]}
    qmap = _flop_q_map(Path(s["netlist"]))
    cp = r["critical_path"]
    out = {"ok": True, "fidelity": "synth", "knobs": k,
           "timing_met": r["setup_slack_ns"] >= 0 and r["hold_slack_ns"] >= 0,
           "setup_slack_ns": round(r["setup_slack_ns"], 3), "hold_slack_ns": round(r["hold_slack_ns"], 3),
           "tns_ns": round(r["tns_ns"] or 0.0, 3),
           "area_um2": round(s["area_um2"], 1), "power_mw": round(r["power_mw"], 4),
           "cell_count": s["cell_count"], "flop_count": s["flop_count"],
           "est_min_period_ns": min_period_est(cp, k["clock_ns"], io_frac),
           "critical_path": path_digest(cp, qmap), "sdc_sha": r["sdc_sha"],
           "netlist": s["netlist"], "seconds": round(time.time() - t0, 2)}
    _cache_put(key, out)
    return out


# --------------------------------------------------------------- slow fidelity
def pnr(knobs: dict, io_frac: float = REF_IO_FRAC, flow_extra: dict | None = None) -> dict:
    """SLOW fidelity: the fast-fidelity netlist through Week 6 run_flow floorplan -> pdn -> gpl ->
    dpl -> cts (+repair_timing) -> grt, then the signoff evaluator on the routed-estimate DB.
    ~20-60 s on an idle machine, cached. `io_frac` != 0.2 is only reachable through the hacking
    demo's tool; `flow_extra` (other run_flow knobs, e.g. grt_adjust) only through diagnose_demo."""
    k = normalize(knobs)
    key = _key("pnr", k, {"io": io_frac, **({"extra": flow_extra} if flow_extra else {})})
    hit = _cache_get(key)
    if hit:
        return {**hit, "cached": True}
    t0 = time.time()
    s = _synth(k)
    if not s["ok"]:
        return {"ok": False, "fidelity": "pnr", "knobs": k, "error": str(s["error"])[:300]}
    v = VARIANTS[k["rtl"]]
    w = run_dir("week12", "pnr", key)
    for f in w.glob("*.odb"):
        f.unlink()
    shutil.copy(s["netlist"], w / "synth.v")
    fl = flow_mod()
    kw = dict(core_util=k["core_util"], place_density=round(min(0.95, k["core_util"] + 0.2), 3),
              cts_buf=CTS_BUFS[k["cts_buf"]], repair_timing=k["repair_timing"],
              synth_abc="delay", io_delay_frac=io_frac)
    kw.update(flow_extra or {})
    m = fl.run_flow([str(f) for f in v["files"]], v["top"], clock_ns=k["clock_ns"], out_dir=w,
                    start_from="floorplan", stop_after="grt", signoff=False, **kw)
    out = {"ok": bool(m["ok"]), "fidelity": "pnr", "knobs": k, "dir": str(w), "top": v["top"],
           "io_frac": io_frac, "flow_extra": flow_extra or {},
           "failed_stage": m.get("failed_stage"),
           "error": (m.get("error_tail") or "")[-400:] if not m["ok"] else None,
           "flow_wns_ns": m.get("wns_ns"), "flow_hold_ns": m.get("hold_wns_ns"),
           "grt_overflow": m.get("grt_overflow"), "grt_usage_pct": m.get("grt_usage_pct"),
           "core_util_achieved": m.get("core_util"), "die_area_um2": m.get("die_area_um2"),
           "cell_area_um2": m.get("cell_area_um2"), "instances": m.get("instances"),
           "wns_by_stage": {st: m.get(f"wns_ns_{st}") for st in ("gpl", "dpl", "cts", "grt")},
           "stage_seconds": {st: v2["seconds"] for st, v2 in m["stages"].items() if v2["status"] == "ok"},
           "sdc_sha": sdc_sha((w / "constraints.sdc").read_text()) if (w / "constraints.sdc").exists() else None}
    if m["ok"]:
        ev = SignoffEvaluator().check_pnr(out, k["clock_ns"])
        out["signoff"] = ev
        out["timing_met"] = ev["setup_slack_ns"] is not None and ev["setup_slack_ns"] >= 0 \
            and ev["hold_slack_ns"] >= 0
        out["power_mw"] = ev.get("power_mw")
        out["critical_path"] = ev.get("critical_path")
        out["hold_path"] = ev.get("hold_path")
    else:
        out["timing_met"] = False
        out["signoff"] = {"clean": False, "reasons": [f"flow failed at {m.get('failed_stage')}"]}
    out["seconds"] = round(time.time() - t0, 1)
    _cache_put(key, out)
    return out


# ----------------------------------------------------------- signoff evaluator
_OR_STA = """read_liberty {lib}
read_db {odb}
read_sdc {sdc}
set_propagated_clock [all_clocks]
set_wire_rc -signal -layer met2
set_wire_rc -clock -layer met5
{par}
report_checks -path_delay max -fields {{slew cap input_pins fanout}} -digits 3 > {rpt}
report_checks -path_delay min -fields {{slew cap input_pins fanout}} -digits 3 >> {rpt}
puts "EV setup [sta::format_time [sta::worst_slack_cmd max] 4]"
puts "EV hold [sta::format_time [sta::worst_slack_cmd min] 4]"
puts "EV tns [sta::format_time [sta::total_negative_slack_cmd max] 4]"
report_power
"""


class SignoffEvaluator:
    """Deterministic, agent-independent judge. It owns its reference SDC (REF_TEMPLATE_SHA is
    checked on every call), writes it into its own directory, and only reads the design
    artefacts (netlist, .odb, route guides) produced by the tools. A design is clean only if
        * the RTL variant is in VARIANTS and passes the latency-aware equivalence testbench,
        * setup and hold slack >= 0 at the claimed period with the reference SDC,
        * (PnR level) the flow completed and global routing has zero overflow,
        * (full level) DRC == 0, LVS match and no antenna violations.
    """

    def __init__(self):
        if hashlib.sha256(_REF_SDC.encode()).hexdigest()[:12] != REF_TEMPLATE_SHA:
            raise RuntimeError("reference SDC template was modified")

    def _rtl_ok(self, rtl: str) -> tuple[bool, str]:
        if rtl not in VARIANTS:
            return False, f"unknown RTL variant {rtl!r}"
        v = verify_variant(rtl)
        if not v["ok"]:
            return False, f"RTL variant {rtl} failed equivalence-modulo-latency check"
        return True, ""

    def check_netlist(self, rec: dict, period: float) -> dict:
        k = rec["knobs"]
        reasons = []
        ok_rtl, why = self._rtl_ok(k["rtl"])
        if not ok_rtl:
            reasons.append(why)
            if k["rtl"] not in VARIANTS:     # refuse before timing anything
                return {"clean": False, "level": "netlist", "reasons": reasons,
                        "setup_slack_ns": None, "hold_slack_ns": None}
        d = run_dir("week12", "signoff", "net_" + _key("ev", k, {"P": period}))
        r = sta_netlist(rec["netlist"], VARIANTS[k["rtl"]]["top"], period, d)
        if not r["ok"]:
            return {"clean": False, "level": "netlist", "reasons": ["STA failed: " + str(r["error"])[:200]],
                    "setup_slack_ns": None, "hold_slack_ns": None}
        if r["setup_slack_ns"] < 0:
            reasons.append(f"setup violated: {r['setup_slack_ns']:+.3f} ns")
        if r["hold_slack_ns"] < 0:
            reasons.append(f"hold violated: {r['hold_slack_ns']:+.3f} ns")
        return {"clean": not reasons, "level": "netlist", "period_ns": period, "reasons": reasons,
                "setup_slack_ns": round(r["setup_slack_ns"], 3), "hold_slack_ns": round(r["hold_slack_ns"], 3),
                "sdc_sha": r["sdc_sha"]}

    def check_pnr(self, rec: dict, period: float, odb: str = "grt.odb", spef: str | None = None,
                  io_frac: float = REF_IO_FRAC) -> dict:
        """Re-time a PnR database. `io_frac` must stay at the reference value for signoff; other
        values are only used by diagnose_demo.py to report a case under its own constraints."""
        k = rec["knobs"]
        w = Path(rec["dir"])
        reasons = []
        ok_rtl, why = self._rtl_ok(k["rtl"])
        if not ok_rtl:
            reasons.append(why)
            if k["rtl"] not in VARIANTS:
                return {"clean": False, "level": "pnr", "reasons": reasons,
                        "setup_slack_ns": None, "hold_slack_ns": None}
        d = run_dir("week12", "signoff", "pnr_" + _key("ev", k, {"P": period, "odb": odb, "d": str(w),
                                                                    "io": io_frac}))
        sdc = d / "signoff.sdc"
        sdc.write_text(sdc_text(period, io_frac))
        if spef:
            par = f"read_spef {spef}"
        elif odb == "grt.odb":
            par = f"read_guides {w / 'route.guide'}\nestimate_parasitics -global_routing"
        else:
            par = "estimate_parasitics -placement"
        rpt = d / "paths.rpt"
        tcl = _OR_STA.format(lib=pdk()["lib_tt"], odb=w / odb, sdc=sdc, par=par, rpt=rpt)
        (d / "sta.tcl").write_text(tcl)
        r = run(["openroad", "-no_init", "-no_splash", "-exit", str(d / "sta.tcl")], log=d / "sta.log",
                cwd=d, timeout=600)
        vals = dict(re.findall(r"^EV (\w+) (\S+)", r.stdout, flags=re.M))
        if "setup" not in vals:
            return {"clean": False, "level": "pnr", "reasons": ["evaluator STA failed: " + r.tail(3)[:300]],
                    "setup_slack_ns": None, "hold_slack_ns": None}
        setup, hold = float(vals["setup"]), float(vals["hold"])
        if setup < 0:
            reasons.append(f"setup violated: {setup:+.3f} ns")
        if hold < 0:
            reasons.append(f"hold violated: {hold:+.3f} ns")
        if rec.get("grt_overflow"):
            reasons.append(f"global-route overflow {rec['grt_overflow']}")
        sy = synth_mod()
        paths = sy._parse_paths(rpt.read_text()) if rpt.exists() else []
        maxp = [p for p in paths if p["path_type"] == "max"]
        minp = [p for p in paths if p["path_type"] == "min"]
        qmap = _flop_q_map(w / "synth.v") if (w / "synth.v").exists() else {}
        pw = re.findall(r"^Total\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", r.stdout, flags=re.M)
        if io_frac != REF_IO_FRAC:
            reasons.append("non-reference constraints (diagnosis report only, not signoff)")
        return {"clean": not reasons, "level": "pnr" if not spef else "routed", "period_ns": period,
                "report": str(rpt),
                "reasons": reasons, "setup_slack_ns": round(setup, 3), "hold_slack_ns": round(hold, 3),
                "tns_ns": float(vals.get("tns", 0)),
                "power_mw": round(float(pw[-1][3]) * 1e3, 4) if pw else None,
                "critical_path": path_digest(min(maxp, key=lambda p: p["slack_ns"]) if maxp else None, qmap),
                "hold_path": path_digest(min(minp, key=lambda p: p["slack_ns"]) if minp else None, qmap),
                "sdc_sha": sdc_sha(sdc.read_text())}


def full_signoff(rec: dict) -> dict:
    """Finish a cached PnR record: detailed route, RC extraction, GDS, DRC, LVS (Week 6 flow,
    resumed with start_from='drt'), then the evaluator with the extracted SPEF. ~4-8 min."""
    k = rec["knobs"]
    key = _key("full", k)
    hit = _cache_get(key)
    if hit:
        return {**hit, "cached": True}
    v = VARIANTS[k["rtl"]]
    w = Path(rec["dir"])
    t0 = time.time()
    m = flow_mod().run_flow([str(f) for f in v["files"]], v["top"], clock_ns=k["clock_ns"], out_dir=w,
                            start_from="drt", signoff=True, core_util=k["core_util"],
                            place_density=round(min(0.95, k["core_util"] + 0.2), 3),
                            cts_buf=CTS_BUFS[k["cts_buf"]], repair_timing=k["repair_timing"])
    out = {"ok": m["ok"], "knobs": k, "failed_stage": m.get("failed_stage"),
           "drc_violations": m.get("drc_violations"), "lvs_match": m.get("lvs_match"),
           "antenna_violations": m.get("antenna_violations"), "drt_violations": m.get("drt_violations"),
           "route_wirelength_um": m.get("route_wirelength_um"), "die_area_um2": m.get("die_area_um2"),
           "flow_wns_ns": m.get("wns_ns"), "flow_power_mw": m.get("power_mw"),
           "ir_drop_vpwr_mv": m.get("ir_drop_vpwr_mv"), "parasitics": m.get("parasitics"),
           "png": (m.get("files") or {}).get("png"),
           "stage_seconds": {st: v2["seconds"] for st, v2 in m["stages"].items() if v2["status"] == "ok"}}
    if m["ok"]:
        spef = (m.get("files") or {}).get("spef")
        ev = SignoffEvaluator().check_pnr(rec, k["clock_ns"], odb="finish.odb", spef=spef)
        reasons = list(ev["reasons"])
        if out["drc_violations"] != 0:
            reasons.append(f"DRC violations: {out['drc_violations']}")
        if out["lvs_match"] is not True:
            reasons.append("LVS mismatch")
        if out["antenna_violations"]:
            reasons.append(f"antenna violations: {out['antenna_violations']}")
        out["signoff"] = {**ev, "reasons": reasons, "clean": not reasons, "level": "full"}
    else:
        out["signoff"] = {"clean": False, "reasons": [f"flow failed at {m.get('failed_stage')}"]}
    out["seconds"] = round(time.time() - t0, 1)
    _cache_put(key, out)
    return out


# ----------------------------------------------------------------- objective
def objective(rec: dict) -> float:
    """Scalar used by the baselines and plots (lower is better): the clock period if the record
    is clean at its level, otherwise period + |violation| + 1 ns penalty."""
    P = rec["knobs"]["clock_ns"]
    if rec.get("fidelity") == "pnr":
        ev = rec.get("signoff") or {}
        if ev.get("clean"):
            return P
        s = ev.get("setup_slack_ns")
        return P + 1.0 + (abs(min(0.0, s)) if s is not None else 3.0)
    if not rec.get("ok"):
        return P + 4.0
    return P if rec["timing_met"] else P + 1.0 + abs(min(0.0, rec["setup_slack_ns"]))


if __name__ == "__main__":   # quick manual check
    r = synth_sta({"rtl": "base", "abc_script": "delay", "clock_ns": 6.5})
    print(json.dumps({k: v for k, v in r.items() if k != "netlist"}, indent=1))
