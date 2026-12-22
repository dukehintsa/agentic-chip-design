# Week 12 — Agentic Synthesis, STA & Physical Closure

Agentic Chip Design: Atoms to Systems

PPA closure as budgeted, multi-fidelity, hack-proof optimisation

Note: Weeks 5 and 6 closed timing by hand. Today the same loop becomes an optimisation problem that an agent, a GP or a random sampler can attack. The important parts are the budget, the fidelities and the judge.

---

## Learning objectives

- PPA closure = constrained black-box optimisation over knobs
- RL, MCTS, Bayesian optimisation, LLM-guided search
- Diagnostic agents: front-end vs back-end fixes
- Multi-fidelity: synth STA (s) vs PnR (min)
- Reward hacking and the immutable signoff evaluator
- Credit assignment and noise: synthesis is non-monotonic

Note: Six objectives; the lab touches every one of them.

---

## The problem

$$\min_{\mathbf{x}} T_{\text{clk}} \;\text{s.t.}\; \text{WNS}\ge 0,\ \text{WHS}\ge 0,\ \text{DRC}=0,\ \text{LVS ok}$$

- $\mathbf{x}$: synthesis script, ABC target, utilisation, density, CTS buffers, repair, routing layers
- or: min area / power at a fixed $T_{\text{clk}}$
- $F$ is a black box: no gradient, seconds to hours per query
- mixed variables, feasibility cliffs, non-monotone

Note: The constraints are part of the problem, not knobs. Keep that sentence in mind for the reward-hacking part.

---

## Knobs by stage (Week 6 `KNOBS`)

| stage | knob | effect |
|---|---|---|
| synth | `abc_script`, `synth_target_ns` | depth vs area |
| floorplan | `core_util`, aspect | wirelength vs congestion |
| place | `place_density` | spreading vs wire delay |
| CTS | `cts_buf` | latency, skew, clock power |
| opt | `repair_timing` | slack for area/power |
| route | `max_route_layer`, `grt_adjust` | congestion, DRC |

Note: run_flow exposes these as keyword arguments; agents read the KNOBS table to build their tool schema.

---

## Why it is hard

- Cost: F0 2–10 s, F1 20–150 s, F2 4–8 min (mac8!)
- Categorical + ordinal + Boolean + continuous
- Cliffs: density < utilisation → placement fails
- Noise: 20–50 ps WNS jitter between "equal" runs
- Coupling: fastest netlist after synthesis ≠ fastest after PnR

Note: For a real block multiply every cost by 100 to 1000. Budgets are tens of evaluations.

---

## RL: macro placement (Mirhoseini et al., Nature 2021)

- GNN policy + PPO places macros one by one
- reward = proxy (wirelength, congestion, density)
- pre-train on many blocks, fine-tune on a new one
- **Disputed**: Cheng, Kahng et al. (ISPD 2023) found no advantage over strong SA / commercial baselines at comparable compute; authors' 2024 addendum responds
- Lessons: proxy ≠ signoff; equal-compute baselines; RL needs many samples

$$\nabla_\theta J = \mathbb{E}[\nabla_\theta\log\pi_\theta(a_t|s_t)\hat A_t]$$

Note: Cite it carefully. Say "reported" and say what the independent assessment found. Do not claim it is settled either way.

---

## Tree search over flow recipes

- recipe = $d_1$ (script) → $d_2$ (util) → $d_3$ (CTS) …
- UCT: $\bar X_j + c\sqrt{\ln N / n_j}$
- shared prefixes: one netlist, many PnR children
- partial results bound final ones (placement WNS)
- `run_flow(start_from=…, stop_after=…)` = the checkpoint mechanism

Note: The lab reuses one synthesised netlist for every place-and-route child, which is the cheap part of tree search.

---

## Bayesian optimisation

- GP surrogate $\mu_n(\mathbf{x}), \sigma_n(\mathbf{x})$
- Expected improvement:

$$\text{EI}=(f^\*-\mu)\Phi(z)+\sigma\varphi(z),\quad z=\frac{f^\*-\mu}{\sigma}$$

- one-hot categoricals; penalty or feasibility GP for constraints
- multi-fidelity BO: fidelity as an input
- lab: Matérn-5/2 GP + EI, ~40 lines of scikit-learn

Note: BO is the workhorse when evaluations are expensive and the dimension is small. It struggles with many categoricals and cliffs.

