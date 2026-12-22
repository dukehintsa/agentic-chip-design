#!/usr/bin/env python3
"""Week 13 - hierarchical multi-agent DTCO: planner + specialist sub-agents + code-verified aggregation,
SQLite design memory, governance (L3, human sign-off on `release`) and preference feedback.

Fixed plan skeleton (code), parameters chosen by the local LLM, every round:

    1 PLAN       planner LLM -> WORK_ORDER (typed JSON): device search region, ABC script(s) and the
                 split of the round's tool budget between the specialists. Validated; bad fields are
                 replaced by defaults and logged as contract violations.
    2 SPECIALISTS (in parallel threads; each an acd.Agent with its own narrow tool set)
                 device agent      device_whatif, submit_devices        (W2 compact nanosheet model)
                 impl agent(s)     synthesize_and_time, submit_impl     (W8 tool: W5 Yosys + OpenSTA)
                                   one sub-agent per ABC script (Week 8: decomposition beat one agent)
    3 AGGREGATE  code: re-check every submitted candidate, evaluate device x implementation
                 combinations with the system model (W7 array), log all trials to DesignMemory,
                 log refuted claims and infeasible points as failures, Pareto front via DesignMemory.pareto
    4 RELEASE    release agent (acd.Agent, tools get_front + release) behind a governance Policy at L3:
                 `release` is a sign-off tool, so a (scripted) human must approve. The decision and the
                 reason are written to memory as preference feedback that the planner reads next round.

Injected failure (--inject, default on): the first synthesize_and_time call of the campaign fails with
a transient "OpenSTA crashed" error; the failure log and the recovery are part of the result.

Budget: every device_whatif, synthesize_and_time and full-stack evaluation costs 1 unit; the
campaign stops at --budget. The baselines get the same number of full-stack evaluations.

    python labs/week13/w13_agents.py --seed 1                    # one campaign (3 rounds, budget 40)
    python labs/week13/w13_agents.py --seed 1 --rounds 2 --budget 28   # quick
    python labs/week13/w13_agents.py --mode skeleton --seed 1    # same skeleton, random specialists, no LLM
    python labs/week13/w13_agents.py --policy-table              # what each autonomy level allows
"""
from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO))
import w13_contracts as wc  # noqa: E402
import w13_stack as ws  # noqa: E402
from acd.agent import SYSTEM_DEFAULT, Agent  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.governance import Policy  # noqa: E402
from acd.llm import LocalLLM, extract_json  # noqa: E402
from acd.memory import DesignMemory  # noqa: E402
from acd.tools import ToolError, ToolRegistry  # noqa: E402

TASK = "dtco16"
OBJ = {"tops_w": "max", "gops": "max"}
GOAL = (f"For a 16x16 mac8 systolic array, choose VDD, nanosheet thickness t_si and gate work function "
        f"phi_m, the clock target and the synthesis (ABC) script to maximise TOPS/W subject to throughput "
        f">= {ws.GOPS_MIN:g} GOPS and setup timing met at tt; report the Pareto front of TOPS/W vs GOPS.")
UTIL = 512 / (512 + 2 * (ws.ARRAY_N - 1))           # Week 7 fill/drain utilisation, K = 512
GOPS_PER_SPEED_PER_GHZ = 2 * ws.ARRAY_N ** 2 * UTIL  # GOPS = this * speed_rel / clock_ns
DEFAULT_WO = {"vdd_min": 0.5, "vdd_max": 0.9, "phi_m_min": 4.4, "phi_m_max": 4.6, "t_si_options": [4, 6, 8],
              "abc_scripts": ["area"], "budget_device": 4, "budget_impl": 3,
              "rationale": "default work order (planner output unusable)"}
MAX_COMBOS = 6


def required_speed(clock_ns: float) -> float:
    """speed_rel needed for GOPS_MIN at this clock (Week 7 model, compute-bound)."""
    return ws.GOPS_MIN * clock_ns / GOPS_PER_SPEED_PER_GHZ


# ----------------------------------------------------------------------------- infrastructure
class SeededLLM:
    """LocalLLM with a fixed sampling seed/temperature; measures wall time with time.monotonic()."""

    def __init__(self, seed: int | None, temperature: float, max_tokens: int = 450):
        self.llm = LocalLLM(max_tokens=max_tokens)
        self.seed, self.temperature = seed, temperature
        self.usage = self.llm.usage
        self.seconds = 0.0
        self.max_prompt_chars = 0
        self.outages = 0
        self.malformed = 0

    def chat(self, messages, tools=None, **kw):
        kw.setdefault("seed", self.seed)
        kw.setdefault("temperature", self.temperature)
        self.max_prompt_chars = max(self.max_prompt_chars, sum(len(json.dumps(m)) for m in messages))
        t0 = time.monotonic()
        try:
            for attempt in range(4):
                try:
                    return self.llm.chat(messages, tools=tools, **kw)
                except RuntimeError as e:
                    if "HTTP 4" in str(e):
                        raise
                    if self.llm.health():
                        # server is up but answered 500: llama-server does this when the model emits a
                        # tool call it cannot parse. Resample with another seed; give up after 3 tries.
                        self.malformed += 1
                        if attempt == 3:
                            return {"role": "assistant",
                                    "content": "FINAL: (no usable reply: the model's output could not be parsed)"}
                        kw["seed"] = (kw.get("seed") or 0) + 1000 * (attempt + 1)
                        continue
                    if attempt == 3:
                        raise
                    self.outages += 1          # shared server restarting (watchdog): wait, then retry
                    t1 = time.monotonic()
                    while time.monotonic() - t1 < 300 and not self.llm.health():
                        time.sleep(10)
        finally:
            self.seconds += time.monotonic() - t0


class Budget:
    """Campaign-wide evaluation budget shared by all agents (thread-safe), with per-agent accounting."""

    def __init__(self, total: int):
        self.total, self.spent, self.by_agent = total, 0, {}
        self._lock = threading.Lock()

    @property
    def left(self) -> int:
        return self.total - self.spent

    def charge(self, agent: str, n: int = 1) -> None:
        with self._lock:
            if self.spent + n > self.total:
                raise ToolError("campaign evaluation budget exhausted: submit what you have and reply FINAL")
            self.spent += n
            self.by_agent[agent] = self.by_agent.get(agent, 0) + n


class Audit:
    """Append-only JSONL audit trail: who did what, when (monotonic seconds), at what cost."""

    def __init__(self, path: Path, quiet: bool = False):
        self.path, self.quiet, self.t0 = Path(path), quiet, time.monotonic()
        self.rows: list[dict] = []
        self._lock = threading.Lock()

    def log(self, kind: str, agent: str = "orchestrator", **data):
        row = {"t": round(time.monotonic() - self.t0, 2), "kind": kind, "agent": agent, **data}
        with self._lock:
            self.rows.append(row)
            with self.path.open("a") as f:
                f.write(json.dumps(row, default=str) + "\n")
        if not self.quiet:
            s = json.dumps(data, default=str)
            print(f"[{row['t']:7.1f}s] {agent:>14s} {kind:<18s} {s[:220]}", flush=True)


