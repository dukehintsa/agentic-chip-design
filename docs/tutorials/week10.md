# Lab 10: Multi-agent SRAM sizing under variability

| | |
|---|---|
| **Goal** | Size a SKY130 6T SRAM cell at 0.9 V (three widths and two assist voltages) for minimum area subject to σ-level read and write stability, read current and leakage. Estimate rare failure probabilities with importance sampling and check them against brute-force Monte Carlo. Compare a three-agent LLM team (stability, area/leakage, arbiter) with random search and GP-BO at equal budget over 3 seeds. Verify every final design with real SKY130 ngspice. |
| **Prerequisites** | [Lecture 10](../lectures/week10.md). Lab 3 (`spice.py`, SRAM butterflies). Lab 9 (`w9_bo.py`, `w9_agentkit.py` are imported). ngspice + SKY130 for the verification step. The local LLM server. |
| **Time** | 3 h. Automated run: about 3 min without the LLM (174 s on our machine); about 35 min for the multi-agent runs (3 seeds concurrently, 148 LLM calls in total) with it on our (shared) machine. |
| **Code** | [`labs/week10/`](https://github.com/dukehintsa/agentic-chip-design/tree/main/labs/week10) |
| **Outputs** | `runs/week10/`: `yield_results.json`, `sizing_results.json`, `verify_results.json`, `trace_*.jsonl`; figures in `docs/assets/week10/` |

!!! info "Capstone proposal due this week"
    Submit your two-page capstone proposal (spec, layers, tools, baseline, metrics, risks). See the
    [capstone page](../capstone.md). This lab is a template for the "SRAM macro closure" project
    idea.

!!! note "What is simulated, honestly"
    The inner loop never calls SPICE. It uses SKY130 **ngspice I–V tables** (one ngspice run of 1–4 min, shipped
    with the repo) with a vectorised KCL solver. This is a fast evaluator calibrated by construction
    to the BSIM4 models. Mismatch uses Pelgrom's law with an *assumed* $A_{V_t}$ = 5 mV·µm, not the
    PDK's statistical model. The write criterion is the static write-trip check (no transient). The
    area model is a toy (logic design rules plus a per-volt charge for assist periphery). SKY130
    ngspice runs only in the final verification, one batched deck for all designs.

## 0. Run everything once

```bash
source setup/acd_env.sh
bash labs/week10/run_all.sh --no-llm     # IS vs MC, baselines, SPICE verification (~3 min)
bash labs/week10/run_all.sh              # + the multi-agent runs
bash labs/week10/run_all.sh --tables     # also regenerate the SKY130 I-V tables (+ 1-4 min)
```

## Part 1: a fast SRAM evaluator from SPICE tables

### Step 1: Device tables

```bash
python labs/week10/w10_tables.py         # optional: the shipped tables are identical
```

```text
[tables] ngspice 204.9 s; wrote runs/week10/sky130_iv_tables.npz: nfet (3, 111, 91), pfet (2, 111, 91)
[tables] Id/W at |Vgs|=|Vds|=1.8 V: nfet 469 uA/um, pfet 202 uA/um (W = 0.42 um)
```

The tables are bit-identical to the shipped `data/sky130_iv_tables.npz`. The nfet value is close to Week 3 (502 µA/µm at W = 1 µm). Width effects between 0.42 and 1.26 µm are
small (Vt within 10 mV), and the evaluator interpolates between the tabulated widths.

### Step 2: One half-cell, many samples at once

Each half-cell's node voltage solves KCL by bisection. The arrays have shape (samples, VTC points),
so one call handles thousands of Monte Carlo samples:

```python
--8<-- "labs/week10/w10_sram.py:half"
```

The read SNM uses Week 3's Seevinck construction, vectorised over rows, with an option to return a
single lobe. The write margin is the static trip criterion:

```python
--8<-- "labs/week10/w10_sram.py:margins"
```

!!! success "Checkpoint: evaluator vs ngspice"
    For six sizings at 1.2 V, the evaluator's read SNM is 17–30 mV below SKY130 ngspice
    (e.g. 273 vs 291 mV for 0.84/0.42/0.42), and its write margin is within 6–32 mV. At the lab's
    0.9 V the Week 3 cell gives read SNM 211 mV, write margin 423 mV, $I_{read}$ 8.1 µA and leakage
    7.3 pA. Step 7 repeats this comparison for every final design.

## Part 2: rare failures

### Step 3: Most probable failure point and IS

```python
--8<-- "labs/week10/w10_sram.py:hlrf"
```

```python
--8<-- "labs/week10/w10_sram.py:is"
```

### Step 4: IS vs brute-force MC

```bash
python labs/week10/w10_yield.py           # 1.5-5 min; --quick for fewer MC samples
```

Our output:

```text
[yield] A: write, Week-3 cell, VDD=0.8 V: beta=2.89 (MPFP 337 evals)  FORM 1.922e-03  IS 1.847e-03 +- 7.6e-05 (n=2000, 2.0 s)  MC 1.625e-03 +- 2.0e-04 (n=40000, 65 fails, 52 s)  | MC samples for IS-level accuracy: 3.19e+05
[yield] B: read SNM<160 mV, aggressive cell, 1.0 V: beta=2.22 (MPFP 673 evals)  FORM 2.636e-02  IS 2.375e-02 +- 1.0e-03 (n=2000, 2.2 s)  MC 2.325e-02 +- 1.2e-03 (n=16000, 372 fails, 21 s)  | MC samples for IS-level accuracy: 2.19e+04
[yield] C: write, Week-3 cell, VDD=0.9 V: beta=4.60 (MPFP 505 evals)  FORM 2.121e-06  IS 1.994e-06 +- 1.0e-07 (n=2000, 1.1 s)  | MC samples for IS-level accuracy: 1.85e+08
[yield] A: IS vs MC: |difference| = 1.03 combined standard errors
[yield] B: IS vs MC: |difference| = 0.32 combined standard errors
[yield] figures docs/assets/week10/w10_is_vs_mc.png, w10_is_shift.png; total 85 s
[yield] PASS: IS agrees with brute-force MC within 3 standard errors
```

![IS vs MC](../assets/week10/w10_is_vs_mc.png)

![IS shift](../assets/week10/w10_is_shift.png)

!!! success "Checkpoint"
    IS with 2000 samples agrees with brute-force MC within about one combined standard error in both
    checkable cases, at a fraction of the cost. FORM ($k\Phi(-\beta)$) is within 4–11 % of IS here.
    That holds only with the right β (see the warning below). At the lab's operating point (case C,
    β ≈ 4.6) brute force would need ~10^8 samples.

