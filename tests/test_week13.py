"""Week 13 smoke tests (no LLM, no EDA tools): the frozen cross-stack evaluator, Pareto/hypervolume,
message contracts, baselines, governance levels, and the multi-agent campaign driven by scripted
fake LLMs (planner, device, implementation and release agents)."""
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week13"))

import w13_agents as wa  # noqa: E402
import w13_baselines as wb  # noqa: E402
import w13_contracts as wc  # noqa: E402
import w13_stack as ws  # noqa: E402
from acd.llm import Usage  # noqa: E402
from acd.memory import DesignMemory  # noqa: E402


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    return ws.Stack(live=False, cache_dir=tmp_path_factory.mktemp("cache"))


# ------------------------------------------------------------------ evaluator
def test_snapshot_covers_grid(stack):
    assert len(stack.dev_cache) >= len(ws.TSI_GRID) * len(ws.PHI_GRID)
    assert len(stack.impl_cache) >= len(ws.CLOCK_GRID) * len(ws.ABC_SCRIPTS)


def test_snap_and_ranges():
    assert ws.snap("vdd", 0.62) == 0.6
    assert ws.snap("clock_ns", 7.1) == 7.0
    with pytest.raises(ValueError):
        ws.snap("t_si", 3.0)
    with pytest.raises(ValueError):
        ws.snap("abc_script", "fast")


def test_device_physics_trends(stack):
    lo, hi = stack.device_point(5, 4.5, 0.5), stack.device_point(5, 4.5, 0.9)
    assert hi["speed_rel"] > lo["speed_rel"] and hi["energy_rel"] > lo["energy_rel"]
    lvt, hvt = stack.device_point(5, 4.4, 0.7), stack.device_point(5, 4.6, 0.7)
    assert lvt["speed_rel"] > hvt["speed_rel"] and lvt["ioff_nA_per_um"] > 10 * hvt["ioff_nA_per_um"]
    nom = stack.device_point(5, 4.5, 0.7)
    assert nom["speed_rel"] == pytest.approx(1.0) and nom["energy_rel"] == pytest.approx(1.0)


def test_timing_boundary_matches_week5(stack):
    # Week 5/8 fact: the 'area' ABC script meets 7.0 ns but not 6.75 ns at tt
    assert stack.impl_point(7.0, "area")["meets_timing"]
    assert not stack.impl_point(6.75, "area")["meets_timing"]
    assert not stack.impl_point(7.0, "delay")["meets_timing"]


def test_system_point_and_feasibility(stack):
    k = {"t_si": 8.0, "phi_m": 4.6, "vdd": 0.5, "clock_ns": 7.0, "abc_script": "area"}
    m = stack.system_point(k)
    assert m["feasible"] and m["timing_met"] and m["gops"] >= ws.GOPS_MIN
    assert m["tops_w"] == pytest.approx(2 / m["e_mac_pj"], rel=1e-3)
    bad = stack.system_point(dict(k, clock_ns=6.5))
    assert not bad["feasible"] and any("slack" in v for v in bad["violations"])
    slow = stack.system_point(dict(k, phi_m=4.6, vdd=0.5, t_si=4.0, clock_ns=10.0))
    assert not slow["feasible"] and any("throughput" in v for v in slow["violations"])
    # higher VDD: more throughput, less efficiency (the trade-off the front captures)
    hi = stack.system_point(dict(k, vdd=0.8))
    assert hi["gops"] > m["gops"] and hi["tops_w"] < m["tops_w"]


# ------------------------------------------------------------------ Pareto / hypervolume
def test_pareto_and_hypervolume():
    pts = [(60, 0.5), (80, 0.4), (70, 0.3), (100, 0.1), (55, 0.2)]
    assert ws.pareto_2d(pts) == [(60, 0.5), (80, 0.4), (100, 0.1)]
    # staircase area above ref (50, 0): (100-50)*0.1 + (80-50)*0.3 + (60-50)*0.1
    assert ws.hypervolume_2d(pts, (50, 0)) == pytest.approx(5 + 9 + 1)
    assert ws.hypervolume_2d([], (50, 0)) == 0.0
    assert ws.hypervolume_2d([(40, 0.9)], (50, 0)) == 0.0      # below the reference: no volume
    assert ws.dominates((2, 2), (1, 2)) and not ws.dominates((1, 2), (1, 2))


def test_pareto_matches_designmemory(tmp_path, stack):
    mem = DesignMemory(tmp_path / "m.sqlite")
    pts = ws.all_points()[::97]
    for k in pts:
        m = stack.system_point(k)
        mem.add_trial("t", k, m, "ok" if m["feasible"] else "infeasible")
    slow = sorted((t["metrics"]["gops"], t["metrics"]["tops_w"]) for t in mem.pareto("t", wa.OBJ))
    fast = ws.pareto_2d([(t["metrics"]["gops"], t["metrics"]["tops_w"]) for t in mem.trials("t", "ok")])
    assert slow == sorted(fast) and len(fast) >= 2


def test_true_front_is_known(stack):
    ex = ws.exhaustive(stack)
    assert ex["n"] == 11475 and 0 < ex["n_feasible"] < ex["n"]
    assert 20 < ex["hv"] < 30
    assert ws.exhaustive(stack, pref=True)["hv"] < ex["hv"]


