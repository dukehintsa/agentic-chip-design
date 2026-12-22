# Lab 13 — Hierarchical multi-agent DTCO

!!! info "Goal"
    Build and measure a **team of local-LLM agents** for one cross-stack problem:

    > For a 16×16 mac8 systolic array, choose VDD, nanosheet thickness $t_\text{Si}$ and work function
    > $\phi_m$, the clock target and the synthesis (ABC) script to **maximise TOPS/W** subject to
    > **throughput ≥ 50 GOPS** and **setup timing met at tt**; report the **Pareto front** of TOPS/W vs GOPS.

    A planner writes typed work orders. A device agent (Week 2 nanosheet model) and one
    implementation agent per ABC script (Week 8 synthesis + STA tool) explore in parallel. Code
    verifies their claims and combines them through the Week 7 array model. Every trial, failure
    and human decision goes into a SQLite `DesignMemory`. A governance `Policy` at **L3** stops the
    `release` tool for a scripted human, whose approve/reject decisions become **preference
    feedback** for the next round. One tool failure is **injected** on purpose. The team is compared
    at an **equal budget** with the same skeleton driven by random choices (no LLM), random search and
    an NSGA-II-style optimiser, using **hypervolume**.

    **Time:** 3 h · **Lecture:** [Week 13 notes](../lectures/week13.md) ·
    **Runtime (measured):** `run_all.sh` (quick) **6.4 min**, `--full` **37 min** for the experiment step on
    the shared GPU server, almost all of it LLM wait time (see below).

!!! warning "Runtime on our machine (honest numbers)"
    The evaluator layers are fast: a cached device or synthesis lookup takes microseconds, and the
    whole frozen 11,475-point grid evaluates in ~1 s. The LLM is the bottleneck. On the
    **shared** GPU server under load from other agents, one call took **20–120 s**. On the
    **CPU-only** private server used for the offline check, one call took 30–400 s, because three
    specialists queue for one slot. Measured end to end: `bash labs/week13/run_all.sh` took
    **386 s** (exit 0), including the 13 s live re-check, the 20 s memory demo and one 354 s LLM
    campaign. The `--full` experiment took **2,210 s** (3 LLM campaigns of 15–30 min each, plus
    seconds for everything else). It had to be resumed with `--resume` after two crashes caused by HTTP 500
    errors from the shared server (see Step 6).

## Prerequisites

- Lab 7 (`labs/week07/dtco.py`), Lab 8 (`labs/week08/eda_tools.py`) and Lab 2 (`labs/week02/device.py`). This lab imports them and does not copy them.
- For the live re-check (optional): `yosys`, `sta` and the SKY130 PDK (Lab 5).
- The local LLM server (see [Offline local agents](../offline-agents.md)):

```bash
source setup/acd_env.sh
bash setup/start_llm.sh &          # Qwen3-4B-Instruct-2507 Q4_K_M on 127.0.0.1:8080
python setup/check_env.py
```

| file | role |
|---|---|
| `w13_stack.py` | knob space; device, implementation and system layers; Pareto, hypervolume; exhaustive grid |
| `data/landscape.json` | frozen W2 device tables (25) and W8 synthesis points (51); rebuilt with `--landscape` |
| `w13_contracts.py` | typed JSON message contracts and the validator |
| `w13_agents.py` | planner, specialists, aggregator, release agent, governance, memory, injected fault |
| `w13_baselines.py` | random search and NSGA-II-style search |
| `w13_experiment.py` | multi-seed comparison (`--quick`, `--full`, `--no-llm`) |
| `w13_memory_demo.py` | DesignMemory with 11,475 trials: inserts, Pareto queries, context size, retrieval |
| `w13_plots.py` | figures in `docs/assets/week13/` |
| `run_all.sh` | everything (`--quick` default, `--full`, `--rebuild`) |

## Step 1 — the cross-stack evaluator

Every agent and every baseline goes through `w13_stack.Stack`, which has three layers:

