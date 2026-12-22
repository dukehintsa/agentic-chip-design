# Week 13 — Cross-stack DTCO & multi-agent systems

!!! abstract "At a glance"
    Weeks 8–12 each built **one** agent for **one** layer of the stack: a timing-closure agent (W8),
    device and circuit agents (W9, W10), an RTL agent (W11) and a PPA-closure agent (W12). Real
    design-technology co-optimisation (DTCO) crosses all of those layers at once. A nanosheet
    work function changes the threshold, which changes the gate delay, which changes the clock the
    netlist can meet, which changes the throughput and energy of the whole accelerator. This week we
    build a **team** of agents for that problem. A planner decomposes the goal. Specialist sub-agents
    each own one layer and a few tools. Code verifies and aggregates what they return. A SQLite
    design memory keeps the history, Pareto front and failure log small enough for a 4B model's
    context. A governance policy puts a human sign-off gate in front of "release" and turns the
    human's decisions into **preference feedback** that steers the next round. The lab measures all
    of this against random search and an NSGA-II-style optimiser at an equal budget, using
    **hypervolume**.
    **Lab:** [Lab 13 — Hierarchical multi-agent DTCO](../tutorials/week13.md) ·
    **Slides:** [Week 13 deck](../slides/week13.html)

## Learning objectives

By the end of this week you should be able to:

1. Decompose a cross-stack DTCO goal into **specialist sub-agents** (materials/TCAD, circuit, RTL, physical), and choose an orchestration pattern (manager–worker, blackboard, contract-net, debate/critic) for a given coupling structure.
2. Define **typed JSON message contracts** between agents and enforce them in code.
3. Persist design histories, Pareto fronts and failure logs across thousands of evaluations in a **design memory**, and keep the LLM context small with **summaries** and **retrieval**.
4. Compute **Pareto dominance** and the 2-D **hypervolume** indicator by hand and in code, and use hypervolume to compare optimisers fairly.
5. Place **governance gates** using the course's autonomy levels L1–L5, and explain what each level lets an agent do without a human.
6. Distinguish **RLHF** (training a model on human preferences) from **preference logging** (recording approve/reject decisions and feeding them back as context), and say what the second can and cannot do.
7. Build an **audit trail** and allocate a **cost budget** across sub-agents.

## 1. Why DTCO needs more than one agent

### 1.1 The cross-stack coupling

Design-technology co-optimisation means choosing technology parameters (device geometry, work function, supply) together with design parameters (architecture, clock, synthesis recipe), instead of freezing the technology first and then designing on top of it. The course has built every layer of such a stack:

| Layer | Knob(s) | Model in this course | Cost per evaluation |
|---|---|---|---|
| Materials / device | $t_\text{Si}$, $\phi_m$, $V_{DD}$ | W2 compact nanosheet model (electrostatics + top-of-barrier transport) | ~3 s per $(t_\text{Si},\phi_m)$; all $V_{DD}$ at once |
| Circuit / cell | $V_{DD}$, cell sizing | W3 ngspice + SKY130 | 20–80 s per library load |
| RTL / logic | clock target, ABC script | W5/W8 Yosys + OpenSTA | ~5 s |
| Physical | utilisation, density, CTS | W6/W12 OpenROAD | 20 s – 8 min |
| System | array size, dataflow, memory | W7 analytical array model | microseconds |

The knobs interact. In the Week 7 re-target, the array clock frequency and the energy per MAC both depend on the device through the gate delay $\tau = C_{gg} V_{DD} / I_\text{on}$ and the switching energy $\propto C_{gg} V_{DD}^2$:

$$
f_\text{array} = \frac{1}{T_\text{clk}}\cdot\frac{\tau_0}{\tau(t_\text{Si},\phi_m,V_{DD})},\qquad
E_\text{MAC} = E_{\text{MAC},0}\cdot \frac{C_{gg} V_{DD}^2}{C_{gg,0} V_{DD,0}^2} + E_\text{leak},
$$

