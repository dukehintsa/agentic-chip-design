# Week 13 - Cross-stack DTCO with a hierarchical multi-agent system

Step-by-step instructions, expected output and exercises: `docs/tutorials/week13.md`
(course site: *Lab 13 - Hierarchical multi-agent DTCO*). Lecture: `docs/lectures/week13.md`.

```bash
bash labs/week13/run_all.sh                 # quick: 1 seed, 2 rounds (LLM-bound, ~5-15 min)
bash labs/week13/run_all.sh --full          # 3 seeds x 3 rounds + baselines (~20-60 min)
python labs/week13/w13_agents.py --seed 1   # one campaign, live log
python labs/week13/w13_agents.py --mode skeleton --seed 1   # same skeleton, no LLM (seconds)
python labs/week13/w13_baselines.py         # random search and NSGA-II-style, 3 seeds
```

| file | role |
|---|---|
| `w13_stack.py` | knob space; device (W2 nanosheet via W7 `dtco`), implementation (W8 `synthesize_and_time`) and system (W7 array model) layers; Pareto, hypervolume; exhaustive grid |
| `data/landscape.json` | frozen device tables + synthesis points so baselines/tests run without EDA tools (`--landscape` rebuilds, `--check` re-verifies live) |
| `w13_contracts.py` | typed JSON message contracts (WORK_ORDER, shortlists, RELEASE_REQUEST) and the validator |
| `w13_agents.py` | planner, device / implementation / release agents, code-verified aggregation, DesignMemory, L3 governance with scripted human, injected fault |
| `w13_baselines.py` | random search and NSGA-II-style search at equal budget |
| `w13_experiment.py` | multi-seed comparison (`--quick`, `--full`, `--no-llm`) |
| `w13_memory_demo.py` | 11,475 trials in DesignMemory: insert cost, Pareto query cost, context size, retrieval |
| `w13_plots.py` | figures into `docs/assets/week13/` |

Outputs: `runs/week13/` (per-campaign `memory.sqlite`, `audit.jsonl`, `traces/`, `result.json`).