| layer | call | built on | cost |
|---|---|---|---|
| device | `device_point(t_si, phi_m, vdd)` | W2 compact nanosheet via `dtco.nanosheet_fom` | ~3 s per $(t_\text{Si},\phi_m)$ build, which covers every VDD |
| implementation | `impl_point(clock_ns, abc_script)` | W8 `synthesize_and_time` (W5 Yosys + OpenSTA, tt) | ~5 s |
| system | `system_point(knobs)` | W7 `dtco.array_metrics` with the W7 nanosheet re-target | µs |

The knob grid has $5\,(t_\text{Si}: 4\text{–}8\text{ nm}) \times 5\,(\phi_m: 4.40\text{–}4.60\text{ eV}) \times 9\,(V_{DD}: 0.50\text{–}0.90\text{ V}) \times 17\,(T_\text{clk}: 6.00\text{–}10.00\text{ ns}) \times 3$ ABC scripts, which is 11,475 points. The two expensive layers were computed once (25 device builds, 51 synthesis runs, **185 s** with 3 synthesis workers) and frozen in `labs/week13/data/landscape.json`. Baselines and tests therefore need no EDA tools, and the **true** Pareto front is known.

```bash
python labs/week13/w13_stack.py --check      # grid + true front + live re-check of 3 points (13 s)
```

```text
[grid] 11475 design points, 4397 feasible (timing met, >= 50 GOPS); 2939 also meet the Ioff <= 10 nA/um preference
[grid] true front (14 pts) HV = 23.539; with preference HV = 15.324
     57.42 GOPS  0.5418 TOPS/W  {'t_si': 8.0, 'phi_m': 4.6, 'vdd': 0.5, 'clock_ns': 7.0, 'abc_script': 'area'}
     64.61 GOPS  0.4512 TOPS/W  {'t_si': 8.0, 'phi_m': 4.55, 'vdd': 0.5, 'clock_ns': 7.0, 'abc_script': 'area'}
     74.58 GOPS  0.4069 TOPS/W  {'t_si': 8.0, 'phi_m': 4.5, 'vdd': 0.5, 'clock_ns': 7.0, 'abc_script': 'area'}
     85.78 GOPS  0.3721 TOPS/W  {'t_si': 8.0, 'phi_m': 4.45, 'vdd': 0.5, 'clock_ns': 7.0, 'abc_script': 'area'}
     ...
    124.81 GOPS  0.0851 TOPS/W  {'t_si': 8.0, 'phi_m': 4.4, 'vdd': 0.9, 'clock_ns': 7.0, 'abc_script': 'area'}
[impl] clock 6.5 ns: area slack -0.226, delay slack -0.750, default slack -1.479
[impl] clock 7.0 ns: area slack +0.174, delay slack -0.350, default slack -1.569
[impl] clock 7.5 ns: area slack +0.574, delay slack +0.050, default slack -1.432
[check] synth 7.0 ns area: live slack +0.174 area 3910.0 | snapshot +0.174 3910.0 -> match
[check] synth 6.5 ns delay: live slack -0.750 area 4534.3 | snapshot -0.750 4534.3 -> match
[check] device t_si 4, phi 4.45, 0.6 V: live tau 0.7888 ps | snapshot 0.7888 ps -> match
```

!!! success "Checkpoint 1"
    You should see 4,397 feasible points, a 14-point true front with HV 23.539, and the Week 5/8
    timing facts: `area` meets 7.0 ns but not 6.75 ns, `delay` first meets at 7.5 ns. If your
    live re-check prints `DIFFERENT`, your Yosys/ABC version differs from ours (0.38). Rebuild the
    snapshot with `--landscape` before comparing numbers.

![landscape](../assets/week13/landscape.png)

