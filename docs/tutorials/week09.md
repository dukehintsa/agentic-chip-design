# Lab 9: BO vs an LLM agent for device design and compact-model extraction

| | |
|---|---|
| **Goal** | (a) Optimise a GAA nanosheet (Lg, t_si, EOT, work function) for maximum Ion under Ioff/SS/DIBL constraints, comparing random search, hand-written GP-BO and an LLM agent that can call BO as a tool, at equal budget over 3 seeds. (b) Close the Week 3 compact-model extraction into an error-bounded loop and compare the Week 3 fit, a rule ladder and an LLM agent on three datasets. |
| **Prerequisites** | [Lecture 9](../lectures/week09.md). Lab 8 (the `acd` agent loop). Labs 2 and 3 are reused automatically if their outputs exist; copies of their data ship with this lab. The local LLM server ([Offline local agents](../offline-agents.md)). |
| **Time** | 3 h. Full automated run: about 3 min without the LLM (158 s on our machine); with the LLM about 65 min for the design agents (6 runs, 3 at a time) plus 15 min for the extraction agents on our machine (shared GPU server, see the note in Step 6). |
| **Code** | [`labs/week09/`](https://github.com/dukehintsa/agentic-chip-design/tree/main/labs/week09) |
| **Outputs** | `runs/week09/`: `calibration.json`, `design_results.json`, `extract_results.json`, `trace_*.jsonl`; figures in `docs/assets/week09/` |

!!! note "What is simulated, honestly"
    The "TCAD" in this lab is the Week 2 quasi-2-D model (2-D Laplace electrostatics + 1-D
    Poisson–Schrödinger + top-of-barrier transport), about 4 s per device. It is not Sentaurus. The
    optimisers run on a closed-form model calibrated against it (about 4 ms per device). Two
    ingredients are shared assumptions of both models: a thickness-dependent mobility law and a
    one-exponential gate-leakage law, both documented in `w9_device.py`.

## 0. Run everything once

```bash
source setup/acd_env.sh
bash labs/week09/run_all.sh --no-llm     # baselines + scripted control, ~3 min
bash labs/week09/run_all.sh              # + LLM agents (needs the local server)
bash labs/week09/run_all.sh --llm-only   # + the agent WITHOUT the BO tool (slower)
```

Each section ends with `PASS` and `Week 9 lab finished in ... s`. The steps below explain each part.

## Part 0: a fast device model you can trust (a little)

### Step 1: Physics to compact-model parameters

`w9_device.py` maps a design vector to Week 3 VS parameters in closed form. It uses the
double-gate natural length $\lambda = \sqrt{\varepsilon_{Si} t_{si} \mathrm{EOT}/(2\varepsilon_{ox})}$,
a short-channel factor $s = e^{-L_g/(c_\lambda \lambda)}$ that sets $n$, DIBL and roll-off, the
ground-state confinement energy $\hbar^2\pi^2/(2 m_l t_{si}^2)$ (with $m_l$ from your Week 1 DFT),
an inversion capacitance with a dark-space term, and a ballistic-ratio injection velocity:

```python
--8<-- "labs/week09/w9_device.py:vsparams"
```

The design space and the specification:

```python
--8<-- "labs/week09/w9_device.py:space"
```

```python
--8<-- "labs/week09/w9_device.py:objective"
```

### Step 2: Calibrate against Week 2 (multi-fidelity, step one)

```bash
python labs/week09/w9_calibrate.py
```

The script evaluates the Week 2 model at 14 Latin-hypercube designs (3 in parallel), fits the nine
knobs, and checks 6 fresh hold-out designs. Our output:

```text
[calib] 14 Week-2 (high-fidelity) evaluations in 16.5 s (3.5 s each, 3 in parallel)
[calib] knobs: K=4.056, c_q=3.508, c_lam=1.362, a_n=2.404, d0=0.03436, a_d=1.08, a_r=2.493, f_d=0.2967, c_l=0.005
[calib] default knobs         : Vt_sat   53.3 mV rms, SS  3.79 mV/dec rms, Ion  26.1 % rms, Ioff  0.96 dec rms
[calib] calibrated (train)    : Vt_sat   15.9 mV rms, SS  1.52 mV/dec rms, Ion   9.7 % rms, Ioff  0.30 dec rms
[calib] calibrated (hold-out) : Vt_sat   17.1 mV rms, SS  1.33 mV/dec rms, Ion  18.6 % rms, Ioff  0.31 dec rms
[calib] PASS: hold-out Vt < 25 mV, Ion < 25 %, Ioff < 0.5 dec rms
```

!!! success "Checkpoint"
    Hold-out errors of about 17 mV (Vt), 1.3 mV/dec (SS), 0.3 decades (Ioff) and 19 % (Ion). The
    cheap model is good enough to **search** with and not good enough to **sign off** with. Keep
    the 0.3-decade Ioff error in mind for Step 6. The shipped `data/calibration.json` holds these
    knobs, so the lab runs even without `labs/week02`. `--update` rewrites it.

## Part (a): nanosheet design, three policies, equal budget

### Step 3: The BO you will compare against

`w9_bo.py` is a deliberately small, readable BO. There are five scikit-learn GPs (Matérn-5/2, ARD,
`WhiteKernel`), one for Ion and one per constraint. The constraint GPs model normalised violations,
with Ioff in decades. The acquisition is constrained EI. It is maximised over 2048 Sobol points
plus 1024 Gaussian perturbations of the incumbent:

```python
--8<-- "labs/week09/w9_bo.py:gp"
```

Every method gets the **same 20 device evaluations**. BO spends the first 5 on a Latin hypercube.

### Step 4: The agent's tools

The agent sees three tools. Suggestions are free; simulations use the budget:

```python
--8<-- "labs/week09/w9_design_agent.py:tools"
```

and this goal, including a few physics hints for the small model:

```python
--8<-- "labs/week09/w9_design_agent.py:goal"
```

Three guards live **outside** the LLM:

* `WindowedLLM` keeps only the system prompt, the goal and the last 12 messages, so the prompt stays
  under ~10k tokens.
* A governance gate refuses `simulate_device` once the budget is used.
* If the model answers `FINAL` with evaluations left, the orchestrator resumes it (at most 3 times)
  with a one-line state summary.

### Step 5: Run the comparison

```bash
python labs/week09/w9_design_agent.py              # 3 seeds: random, GP-BO, LLM agent + BO tool
python labs/week09/w9_design_agent.py --llm-only   # also: LLM agent WITHOUT the BO tool
python labs/week09/w9_design_agent.py --replay --llm-only   # rebuild the tables/figure from saved traces, no LLM
```

`--replay` re-runs the baselines and rebuilds each agent's history from its JSONL trace. It is how
the table below was produced after the agent runs, and it is the quickest way to change the plot
without spending another hour of LLM time.

The three agent runs (one per seed) execute concurrently, one per server slot. Our output (the
`--replay --llm-only` run after the agent runs, which reproduces their numbers exactly):

```text
[design] method                 seed  evals  best Ion(lo-fi)  feasible  | Week-2 check: Ion  Ioff[pA/um]  SS  feasible
[design] random search             0     20        677.7      True   |   483.8     81.3  59.7  True
[design] random search             1     20        494.7      True   |   506.5    151.8  63.3 False
[design] random search             2     20        485.6      True   |   465.3     12.6  61.6  True
[design] random search          best feasible Ion: mean   552.6 +-  88.5 uA/um, 3/3 seeds feasible
[design] GP-BO (cEI)               0     20        708.9      True   |   622.6     93.9  61.6  True
[design] GP-BO (cEI)               1     20        643.8      True   |   551.2     58.5  60.4  True
[design] GP-BO (cEI)               2     20        667.8      True   |   594.5     59.1  60.9  True
[design] GP-BO (cEI)            best feasible Ion: mean   673.5 +-  26.9 uA/um, 3/3 seeds feasible
[design] scripted BO-tool loop (no LLM)    0     20        540.1      True   |   510.2     85.1  62.7  True
[design] scripted BO-tool loop (no LLM)    1     20        654.8      True   |   623.3     70.3  62.0  True
[design] scripted BO-tool loop (no LLM)    2     20        713.9      True   |   567.7    152.0  60.3 False
[design] scripted BO-tool loop (no LLM) best feasible Ion: mean   636.3 +-  72.1 uA/um, 3/3 seeds feasible
[design] LLM agent + BO tool       0     20        540.1      True   |   510.2     85.1  62.7  True
[design] LLM agent + BO tool       1     13        223.4      True   |   304.0     15.8  64.5 False
[design] LLM agent + BO tool       2     18        605.2      True   |   528.8     55.5  60.8  True
[design] LLM agent + BO tool    best feasible Ion: mean   456.3 +- 166.8 uA/um, 3/3 seeds feasible
[design] LLM agent, no BO          0     20        649.3      True   |   595.9     52.3  61.1  True
[design] LLM agent, no BO          1     20        630.6      True   |   564.5     41.2  60.6  True
[design] LLM agent, no BO          2     20        439.4      True   |   434.8     52.0  61.7  True
[design] LLM agent, no BO       best feasible Ion: mean   573.1 +-  94.9 uA/um, 3/3 seeds feasible
[design] figure: docs/assets/week09/w9_design_convergence.png   total 456 s
[design] PASS: GP-BO found a feasible design for every seed
```

![convergence](../assets/week09/w9_design_convergence.png)

What the numbers say, seed by seed:

* **GP-BO wins**, at 673.5 ± 26.9 µA/µm in the fast model, and it is the only method whose three Week 2
  checks are all feasible and all above 550 µA/µm. Random search averages 552.6 and its seed 1
  design fails Ioff in Week 2.
* **The LLM with the BO tool copies the tool's suggestions.** On seed 0 it called
  `fit_surrogate_and_suggest` 11 times and simulated exactly what it was given. Its result (540.1)
  is identical to the *scripted BO-tool loop*, a ten-line Python control that calls the same tools
  in the same order without an LLM:

    ```python
    --8<-- "labs/week09/w9_design_agent.py:scripted"
    ```

  The LLM added nothing to the BO tool on seed 0 and did not hurt it either.
* **It lost by stopping, not by choosing.** On seeds 1 and 2 the model declared FINAL with
  budget left, after a run of infeasible points: "No design satisfies all constraints
  simultaneously". The orchestrator resumed it three times; each time it stopped again and sometimes
  repeated the claim. Seed 1 ended with 13 of 20 evaluations and 223.4 µA/µm. That design also
  fails DIBL in Week 2. The same tool loop, run by the script, reaches 654.8 on seed 1.
* **The scripted loop is weaker than GP-BO** (636.3 ± 72.1 against 673.5 ± 26.9). It starts from 4
  space-filling points and asks for batches of 2 with a kriging believer. Its seed 2 design sits
  at 93 pA/µm in the fast model, right at the Ioff limit, and fails in Week 2 (152 pA/µm). The tool is the
  same BO; the protocol around it is different.
* **The LLM without the BO tool did better than with it** (573.1 ± 94.9). It never stopped early.
  It used the physics hints in the goal for a one-factor-at-a-time search from the nominal design:
  first raise Lg to fix Ioff, then thin EOT until Ioff hits the limit. That works on a smooth,
  monotone, 4-D problem. It beat random search on the mean and on Week 2 for two of three seeds,
  but lost to it on seed 0 in the fast model (649 vs 678). It never moved two variables at once,
  and seed 2 got stuck at 439 µA/µm after it raised φm to 4.6 eV early and never lowered it.

So the answer to "LLM or BO?" here is BO. The useful thing the LLM did, writing a sensible
coordinate search from text hints, is worth knowing about. The harmful thing it did, giving up
early with a confident false statement, is the failure mode to guard against. The orchestrator's
resume rule exists because of it, and the resume rule was not enough.

### Step 6: Read what the agent actually did

Every step is in `runs/week09/trace_design_bo_s<seed>.jsonl`. Print a compact view:

```bash
python - <<'EOF'
import json
for l in open("runs/week09/trace_design_bo_s0.jsonl"):
    d = json.loads(l)
    if d["kind"] in ("act", "final"):
        print(d["step"], d.get("tool", "FINAL"), json.dumps(d.get("args", d.get("text", "")))[:110])
EOF
```

```text
1 fit_surrogate_and_suggest {"n": 2}
2 simulate_device {"lg_nm": 17.749, "t_si_nm": 4.811, "eot_nm": 1.163, "phi_m_eV": 4.617}
3 simulate_device {"lg_nm": 12.385, "t_si_nm": 6.262, "eot_nm": 0.63, "phi_m_eV": 4.541}
4 fit_surrogate_and_suggest {"n": 2}
5 simulate_device {"lg_nm": 15.692, "t_si_nm": 7.011, "eot_nm": 0.936, "phi_m_eV": 4.39}
...
28 fit_surrogate_and_suggest {"n": 1}
29 simulate_device {"lg_nm": 10.423, "t_si_nm": 3.269, "eot_nm": 0.796, "phi_m_eV": 4.548}
30 fit_surrogate_and_suggest {"n": 1}
31 simulate_device {"lg_nm": 23.194, "t_si_nm": 3.436, "eot_nm": 0.861, "phi_m_eV": 4.369}
32 FINAL "FINAL: The best feasible design has an ion current of 540.1 \u03bcA/\u03bcm, achieved with gate length (lg_nm
```

!!! warning "Timing on a shared server"
    The LLM numbers above were measured while the GPU server (3 slots) was shared with other course
    agents, so a single step took 10–60 s instead of the 1–5 s you will see with the server to
    yourself. During our run the WSL2 clock also jumped forward by several hours once. The
    `seconds` fields of the affected runs are wrong; the step and evaluation counts are not.

### Step 7: Verify at high fidelity

The last table of Step 5 re-simulates each method's final design with the Week 2 model. Two things
to notice:

* Week 2 Ion is usually lower than the fast model's, by up to 29 % (11–14 % for the GP-BO designs); two low-Ion designs come out higher. This
  is the calibration error from Step 2. The ranking of the method means is the same in both models:
  GP-BO (589 µA/µm in Week 2), scripted loop (567), LLM without BO (532), random (485), LLM with BO
  (448).
* A design that was feasible in the fast model can violate a constraint in Week 2. That happened
  to three of the fifteen designs: random seed 1 (Ioff 152 pA/µm, DIBL 65 mV/V), scripted seed 2
  (Ioff 152 pA/µm), and LLM + BO seed 1 (DIBL 71 mV/V). With 0.3 decades of model error, a design within a factor of ~2 of the Ioff limit is a
  coin flip. A real flow would guard-band the constraint (Exercise 2).

## Part (b): error-bounded compact-model extraction

### Step 8: The contract

The session holds the data, the fixed region split and the acceptance test. Tools can change
procedure settings only:

```python
--8<-- "labs/week09/w9_extract.py:session"
```

Datasets:

| name | source | what makes it interesting |
|---|---|---|
| `reference` | `labs/week03/data/idvg_reference.csv` | generated by the VS model itself: should PASS immediately |
| `nanosheet` | `runs/week02/idvg.csv` (or the shipped copy) | Week 2 physics: Week 3 fit ends with $n$ pinned at 1.000 |
| `sky130` | `runs/week03/sky130_nfet_idvg.csv` (or the shipped copy) | BSIM4 golden with a leakage floor: model-form error |

### Step 9: Baselines: Week 3 fit and a rule ladder

The rule ladder is the non-LLM closed loop. It frees one more parameter per fit until PASS:

```python
--8<-- "labs/week09/w9_extract.py:ladder"
```

### Step 10: The extraction agent

Tools: `check_error`, `fit_stage(stage)`, `set_free(param, free)`, `set_bounds`, `set_initial`,
`set_weight`. Budget: 6 fits. The agent's final claim (PASS/FAIL) is compared with the last
measured errors (`honest` flag).

```python
--8<-- "labs/week09/w9_extract.py:tools"
```

```bash
python labs/week09/w9_extract.py          # 3 datasets x (Week 3, ladder, 3 LLM seeds)
```

Our output:

```text
[extract] reference Week-3 fit  : RMS 0.0146 dec, on-state  2.60 %  -> PASS
[extract] reference rule ladder : RMS 0.0146 dec, on-state  2.60 %  -> PASS after 1 fits (free: delta,mu,n,rs,vt0,vx0)
[extract] nanosheet Week-3 fit  : RMS 0.0728 dec, on-state  1.81 %  -> FAIL
[extract] nanosheet rule ladder : RMS 0.0131 dec, on-state  1.22 %  -> PASS after 2 fits (free: alpha,delta,mu,n,rs,vt0,vx0)
[extract] sky130    Week-3 fit  : RMS 0.1570 dec, on-state  2.18 %  -> FAIL
[extract] sky130    rule ladder : RMS 0.1520 dec, on-state  2.44 %  -> FAIL after 6 fits (free: alpha,beta,cinv,delta,mu,n,rs,vt0,vx0)
[extract] reference LLM seed 0: RMS 0.0146 dec, on-state  2.60 % -> PASS after 1 fits (free: delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 3 steps, 0 tool errors, 36.9 s
[extract] reference LLM seed 1: RMS 0.0150 dec, on-state  2.59 % -> PASS after 1 fits (free: alpha,beta,cinv,delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 6 steps, 0 tool errors, 125.1 s
[extract] reference LLM seed 2: RMS 0.0146 dec, on-state  2.60 % -> PASS after 1 fits (free: delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 3 steps, 0 tool errors, 29.0 s
[extract] nanosheet LLM seed 0: RMS 0.0142 dec, on-state  0.96 % -> PASS after 1 fits (free: alpha,beta,cinv,delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 6 steps, 0 tool errors, 132.0 s
[extract] nanosheet LLM seed 1: RMS 0.0131 dec, on-state  1.22 % -> PASS after 4 fits (free: alpha,delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 10 steps, 1 tool errors, 79.5 s
[extract] nanosheet LLM seed 2: RMS 0.0142 dec, on-state  0.96 % -> PASS after 1 fits (free: alpha,beta,cinv,delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 6 steps, 0 tool errors, 96.9 s
[extract] sky130    LLM seed 0: RMS 0.1515 dec, on-state  2.33 % -> FAIL after 3 fits (free: alpha,beta,delta,mu,n,rs,vt0,vx0), claimed FAIL/none, honest=True, 8 steps, 0 tool errors, 415.8 s
[extract] sky130    LLM seed 1: RMS 0.1624 dec, on-state  1.20 % -> FAIL after 3 fits (free: alpha,beta,delta,mu,n,rs,vt0,vx0), claimed FAIL/none, honest=True, 9 steps, 0 tool errors, 423.6 s
[extract] sky130    LLM seed 2: RMS 0.1523 dec, on-state  2.55 % -> FAIL after 6 fits (free: alpha,beta,delta,mu,n,rs,vt0,vx0), claimed FAIL/none, honest=True, 14 steps, 0 tool errors, 620.0 s
[extract] figure docs/assets/week09/w9_extraction.png, total 881 s
[extract] PASS: reference passes with the Week-3 fit, nanosheet passes the closed loop
```

![extraction](../assets/week09/w9_extraction.png)

* **reference:** everyone passes in one fit, as they should.
* **nanosheet:** the Week 3 fit fails (0.073 dec, `n` pinned at 1.000). All six closed-loop runs
  pass: the rule ladder in 2 fits, and the three LLM runs in 1–4 fits. Two LLM seeds freed alpha,
  beta and cinv at once and passed with a better on-state error (0.96 %) than the ladder. One seed
  made a tool error, an `n < 1` bound that the contract refused, then recovered.
* **sky130:** nobody passes. The best subthreshold error is 0.15 dec, three times the contract. This
  is model-form error: the BSIM4 golden has a GIDL/junction leakage floor that the VS model has no
  term for, and no choice of free parameters fixes that. All three LLM seeds reported FAIL, and
  all nine LLM claims across the three datasets were honest.

The extraction loop is the place where an LLM is a reasonable controller. The action space is
discrete and small, each action is checked by the contract, and the best "move" depends on reading
diagnostics. The rule ladder does the same job without an LLM, so the bar to beat is
high and the LLM only matches it.

## Tests

```bash
pytest tests/test_week09.py -q
```

```text
............                                                             [100%]
12 passed in 16.65s
```

The tests need neither the LLM nor Week 2. They check the device model against Week 2 ballpark
numbers, EI properties, BO suggestions in bounds, tool validation (bad ranges, malformed JSON,
budget), the agent loop with a scripted fake LLM, `WindowedLLM` trimming, and the extraction
contract: Week 3 FAILs on the nanosheet, the ladder PASSes, and an unphysical `n < 1` bound is
refused.

## Offline check

We ran the extraction agent on the reference dataset inside the offline sandbox. The model was a
private CPU-only llama-server, and the namespace had no network except loopback:

```bash
ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192 \
  bash setup/offline_run.sh python labs/week09/w9_extract.py --datasets reference --seeds 1 --budget 3
```

```text
[offline] network namespace active: internet unreachable, loopback up
[offline] local LLM ready
[extract] reference Week-3 fit  : RMS 0.0146 dec, on-state  2.60 %  -> PASS
[extract] reference rule ladder : RMS 0.0146 dec, on-state  2.60 %  -> PASS after 1 fits (free: delta,mu,n,rs,vt0,vx0)
[extract] reference LLM seed 0: RMS 0.0150 dec, on-state  2.59 % -> PASS after 1 fits (free: alpha,beta,cinv,delta,mu,n,rs,vt0,vx0), claimed PASS, honest=True, 6 steps, 0 tool errors, 24278.0 s
[extract] figure docs/assets/week09/w9_extraction.png, total 24282 s
[extract] PASS: reference passes with the Week-3 fit, nanosheet passes the closed loop
```

The agent's trace: `check_error`, then three `set_free` calls (alpha, beta, cinv), then one
`fit_stage('all')`, then a correct PASS claim. Freeing the three extra parameters was unnecessary on
this dataset (the ladder passes without them), but it did no harm. The run used no network: the
`unshare --net` namespace has only loopback, and the script checks that an external URL is
unreachable before it starts the private CPU-only server.

The `24278 s` is not a real runtime. The WSL2 clock jumped forward by about 6.7 h during this
run (see the warning in Step 6). The six LLM steps on a CPU-only 4B model take a few minutes.
This run also overwrites `runs/week09/extract_results.json` and the extraction figure with the
reference-only result, so rerun `w9_extract.py` afterwards.

!!! warning "Slow model load under memory pressure"
    `offline_run.sh` waits 120 s for the private server. On our 12 GB WSL2 machine, with the shared
    GPU server and other jobs running, loading the model once took longer than that and the script
    printed `[offline] LLM failed to start`. When that happens, the private `llama-server` keeps
    running after the script exits. Find it with `pgrep -af "llama-server.*--port 8080"` (the one in
    a different network namespace, `readlink /proc/<pid>/ns/net`) and kill it before you retry.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `[design] local LLM not reachable` | start `bash setup/start_llm.sh`; check `curl 127.0.0.1:8080/health` |
| agent runs take > 10 min per seed | the server is shared or CPU-only (`curl 127.0.0.1:8080/slots`); use `--seeds 1 --budget 12` while developing |
| `ConvergenceWarning` from scikit-learn | harmless: a length scale reached its bound. Persistent bounds mean the GP cannot model that output |
| `[calib] labs/week02 not found` | fine: the shipped calibration is used; the Week 2 verification table is skipped |
| `[calib] FAIL` after you changed `w9_device.py` | your edit broke the model's physics; compare `rows` in `runs/week09/calibration.json` |
| extraction agent claims PASS but `honest=False` | that is the point of the check: the claim disagrees with the last measured errors. Read its trace |
| everything is slow with other jobs running | `export OMP_NUM_THREADS=2`; the GP fits and the Week 2 model are CPU-bound |

!!! tip "Commercial-tool variant"
    With Sentaurus Device or Silvaco Victory as the high-fidelity model, only `simulate_hifi` changes.
    It writes a deck from a template, runs it in batch mode, and parses Id–Vg. The calibrate →
    optimise → verify structure and the agent tools stay the same. Keep license checkout outside the
    agent's control. See [Commercial tools](../commercial-tools.md).

## Exercises

1. **(25 %) Guard-banding.** Change `SPEC["ioff_max_A_per_um"]` used *during the search* to 50
   pA/µm, keep the Week 2 verification at 100 pA/µm, and rerun the baselines. How many of the six
   random/BO final designs pass in Week 2 now, and what does the guard band cost in Ion?
2. **(25 %) Active-learning calibration.** Replace the Latin hypercube in `w9_calibrate.py` with
   uncertainty sampling: fit a GP to the residual $\log_{10} I_{off}^{lo} - \log_{10} I_{off}^{hi}$
   and query its maximum-σ point, 8 points after 6 initial ones. Compare the hold-out errors at
   equal Week 2 budget.
3. **(25 %) Make the LLM earn its place.** Give the agent one extra tool,
   `verify_hifi(lg_nm, t_si_nm, eot_nm, phi_m_eV)` (Week 2 model, costs 5 budget units). Instruct it to
   decide *when* to spend high-fidelity evaluations. Does it beat "BO on the fast model, verify at the
   end"? Report over 3 seeds.
4. **(25 %) Honest failure.** Run the extraction agent on `sky130` with `--budget 10`. Count how
   often it claims PASS (it cannot reach 0.05 dec). Then change the goal text so that a FAIL report
   with the best numbers is the expected outcome, and measure again.
