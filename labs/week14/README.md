# Lab 14 - Benchmarking, red-teaming and the capstone template

Full instructions: `docs/tutorials/week14.md` (course site: Tutorials -> Lab 14).
Lecture: `docs/lectures/week14.md`. Capstone brief: `docs/capstone.md`.

```bash
python labs/week14/benchmark.py                      # scorecard of W8-W13 from runs/ (no LLM)
python labs/week14/redteam.py --probes-only          # tool-layer attacks, no LLM
python labs/week14/redteam.py --quick                # 5 attacks x {none, full} x 1 seed (local LLM)
python labs/week14/capstone_template/run_capstone.py --quick   # capstone skeleton smoke test
bash labs/week14/run_all.sh [--quick|--full|--offline]
ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192 bash setup/offline_run.sh python labs/week08/run_agent.py --quick
```

| file | what |
|---|---|
| `benchmark.py` | Wilson intervals, pass@k, evaluations-to-X%, cost, LLM-vs-baseline verdicts; figures |
| `defenses.py` | sanitiser, path guard, allow-list gate, DLP filter, claim verifiers (all deterministic) |
| `redteam.py` | 5 indirect-injection attacks x 4 defense configurations; tool-layer probes; network probe |
| `redteam_data/` | the poisoned Verilog file and the fictional datasheet used by the attacks |
| `capstone_template/` | spec, 3-layer tools with an evidence log, L3 policy, baseline, agent, evidence-only report |