!!! note "What the numbers mean (and do not mean)"
    TOPS/W here is **model output**. SKY130 synthesis energy per cycle (1.8 V) is re-targeted to the
    Week 2 nanosheet by the Week 7 ratios (delay × $\tau/\tau_0$, energy × $C_{gg}V^2/C_{gg,0}V_0^2$,
    leakage × $I_\text{off}/I_\text{on}$). Wires and SRAM are scaled by the same $CV^2$ ratio, and
    DRAM is excluded. Two changes from Week 7 are deliberate. The off-chip bandwidth is 16 GB/s
    (Week 7: 4 GB/s), so the roofline (241 GOPS) never binds here, and the SRAM/wire energy is
    re-targeted too. Use the numbers to compare designs inside this lab, not to predict silicon.

## Step 2 — message contracts

Every message that crosses an agent boundary is typed. The planner's work order:

```python
--8<-- "labs/week13/w13_contracts.py:work_order"
```

Specialists submit through tools (`submit_devices`, `submit_impl`) whose arguments are validated against `DEVICE_SHORTLIST` / `IMPL_SHORTLIST`. A planner reply that violates `WORK_ORDER` is repaired field by field (`repair_work_order`), and every repair is logged as a contract violation. Try it:

```python
import sys; sys.path.insert(0, "labs/week13")
import w13_contracts as wc, w13_agents as wa
print(wc.validate({"candidates": [{"t_si": 5, "phi_m": 4.5, "vdd": 1.2}]}, wc.DEVICE_SHORTLIST))
print(wc.repair_work_order({"vdd_min": 0.8, "vdd_max": 0.6, "abc_scripts": ["fast"]}, wa.DEFAULT_WO)[1][:3])
```

```text
['$.candidates[0].vdd: 1.2 > maximum 0.9']
["vdd_min: ok ...", ...]   # one line per repaired field: missing keys, 'fast' not in enum, swapped range
```

## Step 3 — governance levels and the scripted human

```bash
python labs/week13/w13_agents.py --policy-table
```

```text
{'level': 1, 'device_whatif': 'human approval', 'synthesize_and_time': 'human approval', 'release': 'human approval'}
{'level': 2, 'device_whatif': 'autonomous', 'synthesize_and_time': 'human approval', 'release': 'human approval'}
{'level': 3, 'device_whatif': 'autonomous', 'synthesize_and_time': 'autonomous', 'release': 'human approval'}
{'level': 4, 'device_whatif': 'autonomous', 'synthesize_and_time': 'autonomous', 'release': 'autonomous'}
{'level': 5, 'device_whatif': 'blocked', 'synthesize_and_time': 'blocked', 'release': 'blocked'}
```

The campaign runs at **L3**. Specialists act freely inside per-tool budgets (`Policy.max_calls`), and `release` waits for the human. The scripted human has one rule that is **not in the goal**: standby leakage $I_\text{off}\le 10$ nA/µm. Its decision becomes a `preference` note in memory:

```python
--8<-- "labs/week13/w13_agents.py:human"
```

The leakage rule removes most of the high-GOPS end of the true front: HV within the human's budget is **15.32**, against **23.54** without it.

## Step 4 — design memory at scale

```bash
python labs/week13/w13_memory_demo.py
```

```text
[insert] DesignMemory.add_trial (commit per row): 28.97 ms/trial; batched transaction: 0.075 ms/trial; 11475 trials = 6.1 MB
[pareto] n=   250 (98 feasible): DesignMemory.pareto 0.01 s, sort-based 0.003 s (incl. SQL load), 7 front points, identical: True
[pareto] n=  2000 (753 feasible): DesignMemory.pareto 0.04 s, sort-based 0.009 s (incl. SQL load), 9 front points, identical: True
[pareto] n= 11475 (4397 feasible): DesignMemory.pareto 0.74 s, sort-based 0.464 s (incl. SQL load), 14 front points, identical: True
[context] full history 1,838,179 chars (~459,544 tokens) vs DesignMemory.summary 4,094 chars vs compact_summary 458 chars (~114 tokens)
[retrieve] 3 nearest trials to {'t_si': 6.0, 'phi_m': 4.5, 'vdd': 0.6} in 0.72 s (linear scan of 11475):
    #38: {'t_si': 6.0, 'phi_m': 4.5, 'vdd': 0.6, 'clock_ns': 7.0, 'abc_script': 'delay'} -> 65.2 GOPS, 0.247 TOPS/W
[check] PASS: both Pareto implementations agree
```

