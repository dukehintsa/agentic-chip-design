#!/usr/bin/env python3
"""Week 13 - design memory at scale: thousands of trials, a small context, retrieval.

Loads the whole 11,475-point grid (every point evaluated through the same stack the agents use) into a
DesignMemory SQLite file and measures what matters when a campaign runs for thousands of iterations:

  1. insert cost: DesignMemory.add_trial commits per row; a batched transaction is far cheaper
  2. DesignMemory.pareto is O(n^2) in the worst case (pairwise checks); a sort-based 2-D front (w13_stack.pareto_2d) is O(n log n)
  3. context size: the full history vs DesignMemory.summary vs this lab's compact_summary, in characters
  4. retrieval: the k nearest past trials to a query point (what an agent sees instead of everything)

    python labs/week13/w13_memory_demo.py            # ~20-60 s (SQLite on the course filesystem)
"""
from __future__ import annotations

import json
import random
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import w13_agents as wa  # noqa: E402
import w13_stack as ws  # noqa: E402
from acd.eda import run_dir  # noqa: E402
from acd.memory import DesignMemory  # noqa: E402

TASK = wa.TASK


def main() -> int:
    out = run_dir("week13", "memory_demo")
    db = out / "memory_all.sqlite"
    for p in out.glob("memory_*.sqlite"):
        p.unlink()
    st = ws.Stack(live=False)
    pts = ws.all_points()
    random.Random(0).shuffle(pts)                 # "campaign order"
    rows = [(k, st.system_point(k)) for k in pts]
    res = {"n_total": len(rows)}

    # 1. inserts: per-row commit (the DesignMemory API) vs one transaction
    m1 = DesignMemory(out / "memory_percommit.sqlite")
    t0 = time.monotonic()
    for k, m in rows[:300]:
        m1.add_trial(TASK, k, m, "ok" if m["feasible"] else "infeasible", "grid")
    res["insert_per_commit_ms"] = 1e3 * (time.monotonic() - t0) / 300
    mem = DesignMemory(db)
    t0 = time.monotonic()
    with mem.db:                                  # one transaction for all rows
        mem.db.executemany("INSERT INTO trials(ts,task,agent,params,metrics,status) VALUES(?,?,?,?,?,?)",
                           [(time.time(), TASK, "grid", json.dumps(k), json.dumps(m),
                             "ok" if m["feasible"] else "infeasible") for k, m in rows])
    res["insert_batched_ms"] = 1e3 * (time.monotonic() - t0) / len(rows)
    res["db_bytes"] = db.stat().st_size
    print(f"[insert] DesignMemory.add_trial (commit per row): {res['insert_per_commit_ms']:.2f} ms/trial; "
          f"batched transaction: {res['insert_batched_ms']:.3f} ms/trial; {len(rows)} trials = "
          f"{res['db_bytes'] / 1e6:.1f} MB")

    # 2. Pareto: O(n^2) DesignMemory.pareto vs O(n log n) sort-based front, on growing prefixes
    scal = []
    for n in (250, 500, 1000, 2000, len(rows)):
        sub = DesignMemory(out / f"memory_{n}.sqlite")
        with sub.db:
            sub.db.executemany("INSERT INTO trials(ts,task,agent,params,metrics,status) VALUES(?,?,?,?,?,?)",
                               [(0.0, TASK, "grid", json.dumps(k), json.dumps(m),
                                 "ok" if m["feasible"] else "infeasible") for k, m in rows[:n]])
        t0 = time.monotonic()
        feas = [(t["metrics"]["gops"], t["metrics"]["tops_w"]) for t in sub.trials(TASK, "ok")]
        t_load = time.monotonic() - t0
        t0 = time.monotonic()
        fast = ws.pareto_2d(feas)
        t_fast = time.monotonic() - t0 + t_load
        t0 = time.monotonic()
        slow = sub.pareto(TASK, wa.OBJ)
        t_slow = time.monotonic() - t0
        same = sorted((t["metrics"]["gops"], t["metrics"]["tops_w"]) for t in slow) == sorted(fast)
        scal.append({"n": n, "n_feasible": len(feas), "front": len(fast), "t_pareto_s": t_slow,
                     "t_fast_s": t_fast, "same_front": same})
        print(f"[pareto] n={n:6d} ({len(feas)} feasible): DesignMemory.pareto "
              f"{t_slow:.2f} s, sort-based {t_fast:.3f} s "
              f"(incl. SQL load), {len(fast)} front points, identical: {same}")
    res["pareto_scaling"] = scal

    # 3. context size
    full = "\n".join(json.dumps({"params": k, "metrics": {x: m[x] for x in ("gops", "tops_w", "feasible")}})
                     for k, m in rows)
    s1 = mem.summary(TASK, last=8)
    s2 = wa.compact_summary(mem)
    res["context_chars"] = {"full_history": len(full), "DesignMemory.summary": len(s1), "compact_summary": len(s2)}
    print(f"[context] full history {len(full):,} chars (~{len(full) // 4:,} tokens) vs DesignMemory.summary "
          f"{len(s1):,} chars vs compact_summary {len(s2):,} chars (~{len(s2) // 4} tokens)")
    print("[context] compact_summary:\n" + "\n".join("    " + ln for ln in s2.splitlines()))

    # 4. retrieval
    q = {"t_si": 6.0, "phi_m": 4.5, "vdd": 0.6}
    t0 = time.monotonic()
    near = wa.similar_trials(mem, TASK, q, k=3)
    res["retrieval_s"] = time.monotonic() - t0
    res["retrieval"] = [{**t["params"], "gops": t["metrics"]["gops"], "tops_w": t["metrics"]["tops_w"]} for t in near]
    print(f"[retrieve] 3 nearest trials to {q} in {res['retrieval_s']:.2f} s (linear scan of {len(rows)}):")
    for t in near:
        print(f"    #{t['id']}: {t['params']} -> {t['metrics']['gops']:.1f} GOPS, {t['metrics']['tops_w']:.3f} TOPS/W")
    (out / "memory_demo.json").write_text(json.dumps(res, indent=1))
    ok = all(r["same_front"] in (True, None) for r in scal)
    print(f"[check] {'PASS' if ok else 'FAIL'}: both Pareto implementations agree")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