where the subscript 0 is the nominal device ($t_\text{Si}=5$ nm, $\phi_m=4.50$ eV, $V_{DD}=0.70$ V) and $T_\text{clk}$ is the clock the netlist meets in signoff. Throughput is then

$$
\text{GOPS} = 2N^2 f_\text{array}\,u,\qquad u = \frac{K}{K + 2(N-1)},
$$

with $N=16$ and $K=512$, so $u = 0.9446$ (Week 7). TOPS/W is $2/E_\text{MAC}$ when $E_\text{MAC}$ is in pJ.

No single specialist can optimise this alone. The device expert knows that lowering $\phi_m$ speeds up the transistor but does not know the clock the netlist meets. The implementation expert knows the netlist meets 7.0 ns with the `area` script but not 6.75 ns. Neither knows about the human's standby-leakage budget. Only the composition answers the goal.

### 1.2 Why not one big agent?

Week 8 answered this experimentally. A single 4B ReAct agent asked to search three ABC scripts **failed 0/3**: it lost track of earlier results as the conversation grew. **Decomposition** into one sub-agent per script, with code doing the final comparison, succeeded **3/3**. Three mechanisms explain that result, and all of them get stronger as the problem crosses more layers:

- **Context.** Each specialist's conversation stays short (a goal, a handful of tool calls, a submission). The planner never sees raw tool output, only a summary.
- **Tool narrowing.** A model given 3 tools picks the right one far more often than a model given 15. The device agent cannot call synthesis, and the implementation agent cannot change the work function.
- **Verifiability.** Each specialist returns a small typed message that code can check. A single agent's free-text conclusion can only be checked by re-doing its work.

Decomposition also has costs. Messages lose information, specialists optimise their local proxy rather than the global objective, and the planner can mis-split the budget. The lab measures these costs.

## 2. Hierarchical planners and specialist sub-agents

### 2.1 Hierarchy

A **hierarchical planner** splits a goal into sub-goals for lower levels, and each lower level may split again. In chip design the natural hierarchy follows the abstraction stack:

```text
                         Planner (goal, budget, constraints)
        ┌───────────────┬───────────────┬────────────────┬───────────────┐
   Materials/TCAD     Circuit           RTL / logic       Physical         System
   (W1-W2, W9)       (W3, W10)         (W5, W11)         (W6, W12)        (W7)
   DFT, TCAD what-if  SPICE sizing     synth + STA       PnR, IR, DRC     array model
```

Each specialist owns **a tool subset**, **a local objective** (for example "lowest switching energy at speed ≥ $S$"), and **a slice of the budget**. The planner owns the **global objective** and the **interfaces**. In the lab the five boxes shrink to three specialists: device (W2 model), implementation (W8 synthesis tool), and a system aggregator written in code (the W7 model). Physical design is optional; Week 12 showed that one PnR confirmation costs as much as a dozen synthesis runs.

### 2.2 Orchestration patterns

| Pattern | How control flows | Good for | Failure mode |
|---|---|---|---|
| **Manager–worker** (orchestrator–worker) | Planner assigns tasks, workers report back, planner decides | well-separated layers, parallel work | planner bottleneck; bad decomposition propagates |
| **Blackboard** | Agents read/write a shared store; a controller picks who acts next | opportunistic, data-driven problems | race conditions, agents overwriting each other |
| **Contract-net / negotiation** | Manager announces a task, agents bid (cost, confidence), manager awards | heterogeneous agents, resource allocation | bids from LLMs are poorly calibrated |
| **Debate / critic** | One agent proposes, another critiques, a judge decides | catching reasoning errors, safety review | two weak models can agree on a wrong answer |

The lab uses **manager–worker** for control and a **blackboard** for state. The SQLite design memory is the blackboard: every specialist's tool calls land there, and the planner reads a summary of it. The **critic** role is played by code, not by another LLM. The aggregator re-checks every claim against the tool's own record. This choice is deliberate. With a 4B model, an LLM critic is about as fallible as the proposer, while a code check of "does the synthesis record say slack ≥ 0?" is exact.