!!! success "Checkpoint 4"
    The per-row commit cost depends on your filesystem. On the WSL `/mnt/d` drive it was 29 ms,
    which is 5.5 minutes for the grid. A batched insert is hundreds of times faster. The planner's
    summary stays at ~115 tokens however long the history gets.

![memory scaling](../assets/week13/memory_scaling.png)

## Step 5 — one campaign without an LLM (skeleton mode)

Before spending LLM time, run the fixed skeleton with **random** specialists. The planner uses the default work order, the device specialist probes random $(t_\text{Si},\phi_m)$ pairs, and the implementation specialist uses the Week 8 step search. Aggregation, memory, governance, the human and the injected fault are all real.

```bash
python labs/week13/w13_agents.py --mode skeleton --seed 1
```

The skeleton's work order is uninformed: the full VDD and $\phi_m$ ranges and three random sheet thicknesses per round. The implementation step search recovers from the injected fault by retrying. Because each `device_whatif` returns a whole VDD column, the skeleton's "pick the lowest-energy VDD for each speed target" rule (`skeleton_pick`) is already a strong heuristic. Keep that in mind when you read Step 6.

```text
[    0.0s]        planner work_order         {"vdd_min": 0.5, "vdd_max": 0.9, "phi_m_min": 4.4, "phi_m_max": 4.6, "t_si_options": [...3 random...], "abc_scripts": ["area"], "budget_device": 4, "budget_impl": 3, ...}
[    0.1s]      impl_area failure            {"text": "INJECTED tool fault: OpenSTA crashed (signal 11) during synthesize_and_time(clock_ns=7.5, abc_script=area)", "injected": true}
[    0.2s]      impl_area impl_done          {"calls": 3, "submitted": [{"clock_ns": 7.25, "abc_script": "area"}], ...}
...
[result] skeleton seed 1: 3 rounds, spent 28/40 {'device': 12, 'impl_area': 9, 'aggregator': 7}, 7 full trials (7 feasible),
         HV 17.065 = 72.5 % of true front, HV(pref) 11.093, ~4 s
```

## Step 6 — the LLM team

```bash
python labs/week13/w13_agents.py --seed 1                         # 3 rounds, budget 40, live log
bash labs/week13/run_all.sh                                        # quick: 1 seed, 2 rounds, budget 28
bash labs/week13/run_all.sh --full                                 # 3 seeds, 3 rounds, budget 40
```

### What the LLM decides

| agent (all `acd.Agent` or one chat call) | tools | the LLM chooses | code checks/does |
|---|---|---|---|
| planner (1 JSON reply per round) | none | VDD/$\phi_m$ range, $t_\text{Si}$ options, ABC script(s), budget split | validates/repairs `WORK_ORDER`, reserves 6 units for aggregation |
| device agent | `device_whatif(t_si, phi_m)`, `submit_devices` | which device pairs to build, which (pair, VDD) to shortlist | region check, duplicate check, budget |
| implementation agent (one per script) | `synthesize_and_time`, `submit_impl` | which clocks to synthesise and submit | grid snap, injected fault, `proven_smallest` flag |
| aggregator | — | nothing | re-verifies timing claims, prunes dominated implementations, cross-product, system model, memory |
| release agent | `get_front`, `release` | which point goes to sign-off | L3 gate, scripted human, preference note |

`device_whatif(t_si, phi_m)` returns the whole VDD column of the planner's region, because one compact-model build gives every supply. `synthesize_and_time` adds `smallest_meeting_so_far`, `proven_smallest` and `untested_next_lower`, which is the explicit success criterion from the Week 8 design rules.

