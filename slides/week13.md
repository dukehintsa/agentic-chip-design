# Week 13 — Cross-Stack DTCO & Multi-Agent Systems

Agentic Chip Design: Atoms to Systems

A planner, specialists, a memory, and a human at the gate

Note: Weeks 8-12 built one agent per layer. Today they become a team that works on one cross-stack problem, and we measure whether the team beats plain optimisers.

---

## Learning objectives

- Hierarchical planners and specialist sub-agents
- Orchestration patterns: manager–worker, blackboard, contract-net, debate/critic
- Typed JSON message contracts between agents
- Design memory: histories, Pareto fronts, failure logs, small contexts
- Pareto dominance and hypervolume
- Governance L1–L5, sign-off gates, preference feedback, audit, budgets

Note: Seven objectives in the notes. The lab exercises all of them in one campaign.

---

## The cross-stack problem

- 16×16 mac8 systolic array (Week 7 model)
- Device: $t_\text{Si}$, $\phi_m$, $V_{DD}$ (Week 2 nanosheet)
- Implementation: clock target, ABC script (Week 5/8 Yosys + OpenSTA)
- Maximise TOPS/W s.t. GOPS ≥ 50 and timing met at tt
- Report the Pareto front TOPS/W vs GOPS

$$f_\text{array} = \frac{1}{T_\text{clk}}\frac{\tau_0}{\tau},\quad \tau=\frac{C_{gg}V_{DD}}{I_\text{on}},\quad E_\text{MAC}\propto C_{gg}V_{DD}^2$$

Note: Every knob comes from Part 1. The device sets tau and CV^2; the netlist sets the clock; the array model turns both into GOPS and TOPS/W.

---

## Why a team, not one agent

- Week 8: one 4B ReAct agent, 3-way search: **0/3**
- Decomposed sub-agents + code aggregation: **3/3**
- Short contexts per specialist
- Narrow tool sets (2 tools each)
- Typed outputs that code can check
- Cost: lossy hand-offs, local proxies, budget splits

Note: The failure mode in Week 8 was forgetting earlier results. Decomposition is a context-management technique as much as an organisational one.

---

## Hierarchy follows the abstraction stack

```text
                 Planner (goal, budget, constraints)
   ┌────────────┬────────────┬────────────┬────────────┐
 Materials/TCAD  Circuit      RTL/logic    Physical     System
 W1-2, W9        W3, W10      W5, W11      W6, W12      W7
```

- Each specialist: tool subset, local objective, budget slice
- Planner: global objective and interfaces

Note: In the lab the device, implementation and system layers are active; physical is optional because one PnR costs a dozen synth runs.

---

## Orchestration patterns

| Pattern | Good for | Failure mode |
|---|---|---|
| Manager–worker | separable layers, parallel | bad decomposition propagates |
| Blackboard | opportunistic, shared state | agents overwrite each other |
| Contract-net | heterogeneous bidders | LLM bids are uncalibrated |
| Debate / critic | catching errors | two weak models agree wrongly |

Lab: manager–worker control, SQLite blackboard, **code** as the critic

Note: With a 4B model, an LLM critic is as fallible as the proposer. A code check of the synthesis record is exact.

---

## Fixed skeleton, LLM-chosen parameters

![architecture](../assets/week13/architecture.png)

Note: Code owns the loop, verification, Pareto, HV, budgets. The LLM chooses regions, budget split, probe points, clocks, and the release candidate. Report that split honestly.

---

## What the LLM decides (and what it does not)

- Planner: search region, ABC scripts, budget split
- Device agent: which $(t_\text{Si},\phi_m,V_{DD})$ to probe and shortlist
- Impl agent: which clocks to synthesise and submit
- Release agent: which front point goes to sign-off
- **Code:** rounds, verification, cross-product, front, HV, budget enforcement

Note: If you write "the agent found X", you must be able to say which of these decisions produced X.

---

## Message contracts

```json
WORK_ORDER       {"vdd_min":0.5,"vdd_max":0.7,"phi_m_min":4.5,"phi_m_max":4.6,
                  "t_si_options":[6,8],"abc_scripts":["area"],
                  "budget_device":4,"budget_impl":3,"rationale":"..."}
DEVICE_SHORTLIST {"candidates":[{"t_si":8,"phi_m":4.55,"vdd":0.5}]}
IMPL_SHORTLIST   {"candidates":[{"clock_ns":7.0,"abc_script":"area"}]}
RELEASE_REQUEST  {"trial_id":17,"justification":"..."}
```

- Types, enums, ranges; submissions are **tool calls**
- Validate → repair or reject explicitly → log the violation
- Measured: the 4B model often writes "submitted" **without** calling `submit_*` → recover from FINAL JSON or one follow-up turn, and count it