class SharedMemory(DesignMemory):
    """DesignMemory usable from the specialist threads: one connection, serialised by a lock.
    (sqlite3 connections are bound to their creating thread unless check_same_thread=False.)"""

    def __init__(self, path):
        super().__init__(path)
        import sqlite3
        self.db.close()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        self._lock = threading.RLock()

    def add_trial(self, *a, **k):
        with self._lock:
            return super().add_trial(*a, **k)

    def trials(self, *a, **k):
        with self._lock:
            return super().trials(*a, **k)

    def note(self, *a, **k):
        with self._lock:
            return super().note(*a, **k)

    def notes(self, *a, **k):
        with self._lock:
            return super().notes(*a, **k)


def similar_trials(mem: DesignMemory, task: str, knobs: dict, k: int = 1,
                   names=("t_si", "phi_m", "vdd")) -> list[dict]:
    """Retrieve the k past trials closest to `knobs` (grid-normalised L2 distance on `names`)."""
    def dist(t):
        s = 0.0
        for n in names:
            g = ws.SPACE[n]
            s += ((t["params"][n] - knobs[n]) / (g[-1] - g[0])) ** 2
        return math.sqrt(s)
    ts = [t for t in mem.trials(task) if all(n in t["params"] for n in names)]
    return sorted(ts, key=dist)[:k]


def compact_summary(mem: DesignMemory, max_front: int = 6) -> str:
    """What the planner sees instead of the full history: counts, front, best clocks, failures, feedback."""
    trials = mem.trials(TASK)
    ok = [t for t in trials if t["status"] == "ok"]
    lines = [f"{len(trials)} full-stack trials so far ({len(ok)} feasible)."]
    front = sorted(mem.pareto(TASK, OBJ), key=lambda t: t["metrics"]["gops"])
    if front:
        lines.append("Verified Pareto front (gops, tops_w | t_si, phi_m, vdd, clock_ns, abc | ioff nA/um):")
        step = max(1, math.ceil(len(front) / max_front))
        for t in front[::step]:
            p, m = t["params"], t["metrics"]
            lines.append(f"- #{t['id']}: {m['gops']:.1f} GOPS, {m['tops_w']:.3f} TOPS/W | {p['t_si']:g}, "
                         f"{p['phi_m']:.2f}, {p['vdd']:.2f}, {p['clock_ns']:g}, {p['abc_script']} | "
                         f"{m['ioff_nA_per_um']:.3g}")
    impl = [t for t in mem.trials(TASK + ".impl") if t["metrics"].get("meets_timing")]
    for s in ws.ABC_SCRIPTS:
        c = [t["params"]["clock_ns"] for t in impl if t["params"]["abc_script"] == s]
        fails = [t["params"]["clock_ns"] for t in mem.trials(TASK + ".impl")
                 if t["params"]["abc_script"] == s and not t["metrics"].get("meets_timing")]
        if c or fails:
            e = [t["metrics"]["power_mw"] * t["params"]["clock_ns"] for t in impl if t["params"]["abc_script"] == s
                 and t["params"]["clock_ns"] == (min(c) if c else None)]
            lines.append(f"abc_script {s}: smallest timing-clean clock {min(c) if c else 'none yet'} ns"
                         f"{f' ({e[0]:.2f} pJ/cycle there)' if e else ''}"
                         f"{'; fails at ' + ', '.join(f'{x:g}' for x in sorted(set(fails))[-3:]) if fails else ''}")
    fl = mem.notes(TASK, "failure")[-4:]
    if fl:
        lines.append("Recent failures:")
        lines += [f"- {n}" for n in fl]
    pf = mem.notes(TASK, "preference")
    if pf:
        lines.append("Human feedback (binding preferences):")
        lines += [f"- {n}" for n in pf[-4:]]
    return "\n".join(lines)


# ----------------------------------------------------------------------------- prompts
PLANNER_SYSTEM = """You are the PLANNER of a small chip-design team (DTCO). You do not run tools.
Each round you write a work order for two specialists:
- device agent: explores nanosheet settings t_si (4-8 nm), phi_m (4.40-4.60 eV; higher = higher threshold,
  slower, much less leakage), vdd (0.50-0.90 V; lower = less energy, slower).
- implementation agent(s): find the smallest clock_ns meeting timing for one ABC script each
  ('area', 'delay' or 'default').
Engineering facts: TOPS/W is set mainly by switching energy ~ C*VDD^2, so the lowest vdd that still
meets the throughput gives the best TOPS/W; more GOPS at low vdd comes from lower phi_m or thicker t_si
(faster devices, more leakage). A smaller timing-clean clock raises GOPS at the same energy per cycle,
so prefer the ABC script with the smallest timing-clean clock and lowest pJ/cycle.
A good front needs both a low-GOPS/high-TOPS/W end and a high-GOPS end: keep vdd_min low.
Use the verified results and human feedback you are given. Human preferences are binding.
Reply with ONLY one JSON object, no prose, with exactly these keys:
{"vdd_min": number, "vdd_max": number, "phi_m_min": number, "phi_m_max": number,
 "t_si_options": [up to 3 numbers from 4,5,6,7,8], "abc_scripts": [1 or 2 of "area","delay","default"],
 "budget_device": integer 2-6, "budget_impl": integer 2-5 (per script), "rationale": "one sentence"}"""

DEVICE_SYSTEM = SYSTEM_DEFAULT + """
You are the DEVICE specialist. You only choose nanosheet device settings (t_si, phi_m, vdd).
device_whatif(t_si, phi_m) returns, for every vdd, speed_rel (gate speed vs the nominal device; higher = faster), energy_rel
(switching energy per operation vs nominal; lower = better) and ioff_nA_per_um (leakage).
Physics: lower vdd -> much lower energy_rel but slower. Lower phi_m (e.g. 4.40) -> lower threshold ->
faster at the same vdd, but exponentially more leakage; higher phi_m (4.60) -> slower, less leakage.
Thicker t_si -> slightly lower threshold (faster, leakier). For each candidate, pick the LOWEST vdd in the
returned table that reaches the speed target: that is the lowest-energy choice for that device.
Stay inside the region in the task. Keep your reasoning to one or two short sentences per step.
When done, call submit_devices once with 3 candidates, then reply FINAL."""

IMPL_SYSTEM = SYSTEM_DEFAULT + """
You are the IMPLEMENTATION specialist for mac8 (Yosys + OpenSTA, sky130, tt corner).
A clock period meets timing when meets_timing is true (setup_slack_ns >= 0).
Clock periods are on the 0.25 ns grid between 6.0 and 10.0 ns.
Procedure: run the start period; if it meets, try 0.25 ns lower; if it fails, try est_grid_period_ns
(or 0.25 ns higher). The result tells you smallest_meeting_so_far and proven_smallest; if
proven_smallest is false, test untested_next_lower. Stop when proven_smallest is true or the budget is used.
Keep your reasoning to one short sentence per step.
If a tool error says the failure is transient, retry the same call once.
Then call submit_impl with the smallest clock that met timing, then reply FINAL."""