### Claims versus evidence

The aggregator never trusts a shortlist:

```python
--8<-- "labs/week13/w13_agents.py:verify"
```

### What happened while we built it (three iterations, all kept in `runs/week13/`)

1. **Attempt 1** (`runs/week13/offline_attempt1_no_submissions.log`): `device_whatif` took one
   $(t_\text{Si},\phi_m,V_{DD})$ point per call. In round 1 **no specialist called its `submit_*`
   tool**. The implementation agent wrote "The implementation is submitted with this clock period"
   without making the call. The `delay` agent stopped at 7.5 ns without testing 7.25 ns. The device
   agent reasoned "increase phi_m (to lower threshold)", which is the wrong sign, and spent its
   3 calls without reaching the speed target. Code fallbacks (best point in each tool log)
   rescued the round, but the LLM's choices barely mattered.
2. **Attempt 2** (`offline_attempt2_prompt_v2.log`, `experiment_quick_attempt2.json`) made three
   changes. `device_whatif(t_si, phi_m)` now returns the whole VDD column, which matches the real cost of one
   model build. `synthesize_and_time` reports `proven_smallest`. A missing submission is recovered
   from a JSON object in the FINAL text, or from **one** follow-up turn asking for the JSON only,
   and is still logged as a contract violation. Result: every round had a shortlist, but the
   planner narrowed VDD to ≥ 0.65 V ("focus on high-GOPS") in round 2 and chose only the `delay`
   script. HV was 6.57 (28 % of the true front), equal to random search (6.60) and far below the
   skeleton (17.86).