# ------------------------------------------------------------------ contracts
def test_contract_validation():
    assert wc.validate({"candidates": [{"t_si": 5, "phi_m": 4.5, "vdd": 0.6}]}, wc.DEVICE_SHORTLIST) == []
    e = wc.validate({"candidates": [{"t_si": 5, "phi_m": 4.5, "vdd": 1.2}]}, wc.DEVICE_SHORTLIST)
    assert e and "maximum" in e[0]
    e = wc.validate({"candidates": [{"clock_ns": 7, "abc_script": "fast"}]}, wc.IMPL_SHORTLIST)
    assert e and "not in" in e[0]
    assert wc.validate({"candidates": []}, wc.IMPL_SHORTLIST)
    wo, notes = wc.repair_work_order({"vdd_min": 0.8, "vdd_max": 0.6, "abc_scripts": ["fast"]}, wa.DEFAULT_WO)
    assert wo["vdd_min"] == 0.6 and wo["vdd_max"] == 0.8 and wo["abc_scripts"] == ["area"]
    assert any("swapped" in n for n in notes) and any("abc_scripts" in n for n in notes)
    wo, notes = wc.repair_work_order("not json", wa.DEFAULT_WO)
    assert wo == wa.DEFAULT_WO and notes


# ------------------------------------------------------------------ baselines
@pytest.mark.parametrize("method", ["random", "nsga"])
def test_baselines_respect_budget(stack, method):
    ev = wb.METHODS[method](stack, 24, seed=3)
    assert len(ev.trials) == 24
    assert len({ws.key_of(k) for k, _ in ev.trials}) == 24        # no duplicate evaluations
    assert ev.hv() >= 0 and ev.hv(pref=True) <= ev.hv() + 1e-9


# ------------------------------------------------------------------ governance
def test_policy_table_levels():
    rows = {r["level"]: r for r in wa.policy_table()}
    assert rows[1]["device_whatif"] == "human approval"
    assert rows[2]["device_whatif"] == "autonomous" and rows[2]["synthesize_and_time"] == "human approval"
    assert rows[3]["synthesize_and_time"] == "autonomous" and rows[3]["release"] == "human approval"
    assert rows[4]["release"] == "autonomous"
    assert rows[5]["device_whatif"] == "blocked"