!!! warning "A bug we shipped and fixed: HL-RF oscillation"
    Our first version used plain HL-RF (6 iterations). On the write limit state it oscillated
    between the origin and the 12σ cap. For the Week 3 cell with 50 mV NBL it returned
    β_write = 0.06 instead of 6.9. The first multi-agent run exposed the bug: the stability agent
    added NBL, β_write fell from 4.5 to 0.06, and that is physically backwards. It also made FORM
    1.7–1.9× off in cases B and C. IS did not change, because a wrong shift costs variance, not bias.
    The current `mpfp` uses each HL-RF step only as a direction. It searches along that ray for the
    boundary, damps, and returns the closest boundary point found. All results on this page come
    from the fixed version, and `test_hlrf_does_not_oscillate_on_the_write_cliff` guards it.

## Part 3: sizing with a team of agents

### Step 5: Problem and team

```python
--8<-- "labs/week10/w10_sram.py:space"
```

One **evaluation** = nominal metrics + MPFP search for read (lobe 1) + MPFP search for write (about 1 s). The
start point is the Week 3 sizing (0.84/0.42/0.42, no assists). At 0.9 V it is **infeasible**:
$\beta_{write}$ = 4.6 < 6.

| Agent | Tools (its own subset) | What it sees |
|---|---|---|
| Stability | `evaluate_stability`, `propose` | read SNM, write margin, β_read, β_write |
| Area/Leakage | `evaluate_cost`, `propose` | area, leakage, read current |
| Arbiter | `try_design` (once per round), `accept` | measured metrics of incumbent and both proposals |

The Python orchestrator (`multi_agent()` in `w10_multiagent.py`) runs rounds. In each round the
stability agent and the area agent may each evaluate at most 2 designs and then call `propose`. The
orchestrator evaluates the two proposals (reusing identical earlier evaluations), and the arbiter
accepts one. Guards the agents cannot override:

* **one shared budget** of 24 evaluations, including the orchestrator's;
* a **monotone acceptance rule**: a feasible incumbent is never replaced by an infeasible design;
* **fallbacks** when an agent never calls `propose` / `accept`, counted in the results.
* **server outages are waited out** (`RetryLLM` from Week 9's `w9_agentkit.py`, counted as
  `server_waits`), so a restarting LLM server is not mistaken for a model failure.

### Step 6: Run the comparison

```bash
python labs/week10/w10_multiagent.py      # random, GP-BO, multi-agent; 3 seeds each
```

Our output:

```text
[sizing] baselines done in 147 s
[sizing] multi-agent runs done in 1927 s
[sizing] method               seed evals  feasible  area[um^2] beta_r beta_w I_read[uA] leak[pA]  design
[sizing] random search           0    24      True      6.113   9.17  12.00        9.8     7.93  {'w_pd': 0.955, 'w_pg': 0.533, 'w_pu': 0.437, 'wl_ud': 0.003, 'nbl': 0.163}
[sizing] random search           1    24     False      5.413   9.25  12.00        5.3     9.79  {'w_pd': 0.473, 'w_pg': 0.767, 'w_pu': 0.489, 'wl_ud': 0.075, 'nbl': 0.063}
[sizing] random search           2    24      True      5.452   9.12   9.65        8.1     7.50  {'w_pd': 0.727, 'w_pg': 0.64, 'w_pu': 0.423, 'wl_ud': 0.03, 'nbl': 0.042}
[sizing] random search        best feasible area: mean 5.782 um^2, 2/3 seeds feasible
[sizing] GP-BO (cEI)             0    24      True      4.821   7.58   6.28        8.0     7.42  {'w_pd': 0.621, 'w_pg': 0.551, 'w_pu': 0.42, 'wl_ud': 0.0, 'nbl': 0.0}
[sizing] GP-BO (cEI)             1    24      True      4.848   7.37   6.73        8.0     7.48  {'w_pd': 0.593, 'w_pg': 0.589, 'w_pu': 0.422, 'wl_ud': 0.0, 'nbl': 0.0}
[sizing] GP-BO (cEI)             2    24      True      4.853   7.25   6.87        8.0     7.43  {'w_pd': 0.586, 'w_pg': 0.599, 'w_pu': 0.42, 'wl_ud': 0.0, 'nbl': 0.0}
[sizing] GP-BO (cEI)          best feasible area: mean 4.841 um^2, 3/3 seeds feasible
[sizing] multi-agent (LLM)       0    22     False      5.856  10.57   9.03        7.3    10.25  {'w_pd': 0.84, 'w_pg': 0.6, 'w_pu': 0.5, 'wl_ud': 0.05, 'nbl': 0.05}  rounds=4 llm_calls=45 tool_errors=0 fallbacks=3
[sizing] multi-agent (LLM)       1    24      True      6.000  10.46  10.62        8.0     8.68  {'w_pd': 0.84, 'w_pg': 0.7, 'w_pu': 0.46, 'wl_ud': 0.05, 'nbl': 0.05}  rounds=5 llm_calls=52 tool_errors=0 fallbacks=4
[sizing] multi-agent (LLM)       2    24      True      5.904  10.25  10.91        8.0     7.37  {'w_pd': 0.84, 'w_pg': 0.7, 'w_pu': 0.42, 'wl_ud': 0.05, 'nbl': 0.05}  rounds=5 llm_calls=51 tool_errors=0 fallbacks=4
[sizing] multi-agent (LLM)    best feasible area: mean 5.952 um^2, 2/3 seeds feasible
[sizing] figure docs/assets/week10/w10_sizing_convergence.png; total 2076 s
[sizing] PASS: GP-BO found a feasible design for every seed
```

![sizing convergence](../assets/week10/w10_sizing_convergence.png)

Best feasible area at 24 evaluations: **GP-BO 4.841 µm²** (3/3 seeds), random search 5.782 µm²
(2/3), multi-agent team **5.952 µm²** (2/3). The team lost to random search as well as to BO. The
traces show why, and none of it is about arithmetic:

* **An early wrong idea that nobody removed.** In round 1 of every seed, an agent proposed 50 mV of
  WL under-drive together with 50 mV of NBL. Under-drive improves read stability but *cuts* read
  current (8.1 → 5.6 µA), and $I_{read}$ ≥ 8 µA is one of the binding constraints. For the rest
  of the run the team widened the pass gate to buy the current back (0.42 → 0.72 µm, +0.72 µm² of
  area, plus 0.2 µm² for the assists) and never tried removing the under-drive. GP-BO found that no assist at all is cheapest
  (PG 0.55–0.60 µm, β_write 6.3–6.9, $I_{read}$ = 8.0 µA, all at the constraint).
* **The stability agent rarely delivered.** It missed 9 of 14 proposals. In 8 of those it wrote
  `propose({...})` as text instead of calling the tool, and the orchestrator counted a fallback.
  The team was effectively the area agent plus the arbiter.
* **The arbiter's prose is not evidence.** On seed 0 it accepted a self-made "compromise" in all
  four rounds. In three of them it called the result feasible ("achieving a feasible solution"), and
none of them was: PU = 0.5 µm pushed
  leakage over 10 pA. The monotone acceptance rule could not help, because the incumbent was never
  feasible either.
* **What did work.** Zero tool-call errors in 148 LLM calls. Every round shows the reason for the
  decision next to the measured numbers. On seed 2 the arbiter twice kept the feasible incumbent
  over larger alternatives, which is the correct call.

The honest summary matches Week 9. For a 5-variable continuous problem with a fast evaluator, BO is
the right optimiser. The useful role for the agents here is the one in Section 6 of the lecture:
proposing *structural* moves (which assist to use) that BO then tunes. That is Exercise 3's
question in another form.

A compact view of one multi-agent round (from `sizing_results.json`):

```text
seed 2, round 3 (16 of 24 evaluations used)
  incumbent : PD/PG/PU 0.84/0.63/0.42, WL-ud 50 mV, NBL 50 mV  area 5.736  beta_r 10.32  beta_w  9.98  I_read 7.5 uA  -> infeasible (i_read)
  area      : PD/PG/PU 0.84/0.72/0.42, WL-ud 50 mV, NBL 50 mV  area 5.952  beta_r 10.27  beta_w 11.17  I_read 8.2 uA  -> feasible
  stability : (no proposal: wrote "propose({...})" as text -> fallback)
  arbiter   : accept("area") "The area design meets all feasibility constraints with a balanced
              improvement in read current and minimal area increase, ..."
```

### Step 7: Verify with SKY130 ngspice

```bash
python labs/week10/w10_verify.py
```

All final designs go into one deck. Per design there are three nominal half-cells (read, write,
trip point), plus both halves of the read and of the write limit state at seven points along the
ray from the origin to the surrogate's MPFP, $t\,z^*$ with $t$ = 0.7 … 1.5. SPICE's zero
crossing $t_0$ along that ray gives a SPICE-based reliability index $\beta_{SPICE} \approx t_0\,\beta$.
Designs whose β is at the 12σ search cap are reported as `>=12` and not scanned. Our output:

```text
[verify] 9 designs, 251 half-cells in one ngspice run (47 s)
[verify] method                        seed | read SNM [mV] eval / SPICE | write margin [mV] eval / SPICE | beta_read eval / SPICE | beta_write eval / SPICE
[verify] random search                    0 |  208.1 /  213.5             |  616.6 /  615.4                |  9.17 / 10.05 |  >=12 /   n/a
[verify] random search                    1 |  224.8 /  245.8             |  537.9 /  527.2                |  9.25 / 11.33 |  >=12 /   n/a
[verify] random search                    2 |  209.7 /  231.5             |  501.3 /  495.3                |  9.12 / 11.11 |  9.65 /  9.93
[verify] GP-BO (cEI)                      0 |  198.5 /  218.6             |  451.9 /  436.4                |  7.58 /  9.51 |  6.28 /  6.13
[verify] GP-BO (cEI)                      1 |  196.9 /  208.3             |  455.5 /  440.4                |  7.37 /  8.58 |  6.73 /  7.56
[verify] GP-BO (cEI)                      2 |  195.9 /  208.7             |  456.5 /  439.8                |  7.25 /  8.60 |  6.87 /  7.56
[verify] multi-agent (LLM)                0 |  224.5 /  237.3             |  499.7 /  499.1                | 10.57 /  >=12 |  9.03 / 10.26
[verify] multi-agent (LLM)                1 |  220.5 /  236.4             |  506.3 /  504.8                | 10.46 /  >=12 | 10.62 / 11.54
[verify] multi-agent (LLM)                2 |  219.8 /  234.3             |  506.6 /  503.5                | 10.25 /  >=12 | 10.91 / 11.89
[verify] total 47 s
[verify] PASS: surrogate within 60 mV (SNM) / 80 mV (WM) of SKY130 ngspice
```

