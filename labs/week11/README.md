# Lab 11 - Spec -> RTL self-debugging agent, graded by hidden oracles

Full instructions: `docs/tutorials/week11.md` (course site: Tutorials -> Lab 11).

```bash
bash labs/week11/run_all.sh --oracle-only   # ~1 min, no LLM: hidden testbenches + formal vs references/mutants
bash labs/week11/run_all.sh                 # --quick (default): 3 tasks, ~10 min, needs the local LLM (127.0.0.1:8080)
bash labs/week11/run_all.sh --smoke         # counter4 only, ~6 LLM calls (used for the offline check)
bash labs/week11/run_all.sh --full          # pass@k experiment, 6 tasks, hours on a shared server, resumable; writes docs/assets/week11/*.png
```

| path | what |
|---|---|
| `specs/*.md` | the natural-language specs: the ONLY thing the model sees |
| `hidden/tb_*.v`, `hidden/*_ref.v` | hidden self-checking testbenches and reference RTL (mac8 reuses `labs/week04/`) |
| `tasks.py` | task table: ports, waveform-excerpt signals, mutants |
| `rtlagent.py` | tools `write_rtl` / `lint` / `simulate` / `formal_check`, single-shot, repair loop, ReAct agent, pass@k |
| `tbgen.py` | LLM-written testbenches scored against the hidden oracle (self-grading experiment) |
| `triage.py` | bonus: bug localization on the Week 4 mac8 mutants, with a heuristic baseline |
| `run_lab.py` | runs everything, writes `runs/week11/<mode>/` (results.md, summary.json, traces) |

Tools: Icarus Verilog >= 10 (`-g2012`), Yosys >= 0.38, Python 3 + matplotlib, a local
OpenAI-compatible LLM server (see `docs/offline-agents.md`). No internet access is needed.
