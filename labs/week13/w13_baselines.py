#!/usr/bin/env python3
"""Week 13 - non-LLM baselines over the same five knobs, at an equal evaluation budget.

    random   uniform random sampling of the grid (without replacement)
    nsga     a small NSGA-II-style evolutionary search: constrained non-dominated sorting
             (Deb's rules: feasible beats infeasible, infeasible ranked by violation), crowding
             distance, binary tournaments, one-step grid mutation + uniform crossover

Each method gets `budget` full-stack evaluations (one call of Stack.system_point = one unit) and
logs every trial to a DesignMemory, exactly like the multi-agent system.

    python labs/week13/w13_baselines.py --method random --seed 1 --budget 40
    python labs/week13/w13_baselines.py --method nsga --seeds 1 2 3
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w13_stack as ws  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.memory import DesignMemory  # noqa: E402

TASK = "dtco16"


class Evaluator:
    """Budgeted wrapper around Stack.system_point; logs every trial to DesignMemory."""

    def __init__(self, stack: ws.Stack, budget: int, memory: DesignMemory | None = None, agent: str = ""):
        self.stack, self.budget, self.mem, self.agent = stack, budget, memory, agent
        self.trials: list[tuple[dict, dict]] = []

    @property
    def left(self) -> int:
        return self.budget - len(self.trials)

    def __call__(self, k: dict) -> dict:
        if self.left <= 0:
            raise RuntimeError("budget exhausted")
        k = ws.snap_knobs(k)
        m = self.stack.system_point(k)
        self.trials.append((k, m))
        if self.mem is not None:
            self.mem.add_trial(TASK, k, m, "ok" if m["feasible"] else "infeasible", self.agent)
        return m

    def feasible_points(self, pref: bool = False) -> list[tuple]:
        return [(m["gops"], m["tops_w"]) for k, m in self.trials if m["feasible"] and (m["pref_ok"] or not pref)]

    def hv(self, pref: bool = False) -> float:
        return ws.hypervolume_2d(self.feasible_points(pref))


def random_point(rng: random.Random) -> dict:
    return {n: rng.choice(g) for n, g in ws.SPACE.items()}


def run_random(stack, budget: int, seed: int, memory=None) -> Evaluator:
    ev = Evaluator(stack, budget, memory, "random")
    rng = random.Random(seed)
    seen = set()
    while ev.left > 0:
        k = random_point(rng)
        if ws.key_of(k) in seen:
            continue
        seen.add(ws.key_of(k))
        ev(k)
    return ev


# ----------------------------------------------------------------------------- NSGA-II-style
def violation(m: dict) -> float:
    v = 0.0
    if not m["timing_met"]:
        v += -m["setup_slack_ns"]                   # ns of negative slack
    if m["gops"] < ws.GOPS_MIN:
        v += (ws.GOPS_MIN - m["gops"]) / ws.GOPS_MIN
    return v


def _cdom(a: dict, b: dict) -> bool:
    """Constrained domination (Deb 2000): does a dominate b?"""
    va, vb = violation(a), violation(b)
    if va == 0 and vb > 0:
        return True
    if va > 0 and vb > 0:
        return va < vb
    if va > 0 and vb == 0:
        return False
    return ws.dominates((a["gops"], a["tops_w"]), (b["gops"], b["tops_w"]))


def nondominated_sort(pop: list[tuple[dict, dict]]) -> list[list[int]]:
    n = len(pop)
    S = [[] for _ in range(n)]
    cnt = [0] * n
    fronts = [[]]
    for i in range(n):
        for j in range(n):
            if i != j and _cdom(pop[i][1], pop[j][1]):
                S[i].append(j)
            elif i != j and _cdom(pop[j][1], pop[i][1]):
                cnt[i] += 1
        if cnt[i] == 0:
            fronts[0].append(i)
    while fronts[-1]:
        nxt = []
        for i in fronts[-1]:
            for j in S[i]:
                cnt[j] -= 1
                if cnt[j] == 0:
                    nxt.append(j)
        fronts.append(nxt)
    return fronts[:-1]


def crowding(pop, idx: list[int]) -> dict[int, float]:
    d = {i: 0.0 for i in idx}
    for key in ("gops", "tops_w"):
        s = sorted(idx, key=lambda i: pop[i][1][key])
        lo, hi = pop[s[0]][1][key], pop[s[-1]][1][key]
        d[s[0]] = d[s[-1]] = float("inf")
        for a, b, c in zip(s, s[1:], s[2:]):
            if hi > lo:
                d[b] += (pop[c][1][key] - pop[a][1][key]) / (hi - lo)
    return d


def mutate(k: dict, rng: random.Random, p: float = 0.4) -> dict:
    k = dict(k)
    names = list(ws.SPACE)
    for n in names:
        if rng.random() < p:
            g = ws.SPACE[n]
            if n == "abc_script":
                k[n] = rng.choice(g)
            else:
                i = g.index(k[n]) + rng.choice((-2, -1, 1, 2))
                k[n] = g[min(max(i, 0), len(g) - 1)]
    return k


def run_nsga(stack, budget: int, seed: int, memory=None, pop_size: int = 8) -> Evaluator:
    ev = Evaluator(stack, budget, memory, "nsga")
    rng = random.Random(seed)
    seen: set = set()

    def evaluate_new(k):
        tries = 0
        while ws.key_of(k) in seen and tries < 50:
            k = mutate(k, rng, 0.5)
            tries += 1
        seen.add(ws.key_of(k))
        return (ws.snap_knobs(k), ev(k))

    pop = []
    while len(pop) < min(pop_size, budget):
        pop.append(evaluate_new(random_point(rng)))
    while ev.left > 0:
        fronts = nondominated_sort(pop)
        rank = {i: r for r, f in enumerate(fronts) for i in f}
        crowd = {}
        for f in fronts:
            crowd.update(crowding(pop, f))

        def tourn():
            a, b = rng.sample(range(len(pop)), 2)
            return pop[min((a, b), key=lambda i: (rank[i], -crowd[i]))][0]

        children = []
        for _ in range(min(pop_size, ev.left)):
            p1, p2 = tourn(), tourn()
            child = {n: (p1[n] if rng.random() < 0.5 else p2[n]) for n in ws.SPACE}
            children.append(evaluate_new(mutate(child, rng)))
        merged = pop + children
        fronts = nondominated_sort(merged)
        nxt = []
        for f in fronts:
            if len(nxt) + len(f) <= pop_size:
                nxt += f
            else:
                cd = crowding(merged, f)
                nxt += sorted(f, key=lambda i: -cd[i])[:pop_size - len(nxt)]
                break
        pop = [merged[i] for i in nxt]
    return ev


METHODS = {"random": run_random, "nsga": run_nsga}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--method", choices=list(METHODS), nargs="+", default=list(METHODS))
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--budget", type=int, default=40)
    a = ap.parse_args(argv)
    st = ws.Stack(live=False)
    true_hv = ws.exhaustive(st)["hv"]
    out = {}
    for meth in a.method:
        for s in a.seeds:
            t0 = time.monotonic()
            ev = METHODS[meth](st, a.budget, s)
            r = {"hv": ev.hv(), "hv_frac": ev.hv() / true_hv, "hv_pref": ev.hv(pref=True),
                 "n_feasible": len(ev.feasible_points()), "seconds": round(time.monotonic() - t0, 2)}
            out[f"{meth}_{s}"] = r
            print(f"[{meth}] seed {s}: budget {a.budget}, {r['n_feasible']} feasible, HV {r['hv']:.3f} "
                  f"({100 * r['hv_frac']:.1f} % of the true front {true_hv:.3f}), HV(pref) {r['hv_pref']:.3f}")
    (run_dir("week13") / "baselines.json").write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