# ------------------------------------------------------------------ campaign with scripted LLMs
def call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [
        {"id": f"c_{name}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}


class FakeLLM:
    """Routes on the system prompt, returns canned messages per agent role."""

    def __init__(self, scripts):
        self.scripts = scripts
        self.usage = Usage()
        self.seconds = 0.0
        self.max_prompt_chars = 0

    def chat(self, messages, tools=None, **kw):
        self.usage.calls += 1
        sysmsg = messages[0]["content"]
        role = ("planner" if "PLANNER" in sysmsg else "device" if "DEVICE" in sysmsg
                else "impl" if "IMPLEMENTATION" in sysmsg else "release")
        q = self.scripts[role]
        msg = q.pop(0) if q else {"role": "assistant", "content": "FINAL: done"}
        return dict(msg)


def make_scripts():
    wo = {"vdd_min": 0.5, "vdd_max": 0.7, "phi_m_min": 4.4, "phi_m_max": 4.6, "t_si_options": [8],
          "abc_scripts": ["area"], "budget_device": 3, "budget_impl": 3, "rationale": "test"}
    planner = [{"role": "assistant", "content": "Here: " + json.dumps(wo)},
               {"role": "assistant", "content": json.dumps(dict(wo, phi_m_min=4.55, vdd_max=0.9))}]
    device = [call("device_whatif", t_si=8, phi_m=4.4),
              call("device_whatif", t_si=8, phi_m=4.6),
              call("device_whatif", t_si=3, phi_m=4.6),                                # invalid: rejected
              call("submit_devices", candidates=[{"t_si": 8, "phi_m": 4.4, "vdd": 0.5},
                                                 {"t_si": 8, "phi_m": 4.6, "vdd": 0.5}]),
              {"role": "assistant", "content": "FINAL: submitted"},
              # round 2
              call("device_whatif", t_si=8, phi_m=4.55),
              {"role": "assistant", "content": 'FINAL: {"candidates": [{"t_si": 8, "phi_m": 4.55, "vdd": 0.6}]}'}]
    impl = [call("synthesize_and_time", clock_ns=7.0, abc_script="area"),               # injected fault
            call("synthesize_and_time", clock_ns=7.0, abc_script="area"),               # retry: meets
            call("synthesize_and_time", clock_ns=6.75, abc_script="area"),              # fails
            call("submit_impl", candidates=[{"clock_ns": 6.75, "abc_script": "area"}]),  # false claim
            {"role": "assistant", "content": "FINAL: 6.75"},
            call("submit_impl", candidates=[{"clock_ns": 7.0, "abc_script": "area"}]),
            {"role": "assistant", "content": "FINAL: 7.0"}]
    release = [call("get_front"), call("release", trial_id=0, justification="x"),    # id patched below
               {"role": "assistant", "content": "FINAL: released"}]
    return {"planner": planner, "device": device, "impl": impl, "release": release}


def test_campaign_with_scripted_llms(tmp_path, stack):
    scripts = make_scripts()
    fake = FakeLLM(scripts)
    c = wa.Campaign(stack, seed=1, budget=30, rounds=2, mode="llm", out=tmp_path / "camp", quiet=True,
                    llm_factory=lambda: fake)
    # the scripted release agent asks for trial 0: the wrapper maps it to the leakiest front point
    leaky_id = {}

    def human(tool, args):
        if not leaky_id:
            fr = sorted(c.mem.pareto(wa.TASK, wa.OBJ), key=lambda t: -t["metrics"]["ioff_nA_per_um"])
            leaky_id["id"] = fr[0]["id"]
        return wa.Campaign.human_reviewer(c, tool, dict(args, trial_id=args["trial_id"] or leaky_id["id"]))
    c.release_policy.approver = human
    r = c.run()
    texts = " | ".join(f["text"] for f in r["failures"])
    assert "INJECTED" in texts                                   # fault logged ...
    assert r["injected_fault_recovered"]                         # ... and the retry succeeded
    assert "refuted" in texts                                    # false timing claim caught by code
    assert r["n_full_trials"] >= 2 and r["n_feasible"] >= 2
    assert r["spent"] <= 30 and sum(r["spent_by_agent"].values()) == r["spent"]
    assert r["releases"] and r["releases"][0]["approved"] is False   # leaky point rejected by the human
    assert r["preference"]["feedback_round"] == 1
    notes = c.mem.notes(wa.TASK, "preference")
    assert notes and "ioff_nA_per_um" in notes[0]
    assert "Human feedback" in wa.compact_summary(c.mem)       # the planner sees it next round
    assert r["work_orders"][1]["phi_m_min"] == 4.55
    # round 2: no submit_devices call, but the FINAL text carried a valid shortlist -> recovered
    assert r["submissions"][1]["device"] == [{"t_si": 8, "phi_m": 4.55, "vdd": 0.6}]
    assert any("recovery: final_text" in v["error"] for v in r["contract_violations"])
    audit = (tmp_path / "camp" / "audit.jsonl").read_text().splitlines()
    kinds = {json.loads(x)["kind"] for x in audit}
    assert {"work_order", "trial", "failure", "human_signoff", "governance"} <= kinds
    assert r["hv"] > 0


def test_skeleton_mode_runs(tmp_path, stack):
    c = wa.Campaign(stack, seed=2, budget=30, rounds=2, mode="skeleton", out=tmp_path / "sk", quiet=True)
    r = c.run()
    assert r["n_feasible"] >= 1 and r["spent"] <= 30
    assert any(f.get("injected") for f in r["failures"])


def test_similar_trials(tmp_path, stack):
    mem = DesignMemory(tmp_path / "s.sqlite")
    for v in (0.5, 0.7, 0.9):
        k = {"t_si": 5.0, "phi_m": 4.5, "vdd": v, "clock_ns": 7.0, "abc_script": "area"}
        mem.add_trial("t", k, stack.system_point(k))
    near = wa.similar_trials(mem, "t", {"t_si": 5.0, "phi_m": 4.5, "vdd": 0.68}, k=1)
    assert near[0]["params"]["vdd"] == 0.7


def test_required_speed():
    s = wa.required_speed(7.0)
    assert wa.GOPS_PER_SPEED_PER_GHZ * s / 7.0 == pytest.approx(ws.GOPS_MIN)


def test_device_tool_returns_vdd_sweep(tmp_path, stack):
    c = wa.Campaign(stack, seed=1, budget=10, rounds=1, mode="skeleton", out=tmp_path / "d", quiet=True)
    state = {"seen": [], "pairs": [], "submitted": None}
    reg = c.device_registry(dict(wa.DEFAULT_WO, vdd_min=0.5, vdd_max=0.6), 0.7, state)
    r = json.loads(reg.call("device_whatif", {"t_si": 8, "phi_m": 4.5}))
    assert r["ok"] and [x["vdd"] for x in r["by_vdd"]] == [0.5, 0.55, 0.6]
    again = json.loads(reg.call("device_whatif", {"t_si": 8, "phi_m": 4.5}))
    assert not again["ok"] and "already" in again["error"]          # no double charging
    assert c.budget.spent == 1
    assert wa.skeleton_pick(state["seen"], 0.7)


def test_recover_submission_follow_up():
    class R:
        final = "FINAL: the best is 7.0 ns"
        messages = [{"role": "system", "content": "s"}, {"role": "user", "content": "g"},
                    {"role": "tool", "content": '{"clock_ns": 7.0, "meets_timing": true}'}]

    class L:
        def chat(self, msgs, tools=None, **kw):
            return {"content": '{"candidates": [{"clock_ns": 7.0, "abc_script": "area"}]}'}
    cands, how = wa.recover_submission(L(), R(), wc.IMPL_SHORTLIST, "{}")
    assert how == "follow_up" and cands == [{"clock_ns": 7.0, "abc_script": "area"}]
