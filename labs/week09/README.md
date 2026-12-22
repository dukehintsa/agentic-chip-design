# Week 9 lab: agentic device design and error-bounded compact-model extraction

Full instructions: `docs/tutorials/week09.md` (course site: *Tutorials -> Lab 9*).

```bash
bash labs/week09/run_all.sh            # needs the local LLM (127.0.0.1:8080); outputs in runs/week09/
bash labs/week09/run_all.sh --no-llm   # baselines + scripted BO-tool control, ~3 min
python labs/week09/w9_design_agent.py --replay --llm-only   # rebuild design tables/figure from saved traces
```

| File | What it does |
|------|--------------|
| `w9_device.py` | fast GAA nanosheet model (scale length + confinement + injection velocity -> Week 3 VS equations); Week 2 model as high fidelity |
| `w9_calibrate.py` | fits the 9 knobs of the fast model to 14 Week-2 runs, reports hold-out error (`--update` rewrites `data/calibration.json`) |
| `w9_bo.py` | hand-written GP-BO: scikit-learn GPs, constrained expected improvement, kriging-believer batches; random search |
| `w9_agentkit.py` | `WindowedLLM` (small prompts, fixed seed), `ScriptedLLM` (fake LLM for tests), helpers |
| `w9_design_agent.py` | part (a): random vs GP-BO vs scripted BO-tool loop vs LLM agent with `simulate_device` / `get_history` / `fit_surrogate_and_suggest` |
| `w9_extract.py` | part (b): error-bounded VS extraction: Week 3 fit vs rule ladder vs LLM agent on three datasets |
| `data/` | calibration constants, copies of the Week 2 nanosheet and Week 3 SKY130 Id-Vg (used if `runs/` is empty) |
