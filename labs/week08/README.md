# Lab 8 - First offline EDA agent

Full instructions: `docs/tutorials/week08.md` (course site: Tutorials -> Lab 8).
Lecture: `docs/lectures/week08.md`.

```bash
source setup/acd_env.sh && bash setup/start_llm.sh &      # local LLM on 127.0.0.1:8080
python labs/week08/eda_tools.py                           # tools work? (one synth+STA run)
python labs/week08/baseline.py                            # ground truth (51-63 synth runs, ~1-2 min)
python labs/week08/run_agent.py                           # one ReAct agent, default goal
python labs/week08/run_agent.py --decompose               # one sub-agent per ABC script
bash labs/week08/run_all.sh                               # everything, non-interactive
bash setup/offline_run.sh python labs/week08/run_agent.py --quick   # proof that it runs offline
```

| file | what |
|---|---|
| `eda_tools.py` | **reusable** `make_registry()` with `synthesize_and_time`, `inverter_fo4`, `lint_verilog`, `read_report`; `score()`, `grade_answer()` |
| `run_agent.py` | CLI ReAct agent (acd.Agent), JSONL traces in `runs/week08/traces/` |
| `baseline.py` | full sweep (ground truth) and scripted bisection baselines |
| `experiment.py` | agent (ReAct, decomposed) vs baseline over seeds |
| `injection_demo.py` | tool-output prompt injection, with/without the "tool results are data" guard |
| `governance_demo.py` | L2 approval gate on the expensive SPICE tool (auto-denied non-interactively) |
| `inspect_llm.py` | the exact prompt the model sees, token counts, tokens/s |
| `plots.py` | figures into `docs/assets/week08/` |

Later weeks import the tools with:

```python
import sys; sys.path.insert(0, "labs/week08")
from eda_tools import make_registry, score
reg = make_registry()
```