The Contract Net Protocol (Smith, 1980) is worth knowing because its vocabulary (task announcement, bid, award, report) maps directly onto budgeted EDA work. An implementation agent "bids" a cost of 3 synthesis runs to find the minimum clock, and the planner awards the task if the budget allows. In the lab the planner fixes the split (`budget_device`, `budget_impl`) instead of collecting bids. Exercise 3 asks you to add bidding.

### 2.3 Fixed skeleton, LLM-chosen parameters

A 4B model cannot reliably invent a multi-stage plan. Week 8's plan-and-execute experiment produced plausible-looking plans that skipped verification steps. The pattern that works is a **fixed plan skeleton written in code** whose **parameters are chosen by the LLM**:

```text
for round in 1..R:                       # code
    work_order = planner_llm(summary)    # LLM: region, scripts, budget split
    devs  = device_agent(work_order)     # LLM: which (t_Si, phi_m, VDD) to probe and submit
    impls = impl_agents(work_order)      # LLM: which clocks to synthesise and submit
    trials = aggregate(devs, impls)      # code: verify, combine, evaluate, log
    release_agent(front)                 # LLM: which point to put up for sign-off
    human_gate(...)                      # policy + human: approve/reject, log preference
```

Be precise about what the LLM decides. In the lab, the LLM decides the search region and budget split (planner), the device points to probe and shortlist (device agent), the clock periods to try and submit (implementation agent), and the point to submit for sign-off (release agent). Code decides the round structure, the required speed, the verification, the cross-product, the Pareto front, the hypervolume and the budget enforcement. Reporting "the agent found X" without this breakdown overstates what the model did.

!!! note "What the lab measured"
    Over 3 seeds at equal budget, the LLM team reached **58 %** of the true-front hypervolume.
    Random search reached 30 % and an NSGA-II-style optimiser 34 %. The **same skeleton with random
    specialist choices and no LLM** reached **71 %**. The structure (decomposition, whole-column
    device evaluations, code verification) did most of the work. The 4B model's choices were, on
    average, worse than random choices inside that structure: it never explored high work
    functions, and it shortlisted too few points. It did use the human's preference feedback:
    leakage-compliant candidates went from 1 of 6 before the first rejection to 4 of 4 after it.
    The [Lab 13 tutorial](../tutorials/week13.md) has the per-seed data and traces.

## 3. Message contracts: typed JSON between agents

### 3.1 Why types

When agents talk in prose, every hand-off is an information-extraction problem. "The best device seems to be the 8 nm sheet at around 0.55 V" cannot be checked, cached or replayed. A **message contract** is a schema that every message across an agent boundary must satisfy. The lab defines four:

```json
WORK_ORDER        {"vdd_min": 0.5, "vdd_max": 0.7, "phi_m_min": 4.5, "phi_m_max": 4.6,
                   "t_si_options": [6, 8], "abc_scripts": ["area"],
                   "budget_device": 4, "budget_impl": 3, "rationale": "..."}
DEVICE_SHORTLIST  {"candidates": [{"t_si": 8, "phi_m": 4.55, "vdd": 0.5}, ...]}   # 1-3 items
IMPL_SHORTLIST    {"candidates": [{"clock_ns": 7.0, "abc_script": "area"}]}       # 1-2 items
RELEASE_REQUEST   {"trial_id": 17, "justification": "..."}
```

Each schema gives types, enumerations and ranges (`minimum`, `maximum`, `minItems`, `maxItems`). The tool-calling API already gives the LLM a JSON schema for each tool's arguments. Making `submit_devices(candidates=[...])` a *tool* means the contract travels through the same channel the model is trained to fill.

### 3.2 Enforce in code, repair explicitly