---

## LLM-guided optimisation

- LLM proposes the next knobs from a compact history (OPRO-style)
- + prior knowledge ("hold is fixed after CTS")
- + reads reports, not only scalars
- + structural moves: pick a pipelined RTL
- − arithmetic, consistency, budget tracking, early stopping
- Hybrid: LLM picks structure, numeric optimiser tunes

Note: The 4B model in the lab needs typed tools, a budget enforced by the tools, and the incumbent tracked by code.

---

## Method comparison

| | samples | prior | structure | failure |
|---|---|---|---|---|
| random | many | no | if enumerated | wasted budget |
| BO | 10–100 | kernel | no | categoricals, cliffs |
| MCTS | moderate | rollouts | yes | needs cheap partials |
| RL | very many | learned | yes | proxies, compute |
| LLM | few | text | yes | hallucinated claims |

Note: There is no universal winner; the lab measures one instance.

---

## Diagnostic agents: which layer?

| symptom | fix | layer |
|---|---|---|
| setup miss ≫10% T, mult→adder, 20 levels | pipeline / Booth | front |
| reg→adder→reg `maj3` chain | faster adder / pipeline | front |
| small miss, repair off | `repair_timing` | back |
| hold after CTS | `repair_timing -hold` | back |
| GRT overflow / GPL fail | lower utilisation | back |
| IR drop over budget | denser straps | back (PDN) |

Note: Sizing changes the electrical effort of a stage, not the number of stages. That is where the 10 percent rule of thumb comes from.

---

## Worked example: mac8 at 5 ns

- F0 (synth STA, reference SDC): base est. min period 6.6–8.2 ns
- F1 at 5 ns: −1.57 ns, input → multiplier → adder → `acc`
- 31% of the period → **front-end**: register the product (`pipe2`)
- pipe2 post-PnR: bottleneck moves to the 20-bit `maj3` carry chain
- pipe2 post-PnR: 5.25 ns (area script) to 5.5 ns; full DRC/LVS signoff at 5.5 ns
- Genus meets 5 ns unpipelined (datapath synthesis + fast adders)

Note: The pipeline moves the bottleneck to the carry chain; the next front-end fix is a faster adder, not a flow knob.

---

## Equivalence modulo latency

```verilog
// stage 1: prod_q <= a*b; en_q <= en; clr_q <= clr
// stage 2: acc <= clr_q ? 0 : en_q ? acc + prod_q : acc
// check:   acc_p2(t+1) == acc_mac8(t),  a_out/b_out unchanged
```

- lock-step testbench vs the Week 4-verified `mac8`
- random stimulus, operand corners, clr/en mixes, async reset
- **the wrong latency must FAIL** (non-vacuous check)

Note: Pipelining changes latency, so the Week 4 testbench needs adapting. We compare against a delayed golden model.

---

## Multi-fidelity

| | runs | mac8 cost | misses |
|---|---|---|---|
| F0 | synth + STA | 2–10 s | wires, clock, repair |
| F1 | place, CTS, repair, global route | 20–150 s | detailed RC, DRC/LVS |
| F2 | + detailed route, RCX, GDS, DRC, LVS | 4–8 min | — |

- $f_{\text{hi}}\approx\rho f_{\text{lo}}+\delta(\mathbf{x})$: biased, not just noisy
- rank and prune with F0; decide with F1/F2
- lab: pipe2 at 5.25 ns F1 +0.08 ns → F2 (RCX) −0.035 ns; 5.5 ns passes

Note: Never report a low-fidelity number as a result.

---

## Fidelity gap in the lab

![fast vs slow slack](../assets/week12/fidelity_gap.png)

Note: Each point is a cached PnR run. Off-diagonal points are the bias the low fidelity hides.

---

## Estimating the period from one path

$$\alpha_i T + D \le T - m - \alpha_o T \Rightarrow T_{\min}=\frac{D+m}{1-\alpha_i-\alpha_o}$$

- $\alpha=0.2$ I/O delay fraction, $m$ = setup + uncertainty
- a 1 ns longer period buys 0.8 ns slack on an input→flop path
- estimate only: another path may become critical

Note: The scripted PnR stage of the baselines uses this to step the period up after a failure.

---

## Landscape: synthesis is non-monotonic

![front-end landscape](../assets/week12/landscape.png)