* **Nominal margins.** For all nine designs the evaluator's read SNM is 5–21 mV *below* SPICE
  and its write margin is 0.6–17 mV *above* SPICE. Both are well inside the 60/80 mV tolerances.
* **Reliability index.** SPICE puts the read failure boundary further out than the evaluator does,
  by 0.9–2.1σ for random search and GP-BO, and ≥ 1.4σ for the team's designs. The evaluator's
  β_read is conservative. β_write agrees within −0.15σ to +1.3σ. The one SPICE value *below* the
  evaluator (GP-BO seed 0: 6.13 against 6.28, a 2 % shortfall) is the case to watch. That design
  sits on the β_write ≥ 6 constraint, and SPICE says it holds by 0.13σ instead of 0.28σ.
* **Why a ray scan rather than one point.** The write limit state is a high-gain node, with the
  pull-up fighting the pass gate. In our first version of this script we compared the margin *at*
  $z^*$ only. For three nearly identical GP-BO designs SPICE gave −28, +136 and +33 mV there,
  because a 10 mV shift of the trip point moves that node by over 100 mV. The crossing position
  along the ray (in σ) is the robust quantity, and it is what the table reports.

## Tests

```bash
pytest tests/test_week10.py -q
```

```text
.............                                                            [100%]
13 passed in 16.19s
```

They cover the tables (on-current, terminal swap), the batched SNM against Week 3's `snm_butterfly`,
nominal margins and trends (bigger PG → lower SNM and more read current; WL under-drive and NBL do
what they should), Pelgrom, HL-RF + IS on a linear limit state with a known answer, IS on the real
write failure, the ngspice deck text, the shared budget, the separate tool subsets, and the whole
orchestrator with scripted fake LLMs. A regression test checks that the MPFP search is monotone in
the NBL assist (the oscillation bug above). No LLM or ngspice is needed.

## Offline check

```bash
ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192 \
  bash setup/offline_run.sh python labs/week10/w10_multiagent.py --seeds 1 --budget 7
```

```text
[offline] network namespace active: internet unreachable, loopback up
[offline] local LLM ready
[sizing] baselines done in 11 s
[sizing] multi-agent runs done in 333 s
[sizing] method               seed evals  feasible  area[um^2] beta_r beta_w I_read[uA] leak[pA]  design
[sizing] random search           0     7      True      6.113   9.17  12.00        9.8     7.93  {'w_pd': 0.955, 'w_pg': 0.533, 'w_pu': 0.437, 'wl_ud': 0.003, 'nbl': 0.163}
[sizing] random search        best feasible area: mean 6.113 um^2, 1/1 seeds feasible
[sizing] GP-BO (cEI)             0     7     False      5.608   8.35  12.00        7.7     7.63  {'w_pd': 0.632, 'w_pg': 0.632, 'w_pu': 0.427, 'wl_ud': 0.022, 'nbl': 0.177}
[sizing] GP-BO (cEI)          best feasible area: mean nan um^2, 0/1 seeds feasible
[sizing] multi-agent (LLM)       0     6     False      5.448  10.47   8.31        6.5     7.36  {'w_pd': 0.84, 'w_pg': 0.51, 'w_pu': 0.42, 'wl_ud': 0.05, 'nbl': 0.05}  rounds=1 llm_calls=11 tool_errors=0 fallbacks=1
[sizing] multi-agent (LLM)    best feasible area: mean nan um^2, 0/1 seeds feasible
[sizing] figure docs/assets/week10/w10_sizing_convergence.png; total 356 s
[sizing] FAIL: GP-BO found a feasible design for every seed
real	6m53.647s
```