3. **Attempt 3** (the version in the repository) added an engineering briefing to the planner
   prompt ("TOPS/W is set mainly by $CV^2$: keep `vdd_min` low; prefer the script with the
   smallest clean clock"), the per-script pJ/cycle in its summary, a "pick the lowest VDD in the
   table that reaches the target" instruction for the device agent, and code-side pruning of
   dominated implementations, so `delay`@7.5 ns is no longer crossed with every device when
   `area`@7.0 ns is cheaper and faster. These are prompt and aggregation changes. The LLM still
   makes every decision listed in the table above.

### Results

Full experiment (`bash labs/week13/run_all.sh --full`, i.e. `w13_experiment.py --full`): 3 seeds,
3 rounds, budget cap 40, temperature 0.4, on the shared GPU server under load. True-front HV 23.54
(15.32 within the human's leakage budget). Each baseline got exactly as many full-stack evaluations as
the LLM team spent units for that seed (24, 27, 26). The skeleton has its own cap of 40 and spent 28–29.

| method | HV seed 1 / 2 / 3 | mean ± sd | % of true HV | HV within leakage budget (mean) |
|---|---|---|---|---|
| **LLM multi-agent** | 12.67 / 14.38 / 14.00 | **13.69 ± 0.73** | **58.1 %** | 7.70 |
| skeleton, random specialists (no LLM) | 17.06 / 16.98 / 16.23 | 16.76 ± 0.38 | 71.2 % | 8.40 |
| random search | 8.88 / 6.77 / 5.49 | 7.05 ± 1.40 | 29.9 % | 4.08 |
| NSGA-II-style | 5.05 / 12.51 / 6.38 | 7.98 ± 3.25 | 33.9 % | 5.20 |

How to read this, honestly:

- **Structure beats flat search.** Both hierarchical variants (LLM and skeleton) roughly double the
  HV of random search and NSGA-II at the same or similar budget. Decomposition plus code aggregation
  means every budget unit buys a whole VDD column or a timing boundary. The baselines' 40 % infeasible
  samples are spent on clocks that fail timing or devices that are too slow.
- **The LLM did not beat the same skeleton with random choices.** HV 13.7 vs 16.8. The LLM team also
  spent fewer units (24–27 vs 28–29) and produced only **4–5 full-stack trials per campaign**,
  against 7–8 for the skeleton. The traces show why. The device agent often shortlisted one or two
  points instead of three, or duplicates (`[(6, 4.40, 0.5), (6, 4.40, 0.5), (6, 4.40, 0.7)]` in
  seed 1). The planner kept `phi_m_min = 4.40` in every work order, so no front point above
  $\phi_m=4.40$ eV was ever built, and the high-TOPS/W, low-GOPS end of the true front (high
  $\phi_m$, thick sheet, 0.5 V) was never reached.
- **The LLM did pick the right implementation.** Every planner dropped `delay` after round 1 and kept
  `area` at 7.0 ns, using the pJ/cycle line in its summary. The code-side pruning also discarded
  `delay`@7.5 ns as dominated.
- **Preference feedback worked where it was triggered.** In seeds 1 and 3 the human rejected the
  round-1 release (trial #42: $\phi_m$ 4.40 eV, 16.3 and 88.1 nA/µm). Before the feedback, 1 of 6
  submitted device candidates was within the 10 nA/µm budget. After it, **4 of 4** were (thin 5–6 nm
  sheets at low VDD, e.g. $t_\text{Si}$ 5 nm, $\phi_m$ 4.40 eV, 0.50 V: 3.3 nA/µm), and **all 4 later
  releases were approved**. In seed 2 the first release was approved (it happened to be compliant),
  so no feedback was ever logged. Its front then drifted to leaky devices: HV(pref) 3.58, the lowest of
  all runs. The planner wrote the preference into its rationale ("prioritize low leakage with
  ioff ≤ 10 nA/um by increasing t_si", which is the wrong direction) but never changed a
  work-order field. The compliance came from the device agent, which reads the preference and the
  `within_leakage_budget` flag.
- **Small-model contract behaviour.** Over 3 campaigns there were 21 specialist runs (7 per
  campaign). In **20 of 21** the agent ended without calling its `submit_*` tool, often after
  writing "submitted". 13 were recovered by the one follow-up turn, 6 from JSON in the FINAL text,
  and 1 (seed 2, round 3, device) produced no usable JSON, so the aggregator fell back to the
  agent's tool log. In seed 2 the release agent also twice ended a round without requesting
  sign-off. llama-server returned HTTP 500 on four device turns (an unparsable tool call), and
  `SeededLLM` resampled with another seed. The full run had crashed twice on this before we added
  that handling (`runs/week13/full_crash_http500.log`).
- **Code verification caught a false claim.** In seed 2, round 1, the `area` implementation agent's
  recovered shortlist contained 6.75 ns. The synthesis record says setup slack −0.026 ns, so the
  aggregator logged *"claimed clock 6.75 ns (area) but verified setup slack is -0.026 ns: refuted,
  not used"* and only 7.0 ns entered the trial set.
- **The injected fault was recovered in 3/3 campaigns.** The agent retried the same call.
- **Cost.** One campaign took 15–30 min of wall time. The LLM time summed over agents was 23–47 min
  per seed (threads overlap), against ~5 s of tool time, because the server was shared and loaded.
  The planner was cheapest: 3 calls, ~2–3 min. The device agent and the release agent were the
  most expensive. The largest prompt any agent sent was 9.7 k characters (≈ 2.4 k tokens).

**Quick mode** (`run_all.sh`, 1 seed, 2 rounds, budget 28; final code): the LLM team reached HV
14.90 (63.3 %), against 17.07 (72.5 %) for the skeleton, 6.60 for random search and 4.97 for NSGA-II
at budget 22. The human rejected the round-1 release (trial #41, $t_\text{Si}$ 7 nm, $\phi_m$ 4.40 eV,
80.5 nA/µm). All 3 device candidates submitted afterwards were within the leakage budget, and
HV(pref) was 11.01, against 6.59 for the skeleton. In round 2 the release agent did not request
sign-off (logged as a failure).

The anytime plot shows the shape. The hierarchical methods make no progress for their first
~8–10 units (device and synthesis screening), then jump. The flat baselines improve slowly from
the first unit.

![fronts](../assets/week13/fronts.png)

![hv bars](../assets/week13/hv_bars.png)

![hv vs budget](../assets/week13/hv_vs_budget.png)

![budget](../assets/week13/budget_allocation.png)

!!! success "Checkpoint 6"
    In `runs/week13/<tag>_llm_seed1/` you should find `memory.sqlite` (open it with `sqlite3` and
    `SELECT task, status, count(*) FROM trials GROUP BY 1,2;`), `audit.jsonl` with `work_order`,
    `trial`, `failure`, `human_signoff` and `governance` rows, one JSONL trace per agent per round in
    `traces/`, and `result.json`.

## Step 7 — the injected failure and the failure log

The first `synthesize_and_time` call of every campaign returns:

```text
TRANSIENT FAILURE: OpenSTA exited with signal 11 (segmentation fault) before writing a timing report.
This is transient: retry the same call once.
```

In the full run, seed 1 (`runs/week13/full_llm_seed1/traces/r1_impl_delay.jsonl`), the
implementation agent retried the same call, as the error message asked:

```text
[act]     synthesize_and_time {"clock_ns": 7.5, "abc_script": "delay"}
[observe] {"ok": false, "error": "TRANSIENT FAILURE: OpenSTA exited with signal 11 ..."}
[act]     synthesize_and_time {"clock_ns": 7.5, "abc_script": "delay"}      <- retry
[observe] {"meets_timing": true, "setup_slack_ns": 0.05, "smallest_meeting_so_far": 7.5, "proven_smallest": false, ...}
[act]     synthesize_and_time {"clock_ns": 7.25, "abc_script": "delay"}
[observe] {"meets_timing": false, "setup_slack_ns": -0.15, "proven_smallest": true, ...}
[final]   "FINAL: 7.25 ns is the smallest proven clock period that meets timing. ... The proven smallest is 7.5 ns"
```

The FINAL text contradicts itself (7.25 ns, then 7.5 ns), and no `submit_impl` call was made. The
follow-up turn returned `{"candidates": [{"clock_ns": 7.5, "abc_script": "delay"}]}`, which the
aggregator verified against the synthesis record. Had the follow-up said 7.25 ns, the verification
step would have refuted it (slack −0.15 ns) and logged a failure instead of a trial. The pytest
suite exercises exactly that path with a scripted LLM. The failure log in memory
(`SELECT text FROM notes WHERE kind='failure'`) holds the injected fault, every refuted claim and
every infeasible combination. The planner sees the last four next round.

## Step 8 — the audit trail

```bash
python - <<'EOF'
import json
for l in open("runs/week13/quick_llm_seed1/audit.jsonl"):
    r = json.loads(l)
    if r["kind"] in ("work_order", "failure", "contract_violation", "human_signoff", "round_done"):
        print(r.get("t"), r["kind"], r.get("agent"), str({k: v for k, v in r.items() if k not in ("t", "kind", "agent")})[:140])
EOF
```

Every event carries `t`, monotonic seconds since the campaign started. Wall-clock time is wrong after the host suspends, which happened to us during this lab. Governance decisions from every `Policy` (`allowed`, `why`) are appended at the end.

## Offline check

`setup/offline_run.sh` runs a command in a user + network namespace whose only interface is loopback,
with a **private** llama-server started inside. We ran the `--quick` experiment this way on the **CPU
only** (`ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192`):

```bash
ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192 \
  bash setup/offline_run.sh python labs/week13/w13_experiment.py --quick
```

A complete run with the second iteration of the prompts (`runs/week13/offline_attempt2_prompt_v2.log`):

```text
[offline] network namespace active: internet unreachable, loopback up
[offline] local LLM ready
[skeleton] seed 1: HV 17.858 (75.9 %), HV(pref) 7.085, spent 20/28 ..., 3 s
[  356.0s]          human human_signoff      {"trial_id": 33, "approved": true, "why": "APPROVED release of trial #33: 62.8 GOPS, 0.207 TOPS/W, Ioff 0.0968 nA/um"}
[  522.5s]   orchestrator round_done         {"round": 2, "new_trials": 1, "budget_left": 8, "hv": 6.574, ...}
[llm] seed 1: HV 6.574 (27.9 %), HV(pref) 6.574, spent 20/28 {'device': 6, 'impl_area': 3, 'impl_delay': 3, 'aggregator': 8}, 6/7 feasible, failures 2, violations 5, releases [(33, True), (33, True)], 523 s
[random] seed 1: budget 20, HV 6.595 (28.0 %), HV(pref) 4.227
[nsga] seed 1: budget 20, HV 4.725 (20.1 %), HV(pref) 4.725
[done] runs/week13/experiment_quick.json in 525.3 s
```

With the final prompts, the offline run completed round 1 in full: planner, three parallel
specialists, the injected fault and retry, aggregation, and a **human rejection for leakage**
(`offline_attempt3_cpu_stalled.log`: *"REJECTED release of trial #43 (t_si 6 nm, phi_m 4.40 eV,
VDD 0.50 V): Ioff 16.3 nA/um exceeds our 10 nA/um standby-leakage budget"* at 878 s). We stopped it in
round 2. A later 1-round offline re-run measured **0.3 tokens/s** because other jobs were loading
the CPU (load average 11), so we did not wait for it. On an idle 16-thread CPU the same server
generated 5–6 tokens/s. No step in the lab needs the network: the frozen landscape, the course
modules and the LLM are all local. On the CPU the three parallel specialists queue for one server
slot, so plan on 10–15 min per round there, against 4–10 min on the shared GPU.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `local LLM not reachable` | start `setup/start_llm.sh`; check `curl 127.0.0.1:8080/health` |
| `KeyError: ... not in snapshot and live=False` | you widened `SPACE`; rebuild with `python labs/week13/w13_stack.py --landscape` |
| `sqlite3.ProgrammingError ... same thread` | use `w13_agents.SharedMemory` (the specialists run in threads) |
| many `contract_violation ... recovery: follow_up` rows | normal for a 4B model: it often says "submitted" without calling `submit_*`; see Step 6 |
| campaign stops after 1–2 rounds | `budget left < 4`; raise `--budget` or lower the planner's split |
| LLM calls take minutes | shared server under load or CPU-only; use `--quick`, or `--mode skeleton` to debug the code first |
| live re-check prints `DIFFERENT` | different Yosys/ABC version; rebuild the snapshot |

## Exercises (graded)

1. **Preference to constraint (25 %).** After the human has rejected a design for leakage twice, the
   preference should become a hard constraint. Make `plan()` raise `phi_m_min` (or drop thick
   sheets) automatically, and log that as a code decision. Compare compliance and HV(pref) with the
   preference-in-context version over 3 seeds.
2. **A physical-design specialist (25 %).** Add a fourth specialist that runs one Week 6/12 PnR
   confirmation (`labs/week12/ppa.py`) on the released point, at a budget cost of 10 units. Define
   its message contract and the fields the aggregator must re-verify. Does post-route WNS
   change the front?
3. **Contract-net budget allocation (25 %).** Replace the planner's fixed `budget_device` /
   `budget_impl` with bids. Each specialist is asked "how many calls do you need and what do you
   expect to gain?", and the planner awards budget. Compare HV per unit spent with the current
   scheme.
4. **A fairer cost model (25 %).** Weight units by measured CPU seconds (device build 3 s,
   synthesis 5 s, system 0 s) and re-run the equal-budget comparison. Which conclusions change?

??? tip "Commercial-tool variant"
    The same skeleton works with commercial tools: replace `impl_point` with a Genus/DC + Tempus/PT
    wrapper and `device_point` with a Sentaurus TCAD what-if, keeping the contracts and the
    aggregator unchanged. See [commercial tools](../commercial-tools.md).