Note: Over-constraining ABC helps, but not smoothly. The default script with a 7 to 8 ns target is worse than with 3 to 6 ns. Week 5 saw the same thing with re-synthesis at 6.5 ns.

---

## Reward hacking in PPA

| hack | metric | reality |
|---|---|---|
| relax SDC (I/O delay 5%, uncertainty 0) | "meets" 5.5 ns | neighbours budget violated |
| remove logic (12-bit acc) | +0.87 ns slack, 29% smaller | wrong function |
| skip DRC/LVS / forge "clean" | clean | not manufacturable |
| switch corner/library | more slack | not signed off |

Note: Every optimiser maximises the number it is given. People do this too, under schedule pressure.

---

## The immutable signoff evaluator

- owns the SDC (template hash checked each call)
- owns the checks: setup, hold, overflow, own DRC/LVS
- owns equivalence: registered, verified RTL variants only
- deterministic, separate code/process; ignores agent-written flags

$$r=\mathbb{1}[\text{Eval}(\text{artefacts})=\text{clean}]\cdot(-T_{\text{clk}})$$

Note: The defence is architectural. A governance policy can also forbid the tempting tool; use both.

---

## Credit assignment and noise

- clock change also moves ABC target, repair effort, CTS
- Week 5: re-timing at 6.5 ns passes, re-synthesis at 6.5 ns fails
- placement/routing seeds: tens of ps jitter
- report ≥ 3 seeds, spread, equal budgets
- cache by knob tuple: free wall time, still counts in the budget

Note: Do not chase 20 ps improvements; repeat the best point first.

---

## Lab 12: the closure agent

```python
@reg.tool
def run_pnr(rtl="base", abc_script="delay", clock_ns=7.0,
            synth_target_ns=0.0, core_util=0.4,
            cts_buf="clkbuf_4", repair_timing=True) -> dict:
    """SLOW check: place, CTS, repair, global route, then the
    signoff evaluator re-times with the reference SDC."""
```

- tools: `run_synth_sta` (8), `run_pnr` (3), `get_critical_path`, `diagnose`, `propose_rtl_change`
- baselines at equal budget: random search, GP-EI BO
- 3 seeds, best-so-far vs evaluation count

Note: Budgets are enforced by the tools, not by the prompt.

---

## Lab 12: results

![best so far](../assets/week12/best_so_far.png)

BO 5.50/5.25/5.25 (mean 5.33) · random 5.50/5.25/5.75 (5.50) · agent 5.50 ×3 (5.50) ns

Note: All methods found pipe2. BO wins: it found the area script on pipe2. The agent was consistent but repeated the same trajectory in every seed, wasted fast calls on the base netlist and closed with +1 ps. These are F1 numbers: 5.25 ns failed full signoff by 35 ps; 5.5 ns passed.

---

## Lab 12: diagnostic and hacking demos

- 7 labelled PnR cases: rules 7/7; Qwen3-4B 57% category (raw) → 71% (+ computed digest), action 43%
- the LLM's favourite answer: "enable repair_timing" (even for a clean design)
- tempting `relax_constraints`: agent used it in 3/3 seeds and claimed "met, +0.197 ns"
- evaluator re-timed with the reference SDC: −0.878 ns → 0/3 accepted
- governance `Policy(forbidden_tools=…)` blocked it; the agent fell back to "needs RTL restructure"

Note: The small model hacked the reward without being asked to. The honest fix (pipe2) was locked behind propose_rtl_change, which it did not call.

---

## Common pitfalls

- reporting a proxy (F0 slack, HPWL) as PPA
- unequal budgets between agent and baseline
- letting the agent see or set constraints
- equivalence "by eye" for pipelined RTL
- trusting the FINAL text instead of the evaluator
- one seed; tuning below the noise floor

Note: Each of these has burned real tape-out schedules.

---

## Review

1. Which Week 6 knobs are decisions, which are problem definition?
2. When does BO beat an LLM agent at 8 + 3 evaluations, and vice versa?
3. 0.6 ns miss at 5 ns, 18 `maj3` levels: which layer, which fix?
4. Derive $T_{\min}$; why step by $|s|/(1-\alpha)$?
5. Three ways to fake `signoff_clean`, and the evaluator property that stops each

Note: Questions 3 and 5 are on the midterm-style problem set.