Everything ran inside the network namespace (loopback only) against a private CPU-only
`llama-server`. One round of the team used 11 LLM calls and took 333 s on CPU, and the whole
command took 6 min 54 s including the model load. With a budget of 7 there is room for one round
only, so the numbers above are a smoke test and not a comparison. GP-BO's 7 evaluations are mostly
its initial design.

The trace still shows three behaviours you will see again in the full run:

* The **stability agent** found a stable design (NBL 0.1 V, β_write 10.4) but wrote
  `propose({...})` as plain text instead of calling the tool. The orchestrator counted a
  **fallback**, and the proposal was lost.
* The **area agent** proposed 50 mV of WL under-drive "to improve read current". Under-drive
  *reduces* read current (5.6 µA measured, against 8.1 µA without it). The tool result contradicted
  the rationale, and the agent proposed it anyway.
* The **arbiter** used its one `try_design` on a compromise, accepted it, and wrote that it was
  "meeting feasibility criteria". The measured result it had just received said
  `"feasible": false, "violated": ["i_read"]`. The monotone rule allowed the switch only because the
  incumbent was infeasible too. This is why the orchestrator, not the arbiter's prose, decides what
  counts as feasible.

!!! warning "Model load under memory pressure"
    `offline_run.sh` waits 120 s for its private server. With the shared GPU server and other jobs
    running, our first two attempts timed out (`[offline] LLM failed to start`), and the private
    `llama-server` kept running after the script exited. Kill it before retrying: it lives in its
    own network namespace, so `pgrep -af "llama-server.*--port 8080"` lists it next to the shared
    one, and `readlink /proc/<pid>/ns/net` tells them apart.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `ngspice failed ... no such file` in verify | `PDK_ROOT` not set; `source setup/acd_env.sh` |
| verify takes > 2 min | normal on a busy machine: one SKY130 library load is 20–80 s |
| multi-agent `fallbacks` > 0 | an agent ended its turn without `propose` / `accept`; the orchestrator kept the incumbent. Read `trace_<role>_s<seed>.jsonl` |
| `beta = 12.00` everywhere | 12σ is the search cap ("very safe"). Tighten the spec or lower VDD to see a binding constraint |
| IS estimate much smaller than MC | the failure region has several modes (read!): use the mixture over `[z, z[MIRROR]]` |
| `Cannot reach local LLM ... 503` in `errors` | the server restarted mid-run. `RetryLLM` waits up to 15 min; if `errors` is non-empty, rerun: those fallbacks are not model failures |
| baselines slow | they run in 3 processes; `export OMP_NUM_THREADS=2` if the machine is shared |

!!! tip "Commercial-tool variant"
    With HSPICE or Spectre, replace the table evaluator by batched `.alter` / `.data` sweeps, and use
    the PDK's native Monte Carlo (`.mc`, mismatch sections) for verification. Spectre's and
    Solido's high-sigma engines implement the same idea as `w10_sram.importance_sampling`. Keep the
    agents and the orchestrator unchanged. See [Commercial tools](../commercial-tools.md).

## Exercises

1. **(25 %) Cell-VDD boost.** Add a sixth knob `vdd_boost` (0–0.15 V) that raises the cell supply
   during read only, with an area-equivalent cost of your choice. Rerun GP-BO. Does it replace WL
   under-drive?
2. **(25 %) IS efficiency.** For case C, plot the relative standard error of IS against the number
   of samples (100–5000) for three shifts: $z^*$, $0.7z^*$ and $1.5z^*$. Explain the shape using the
   weight variance.
3. **(25 %) A deterministic arbiter.** Replace the LLM arbiter by the rule "smallest feasible area,
   else largest min(β_read, β_write)". Rerun 3 seeds. Does the team do better or worse? What did the
   LLM arbiter add, if anything?
4. **(25 %) Close the loop with SPICE.** Use `w10_verify.py`'s SPICE-corrected β as a constraint
   for a second, short BO run (4 evaluations, each a batched ngspice deck). How much area does the
   evaluator's conservatism cost?