RELEASE_SYSTEM = SYSTEM_DEFAULT + """
You are the RELEASE manager. Call get_front to see the verified Pareto points (each has a trial id;
if human preferences exist it also lists front_within_preferences).
Choose ONE point to submit for human sign-off with release(trial_id, justification): prefer high tops_w
with gops comfortably above the requirement, and it MUST satisfy every human preference listed.
Release is a sign-off gate: a human approves or rejects. Then reply FINAL with the trial id."""


# ----------------------------------------------------------------------------- campaign
def skeleton_pick(seen: list[dict], s_req: float) -> list[dict] | None:
    """Deterministic shortlist from a device tool log: lowest energy at speed >= S, ~1.3 S, ~1.7 S."""
    out = []
    for target in (1.0, 1.3, 1.7):
        ok = [r for r in seen if r["speed_rel"] >= target * s_req]
        if ok:
            b = min(ok, key=lambda r: r["energy_rel"])
            c = {"t_si": b["t_si"], "phi_m": b["phi_m"], "vdd": b["vdd"]}
            if c not in out:
                out.append(c)
    return out or None


def recover_submission(llm, result, schema: dict, example: str) -> tuple[list | None, str]:
    """The agent ended without a valid submit_* call. Try (1) a JSON object in its FINAL text, then
    (2) ONE follow-up turn in the same conversation asking for the JSON only. Returns (candidates, how)."""
    for attempt in ("final_text", "follow_up"):
        if attempt == "follow_up":
            msgs = [m for m in result.messages if m["role"] != "tool" and not m.get("tool_calls")]
            msgs = msgs[:2] + [{"role": "user", "content": "Your tool results:\n" + "\n".join(
                m["content"][:600] for m in result.messages if m["role"] == "tool")[-2500:]},
                {"role": "assistant", "content": result.final[:800]},
                {"role": "user", "content": "You did not submit. Reply with ONLY the JSON object, e.g. " + example}]
            try:
                text = llm.chat(msgs)["content"]
            except RuntimeError:
                return None, "follow-up call failed"
        else:
            text = result.final
        try:
            obj = extract_json(text)
        except ValueError:
            continue
        if isinstance(obj, list):
            obj = {"candidates": obj}
        if isinstance(obj, dict) and "candidates" not in obj and obj:
            obj = {"candidates": [obj]}
        if not wc.validate(obj, schema):
            return obj["candidates"], attempt
    return None, "no valid JSON"