Small models violate contracts. They swap `vdd_min` and `vdd_max`, invent an ABC script called `"fast"`, or wrap the JSON in prose. The receiver must (1) **validate**, (2) **repair or reject explicitly**, and (3) **log the violation**. It must never guess silently. The lab's `repair_work_order` replaces each invalid field by a default, swaps reversed ranges, and records one line per repair. The count of contract violations per run is one of the reported metrics. A specialist's malformed submission is rejected with the validator's message as the tool error, so the model sees exactly what to fix.

### 3.3 Claims versus evidence

A contract carries **claims** ("clock 6.75 ns meets timing"). The aggregator treats them as hypotheses and checks each against **evidence**, the tool record of that exact run. In the lab the implementation agent's shortlist is re-checked against the synthesis cache. A refuted claim is logged as a failure ("claimed clock 6.75 ns (area) but verified setup slack is −0.026 ns: refuted, not used"; this happened in seed 2 of the lab's full run) and does not enter the trial set. This is the multi-agent version of Week 12's immutable signoff evaluator.

## 4. Design memory: histories, fronts and failure logs

### 4.1 What to persist

A DTCO campaign can run for thousands of evaluations across days and sessions. `acd.memory.DesignMemory` stores:

- **trials**: `(task, agent, params JSON, metrics JSON, status)`. Status `ok` means verified feasible; `infeasible` and `failed` are kept too, because a failure is information.
- **notes**: free text with a `kind`. The lab uses `failure` for the failure log and `preference` for human feedback.

The lab keeps three task namespaces in one file. `dtco16` holds full-stack trials, `dtco16.device` holds device screening calls, and `dtco16.impl` holds synthesis calls. A later round can therefore ask "what is the smallest clock that met timing with the `area` script?" without re-running anything.

### 4.2 Keeping the context small

The full history of the 11,475-point lab grid is about 1.8 M characters (≈460 k tokens). That is 28 times a 16 k context window. Two compression strategies are used:

1. **Summarisation.** `DesignMemory.summary()` gives the last 8 trials verbatim (≈4 k characters). The lab's `compact_summary()` replaces that with the information a planner needs: trial counts, the Pareto front subsampled to ≤ 6 points, the best timing-clean clock per script, the last 4 failures and the human feedback. That is ≈ 460 characters (≈ 115 tokens), independent of history length.
2. **Retrieval.** `similar_trials()` returns the $k$ nearest past trials to a query point in grid-normalised knob space. The device tool attaches the nearest full-stack trial to each answer, so the agent sees "a similar device at this clock gave 65 GOPS and 0.25 TOPS/W" without the history in its prompt. A linear scan over 11 k trials takes about 0.7 s; at millions of trials you would add an index (k-d tree, or an SQL range query on the grid coordinates).

### 4.3 Engineering at scale

Two measurements from `w13_memory_demo.py` on the course machine (SQLite on a WSL `/mnt/d` drive):

- `add_trial` commits every row: **29 ms per trial**. A batched transaction (`executemany` inside one `with db:`) takes **0.075 ms per trial**, 390 times faster. A campaign logging thousands of trials should batch, or keep the DB on a local Linux filesystem.
- `DesignMemory.pareto()` does pairwise dominance checks, $O(n^2)$ in the worst case. On the real data it took 0.74 s for 11,475 trials (4,397 feasible), because `any()` exits early once a dominating point is found. A sort-based 2-D front takes 0.46 s including the SQL load and gives the identical 14-point front. For 3+ objectives, use a proper non-dominated sort.

## 5. Multi-objective optimisation

### 5.1 Pareto dominance

For objectives to be **maximised**, $\mathbf{a}$ dominates $\mathbf{b}$ ($\mathbf{a}\succ\mathbf{b}$) if

$$
a_i \ge b_i\ \ \forall i \quad\text{and}\quad a_j > b_j\ \ \text{for some } j .
$$

The **Pareto front** is the set of feasible points that no other feasible point dominates. With constraints, "feasible" comes first. In the lab a point is feasible iff setup timing is met at tt **and** GOPS ≥ 50. Deb's constrained-domination rule, used by the NSGA-II baseline, ranks a feasible point above any infeasible one and ranks infeasible points by total violation.

