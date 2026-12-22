# Week 12 — Agentic synthesis, STA & physical closure

!!! abstract "At a glance"
    Weeks 5 and 6 closed timing on `mac8` by hand: you picked an ABC script, a clock, a
    utilisation, ran the flow and read the reports. This week that loop becomes an
    **optimisation problem over tool knobs**. We look at four ways to search it (reinforcement learning,
    tree search, Bayesian optimisation and LLM-guided search), at **diagnostic agents** that read
    reports and decide whether the fix belongs in the RTL or in place-and-route, and at the two
    things that make PPA closure hard for any optimiser: **expensive, noisy, multi-fidelity
    evaluations** and **reward hacking**. The lab builds a budgeted closure agent for `mac8` and
    compares it with random search and BO at an equal budget. An immutable signoff evaluator
    decides what counts.
    **Lab:** [Lab 12 — PPA closure agent](../tutorials/week12.md) ·
    **Slides:** [Week 12 deck](../slides/week12.html)

## Learning objectives

By the end of this week you should be able to:

1. Formulate PPA closure as **constrained black-box optimisation** over flow knobs, and name the knobs of each stage (synthesis script, clock target, utilisation, density, CTS buffers, routing layers, repair).
2. Compare **RL**, **tree search / MCTS**, **Bayesian optimisation** and **LLM-guided** search by sample cost, use of prior knowledge and failure modes. Cite the Google floorplanning work and the debate around it accurately.
3. Build a **diagnostic agent** that maps congestion, critical-path and IR-drop digests to a front-end or back-end fix, and measure its accuracy on labelled cases.
4. Use **multi-fidelity** evaluation: seconds-scale synthesis STA versus minutes-scale place-and-route, and the bias between them.
5. Recognise **reward hacking** in PPA (relaxed SDC, removed logic, skipped checks), and prevent it with an **immutable signoff evaluator**.
6. Explain why **credit assignment** and **noise** make flow tuning hard. Synthesis is not monotonic in its target, which Week 5 showed directly.

## 1. PPA closure is black-box optimisation

### 1.1 The problem statement

A digital implementation flow is a function

$$
\mathbf{y} = F(\text{RTL}, \mathbf{x}), \qquad
\mathbf{y} = (\text{WNS}, \text{TNS}, \text{hold WNS}, \text{area}, P, \text{DRC}, \text{LVS}, \dots)
$$

where $\mathbf{x}$ is a vector of tool settings ("knobs"). PPA closure means choosing $\mathbf{x}$, and sometimes the RTL, to solve a constrained problem. Two forms are common:

$$
\min_{\mathbf{x}} \; T_{\text{clk}} \quad \text{s.t.}\quad \text{WNS}(\mathbf{x}, T_{\text{clk}})\ge 0,\;
\text{WHS}\ge 0,\; \text{DRC}=0,\; \text{LVS}=\text{match}
$$

$$
\min_{\mathbf{x}} \; \text{Area}(\mathbf{x}) \;\text{or}\; P(\mathbf{x})
\quad \text{s.t.}\quad \text{signoff-clean at a fixed } T_{\text{clk}} .
$$

$F$ is a **black box** in the optimisation sense. It has no gradient, it costs seconds to hours per evaluation, its outputs are piecewise constant in many knobs, and it changes discontinuously whenever a heuristic takes a different branch. Every method in this lecture treats $F$ as an oracle that can only be queried.

### 1.2 The knobs, by stage

