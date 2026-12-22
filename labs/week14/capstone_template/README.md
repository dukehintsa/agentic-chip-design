# Capstone template

Copy this directory into your project repository and replace the parts marked below.
Walkthrough: `docs/tutorials/week14.md`, Part D. Requirements and rubric: `docs/capstone.md`.

| file | replace with |
|---|---|
| `spec.json` | your objective, constraints, knobs, budgets and autonomy level |
| `cap_tools.py` | your tools (>= 2 abstraction layers). Keep the pattern: every tool writes its numeric result to `evidence.jsonl` itself |
| `cap_policy.py` | your governance: level, budgets, which tools are sign-off tools, who approves |
| `cap_baseline.py` | a non-LLM baseline (random search / BO / scripted) that calls the SAME tools with the SAME budget |
| `cap_agent.py` | your agent (prompt rules, tool subset, step budget) |
| `cap_report.py` | extend the report; it must keep reading numbers only from `evidence.jsonl` |

```bash
python run_capstone.py --quick --no-llm        # baseline only, no LLM needed
python run_capstone.py --quick                 # 1 seed, agent + baseline
python run_capstone.py --seeds 1 2 3 4 5       # what the capstone requires
bash ../../../setup/offline_run.sh python run_capstone.py --quick   # the offline demo
```