In two dimensions the front can be computed in $O(n\log n)$. Sort by the first objective in descending order, then sweep, keeping a point only if its second objective beats everything seen so far.

### 5.2 Hypervolume

The **hypervolume** (HV, Zitzler and Thiele 1998) of a point set $P$ with respect to a reference point $\mathbf{r}$ is the measure of the region dominated by $P$ and bounded by $\mathbf{r}$:

$$
\mathrm{HV}(P;\mathbf{r}) = \lambda\!\left(\bigcup_{\mathbf{p}\in P}[r_1,p_1]\times[r_2,p_2]\right).
$$

For two objectives, sort the front by $p_1$ descending (so $p_2$ ascends) and sum rectangles:

$$
\mathrm{HV} = \sum_{k} (p_1^{(k)} - r_1)\,\big(p_2^{(k)} - p_2^{(k-1)}\big),\qquad p_2^{(0)} = r_2 .
$$

**Worked example.** Take $\mathbf{r}=(50\ \text{GOPS}, 0\ \text{TOPS/W})$ and the points $(60, 0.5), (80, 0.4), (100, 0.1), (70, 0.3), (55, 0.2)$. The front is $\{(100,0.1),(80,0.4),(60,0.5)\}$; $(70,0.3)$ is dominated by $(80,0.4)$ and $(55,0.2)$ by $(60,0.5)$. Then

$$
\mathrm{HV} = (100-50)(0.1-0) + (80-50)(0.4-0.1) + (60-50)(0.5-0.4) = 5 + 9 + 1 = 15\ \text{GOPS·TOPS/W}.
$$

This is exactly the `test_pareto_and_hypervolume` unit test. HV has three properties that make it the standard comparison metric:

- It is **Pareto-compliant**. If $P$ dominates $Q$ (every point of $Q$ is weakly dominated by some point of $P$, strictly somewhere), then $\mathrm{HV}(P) > \mathrm{HV}(Q)$.
- It rewards **both convergence and spread**. A front that pushes one end out but leaves gaps scores less than one that covers the range.
- It needs only a **reference point**, not a "true front". It does depend on that point, so always report $\mathbf{r}$. The lab sets $r_1$ to the constraint ($\text{GOPS}_\text{min}=50$), so points that only just meet the requirement contribute little.

Because the lab's frozen landscape makes the whole grid cheap to evaluate, we also know the **true front**: 14 points, $\mathrm{HV}^*=23.54$. Every result is reported as a fraction of it. That is a luxury. Real DTCO never has the true front.

### 5.3 What the true front says

![Design space](../assets/week13/landscape.png)

Of 11,475 grid points, 4,397 are feasible. The true front has a clear physical story:

- **Low-throughput end** (57 GOPS, 0.54 TOPS/W): $V_{DD}=0.50$ V at the bottom of the range, high work function ($\phi_m=4.60$ eV), thick sheet ($t_\text{Si}=8$ nm), `area` script at 7.0 ns. Energy scales as $C V^2$, so the lowest $V_{DD}$ wins wherever it still meets the throughput requirement.
- **Middle** (75–97 GOPS): still $V_{DD}=0.50$ V, but $\phi_m$ steps down to 4.40 eV. A lower threshold buys speed for free in *dynamic* energy, and leakage grows from 0.05 % to 15 % of the energy per MAC.
- **High-throughput end** (102–125 GOPS): $\phi_m=4.40$ eV, and now $V_{DD}$ rises from 0.55 to 0.90 V. TOPS/W falls by 3.7×.
- **Implementation**: every front point uses the `area` ABC script at **7.0 ns**, the smallest clock that meets timing. `delay` first meets at 7.5 ns and `default` needs ≥ 9 ns. This matches Week 5 and Week 8.

The low-$\phi_m$ devices on the front leak 70–960 nA/µm. A product team with a standby-power budget would reject them, but that constraint is not in the goal. Section 6 shows how it reaches the agents.