Note: Small models swap min/max and invent enum values. Never guess silently; count violations as a metric.

---

## Claims vs evidence

- A shortlist is a **claim**: "6.75 ns meets timing"
- Aggregator checks the tool's own record of that run
- Refuted → failure log, not a trial

```text
claimed clock 6.75 ns (area) but verified setup slack is -0.026 ns: refuted
```

Note: This is Week 12's immutable evaluator, applied at every agent boundary.

---

## Design memory

- `trials(task, agent, params, metrics, status)` + `notes(kind)`
- Namespaces: `dtco16`, `dtco16.device`, `dtco16.impl`
- Failure log = notes of kind `failure`
- Human feedback = notes of kind `preference`
- Pareto front: `DesignMemory.pareto(task, {"tops_w":"max","gops":"max"})`

Note: Infeasible and failed trials are kept. A failure is information the next round can use.

---

## Keeping the context small

![memory](../assets/week13/memory_scaling.png)

- 11,475 trials: 1.8 M chars (~460 k tokens) vs compact summary ~115 tokens
- Retrieval: k nearest past trials attached to tool output

Note: The summary contains counts, a subsampled front, best clock per script, last failures, human feedback. Its size does not grow with history.

---

## Memory at scale: two measurements

- `add_trial` commits per row: **29 ms/trial** on `/mnt/d`
- Batched transaction: **0.075 ms/trial** (390× faster)
- `DesignMemory.pareto`, 11 k trials: 0.74 s ($O(n^2)$ worst case)
- Sort-based 2-D front: 0.46 s incl. SQL load, identical 14 points

Note: Thousands of iterations make engineering details matter: batch commits, keep the DB on a local filesystem, use n log n fronts.

---

## Pareto dominance

$$\mathbf{a}\succ\mathbf{b} \iff a_i\ge b_i\ \forall i \;\wedge\; \exists j: a_j>b_j$$