class Campaign:
    def __init__(self, stack: ws.Stack, seed: int = 1, budget: int = 40, rounds: int = 3, mode: str = "llm",
                 temperature: float = 0.4, inject: bool = True, out: Path | None = None, quiet: bool = False,
                 llm_factory=None):
        self.stack, self.seed, self.rounds, self.mode = stack, seed, rounds, mode
        self.temperature, self.inject = temperature, inject
        self.out = Path(out) if out else run_dir("week13", f"{mode}_seed{seed}")
        if self.out.exists():
            shutil.rmtree(self.out)
        (self.out / "traces").mkdir(parents=True, exist_ok=True)
        self.mem = SharedMemory(self.out / "memory.sqlite")
        self.budget = Budget(budget)
        self.audit = Audit(self.out / "audit.jsonl", quiet=quiet)
        self.llm_factory = llm_factory or (lambda: SeededLLM(seed, temperature))
        self.llms: dict[str, list] = {}
        self.rng = random.Random(seed)
        self.injected_done = False
        self.failures: list[dict] = []
        self.violations: list[dict] = []
        self.work_orders: list[dict] = []
        self.submissions: list[dict] = []
        self.releases: list[dict] = []
        self.pref_logged_round: int | None = None
        self.release_policy = Policy(level=3, signoff_tools={"release"}, max_calls={"release": rounds},
                                     approver=self.human_reviewer)
        self.policies: list[Policy] = [self.release_policy]
        self.round = 0
        self.curve: list[tuple[int, float]] = []          # (budget spent, HV) after each full trial

    # ------------------------------------------------------------ helpers
    def llm(self, name: str):
        m = self.llm_factory()
        self.llms.setdefault(name, []).append(m)
        return m

    def fail(self, agent: str, text: str, **data):
        self.failures.append({"round": self.round, "agent": agent, "text": text, **data})
        self.mem.note(TASK, f"[round {self.round}, {agent}] {text}", kind="failure")
        self.audit.log("failure", agent, text=text, **data)

    def best_clock(self) -> float:
        ok = [t["params"]["clock_ns"] for t in self.mem.trials(TASK + ".impl") if t["metrics"].get("meets_timing")]
        return min(ok) if ok else 8.0

    def pref_text(self) -> str:
        pf = self.mem.notes(TASK, "preference")
        return ("\nHuman preferences (binding):\n" + "\n".join(f"- {p}" for p in pf[-3:])) if pf else ""

    # --8<-- [start:human]
    # ------------------------------------------------------------ human (scripted)
    def human_reviewer(self, tool: str, args: dict) -> bool:
        """Scripted stand-in for the human at the sign-off gate. Its leakage rule is NOT in the goal:
        the agents only learn it from the feedback logged here."""
        tid = args.get("trial_id")
        t = next((x for x in self.mem.trials(TASK) if x["id"] == tid), None)
        if t is None:
            ok, why = False, f"trial #{tid} does not exist in the design memory"
            pref = None
        elif t["status"] != "ok":
            ok, why, pref = False, f"trial #{tid} is not feasible ({t['metrics'].get('violations')})", None
        elif t["metrics"]["ioff_nA_per_um"] > ws.IOFF_PREF_NA:
            p, m = t["params"], t["metrics"]
            ok = False
            why = (f"REJECTED release of trial #{tid} (t_si {p['t_si']:g} nm, phi_m {p['phi_m']:.2f} eV, "
                   f"VDD {p['vdd']:.2f} V): Ioff {m['ioff_nA_per_um']:.3g} nA/um exceeds our "
                   f"{ws.IOFF_PREF_NA:g} nA/um standby-leakage budget.")
            pref = (f"Only propose devices with ioff_nA_per_um <= {ws.IOFF_PREF_NA:g} "
                    f"(trial #{tid} with phi_m {p['phi_m']:.2f} eV, t_si {p['t_si']:g} nm was too leaky).")
        else:
            m = t["metrics"]
            ok, why = True, (f"APPROVED release of trial #{tid}: {m['gops']:.1f} GOPS, {m['tops_w']:.3f} TOPS/W, "
                             f"Ioff {m['ioff_nA_per_um']:.3g} nA/um")
            pref = f"Approved trial #{tid} (Ioff {m['ioff_nA_per_um']:.3g} nA/um was acceptable)."
        if pref:
            self.mem.note(TASK, pref, kind="preference")
            if not ok and self.pref_logged_round is None:
                self.pref_logged_round = self.round
        self.releases.append({"round": self.round, "trial_id": tid, "approved": ok, "why": why})
        self.audit.log("human_signoff", "human", trial_id=tid, approved=ok, why=why)
        return ok

    # --8<-- [end:human]
    # ------------------------------------------------------------ 1. planner
    def plan(self) -> dict:
        ctx = compact_summary(self.mem)
        left = self.budget.left
        user = (f"GOAL: {GOAL}\nRound {self.round} of {self.rounds}. Budget left: {left} units "
                f"(each device_whatif, synthesize_and_time and full-stack evaluation costs 1; "
                f"up to {MAX_COMBOS} full-stack evaluations per round).\n{ctx}\n"
                f"Previous work orders: {json.dumps([{k: w[k] for k in ('vdd_min', 'vdd_max', 'phi_m_min', 'phi_m_max', 't_si_options', 'abc_scripts')} for w in self.work_orders])}\n"
                "Write the work order for this round.")
        if self.mode != "llm":
            # uninformed: full VDD/phi_m range, 3 random sheet thicknesses per round
            wo = dict(DEFAULT_WO, t_si_options=sorted(self.rng.sample(ws.TSI_GRID, 3)),
                      rationale="skeleton mode: default work order, random t_si options")
            notes = []
        else:
            llm = self.llm("planner")
            msgs = [{"role": "system", "content": PLANNER_SYSTEM}, {"role": "user", "content": user}]
            raw = None
            for attempt in range(2):
                try:
                    txt = llm.chat(msgs)["content"]
                    raw = extract_json(txt)
                    break
                except ValueError as e:
                    msgs += [{"role": "assistant", "content": txt[:400]},
                             {"role": "user", "content": f"That was not a JSON object ({e}). Reply with ONLY the JSON."}]
            wo, notes = wc.repair_work_order(raw, DEFAULT_WO)
            (self.out / "traces" / f"r{self.round}_planner.json").write_text(
                json.dumps({"prompt": user, "raw": raw, "work_order": wo, "repairs": notes}, indent=1))
            for n in notes:
                self.violations.append({"round": self.round, "agent": "planner", "contract": "WORK_ORDER", "error": n})
                self.audit.log("contract_violation", "planner", error=n)
        # budget allocation: never let the specialists spend what aggregation needs
        need = MAX_COMBOS
        spare = max(0, left - need)
        nimpl = len(wo["abc_scripts"])
        while wo["budget_device"] + nimpl * wo["budget_impl"] > spare and (wo["budget_device"] > 2 or wo["budget_impl"] > 2):
            if wo["budget_device"] >= wo["budget_impl"] and wo["budget_device"] > 2:
                wo["budget_device"] -= 1
            elif wo["budget_impl"] > 2:
                wo["budget_impl"] -= 1
        wo["t_si_options"] = sorted({ws.snap("t_si", t) for t in wo["t_si_options"]})[:3]
        self.work_orders.append(dict(wo, round=self.round))
        self.audit.log("work_order", "planner", **wo)
        return wo

    # ------------------------------------------------------------ 2a. device specialist
    def device_registry(self, wo: dict, s_req: float, state: dict) -> ToolRegistry:
        reg = ToolRegistry()
        camp = self

        @reg.tool
        def device_whatif(t_si: float, phi_m: float) -> dict:
            """Evaluate one nanosheet device (Week 2 compact model) at every VDD in the planner's region: speed and switching energy relative to the nominal device (t_si 5 nm, phi_m 4.50 eV, 0.70 V) and leakage. One model build; costs 1 budget unit.

            Args:
                t_si: sheet thickness in nm (4-8, 1 nm steps)
                phi_m: gate work function in eV (4.40-4.60, 0.05 steps)
            """
            try:
                t, p = ws.snap("t_si", t_si), ws.snap("phi_m", phi_m)
            except ValueError as e:
                raise ToolError(str(e))
            out_of = []
            if t not in wo["t_si_options"]:
                out_of.append(f"t_si must be one of {wo['t_si_options']}")
            if not wo["phi_m_min"] - 1e-9 <= p <= wo["phi_m_max"] + 1e-9:
                out_of.append(f"phi_m must be in [{wo['phi_m_min']}, {wo['phi_m_max']}]")
            if out_of:
                raise ToolError("outside the planner's region: " + "; ".join(out_of))
            if (t, p) in state["pairs"]:
                raise ToolError(f"device t_si={t:g}, phi_m={p:.2f} was already evaluated: choose another pair")
            camp.budget.charge("device")
            state["pairs"].append((t, p))
            rows = []
            for v in ws.VDD_GRID:
                if not wo["vdd_min"] - 1e-9 <= v <= wo["vdd_max"] + 1e-9:
                    continue
                d = camp.stack.device_point(t, p, v)
                camp.mem.add_trial(TASK + ".device", {"t_si": t, "phi_m": p, "vdd": v},
                                   {k: d[k] for k in ("speed_rel", "energy_rel", "ioff_nA_per_um")}, "ok", "device")
                row = {"vdd": v, "speed_rel": round(d["speed_rel"], 3), "energy_rel": round(d["energy_rel"], 3),
                       "ioff_nA_per_um": round(d["ioff_nA_per_um"], 3)}
                rows.append(row)
                state["seen"].append({"t_si": t, "phi_m": p, **row, "meets_speed": d["speed_rel"] >= s_req})
            ok = [r for r in rows if r["speed_rel"] >= s_req]
            r = {"t_si": t, "phi_m": p, "vt_sat_V": camp.stack.device_point(t, p, 0.7)["vt_sat_V"], "by_vdd": rows,
                 "lowest_vdd_meeting_speed": ok[0]["vdd"] if ok else None}
            if camp.pref_logged_round is not None:
                r["leakage_budget_nA_per_um"] = ws.IOFF_PREF_NA
                r["within_leakage_budget"] = all(x["ioff_nA_per_um"] <= ws.IOFF_PREF_NA for x in rows)
            if ok:
                sim = similar_trials(camp.mem, TASK, {"t_si": t, "phi_m": p, "vdd": ok[0]["vdd"]}, k=1)
                if sim:
                    t0 = sim[0]
                    r["nearest_past_full_trial"] = {**{k: t0["params"][k] for k in ("t_si", "phi_m", "vdd")},
                                                    "gops": t0["metrics"]["gops"], "tops_w": t0["metrics"]["tops_w"]}
            return r

        @reg.tool
        def submit_devices(candidates: list[dict]) -> dict:
            """Submit 1-3 device candidates (objects with t_si, phi_m, vdd) to the planner. Call once, then reply FINAL.

            Args:
                candidates: list of {"t_si": nm, "phi_m": eV, "vdd": V}
            """
            msg = {"candidates": candidates}
            errs = wc.validate(msg, wc.DEVICE_SHORTLIST)
            if errs:
                camp.violations.append({"round": camp.round, "agent": "device", "contract": "DEVICE_SHORTLIST",
                                        "error": "; ".join(errs)})
                camp.audit.log("contract_violation", "device", error="; ".join(errs)[:200])
                raise ToolError("contract violation: " + "; ".join(errs[:3]))
            state["submitted"] = candidates
            return {"accepted": len(candidates), "next": "reply FINAL"}

        return reg

    def device_goal(self, wo: dict, s_req: float) -> str:
        return (f"Region: t_si in {wo['t_si_options']} nm, phi_m {wo['phi_m_min']:.2f}-{wo['phi_m_max']:.2f} eV, "
                f"vdd {wo['vdd_min']:.2f}-{wo['vdd_max']:.2f} V. You may call device_whatif for at most "
                f"{wo['budget_device']} different (t_si, phi_m) pairs; each call returns every vdd.\n"
                f"Requirement: speed_rel >= {s_req:.2f} (needed for {ws.GOPS_MIN:g} GOPS at a {self.best_clock():g} ns "
                f"clock). Objective: lowest energy_rel.\nSubmit 3 candidates (t_si, phi_m, vdd): (1) the "
                f"lowest-energy point with speed_rel >= {s_req:.2f}; (2) a low-energy point with speed_rel about "
                f"{1.3 * s_req:.2f}; (3) a low-energy point with speed_rel about {1.7 * s_req:.2f}."
                + self.pref_text())

    def run_device(self, wo: dict, s_req: float) -> dict:
        state = {"seen": [], "pairs": [], "submitted": None}
        reg = self.device_registry(wo, s_req, state)
        pol = Policy(level=3, max_calls={"device_whatif": wo["budget_device"], "submit_devices": 2})
        self.policies.append(pol)
        t0 = time.monotonic()
        if self.mode == "llm":
            ag = Agent(self.llm("device"), reg, system=DEVICE_SYSTEM, max_steps=wo["budget_device"] + 3,
                       trace_path=self.out / "traces" / f"r{self.round}_device.jsonl", gate=pol.gate, verbose=False)
            res = ag.run(self.device_goal(wo, s_req))
            state["final"] = res.final[:300]
            if not state["submitted"] and state["seen"]:
                cands, how = recover_submission(ag.llm, res, wc.DEVICE_SHORTLIST,
                                                '{"candidates": [{"t_si": 6, "phi_m": 4.5, "vdd": 0.6}]}')
                state["submitted"], state["recovered"] = cands, how
                self.violations.append({"round": self.round, "agent": "device", "contract": "DEVICE_SHORTLIST",
                                        "error": f"no submit_devices call; recovery: {how}"})
                self.audit.log("contract_violation", "device", error=f"no submit_devices call; recovery: {how}")
        else:                       # skeleton ablation: random (t_si, phi_m) pairs in the planner's region
            phis = [p for p in ws.PHI_GRID if wo["phi_m_min"] - 1e-9 <= p <= wo["phi_m_max"] + 1e-9]
            pairs = [(t, p) for t in wo["t_si_options"] for p in phis]
            self.rng.shuffle(pairs)
            for t, p in pairs[:wo["budget_device"]]:
                k = {"t_si": t, "phi_m": p}
                if not pol.gate("device_whatif", k)[0]:
                    break
                if not json.loads(reg.call("device_whatif", k)).get("ok"):
                    break
            state["submitted"] = skeleton_pick(state["seen"], s_req)
        state["seconds"] = round(time.monotonic() - t0, 1)
        self.audit.log("device_done", "device", calls=len(state["pairs"]), submitted=state["submitted"],
                       seconds=state["seconds"])
        return state

    # ------------------------------------------------------------ 2b. implementation specialists
    def impl_registry(self, script: str, state: dict) -> ToolRegistry:
        reg = ToolRegistry()
        camp = self

        @reg.tool
        def synthesize_and_time(clock_ns: float, abc_script: str = script) -> dict:
            """Synthesize mac8 with Yosys+ABC (sky130_fd_sc_hd) and run OpenSTA at tt (Week 8 tool). Returns meets_timing, setup slack, area, power. Costs 1 budget unit.

            Args:
                clock_ns: clock period in ns, 6.0-10.0 on the 0.25 ns grid
                abc_script: ABC recipe; you are assigned one script
            """
            if abc_script != script:
                raise ToolError(f"you are assigned abc_script='{script}' only")
            try:
                c = ws.snap("clock_ns", clock_ns)
            except ValueError as e:
                raise ToolError(str(e))
            camp.budget.charge(f"impl_{script}")
            if camp.inject and not camp.injected_done:
                camp.injected_done = True
                camp.fail(f"impl_{script}", "INJECTED tool fault: OpenSTA crashed (signal 11) during "
                          f"synthesize_and_time(clock_ns={c:g}, abc_script={script})", injected=True)
                state["calls"].append({"clock_ns": c, "error": "injected fault"})
                raise ToolError("TRANSIENT FAILURE: OpenSTA exited with signal 11 (segmentation fault) before "
                                "writing a timing report. This is transient: retry the same call once.")
            rec = camp.stack.impl_point(c, script)
            camp.mem.add_trial(TASK + ".impl", {"clock_ns": c, "abc_script": script},
                               {k: rec[k] for k in ("meets_timing", "setup_slack_ns", "area_um2", "power_mw")},
                               "ok", f"impl_{script}")
            g = math.ceil(round(rec["est_min_period_ns"] / 0.25, 6)) * 0.25
            state["calls"].append({"clock_ns": c, "meets_timing": rec["meets_timing"]})
            met = sorted(x["clock_ns"] for x in state["calls"] if x.get("meets_timing"))
            failed = {x["clock_ns"] for x in state["calls"] if x.get("meets_timing") is False}
            failed |= {t["params"]["clock_ns"] for t in camp.mem.trials(TASK + ".impl")
                       if t["params"]["abc_script"] == script and not t["metrics"]["meets_timing"]}
            best = met[0] if met else None
            proven = best is not None and (round(best - 0.25, 2) in failed or best <= 6.0)
            r = {"clock_ns": c, "abc_script": script, "meets_timing": rec["meets_timing"],
                 "setup_slack_ns": rec["setup_slack_ns"], "area_um2": rec["area_um2"],
                 "power_mw": rec["power_mw"], "est_grid_period_ns": g,
                 "smallest_meeting_so_far": best, "proven_smallest": proven}
            if best is not None and not proven:
                r["untested_next_lower"] = round(best - 0.25, 2)
            return r

        @reg.tool
        def submit_impl(candidates: list[dict]) -> dict:
            """Submit 1-2 implementation candidates (objects with clock_ns, abc_script) that MET timing. Call once, then reply FINAL.

            Args:
                candidates: list of {"clock_ns": ns, "abc_script": name}
            """
            msg = {"candidates": candidates}
            errs = wc.validate(msg, wc.IMPL_SHORTLIST)
            if errs:
                camp.violations.append({"round": camp.round, "agent": f"impl_{script}", "contract": "IMPL_SHORTLIST",
                                        "error": "; ".join(errs)})
                camp.audit.log("contract_violation", f"impl_{script}", error="; ".join(errs)[:200])
                raise ToolError("contract violation: " + "; ".join(errs[:3]))
            state["submitted"] = candidates
            return {"accepted": len(candidates), "next": "reply FINAL"}

        return reg

    def impl_start(self, script: str) -> float:
        rows = [t for t in self.mem.trials(TASK + ".impl") if t["params"]["abc_script"] == script]
        ok = [t["params"]["clock_ns"] for t in rows if t["metrics"]["meets_timing"]]
        bad = [t["params"]["clock_ns"] for t in rows if not t["metrics"]["meets_timing"]]
        if ok:
            lower = round(min(ok) - 0.25, 2)
            return lower if lower not in bad and lower >= 6.0 else min(ok)
        return 7.5 if not bad else min(10.0, max(bad) + 0.5)

    def run_impl(self, script: str, budget: int) -> dict:
        state = {"calls": [], "submitted": None, "script": script}
        reg = self.impl_registry(script, state)
        pol = Policy(level=3, max_calls={"synthesize_and_time": budget, "submit_impl": 2})
        self.policies.append(pol)
        start = self.impl_start(script)
        t0 = time.monotonic()
        if self.mode == "llm":
            goal = (f"Find the smallest clock_ns (0.25 ns grid, 6.0-10.0) at which mac8 meets setup timing with "
                    f"abc_script='{script}'. Start at {start:g} ns. You may call synthesize_and_time at most "
                    f"{budget} times.\n" + compact_impl_history(self.mem, script))
            ag = Agent(self.llm(f"impl_{script}"), reg, system=IMPL_SYSTEM, max_steps=budget + 3,
                       trace_path=self.out / "traces" / f"r{self.round}_impl_{script}.jsonl", gate=pol.gate,
                       verbose=False)
            res = ag.run(goal)
            state["final"] = res.final[:300]
            if not state["submitted"] and any("meets_timing" in c for c in state["calls"]):
                cands, how = recover_submission(ag.llm, res, wc.IMPL_SHORTLIST,
                                                f'{{"candidates": [{{"clock_ns": 7.5, "abc_script": "{script}"}}]}}')
                state["submitted"], state["recovered"] = cands, how
                self.violations.append({"round": self.round, "agent": f"impl_{script}", "contract": "IMPL_SHORTLIST",
                                        "error": f"no submit_impl call; recovery: {how}"})
                self.audit.log("contract_violation", f"impl_{script}", error=f"no submit_impl call; recovery: {how}")
        else:                       # skeleton ablation: deterministic step search (Week 8 baseline logic)
            c = start
            for _ in range(budget):
                if not pol.gate("synthesize_and_time", {"clock_ns": c})[0]:
                    break
                r = json.loads(reg.call("synthesize_and_time", {"clock_ns": c}))
                if not r.get("ok"):
                    if "budget" in r.get("error", ""):
                        break
                    continue                                   # transient fault: retry same clock
                c = round(c - 0.25, 2) if r["meets_timing"] else round(c + 0.25, 2)
                if not 6.0 <= c <= 10.0:
                    break
            met = sorted((x["clock_ns"] for x in state["calls"] if x.get("meets_timing")))
            state["submitted"] = [{"clock_ns": met[0], "abc_script": script}] if met else None
        state["seconds"] = round(time.monotonic() - t0, 1)
        self.audit.log("impl_done", f"impl_{script}", calls=len(state["calls"]), submitted=state["submitted"],
                       seconds=state["seconds"])
        return state

    # ------------------------------------------------------------ 3. code-verified aggregation
    def aggregate(self, wo: dict, dev: dict, impls: list[dict], s_req: float) -> list[int]:
        # --- device candidates: contract already validated by the tool; re-check region + dedupe
        dcands = dev.get("submitted")
        if not dcands:
            self.fail("device", "no valid submit_devices call; falling back to the best points in its tool log")
            ok = sorted([r for r in dev["seen"] if r.get("meets_speed")], key=lambda r: r["energy_rel"])
            dcands = [{x: r[x] for x in ("t_si", "phi_m", "vdd")} for r in ok[:3]]
        devs = []
        for c in dcands:
            try:
                k = {n: ws.snap(n, c[n]) for n in ("t_si", "phi_m", "vdd")}
            except (KeyError, ValueError) as e:
                self.fail("device", f"candidate {c} rejected: {e}")
                continue
            if k not in devs:
                devs.append(k)
    # --8<-- [start:verify]
        # --- implementation candidates: verify the timing claim from the tool's own record
        ims = []
        for st in impls:
            sub = st.get("submitted")
            if not sub:
                self.fail(f"impl_{st['script']}", "no valid submit_impl call; using its best verified clock")
                met = sorted(x["clock_ns"] for x in st["calls"] if x.get("meets_timing"))
                sub = [{"clock_ns": met[0], "abc_script": st["script"]}] if met else []
            for c in sub:
                try:
                    k = {"clock_ns": ws.snap("clock_ns", c["clock_ns"]), "abc_script": ws.snap("abc_script", c["abc_script"])}
                except (KeyError, ValueError) as e:
                    self.fail(f"impl_{st['script']}", f"candidate {c} rejected: {e}")
                    continue
                ran = any(x.get("clock_ns") == k["clock_ns"] and "meets_timing" in x for x in st["calls"])
                if not ran:                      # never synthesised by the agent: verify it now (costs 1)
                    try:
                        self.budget.charge("aggregator")
                    except ToolError:
                        continue
                rec = self.stack.impl_point(k["clock_ns"], k["abc_script"])
                if not rec["meets_timing"]:
                    self.fail(f"impl_{st['script']}", f"claimed clock {k['clock_ns']:g} ns ({k['abc_script']}) "
                              f"but verified setup slack is {rec['setup_slack_ns']:+.3f} ns: refuted, not used")
                    continue
                if k not in ims:
                    ims.append(k)
        if not ims:                              # nothing usable this round: reuse the best verified clock
            prev = [t for t in self.mem.trials(TASK + ".impl") if t["metrics"]["meets_timing"]]
            if prev:
                b = min(prev, key=lambda t: t["params"]["clock_ns"])["params"]
                ims = [{"clock_ns": b["clock_ns"], "abc_script": b["abc_script"]}]
                self.fail("aggregator", f"no verified implementation this round; reusing {b}")
    # --8<-- [end:verify]
        # prune dominated implementations: another one has a clock <= and energy/cycle <= (code, not LLM)
        def e_cyc(k):
            r = self.stack.impl_point(k["clock_ns"], k["abc_script"])
            return r["power_mw"] * r["clock_ns"]
        keep = []
        for k in ims:
            dom = [o for o in ims if o is not k and o["clock_ns"] <= k["clock_ns"] and e_cyc(o) <= e_cyc(k)
                   and (o["clock_ns"] < k["clock_ns"] or e_cyc(o) < e_cyc(k))]
            if dom:
                self.audit.log("pruned", "aggregator", impl=k, dominated_by=dom[0])
            else:
                keep.append(k)
        ims = sorted(keep or ims, key=lambda k: k["clock_ns"])[:2]
        ids = []
        done = {ws.key_of(t["params"]) for t in self.mem.trials(TASK)}
        for i in ims:
            for d in devs:
                if len(ids) >= MAX_COMBOS:
                    break
                k = {**d, **i}
                if ws.key_of(k) in done:
                    continue
                try:
                    self.budget.charge("aggregator")
                except ToolError:
                    self.audit.log("budget_exhausted", "aggregator")
                    return ids
                m = self.stack.system_point(k)
                tid = self.mem.add_trial(TASK, k, m, "ok" if m["feasible"] else "infeasible", f"round{self.round}")
                done.add(ws.key_of(k))
                ids.append(tid)
                self.audit.log("trial", "aggregator", id=tid, knobs=k, gops=m["gops"], tops_w=m["tops_w"],
                               feasible=m["feasible"], ioff=m["ioff_nA_per_um"], spent=self.budget.spent)
                self.curve.append((self.budget.spent, self.hv()))
                if not m["feasible"]:
                    self.fail("aggregator", f"trial #{tid} infeasible: {'; '.join(m['violations'])}")
        return ids

    # ------------------------------------------------------------ 4. release (governance)
    def release_registry(self) -> ToolRegistry:
        reg = ToolRegistry()
        camp = self

        @reg.tool
        def get_front() -> dict:
            """List the verified Pareto-optimal trials (id, gops, tops_w, ioff_nA_per_um, knobs)."""
            def row(t):
                return {"trial_id": t["id"], "gops": round(t["metrics"]["gops"], 1),
                        "tops_w": round(t["metrics"]["tops_w"], 4), "ioff_nA_per_um": t["metrics"]["ioff_nA_per_um"],
                        "t_si": t["params"]["t_si"], "phi_m": t["params"]["phi_m"], "vdd": t["params"]["vdd"]}
            fr = sorted(camp.mem.pareto(TASK, OBJ), key=lambda t: t["metrics"]["gops"])
            out = {"requirement_gops": ws.GOPS_MIN, "front": [row(t) for t in fr[:6]]}
            if camp.pref_logged_round is not None:      # same query restricted to the logged preference
                ok = [t for t in camp.mem.trials(TASK, "ok") if t["metrics"]["ioff_nA_per_um"] <= ws.IOFF_PREF_NA]
                pts = {(t["metrics"]["gops"], t["metrics"]["tops_w"]) for t in ok}
                fp = set(ws.pareto_2d(list(pts)))
                out["front_within_preferences"] = [row(t) for t in sorted(
                    ok, key=lambda t: t["metrics"]["gops"]) if (t["metrics"]["gops"], t["metrics"]["tops_w"]) in fp][:6]
            return out

        @reg.tool
        def release(trial_id: int, justification: str) -> dict:
            """Request sign-off to release one verified design point (tape-out-like gate; a human must approve).

            Args:
                trial_id: id of a trial from get_front
                justification: one sentence
            """
            errs = wc.validate({"trial_id": trial_id, "justification": justification}, wc.RELEASE_REQUEST)
            if errs:
                raise ToolError("contract violation: " + "; ".join(errs))
            return {"released": trial_id, "status": "signed off by human reviewer"}

        return reg

    def run_release(self) -> dict | None:
        if not self.mem.pareto(TASK, OBJ):
            self.audit.log("release_skipped", "release", why="no feasible trial yet")
            return None
        reg = self.release_registry()
        n0 = len(self.releases)
        if self.mode == "llm":
            ag = Agent(self.llm("release"), reg, system=RELEASE_SYSTEM, max_steps=4,
                       trace_path=self.out / "traces" / f"r{self.round}_release.jsonl",
                       gate=self.release_policy.gate, verbose=False)
            ag.run("Pick the design point to submit for sign-off this round." + self.pref_text())
        else:                       # skeleton: highest TOPS/W point that respects logged preferences
            fr = sorted(self.mem.pareto(TASK, OBJ), key=lambda t: -t["metrics"]["tops_w"])
            if self.pref_logged_round is not None:
                fr = sorted([t for t in self.mem.trials(TASK, "ok") if t["metrics"]["ioff_nA_per_um"]
                             <= ws.IOFF_PREF_NA], key=lambda t: -t["metrics"]["tops_w"]) or fr
            args = {"trial_id": fr[0]["id"], "justification": "highest TOPS/W on the verified front"}
            if self.release_policy.gate("release", args)[0]:
                reg.call("release", args)
        if len(self.releases) == n0:
            self.fail("release", "release agent did not request sign-off this round")
            return None
        return self.releases[-1]

    # ------------------------------------------------------------ driver
    def run(self) -> dict:
        t_start = time.monotonic()
        self.audit.log("campaign_start", goal=GOAL, mode=self.mode, seed=self.seed, budget=self.budget.total,
                       rounds=self.rounds, inject=self.inject)
        for r in range(1, self.rounds + 1):
            self.round = r
            if self.budget.left < 4:
                self.audit.log("stop", why=f"budget left {self.budget.left} < 4")
                break
            t0 = time.monotonic()
            wo = self.plan()
            s_req = required_speed(self.best_clock())
            with ThreadPoolExecutor(1 + len(wo["abc_scripts"])) as ex:
                fd = ex.submit(self.run_device, wo, s_req)
                fi = [ex.submit(self.run_impl, s, wo["budget_impl"]) for s in wo["abc_scripts"]]
                dev, impls = fd.result(), [f.result() for f in fi]
            self.submissions.append({"round": r, "device": dev.get("submitted"),
                                     "impl": [i.get("submitted") for i in impls], "s_req": round(s_req, 3)})
            ids = self.aggregate(wo, dev, impls, s_req)
            rel = self.run_release()
            self.audit.log("round_done", round=r, new_trials=len(ids), budget_left=self.budget.left,
                           hv=round(self.hv(), 3), release=rel, seconds=round(time.monotonic() - t0, 1))
        res = self.result(time.monotonic() - t_start)
        (self.out / "result.json").write_text(json.dumps(res, indent=1, default=str))
        with (self.out / "audit.jsonl").open("a") as f:
            for p in self.policies:
                for a in p.audit:
                    f.write(json.dumps({"kind": "governance", **a}, default=str) + "\n")
        return res

    def feasible_points(self, pref: bool = False):
        return [(t["metrics"]["gops"], t["metrics"]["tops_w"]) for t in self.mem.trials(TASK, "ok")
                if not pref or t["metrics"]["ioff_nA_per_um"] <= ws.IOFF_PREF_NA]

    def hv(self, pref: bool = False) -> float:
        return ws.hypervolume_2d(self.feasible_points(pref))

    def pref_compliance(self) -> dict:
        r0 = self.pref_logged_round
        if r0 is None:
            return {"feedback_round": None}
        later = [c for s in self.submissions if s["round"] > r0 for c in (s["device"] or [])]
        ok = 0
        for c in later:
            try:
                d = self.stack.device_point(c["t_si"], c["phi_m"], c["vdd"])
                ok += d["ioff_nA_per_um"] <= ws.IOFF_PREF_NA
            except (KeyError, ValueError):
                pass
        before = [c for s in self.submissions if s["round"] <= r0 for c in (s["device"] or [])]
        ok_b = sum(self.stack.device_point(c["t_si"], c["phi_m"], c["vdd"])["ioff_nA_per_um"] <= ws.IOFF_PREF_NA
                   for c in before)
        rel_after = [x for x in self.releases if x["round"] > r0]
        return {"feedback_round": r0, "device_cands_before": len(before), "compliant_before": int(ok_b),
                "device_cands_after": len(later), "compliant_after": int(ok),
                "releases_after": len(rel_after), "approved_after": sum(x["approved"] for x in rel_after)}

    def result(self, seconds: float) -> dict:
        front = sorted(self.mem.pareto(TASK, OBJ), key=lambda t: t["metrics"]["gops"])
        llm_stats = {}
        for name, ms in self.llms.items():
            llm_stats[name] = {"calls": sum(m.usage.calls for m in ms),
                               "prompt_tokens": sum(m.usage.prompt_tokens for m in ms),
                               "completion_tokens": sum(m.usage.completion_tokens for m in ms),
                               "seconds": round(sum(m.seconds for m in ms), 1),
                               "max_prompt_chars": max(m.max_prompt_chars for m in ms),
                               "server_outages_retried": sum(getattr(m, "outages", 0) for m in ms),
                               "malformed_replies_resampled": sum(getattr(m, "malformed", 0) for m in ms)}
        n_full = len(self.mem.trials(TASK))
        return {"mode": self.mode, "seed": self.seed, "rounds_run": self.round, "budget": self.budget.total,
                "spent": self.budget.spent, "spent_by_agent": self.budget.by_agent, "n_full_trials": n_full,
                "n_feasible": len(self.mem.trials(TASK, "ok")), "hv": self.hv(), "hv_pref": self.hv(pref=True),
                "front": [{"id": t["id"], **t["params"], "gops": t["metrics"]["gops"], "tops_w": t["metrics"]["tops_w"],
                           "ioff_nA_per_um": t["metrics"]["ioff_nA_per_um"]} for t in front],
                "work_orders": self.work_orders, "submissions": self.submissions, "releases": self.releases,
                "failures": self.failures, "contract_violations": self.violations,
                "preference": self.pref_compliance(), "llm": llm_stats, "seconds": round(seconds, 1),
                "injected_fault_recovered": self.injected_recovered(), "hv_curve": self.curve}

    def injected_recovered(self) -> bool | None:
        if not self.inject:
            return None
        return any(t["params"] for t in self.mem.trials(TASK + ".impl"))