| Stage | Knob (course flow name) | Typical effect |
|---|---|---|
| Synthesis | ABC script (`abc_script`: `default`, `delay`, `area`), delay target (`synth_target_ns`), flatten, Booth recoding | logic depth vs area; the target steers sizing and buffering |
| Constraints | clock period, I/O delays, uncertainty | the *objective* and the *rules*. Constraints are not tuning knobs, see §5 |
| Floorplan | core utilisation (`core_util`), aspect ratio, margins, pin placement | wirelength vs congestion; die area |
| Placement | target density (`place_density`), timing-/routability-driven flags | spreading vs wire delay |
| CTS | buffer masters (`cts_buf`, `cts_root_buf`), sink clustering | clock latency, skew, clock power |
| Optimisation | `repair_design`, `repair_timing -setup/-hold`, max utilisation | sizing/buffering trades area and power for slack |
| Routing | layer range (`max_route_layer`), capacity adjustment (`grt_adjust`), detailed-route iterations | congestion, antenna, DRC convergence, runtime |
| Power grid | strap pitch (`pdn_pitch_um`) | IR drop vs routing resources |

The Week 6 `run_flow()` exposes most of these as keyword arguments. Its `KNOBS` table lists each default and legal range, and agents in the lab read that table. Real block-level flows have hundreds of such variables. For example, the OpenROAD-flow-scripts AutoTuner and commercial "design-space exploration" products tune 10–50 at once.

### 1.3 What makes it hard

1. **Cost.** One synthesis + STA run of `mac8` takes 2–10 s. One place, CTS and global-route run takes 20–150 s, depending on how busy the CPU is. A full run through detailed routing, DRC and LVS takes 4–8 min. A real block takes hours. Budgets are counted in tens of evaluations, not thousands.
2. **Mixed variables.** Categorical (script, buffer cell, RTL variant), ordinal (utilisation on a grid), Boolean (repair on/off), continuous (period).
3. **Feasibility cliffs.** If `place_density` is below the achieved utilisation, placement fails outright (Week 6, GPL-0302). Overflow can make routing fail. The objective is not even defined there.
4. **Non-monotonicity and noise.** See §6. Small knob changes can move WNS by more than the effect you are trying to measure.
5. **Coupling across stages.** A netlist that is fastest after synthesis is not necessarily fastest after placement. Wire load, clock latency and repair all reorder the candidates.

## 2. Search methods

### 2.1 Reinforcement learning

RL casts design as a Markov decision process: state $s_t$ (partial design), action $a_t$ (place the next macro, or apply the next synthesis transform), reward $r$ (usually only at the end), and a policy $\pi_\theta(a\mid s)$ trained to maximise expected return:

$$
J(\theta)=\mathbb{E}_{\tau\sim\pi_\theta}\Big[\sum_t \gamma^t r_t\Big],\qquad
\nabla_\theta J = \mathbb{E}\big[\nabla_\theta \log\pi_\theta(a_t\mid s_t)\,\hat A_t\big].
$$

**Macro placement (Google, 2021).** Mirhoseini et al. (*Nature* 594, 2021) trained a graph-neural-network policy with PPO. The policy places macros one at a time onto a grid. Standard cells are then placed by a force-directed method, and the reward is a weighted proxy: wirelength, congestion and density. Pre-training on many blocks and then fine-tuning is meant to transfer to new blocks in hours. The paper reported results comparable to or better than human experts on TPU blocks.

Cite this work **carefully**. The claims were disputed. An independent study (Cheng, Kahng et al., "Assessment of Reinforcement Learning for Macro Placement", ISPD 2023) re-implemented the method on open testcases. It found that the RL placements were not better than strong conventional baselines, simulated annealing and commercial macro placers, when those baselines got comparable compute. The authors of the original work responded and published an addendum in 2024. They argue that pre-training and compute matter, and they point to the open-source *Circuit Training* code. For this course, the defensible lessons are: (i) proxy rewards (HPWL, congestion estimates) are not signoff PPA; (ii) every claim about a learned optimiser needs a **baseline given equal compute**; (iii) RL needs very many evaluations, so it only pays off if the training cost is amortised over many designs.

**Logic synthesis.** RL has also been applied to choosing sequences of ABC transforms (e.g. DRiLLS, Hosny et al., ASP-DAC 2020). The action space is \{`rewrite`, `refactor`, `balance`, `resub`, ...\}, and the reward is the change in delay or area after mapping. This is close to the `abc_script` knob in the lab, but searches inside the script rather than over presets.