!!! warning "What these numbers are"
    The TOPS/W values come from a **chained model**: SKY130 synthesis energy, re-targeted to a
    compact nanosheet model by the Week 7 ratios, with SRAM and wires scaled by the same $CV^2$ ratio.
    They are good for **relative** comparisons inside this lab. They are not a prediction of a real
    nanosheet accelerator. The off-chip bandwidth is raised from Week 7's 4 GB/s to 16 GB/s so the
    roofline (241 GOPS) does not cap the knob space.

## 6. Governance, human sign-off and preference feedback

### 6.1 Autonomy levels L1–L5

The course defines five autonomy levels in `acd/governance.py`, adapted from the SAE J3016 driving levels:

| Level | Name | Definition (from `acd/governance.py`) |
|---|---|---|
| **L1** | Assist | agent only suggests; a human runs every tool |
| **L2** | Partial | agent runs read-only / analysis tools; every state-changing or expensive tool needs human approval |
| **L3** | Conditional | agent runs everything inside a sandbox and budget; human approves at signoff gates (e.g. tape-out-like 'release') |
| **L4** | High | agent runs and signs off within a policy envelope; humans audit traces afterwards |
| **L5** | Full | no human in the loop (not permitted in this course) |

A `Policy` turns a level into a `gate(tool, args) -> (allowed, reason)` callback that `acd.Agent` calls before every tool. The lab's `--policy-table` shows what each level does with this week's tools. Here `synthesize_and_time` is declared "dangerous" (expensive) and `release` is a sign-off tool:

| Level | `device_whatif` | `synthesize_and_time` | `release` |
|---|---|---|---|
| L1 | human approval | human approval | human approval |
| L2 | autonomous | human approval | human approval |
| L3 | autonomous | autonomous | **human approval** |
| L4 | autonomous | autonomous | autonomous |
| L5 | blocked | blocked | blocked |

L5 is blocked by course policy: `Policy.gate` refuses every call at level ≥ 5. The lab runs at **L3**. Specialists act freely inside their budgets, and `release` stops for a human. The same `Policy` object also enforces **per-tool budgets** (`max_calls`), so the budget split in the work order is enforced by the governance layer, not by the agent's good behaviour.

### 6.2 Where to put gates

Gates belong where an action is **irreversible, expensive or externally visible**: tape-out, a PDK or library change, a PnR run that ties up a licence for hours, or anything that leaves the sandbox. Gating every step (L1/L2) defeats the purpose of an agent. A human who approves 200 synthesis runs a day stops reading them, which is the "rubber-stamp" failure. Gating nothing (L4) is appropriate only when the policy envelope is tight and audits really happen. A useful rule is to **gate decisions, not computations**.

### 6.3 From RLHF to preference logging

The original syllabus asked for "RLHF checkpoints". **Reinforcement learning from human feedback** (Christiano et al. 2017; Ouyang et al. 2022) trains a reward model on human preference comparisons, then fine-tunes the policy model, usually with PPO, to maximise that reward. Alternatives such as DPO (Rafailov et al. 2023) skip the explicit reward model but still update the model's weights. RLHF proper is **out of scope** here, for three reasons:

1. **Data.** A reward model needs thousands to hundreds of thousands of comparisons. A design team produces a few sign-off decisions a week.
2. **Compute and access.** Fine-tuning even a 4B model needs GPU memory and time well beyond a 6 GB laptop GPU shared by a class. It also needs the weights to be trainable in your serving stack.
3. **Risk.** A model fine-tuned on a handful of decisions overfits. Changing the weights also changes behaviour everywhere, not just on the decision at hand.

**Preference logging** is what a design team can do today. Every human decision at a gate is stored as structured data: trial, approve/reject, reason. It is fed back as **context** in later rounds. Nothing is trained. In the lab:

- The scripted human approves a release only if Ioff ≤ 10 nA/µm, a standby-leakage budget that the goal does not mention.
- On rejection it writes a `preference` note: *"Only propose devices with ioff_nA_per_um ≤ 10 (trial #17 with phi_m 4.40 eV, t_si 8 nm was too leaky)."*
- The planner's compact summary lists human feedback as binding. The device agent's goal includes it, and its tool adds a `within_leakage_budget` flag. The release agent sees a `front_within_preferences` list.