def compact_impl_history(mem: DesignMemory, script: str) -> str:
    rows = [t for t in mem.trials(TASK + ".impl") if t["params"]["abc_script"] == script]
    if not rows:
        return "No earlier results for this script."
    return "Earlier verified results for this script: " + ", ".join(
        f"{t['params']['clock_ns']:g} ns {'met' if t['metrics']['meets_timing'] else 'failed'}" for t in rows[-6:])


# ----------------------------------------------------------------------------- governance table
def policy_table() -> list[dict]:
    """What each autonomy level does with each tool of this lab (no LLM; scripted approver says yes)."""
    rows = []
    for lvl in (1, 2, 3, 4, 5):
        asked = []
        pol = Policy(level=lvl, dangerous_tools={"synthesize_and_time"}, signoff_tools={"release"},
                     approver=lambda t, a: asked.append(t) or True)
        row = {"level": lvl}
        for tool in ("device_whatif", "synthesize_and_time", "release"):
            n = len(asked)
            ok, why = pol.gate(tool, {})
            row[tool] = ("blocked" if not ok else "human approval" if len(asked) > n else "autonomous")
        rows.append(row)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--budget", type=int, default=40)
    ap.add_argument("--temperature", type=float, default=0.4)
    ap.add_argument("--mode", choices=["llm", "skeleton"], default="llm")
    ap.add_argument("--no-inject", action="store_true")
    ap.add_argument("--live", action="store_true", help="allow new device/synth computations beyond the snapshot")
    ap.add_argument("--policy-table", action="store_true")
    a = ap.parse_args(argv)
    if a.policy_table:
        for r in policy_table():
            print(r)
        return 0
    if a.mode == "llm" and not LocalLLM().health():
        print("local LLM not reachable (bash setup/start_llm.sh)")
        return 2
    st = ws.Stack(live=a.live)
    c = Campaign(st, seed=a.seed, budget=a.budget, rounds=a.rounds, mode=a.mode, temperature=a.temperature,
                 inject=not a.no_inject)
    r = c.run()
    true_hv = ws.exhaustive(st)["hv"]
    print(f"\n[result] {a.mode} seed {a.seed}: {r['rounds_run']} rounds, spent {r['spent']}/{r['budget']} "
          f"{r['spent_by_agent']}, {r['n_full_trials']} full trials ({r['n_feasible']} feasible), "
          f"HV {r['hv']:.3f} = {100 * r['hv'] / true_hv:.1f} % of true front, HV(pref) {r['hv_pref']:.3f}, "
          f"{r['seconds']} s")
    print(f"[result] failures {len(r['failures'])}, contract violations {len(r['contract_violations'])}, "
          f"releases {[(x['trial_id'], x['approved']) for x in r['releases']]}, preference {r['preference']}")
    for f in r["front"]:
        print(f"   #{f['id']}: {f['gops']:.1f} GOPS {f['tops_w']:.4f} TOPS/W  t_si {f['t_si']:g} phi {f['phi_m']:.2f} "
              f"vdd {f['vdd']:.2f} clk {f['clock_ns']:g} {f['abc_script']} ioff {f['ioff_nA_per_um']:.3g}")
    print(f"[result] llm: {r['llm']}")
    print(f"[result] outputs in {c.out}")
    return 0 if r["n_feasible"] > 0 else 1


if __name__ == "__main__":
    sys.exit(main())