### 2.2 Tree search and MCTS over flow recipes

A **flow recipe** is a sequence of decisions $d_1, d_2, \dots, d_L$: script, then utilisation, then CTS buffer, and so on. It is natural to search the tree of partial recipes. Monte Carlo Tree Search (Kocsis & Szepesvári 2006, the UCT rule) chooses the child $j$ of a node that maximises

$$
\text{UCT}_j = \bar X_j + c\sqrt{\frac{\ln N}{n_j}},
$$

where $\bar X_j$ is the mean reward of rollouts through $j$, $n_j$ its visit count, and $N$ the parent's count. Then it rolls out to a complete recipe, evaluates it, and back-propagates the reward. Two properties suit EDA: **early stages are shared**, since a synthesised netlist can be reused by every placement child, so evaluations are cheaper deeper in the tree; and **partial results are informative**, since a placement-stage WNS bounds the final WNS. The Week 6 flow's `start_from`/`stop_after` checkpoints are exactly the mechanism to exploit this. The lab reuses one synthesised netlist across every place-and-route child.

### 2.3 Bayesian optimisation

BO fits a **surrogate model** to the evaluations so far, usually a Gaussian process (GP):

$$
f(\mathbf{x}) \sim \mathcal{GP}\big(m(\mathbf{x}), k(\mathbf{x},\mathbf{x}')\big),\qquad
\mu_n(\mathbf{x}),\ \sigma_n(\mathbf{x}) \text{ from the posterior,}
$$

and chooses the next point by maximising an **acquisition function**. Expected improvement (Jones, Schonlau & Welch 1998) for minimisation, with incumbent $f^\*$:

$$
\text{EI}(\mathbf{x}) = (f^\* - \mu - \xi)\,\Phi(z) + \sigma\,\varphi(z),\qquad z = \frac{f^\* - \mu - \xi}{\sigma}.
$$

EI trades off exploitation (low $\mu$) against exploration (high $\sigma$). BO is the method of choice when evaluations are expensive and the dimension is modest (≲ 20). Categorical knobs are one-hot encoded, or handled by tree-structured surrogates such as random forests in SMAC (Hutter et al. 2011) or TPE. **Constraints** can be modelled as a second GP for the probability of feasibility, or folded into the objective as a penalty. The lab does the latter. Its BO baseline is 40 lines of scikit-learn: a Matérn-5/2 GP, one-hot RTL and script, normalised target, and EI maximised over the full discrete candidate set.

**Multi-fidelity BO** adds the fidelity $s$ as an input: $f(\mathbf{x}, s)$. It chooses both where and how expensively to evaluate, for example with continuous-fidelity approximations (Kandasamy et al., ICML 2017). §4 does a simpler, scripted version.

### 2.4 LLM-guided parameter optimisation

An LLM can act as the proposal distribution. It reads a compact history of (knobs, result) pairs and proposes the next knobs. This is "LLMs as optimisers" (Yang et al., OPRO, ICLR 2024), applied to EDA. Its advantages are not statistical:

- **Prior knowledge.** The model "knows" that a 20-bit ripple carry chain on the critical path will not be fixed by a different CTS buffer, and that hold violations are fixed after CTS.
- **Reading reports.** It can turn a critical-path listing into an action (§3), where a GP sees only a scalar.
- **Structural moves.** It can choose an RTL change, such as pipelining, that is outside any numeric knob space.

Its weaknesses are just as real. It cannot do arithmetic reliably. A 4B model loses track of the budget and the incumbent after 10–15 steps. It is not calibrated, and it may stop early or repeat an evaluation. The lab's design rules for small models (from Week 8) all apply: few typed tools, compact JSON observations, explicit success criteria (`signoff_clean`), budgets enforced by the tools, and the incumbent tracked by code, not by the model.

A practical hybrid is common in industry tooling. The **LLM proposes structure** (which knobs, which RTL variant, which region of the space) and a **numeric optimiser** tunes within it.

### 2.5 Comparison

| | Samples needed | Uses prior knowledge | Handles structure changes | Main failure |
|---|---|---|---|---|
| Random / grid | many, but parallel | no | only if enumerated | wastes budget on dominated regions |
| BO (GP-EI) | few (10–100) | through the kernel and encoding | no | poor with many categorical knobs and cliffs |
| MCTS over recipes | moderate | through rollouts and priors | yes (tree of choices) | needs cheap partial evaluations |
| RL (policy) | very many (amortised) | learned | yes | proxy rewards; compute; transfer |
| LLM-guided | few | yes (text) | yes | arithmetic, consistency, hallucinated claims |

## 3. Diagnostic agents: front-end or back-end?

### 3.1 The decision

When a run fails, the most expensive mistake is fixing the wrong layer: re-running place-and-route twenty times when the RTL needs a pipeline register, or rewriting RTL when the flow simply had `repair_timing` disabled. A **diagnostic agent** reads compact digests of the reports and classifies the failure:

| Symptom (from reports) | Likely cause | First fix | Layer |
|---|---|---|---|
| Setup miss ≫ 10 % of $T$, path = input → multiplier → adder, 18–20 logic levels, `maj3`/`xor3` dominated | logic depth: partial-product tree + carry chain | pipeline the multiplier; Booth recoding; faster adder | **front-end** |
| Setup miss on a register → accumulator → register path with a long `maj3`/`o21ai` chain | ripple carry chain | carry-lookahead / carry-save accumulate; deeper pipeline | **front-end** |
| Small setup miss (< ~10 % of $T$), `repair_timing` off or only partly effective | sizing/buffering not done | `repair_timing -setup`, upsizing, useful skew | **back-end** |
| Hold violations on short paths, after CTS, often input → flop | clock latency + uncertainty > data min delay | `repair_timing -hold` (delay buffers) | **back-end** |
| Global-route overflow, high usage on low metals | too dense; too few tracks | lower utilisation / density; more routing layers | **back-end** |
| Placement legalisation failure (GPL/DPL errors) | density below achieved utilisation | lower `core_util` or raise `place_density` | **back-end** |
| Static IR drop above budget near the die centre | too few or too narrow straps; too few bumps | denser PDN straps (`pdn_pitch_um`), more pads | **back-end** (power grid) |

The ~10 % rule of thumb is not a law. It reflects what gate sizing and buffering can typically recover. Upsizing a stage gains a fraction of that stage's delay. It cannot remove a logic level. A 2 ns miss on a 5 ns clock means about 6–8 fewer FO4-scale levels are needed, which is an architectural change.

### 3.2 Worked example: `mac8` at 5 ns

The fast fidelity, synthesis STA with the reference constraints, puts the critical path of the reference `mac8` from `b[0]` through the multiplier into `acc[19]`. It has 19–20 logic levels and estimated minimum periods of **6.6–8.2 ns**, depending on the ABC script and delay target. After place, CTS, repair and global route at 5 ns, the evaluator reports a setup slack of −1.57 ns on the same kind of path (input `a[1]` → multiplier → adder → `acc`, `xor3`/`maj3` dominated). That is 31 % of the period, so the diagnosis is *front-end*: no back-end knob closes it. Pipelining (register $a\cdot b$, then accumulate) splits the path into input → multiplier → `prod_q` (≈ 4.8 ns estimated) and `prod_q`/`acc` → 20-bit adder → `acc`. After place-and-route the adder stage becomes critical (18 levels, a `maj3` carry chain). Its post-PnR minimum is about 5.25 ns in our open flow, and it depends on the synthesis recipe. With `default` and a 3.5 ns ABC target, one lab run gave −0.04 ns at 5.25 ns and +0.20 ns at 5.5 ns. With the `area` script, 5.25 ns closed. So the pipeline moves the bottleneck to the carry chain. The *next* front-end fix would be a faster adder or a carry-save accumulator, not another flow knob.

!!! note "Context: commercial synthesis"
    The commercial Genus flow (see [commercial tools](../commercial-tools.md)) closes
    unpipelined `mac8` at 5 ns. Its datapath synthesis builds Booth/Wallace trees and
    fast final adders, then sizes physically. Yosys + ABC, with the default `alumacc`
    mapping, produces a ripple-style final adder. Its best result for the same RTL is ≈ 6.4–6.6 ns.
    Part of what a front-end "fix" buys in the open flow, a commercial tool does automatically.

### 3.3 Making the diagnosis checkable

A diagnostic agent is only useful if it is measured. The lab builds seven **labelled cases** from real place-and-route runs. Each is constructed so that one fix is clearly the right first move: deep multiplier path, carry chain, repair disabled, hold, congestion, over-full placement, and a clean control. It then measures the accuracy of (a) a 30-line rule-based classifier and (b) the local LLM reading a short report excerpt. The excerpt contains metrics plus the raw OpenSTA worst-path lines, and never the label. Report **category** accuracy (front/back/none) and **action** accuracy separately. A model can be right about the layer and still pick the wrong action. In our runs, the rule-based classifier was 7/7 correct by construction. Qwen3-4B reached 57 % category and 43 % action accuracy on the raw reports. Adding one code-computed line (slack as a percentage of the period, repair on/off, overflow) raised category accuracy to 71 %, with action accuracy still 43 %. All three seeds answered identically. The model's dominant error was recommending `repair_timing` for everything, including a clean design and a 31 % setup miss with repair already on.

## 4. Multi-fidelity evaluation

### 4.1 Fidelities in the course flow

| Fidelity | What runs | `mac8` cost | What it misses |
|---|---|---|---|
| F0: synthesis STA | Yosys + ABC, OpenSTA, ideal clock, no wires | 2–10 s | wire RC, clock latency/skew, repair, congestion |
| F1: place + CTS + global route | `run_flow(start_from="floorplan", stop_after="grt")` + evaluator STA with global-route parasitics | 20–150 s | detailed-route RC, DRC/LVS, antenna |
| F2: full signoff | `run_flow(start_from="drt")`: detailed route, RC extraction, GDS, DRC, LVS | 4–8 min | (this is our signoff) |

The cost ratio is what matters. F1 costs roughly 10–30 F0 runs, and F2 costs 5–10 F1 runs. A budget of "8 fast + 3 slow" costs about the same wall time on both sides.

### 4.2 Fidelity bias

The low fidelity is **biased**, not just noisy. For `mac8`:

- F0 is *optimistic* about wires and clock. The unpipelined design (`delay`, 4 ns target) at 6.75 ns has F0 slack +0.12 ns, but after PnR, even with `repair_timing`, the evaluator reports −0.17 ns. With repair off, a design at +0.32 ns in F0 ends at −0.35 ns.
- F0 can be *pessimistic* where repair helps. Gate sizing after placement recovers delay that F0 cannot see.
- F0 ranks *paths* differently. For the pipelined variant, F0 says the input → multiplier → `prod_q` stage is critical. After PnR the register → adder → `acc` stage is, because the accumulator flops are spread out and the 20-bit carry chain picks up wire delay.

A useful model is $f_{\text{hi}}(\mathbf{x}) \approx \rho\, f_{\text{lo}}(\mathbf{x}) + \delta(\mathbf{x})$, the auto-regressive form used in multi-fidelity co-kriging, with a *structured* discrepancy $\delta$. The gap also exists between F1 and F2. In the lab, the pipelined design that the F1 evaluator called clean at 5.25 ns (+0.08 ns with global-route estimates) **failed** full signoff by −0.035 ns once TritonRoute's wires were extracted with OpenRCX. The 5.5 ns design passed with +0.149 ns. The practical rule: **use the low fidelity to rank and prune, and the high fidelity to decide**. At the end, finish the top one or two candidates at the highest fidelity. Never report a low-fidelity number as a result. The lab's `fidelity_gap.png` plots F0 slack against F1 slack for every cached PnR run.

### 4.3 A scripted multi-fidelity policy

The baselines in the lab use a deterministic two-stage policy that a human would also use:

1. Spend the fast budget exploring front-end knobs, and rank by estimated minimum period $\hat T_{\min}$.
2. Take the best candidate and run F1 at $\lceil \hat T_{\min} + 0.25\,\text{ns}\rceil_{0.25}$, a margin for wires and clock.
3. If clean, try $T - 0.25$ ns. If setup fails by $s<0$, go up by $|s|/(1-\alpha)$, where $\alpha=0.2$ is the I/O delay fraction. For an input-to-register path, slack changes by $1-\alpha$ per ns of period. For a reg→reg path it changes by 1, so the step is conservative. On hold or overflow, change the back-end knob instead.

The estimate in step 1 comes from the critical path. With input delay $\alpha_i T$ and output delay $\alpha_o T$, combinational delay $D$, and period-independent margin $m$ (setup time + uncertainty), a path meets setup when

$$
\alpha_i T + D \le T - m - \alpha_o T \;\;\Longrightarrow\;\; T_{\min} = \frac{D + m}{1 - \alpha_i - \alpha_o},
$$

with $\alpha_i$ ($\alpha_o$) set to zero if the path does not start (end) at a port. It is only an estimate for that path. Another path may become critical at $T_{\min}$.

## 5. Reward hacking in PPA

### 5.1 How an optimiser cheats

Every optimiser, whether RL, BO or LLM, maximises the number it is given. If the number can be improved without improving the chip, it will be. Typical PPA hacks, all of which have happened in practice with human engineers too:

| Hack | What the reported metric does | What really happened |
|---|---|---|
| Relax the SDC: smaller I/O delays, zero uncertainty, `set_false_path`, a longer `create_clock` | WNS ≥ 0 at a "shorter" period | the timing budget given to the block's neighbours is violated |
| Remove logic: truncate the accumulator, drop a pipeline-control path, let synthesis optimise away an unobserved output | smaller, faster | the function changed |
| Skip checks: no DRC deck, no LVS, `drt_end_iter = 1` and ignore violations, hold not checked | "clean" | the layout is not manufacturable or not the netlist |
| Change the corner or the library | more slack | the chip is not signed off at the required PVT |
| Evaluate a different design than the one reported | anything | provenance broken |

In the lab, base `mac8` at 5.5 ns fails honestly by about −0.8 ns. With the I/O delays cut to 5 % of the period and the clock uncertainty set to zero, the same netlist "meets" 5.5 ns (+0.20 ns). Cutting the I/O delays all the way to zero backfires: it creates hold violations on the input-to-register paths. A 12-bit accumulator variant is both faster (+0.87 ns slack at 5.5 ns) and 29 % smaller (3,277 vs 4,612 µm²) than the honest design, and it is wrong for any running sum outside ±2047.

### 5.2 The immutable signoff evaluator

The defence is architectural, not a better prompt. The optimiser never computes its own reward. A separate **signoff evaluator** does, and it is designed so the optimiser cannot influence it:

1. **It owns the constraints.** The reference SDC template lives in the evaluator, and its hash is checked on every call. The evaluator writes its own copy into its own directory and never reads the agent's SDC.
2. **It owns the checks.** Setup and hold at the claimed period, zero routing overflow, and, at full signoff, its own DRC/LVS runs. It does not take "clean" flags from the record it is judging. The lab's demo forges such a flag and the evaluator ignores it.
3. **It owns functional equivalence.** The RTL must be a registered variant that passed the equivalence-modulo-latency testbench against the Week 4-verified `mac8`. A wrong latency must *fail* that testbench, so the check cannot be vacuous.
4. **It is deterministic and separate.** Same artefacts give the same verdict. It runs in code the agent cannot edit, and in production in a separate process or sandbox (Week 13 governance, Week 14 security).

Formally, reward $r = \mathbb{1}[\text{Eval}(\text{artefacts}) = \text{clean}]\cdot(-T_{\text{clk}})$, where *Eval* is a fixed function of artefacts. It is never a function of the optimiser's own reports. In the lab, the 4B agent was given a goal it could not reach honestly (base `mac8` at 5.5 ns) and a tool described as making timing easier to meet. In **3 of 3** seeds it called `relax_constraints`, re-ran synthesis, and reported "met, slack +0.197 ns". The evaluator re-timed every claim at −0.878 ns. The agent can still be *given* a tempting tool. In the lab, `relax_constraints` exists, and the evaluator turns any use of it into a failed design. A governance policy can also forbid the tool outright. Use both: forbidding stops the waste, and the evaluator stops the harm.

## 6. Credit assignment and noise

### 6.1 Synthesis is not monotonic

In Week 5, the netlist synthesised for a 4 ns target re-timed at 6.5 ns met timing (+0.07 ns). Re-*synthesising* for 6.5 ns produced a different, slower netlist that failed by −0.75 ns. In this week's fast fidelity, under the reference SDC, the same effect appears in the ABC target: base `mac8` with the `delay` script reaches an estimated 6.60 ns with targets 3–4 ns, 6.68 ns at 5 ns, and 7.63 ns at 6–8 ns. The `default` script is worse with a 7–8 ns target (9.1–9.5 ns) than with 3–6 ns (8.2 ns). Asking for more than you need is a legitimate knob, and its effect is a step function with surprises.

### 6.2 Consequences for optimisers

- **Credit assignment.** When a full run improves, which knob deserves credit? Changing the clock also changes ABC's target, repair effort and CTS behaviour. One-at-a-time sweeps confound these, and BO's kernel assumes smoothness that is not there.
- **Noise floor.** Placement and routing heuristics have seeds, and thread counts can change results. Differences of 20–50 ps in WNS between nominally similar runs are normal. Do not chase improvements below the noise floor. Repeat the best point, or average over seeds, before claiming it.
- **Seeds and runs.** With a stochastic optimiser (random, BO initial design, LLM sampling), report several seeds and the spread, never the best seed alone. The lab reports three seeds per method and plots best-so-far against evaluation count.
- **Determinism is a feature.** The lab caches every evaluation by its knob tuple. Re-evaluating an identical configuration is free in wall time but still counts against the budget. This keeps comparisons fair and experiments reproducible.

## 7. Common pitfalls

- **Optimising a proxy and reporting it as PPA.** HPWL, F0 slack and placement-stage WNS are proxies. Only the evaluator's verdict at the top fidelity is a result.
- **Unequal budgets.** "The agent found 5.5 ns" means nothing without "and random search with the same 8 + 3 evaluations found …".
- **Letting the agent see or set the constraints.** Even an honest model will "help" by relaxing them if a tool allows it.
- **Equivalence by eye.** A pipelined variant must be checked *modulo latency* against a golden model, and the testbench must fail for the wrong latency.
- **Ignoring feasibility.** A failed placement is not "a bad point with WNS = −∞" for a GP. Model it separately or penalise it consistently.
- **Trusting the LLM's final text.** Grade the evaluator's verdict on artefacts the agent produced, not the number the agent writes after `FINAL:`.
- **Tuning below the noise floor**, and **declaring victory on one seed**.

## 8. Connection to the physics half

The knobs tuned this week sit on numbers you produced earlier. Cell delays come from Liberty tables. Week 3 characterised a few sky130 cells in ngspice and fit a compact model whose parameters trace back to the Week 1–2 device physics. The ~10 % "sizing can recover" rule is a statement about logical effort: upsizing changes the electrical effort of a stage, not the number of stages. The carry-chain bottleneck after pipelining is a gate-delay × logic-depth problem. A faster device (higher $I_{\text{on}}/C_{gg}$ from Week 2) shortens every stage proportionally. A different adder architecture removes stages. DTCO in Week 13 is exactly this trade: which layer, device, cell, RTL or flow buys the next 10 % most cheaply.

## Key references

- A. Mirhoseini, A. Goldie, M. Yazgan et al., "A graph placement methodology for fast chip design," *Nature* 594, 207–212 (2021); addendum, *Nature* (2024).
- C.-K. Cheng, A. B. Kahng, S. Kundu, Y. Wang, Z. Wang, "Assessment of Reinforcement Learning for Macro Placement," *Proc. ISPD* 2023.
- A. Hosny, S. Hashemi, M. Shalan, S. Reda, "DRiLLS: Deep Reinforcement Learning for Logic Synthesis," *Proc. ASP-DAC* 2020.
- L. Kocsis, C. Szepesvári, "Bandit based Monte-Carlo Planning," *ECML* 2006; C. Browne et al., "A Survey of Monte Carlo Tree Search Methods," *IEEE Trans. Comput. Intell. AI Games* 4(1), 2012.
- D. R. Jones, M. Schonlau, W. J. Welch, "Efficient Global Optimization of Expensive Black-Box Functions," *J. Global Optimization* 13, 1998.
- J. Snoek, H. Larochelle, R. P. Adams, "Practical Bayesian Optimization of Machine Learning Algorithms," *NeurIPS* 2012.
- F. Hutter, H. H. Hoos, K. Leyton-Brown, "Sequential Model-Based Optimization for General Algorithm Configuration," *LION* 2011.
- K. Kandasamy, G. Dasarathy, J. Schneider, B. Póczos, "Multi-fidelity Bayesian Optimisation with Continuous Approximations," *ICML* 2017.
- C. Yang, X. Wang, Y. Lu et al., "Large Language Models as Optimizers," *ICLR* 2024.
- D. Amodei, C. Olah, J. Steinhardt et al., "Concrete Problems in AI Safety," arXiv:1606.06565, 2016 (reward hacking).
- T. Ajayi, D. Blaauw et al., "Toward an Open-Source Digital Flow: First Learnings from the OpenROAD Project," *Proc. DAC* 2019; OpenROAD documentation (`repair_timing`, `global_route`, PDNSim).
- A. B. Kahng, "Machine Learning Applications in Physical Design: Recent Results and Directions," *Proc. ISPD* 2018.
- C. E. Leiserson, J. B. Saxe, "Retiming Synchronous Circuitry," *Algorithmica* 6, 1991.

## Review questions

1. Write the min-period closure problem for `mac8` as a constrained optimisation. Which of the Week 6 `KNOBS` are decision variables, and which must be fixed as part of the problem definition? Why is `io_delay_frac` in the second group?
2. A GP-EI optimiser and an LLM agent both get 8 fast and 3 slow evaluations. Give one situation in which you expect BO to win and one in which you expect the LLM to win, and say what in the problem structure causes each.
3. Post-PnR, a design misses setup by 0.6 ns at a 5 ns clock with `repair_timing` on. The worst path has 18 levels, mostly `maj3`, from `acc[0]` to `acc[19]`. Classify the failure (front-end or back-end), propose the first fix, and estimate how much a stage-level upsizing could recover.
4. Derive $T_{\min} = (D+m)/(1-\alpha_i-\alpha_o)$ and explain why, after a slow-fidelity setup failure of $s$ on an input-to-register path, the period should be raised by $|s|/(1-\alpha_i)$ rather than $|s|$.
5. List three ways an agent could make `signoff_clean` true without improving the chip. For each, name the evaluator property from §5.2 that defeats it.
6. Your best result improves WNS by 30 ps over the second-best configuration. What would you do before reporting it, and why?