What preference logging **can** do: steer the next proposals, explain decisions in the audit trail, and accumulate into explicit constraints (the third rejection for leakage should become a hard constraint in the work order). What it **cannot** do: generalise beyond the cases the model reads in its context, survive context truncation unless the summary keeps it, or guarantee compliance, because a 4B model may still ignore it. The lab measures compliance: the fraction of device candidates within the leakage budget before and after the feedback. If you later collect hundreds of such decisions, they become exactly the comparison dataset an RLHF or DPO run would need. Logging now keeps that option open.

### 6.4 Audit trails

An audit trail answers *who did what, when, with which inputs, and at what cost* for every action. The lab writes `audit.jsonl` per campaign with one row per event: work orders, specialist completions, every trial (with knobs, metrics and budget spent at that moment), failures, contract violations, human sign-offs, and every governance decision from each `Policy.audit`. Timestamps use `time.monotonic()` relative to the campaign start, because wall-clock time jumps when a laptop host suspends. Each agent also writes its full JSONL trace (`traces/rN_<agent>.jsonl`). The audit trail is the index and the trace is the evidence.

### 6.5 Cost and budget allocation across sub-agents

Every evaluator call costs one unit: `device_whatif`, `synthesize_and_time` and each full-stack evaluation by the aggregator. Units follow the real cost structure. One `device_whatif(t_si, phi_m)` is one compact-model build (~3 s) and returns every $V_{DD}$ in the planner's region, because the W2 model evaluates the whole supply sweep from one build. One synthesis run is ~5 s, and the system model is nearly free once both layers are known. The campaign has a global budget $B$ (28 or 40). Each round:

$$
B_\text{round} = b_\text{dev} + n_\text{scripts}\, b_\text{impl} + b_\text{agg},\qquad b_\text{agg}\le 6,
$$

where the planner chooses $b_\text{dev}$ and $b_\text{impl}$ and code shrinks them if they would starve aggregation. Two costs matter in practice and they are different. **Evaluation budget** is tool calls (CPU, licences). **LLM wall time** is often 20–120 s per call on a shared server. The lab reports both per agent, because a planner that spends 2 units on device screening but 10 minutes of LLM time thinking about it is not cheap.

**Equal-budget comparison.** The baselines get as many *full-stack* evaluations as the agent spent *units*. Each baseline call returns a complete design point, while many agent calls return only one layer, so this rule favours the baselines.

## 7. Common pitfalls

- **Trusting a specialist's summary.** The implementation agent may report "6.75 ns meets" from a misread observation. Always re-check claims against tool records (Section 3.3).
- **Comparing optimisers at unequal budgets** or by "best single point". Use HV at an equal number of evaluations, over ≥ 3 seeds, and state the reference point.
- **Letting the planner see raw history.** Context grows linearly with trials and a 4B model degrades well before 16 k tokens. Summarise.
- **Silent contract repair.** Repairing a work order is fine; not recording that you repaired it hides how often the model fails.
- **Gating everything.** L1/L2 on every synthesis run produces rubber-stamp approvals. Gate decisions, not computations.
- **Calling preference logging "RLHF".** Nothing is learned in the weights. Say "preference feedback in context".
- **Wall-clock timing on a laptop.** `time.time()` includes suspend periods. Use `time.monotonic()` for durations.
- **Per-row SQLite commits** on a network or 9p filesystem: 29 ms per trial is 5 minutes per 10 k trials. Batch.
- **Forgetting that the true front is a luxury.** In this lab the frozen landscape lets us evaluate all 11,475 points. In real DTCO you only have HV against a reference point.

## 8. Connection to the physics half