- Feasible first (Deb's constrained domination)
- Feasible = timing met **and** GOPS ≥ 50
- 2-D front in $O(n\log n)$: sort, sweep, keep improving points

Note: NSGA-II's baseline uses exactly this constrained domination to rank infeasible points by violation.

---

## Hypervolume

$$\mathrm{HV}=\sum_k (p_1^{(k)}-r_1)\,(p_2^{(k)}-p_2^{(k-1)})$$

- Ref $\mathbf{r}=(50\ \text{GOPS}, 0)$
- Example: front $(100,0.1),(80,0.4),(60,0.5)$
- HV $=50\cdot0.1+30\cdot0.3+10\cdot0.1=15$
- Pareto-compliant; rewards convergence and spread

Note: Always report the reference point. Here r1 equals the constraint, so barely-feasible points add little.

---

## The true front (known only because the grid is frozen)

![landscape](../assets/week13/landscape.png)

Note: 4,397 of 11,475 points are feasible; 14-point front, HV 23.54. Low-GOPS end: 0.5 V, high phi_m. High-GOPS end: phi_m 4.40 and rising VDD. All front points use the area script at 7.0 ns.

---

## Physics of the front

- Lowest $V_{DD}$ wins while throughput allows: $E\propto CV^2$
- More speed: lower $\phi_m$ → lower $V_t$ → overdrive for free
- Price: $I_\text{off}\propto 10^{-V_t/S}$, $S\approx 62$ mV/dec
- Leaky end: 70–960 nA/µm, leakage up to 15 % of E/MAC
- Implementation: `area` @ 7.0 ns on every front point

Note: The human's standby budget, 10 nA/um, cuts the true HV from 23.5 to 15.3. That constraint is not in the goal.

---

## Autonomy levels L1–L5 (acd/governance.py)

| Level | Definition |
|---|---|
| L1 Assist | agent only suggests; a human runs every tool |
| L2 Partial | read-only/analysis tools; state-changing or expensive need approval |
| L3 Conditional | everything in sandbox + budget; human approves sign-off gates |
| L4 High | runs and signs off within a policy envelope; humans audit afterwards |
| L5 Full | no human in the loop (not permitted in this course) |

Note: These are the exact definitions in the course library. The lab runs at L3.

---

## The gate in this lab

| Level | device_whatif | synthesize_and_time | release |
|---|---|---|---|
| L1 | human | human | human |
| L2 | auto | human | human |
| L3 | auto | auto | **human** |
| L4 | auto | auto | auto |
| L5 | blocked | blocked | blocked |

- `Policy.max_calls` also enforces each specialist's budget
- Gate decisions, not computations

Note: Printed by `w13_agents.py --policy-table`. Approving 200 synth runs a day is rubber-stamping.

---

## RLHF vs preference logging

- RLHF: reward model from comparisons → PPO fine-tune of weights
- DPO: preference loss directly on weights
- Out of scope: needs thousands of comparisons, GPU training, weight access
- **Preference logging:** store approve/reject + reason, feed back as context
- Can steer next proposals; cannot generalise past the context window
- Logged decisions = the dataset a future DPO run would need

Note: Say "preference feedback in context", not RLHF. Nothing is learned in the weights.

---

## Preference feedback, concretely

```text
human: REJECTED release of trial #17 (t_si 8 nm, phi_m 4.40 eV, VDD 0.50 V):
       Ioff 406 nA/um exceeds our 10 nA/um standby-leakage budget.
memory(preference): Only propose devices with ioff_nA_per_um <= 10 ...
next round: planner summary, device goal, within_leakage_budget flag,
            front_within_preferences for the release agent
```

- Metric: compliant device candidates before vs after feedback

Note: The rule is hidden from the goal on purpose: agents can only learn it from the gate.

---

## Audit trail and budgets

- `audit.jsonl`: work orders, trials, failures, violations, sign-offs, every gate decision
- Times from `time.monotonic()` (hosts suspend)
- 1 unit = device_whatif, synthesize_and_time or one full evaluation
- Planner splits $b_\text{dev}$, $b_\text{impl}$; code reserves $b_\text{agg}\le 6$
- Report LLM wall time per agent separately

Note: Evaluation budget and LLM time are different costs; the planner can be cheap in one and expensive in the other.

---

## Injected failure and recovery

- First synthesis call: "OpenSTA exited with signal 11 ... transient: retry"
- Logged as failure; the impl agent retries
- Refuted claims and infeasible combos also logged
- Planner sees the last 4 failures next round

Note: A team that never sees failures in testing will meet them first in production. Inject them.

---

## Equal-budget comparison

- LLM team vs **skeleton with random specialists** (no LLM) vs random search vs NSGA-II-style
- Baselines get as many full evaluations as the team spent units
- Favours baselines: their calls return complete design points
- Metric: HV (and HV within the human's leakage budget), ≥ 3 seeds

Note: The skeleton ablation separates what the structure buys from what the LLM buys.

---

## Results: 3 seeds, equal budget

| method | HV mean ± sd | % of true |
|---|---|---|
| LLM multi-agent | 13.69 ± 0.73 | 58 % |
| skeleton, random specialists | 16.76 ± 0.38 | 71 % |
| random search | 7.05 ± 1.40 | 30 % |
| NSGA-II-style | 7.98 ± 3.25 | 34 % |

- Structure ≫ flat search; the 4B model's choices < random choices inside the structure
- Preference feedback: compliant candidates 1/6 before → 4/4 after rejection
- 20/21 specialist runs never called `submit_*`; injected fault recovered 3/3

Note: Report it as measured. The LLM never raised phi_m_min, so the high-TOPS/W end of the front stayed unexplored. The planner did learn to drop the delay script.

---

## Fronts and anytime HV

![fronts](../assets/week13/fronts.png)

Note: Seed 1. Hierarchical methods spend ~8-10 units on screening before the first full trial, then jump.

---

## Pitfalls

- Trusting a specialist's summary
- Unequal budgets or best-single-point comparisons
- Raw history in the planner prompt
- Silent contract repair
- Gating everything; calling preference logging RLHF
- `time.time()` on a laptop; per-row SQLite commits

Note: Each of these appeared at least once while building the lab.

---

## Lab 13

```bash
bash labs/week13/run_all.sh          # quick: 1 seed, 2 rounds
bash labs/week13/run_all.sh --full   # 3 seeds x 3 rounds + baselines
python labs/week13/w13_agents.py --mode skeleton --seed 1
bash setup/offline_run.sh python labs/week13/w13_agents.py --rounds 1 --budget 16
```

- Outputs: `runs/week13/*/memory.sqlite`, `audit.jsonl`, `traces/`

Note: The skeleton mode runs in seconds without an LLM. Use it to debug the aggregation before spending LLM time.

---

## Review

- Which part of the front survives $V_{DD}\le 0.7$ V, $\phi_m\ge 4.5$ eV?
- HV of $(57.4,0.542),(64.6,0.451),(74.6,0.407)$, ref $(50,0)$?
- Why does the equal-budget rule favour the baselines?
- Which autonomy level for a library change? A nightly sweep?
- What would make you move from preference logging to DPO?

Note: Answers to the first two are in the lecture notes' Section 5.
