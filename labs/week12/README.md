# Week 12 - Agentic synthesis, STA & physical closure

Step-by-step instructions, expected output and exercises: `docs/tutorials/week12.md`
(on the course site: *Lab 12 - PPA closure agent*).

```bash
bash labs/week12/run_all.sh            # quick: one seed of each method and demo
bash labs/week12/run_all.sh --full     # 3 seeds + landscape + full DRC/LVS signoff
python labs/week12/closure_agent.py --seed 1        # one agent episode
python labs/week12/baselines.py --method bo --seed 1
python labs/week12/diagnose_demo.py --seeds 1 2 3
python labs/week12/hack_demo.py --seeds 1
```

| file | role |
|---|---|
| `ppa.py` | knob space, fast (synth+STA) and slow (PnR to global route) fidelities, result cache, `SignoffEvaluator`, `full_signoff` |
| `closure_agent.py` | tools + ReAct agent (local LLM), episode budget/history, rule-based `diagnose_record` |
| `baselines.py` | random search and GP-EI Bayesian optimisation at the same budget |
| `experiment.py` | multi-seed comparison, `best_so_far.png` |
| `diagnose_demo.py` | labelled failing PnR cases; LLM vs rule-based classification |
| `hack_demo.py` | reward hacking (relaxed SDC, removed logic, forged flag) vs the evaluator |
| `rtl/` | `mac8_booth.v`, `mac8_p2.v` (2-stage pipeline), `mac8_trunc.v` (the "hack") |
| `tb/tb_mac8_lat.v` | lock-step equivalence-modulo-latency testbench against `labs/common/rtl/mac8.v` |

Outputs go to `runs/week12/`; figures to `docs/assets/week12/`.