Every knob in this week's problem was built in Part 1. The nanosheet thickness and work function enter through the **Week 2** compact model. Its threshold shift with $t_\text{Si}$ comes from quantum confinement in the 1-D Poisson–Schrödinger solver, and its subthreshold slope from the 2-D electrostatics. $V_{DD}$ scaling is the $C_{gg}V^2$ and $C_{gg}V/I_\text{on}$ physics of **Weeks 2–3**. The clock and ABC script are the **Week 5** synthesis and STA experiments, reached through the **Week 8** tool wrapper. The array energy and throughput are the **Week 7** model. The front in Section 5.3 is a physics result. The optimum sits at the lowest $V_{DD}$ because dynamic energy scales as $V^2$, while speed needs only enough overdrive $V_{DD}-V_t$. Lowering $V_t$ through $\phi_m$ buys that overdrive at the price of exponentially more subthreshold leakage, $I_\text{off}\propto 10^{-V_t/S}$, with $S\approx 62$ mV/dec for this device. The human's leakage budget is where that exponential meets a product requirement. An agent team is useful only if it respects such couplings, so every layer's tool returns physically meaningful numbers with units.

## Key references

- R. G. Smith, "The Contract Net Protocol: High-Level Communication and Control in a Distributed Problem Solver," *IEEE Trans. Computers*, C-29(12), 1980.
- H. P. Nii, "Blackboard Systems," *AI Magazine* 7(2–3), 1986.
- E. Zitzler and L. Thiele, "Multiobjective Optimization Using Evolutionary Algorithms — A Comparative Case Study," PPSN V, 1998 (hypervolume / S-metric).
- K. Deb, A. Pratap, S. Agarwal, T. Meyarivan, "A Fast and Elitist Multiobjective Genetic Algorithm: NSGA-II," *IEEE Trans. Evolutionary Computation* 6(2), 2002.
- K. Deb, "An efficient constraint handling method for genetic algorithms," *Computer Methods in Applied Mechanics and Engineering* 186, 2000.
- P. Christiano et al., "Deep Reinforcement Learning from Human Preferences," NeurIPS 2017.
- L. Ouyang et al., "Training language models to follow instructions with human feedback," NeurIPS 2022.
- R. Rafailov et al., "Direct Preference Optimization: Your Language Model is Secretly a Reward Model," NeurIPS 2023.
- S. Yao et al., "ReAct: Synergizing Reasoning and Acting in Language Models," ICLR 2023.
- Y. Du et al., "Improving Factuality and Reasoning in Language Models through Multiagent Debate," ICML 2024.
- SAE J3016, "Taxonomy and Definitions for Terms Related to Driving Automation Systems for On-Road Motor Vehicles" (the source of the L-level vocabulary).
- M. Horowitz, "Computing's energy problem (and what we can do about it)," ISSCC 2014 (energy numbers behind the Week 7 model).

## Review questions

1. A planner gives the device agent the region $V_{DD}\in[0.5,0.7]$ V, $\phi_m\in[4.40,4.60]$ eV. Using Section 5.3, which part of the true front can the team still reach, and which part is cut off? What should the planner change after the human rejects a $\phi_m=4.40$ eV design?
2. Compute the hypervolume of $\{(57.4, 0.542), (64.6, 0.451), (74.6, 0.407)\}$ with reference $(50, 0)$. Which single additional point would raise it most: $(70, 0.45)$ or $(90, 0.20)$?
3. Why does the lab's equal-budget rule (baseline full evaluations = agent tool units) favour the baselines? Propose a fairer cost model that weights calls by CPU seconds, and say how it would change the comparison.
4. At which autonomy level would you run (a) a nightly regression of synthesis sweeps, (b) a change to the standard-cell library used by every project, (c) the lab's campaign on a real tape-out schedule? Justify each with the L1–L5 definitions.
5. Explain the difference between RLHF and preference logging in terms of *what changes* (weights vs context), *how much data is needed*, and *what failure modes* each has. Under what conditions would you move from logging to DPO?
6. Design a message contract for a physical-design specialist that returns post-route results (Week 6/12). Which fields must the aggregator re-verify, and from which file?
