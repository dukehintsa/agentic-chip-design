# Week 10: Agentic circuit sizing and macro closure

!!! abstract "Where this week sits"
    Week 3 simulated a SKY130 6T SRAM cell at one sizing and one corner: read SNM 417 mV, hold SNM
    708 mV at 1.8 V. Week 9 turned single simulations into closed-loop searches with Bayesian
    optimization and an LLM agent. This week we do the same for **circuits**, where two new
    difficulties appear. First, the specification is statistical. An SRAM macro with $10^6$ cells
    must work for essentially every cell, so the relevant failure probabilities are $10^{-6}$ to
    $10^{-9}$, far beyond what plain Monte Carlo can see. Second, there are several objectives owned by
    different "experts": stability, read current, leakage, area. That is a natural fit for
    **multi-agent** patterns, and it is also where they most easily go wrong.

!!! info "Capstone proposal due this week"
    Your capstone proposal is due at the end of Week 10. It is two pages: spec, abstraction layers,
    tools, non-LLM baseline, metrics and risks. See the [capstone page](../capstone.md) for the
    hard requirements and the timeline. The patterns from this week (specialist agents, an arbiter,
    equal-budget baselines, high-sigma verification) make good building blocks. "SRAM macro
    closure" is one of the listed example projects.

## Learning objectives

By the end of this week you should be able to:

1. Formulate transistor sizing as a constrained optimisation problem and recognise when it is convex
   (geometric programming) and when it is a black box.
2. Explain 6T SRAM read stability, write ability and hold stability in terms of device strength
   ratios. Compute a static noise margin and a write margin from VTCs, and explain the effect of word-line
   under-drive, negative bit line and cell-VDD boost.
3. Estimate sense-amplifier offset from Pelgrom mismatch and translate it into a bit-line swing and
   a read-current requirement.
4. Relate cell failure probability, array size and yield. Explain why $10^{-9}$-level failure
   probabilities ("6σ") are needed and why brute-force Monte Carlo cannot reach them.
5. Derive mean-shift importance sampling, find the most probable failure point with the HL-RF
   iteration, and estimate the variance of the IS estimator.
6. Design a multi-agent loop (proposer/critic, specialists per objective, arbiter), put guards around
   it, and compare it fairly against random search and BO at equal evaluation budget.

## 1. Sizing as constrained optimisation

### 1.1 Digital: geometric programming

For a chain of logic gates with logical effort $g_i$, parasitic delay $p_i$ and sizes $x_i$, the
Elmore-type delay is a **posynomial** in the sizes:

$$
D(x) = \sum_i \left(p_i + g_i \frac{C_{i+1}(x)}{C_i(x)}\right),\qquad C_i \propto x_i
$$

Area $\sum_i a_i x_i$ and power are posynomials too. Minimising area subject to $D \le D_{max}$ is
a **geometric program**. With the change of variables $x_i = e^{y_i}$ it becomes convex, so the
global optimum is found in milliseconds (Boyd et al., "Digital circuit optimization via geometric
programming", 2005). Commercial gate sizers in synthesis and place-and-route solve variants of this
with Lagrangian relaxation over whole netlists. **No agent is needed** for this part. If a problem is
convex, solve it.

### 1.2 Analog and memory: black boxes with statistics

An SRAM cell is different on three counts:

* The metrics (SNM, write margin) come from **nonlinear DC solutions** (butterfly curves). They are
  not posynomials.
* The constraints are on **tails of distributions** caused by random mismatch, not on nominal
  values.
* Some knobs are not widths at all: assist voltages, timing, supply.

So the problem is

$$
\min_{x}\ \text{Area}(x)\quad \text{s.t.}\quad
P_{fail,read}(x) \le p^*,\ P_{fail,write}(x) \le p^*,\ I_{read}(x) \ge I_{min},\ I_{leak}(x) \le I_{max}
$$

where $x$ contains the widths and the assist settings, and each $P_{fail}$ is an expensive
statistical estimate. In the lab, $x = (W_{PD}, W_{PG}, W_{PU}, V_{WL,ud}, V_{NBL})$ at
$V_{DD} = 0.9$ V with SKY130 1.8 V devices ($L = 0.15$ µm). Constraints are expressed as
$\beta \ge 6$, where $\beta$ is the sigma distance to failure defined in Section 4. The required
read current is $\ge 8$ µA, and the hold leakage $\le 10$ pA.

## 2. The 6T SRAM cell

```text
            VDD                VDD
             |                  |
           PU_L               PU_R
   BL --PG_L-- Q  <-------->  QB --PG_R-- BLB         WL drives both PG gates
           PD_L               PD_R
             |                  |
            GND                GND
```

### 2.1 Three operations, three ratio conditions

* **Hold** (WL = 0): two cross-coupled inverters. The hold SNM is large: 708 mV at 1.8 V in Week 3.
* **Read** (BL, BLB precharged to VDD, WL = 1): the node storing 0, say Q, is pulled up through
  PG_L while PD_L holds it down. Q rises to a "read bump" $V_{read}$. If $V_{read}$ exceeds the trip
  point of the other inverter, the cell flips: a **read upset**. Stability needs PD stronger than PG.
  The **cell ratio** $CR = (W/L)_{PD}/(W/L)_{PG}$ is typically 1.5–2.5.
* **Write** (BL = 0 on the side storing 1): PG_L must overpower PU_L and pull Q below the trip point of
  the right inverter. Write ability needs PG stronger than PU. The **pull-up ratio**
  $PR = (W/L)_{PU}/(W/L)_{PG}$ is typically ≤ 1. With SKY130 the PMOS is already weak: about
  200 µA/µm against about 470 µA/µm for the NMOS at 1.8 V (Week 3 tables).

Read wants a *weak* PG, write wants a *strong* PG. This conflict is the reason for assists.

### 2.2 Static noise margin and write margin

The read SNM (Seevinck, List & Lohstroh 1987) is the side of the largest square that fits inside
the smaller lobe of the butterfly plot. The butterfly is the VTC of one half-cell plotted together
with the mirrored VTC of the other. Rotating the plane by 45° turns "largest square" into "largest
vertical gap / √2". `snm_butterfly` (Week 3) and its vectorised version `snm_batch` (this week)
compute exactly that.

For writing we use the **static write-trip criterion**. With QB = 0, Q sits at $V_{Q,w}$, where the
PU_L current equals the PG_L current into the bit line at $-V_{NBL}$. The write succeeds if
$V_{Q,w}$ is below the switching threshold $V_M$ of the right half-cell. So

$$
WM = V_{M,R} - V_{Q,w} > 0
$$

This is a first-order static check. Dynamic write (finite WL pulse, bit-line RC) needs transient
simulation, which we leave as an exercise.

At 0.9 V, our table-model evaluator gives these values for the Week 3 sizing (PD/PG/PU = 0.84/0.42/0.42 µm):
read SNM = 211 mV, write margin = 423 mV, read current = 8.1 µA, hold leakage = 7.3 pA. SKY130 ngspice
on the same cell at 1.0 V and 1.2 V agrees with the evaluator to within 20–30 mV on SNM. The
evaluator is systematically slightly *low*, i.e. conservative. The tutorial verifies the final designs.

### 2.3 Assist schemes

| Assist | When | What it does | Cost |
|---|---|---|---|
| **WL under-drive** ($V_{WL} = V_{DD} - \Delta$) | read | weakens PG → lower read bump → higher read SNM | lower read current (slower) |
| **Negative bit line** ($V_{BL} = -\Delta$) | write | raises PG $V_{GS}$ and $V_{DS}$ → stronger write | charge pump / boost capacitor, energy, reliability of PG oxide |
| **Cell-VDD boost** (or collapse) | read (boost) / write (collapse) | boost strengthens the cross-coupled inverters for read; collapse weakens PU for write | separate cell supply, area, settling time |
| WL over-drive | write | stronger PG | hurts half-selected cells in the same row |

Assists change the **shape** of the trade-off. Without them, the only knobs are three widths, and
read and write pull PG in opposite directions. With them, the designer can fix read with WL
under-drive and write with NBL, and spend area only where it is cheapest. In the lab's toy area model,
NBL costs 0.3 µm² per 100 mV (peripheral charge pump amortised over a 256-row column). Widening PG
from 0.42 to 0.60 µm costs 0.43 µm². That is exactly the kind of non-obvious comparison an
optimiser, or a well-prompted agent, should discover.

## 3. Sense amplifiers and offset

The bit line does not swing fully during a read. A latch-type sense amplifier resolves a small
differential $\Delta V_{BL}$, developed in time

$$
t_{BL} = \frac{C_{BL}\,\Delta V_{BL}}{I_{read}}
$$

The SA has an input-referred **offset** caused by mismatch of its input pair and latch:

$$
\sigma_{os} \approx \sqrt{2}\,\sigma_{V_t,\,pair} = \sqrt{2}\,\frac{A_{V_t}}{\sqrt{W L}}
$$

which is dominated by the input pair. To read correctly with failure probability $p$, you need
$\Delta V_{BL} \ge k\,\sigma_{os}$ with $k = -\Phi^{-1}(p)$, plus margin for bit-line leakage and
coupling. **Worked example.** Input pair W/L = 2 µm/0.3 µm, $A_{V_t}$ = 5 mV·µm, so
$\sigma_{V_t} = 5/\sqrt{0.6} = 6.5$ mV and $\sigma_{os} = 9.1$ mV. For $p = 10^{-9}$ per
column-read, $k = 6.0$, so $\Delta V_{BL} \ge 55$ mV. With $C_{BL}$ = 100 fF (256 cells) and
$I_{read}$ = 8 µA from our cell, $t_{BL}$ = 100 fF × 55 mV / 8 µA ≈ 0.69 ns. This connects the cell's
read current (a cell-level variable) to the macro's access time. Halving $I_{read}$, e.g. by heavy WL
under-drive, doubles this part of the access time. The SA offset is itself a statistical spec, and
SA designs are verified with exactly the importance-sampling machinery of Section 5.

## 4. Mismatch, Monte Carlo and yield

### 4.1 Pelgrom's law

Random dopant fluctuation, line-edge roughness and gate-granularity effects average over the gate
area. For two nominally identical devices (Pelgrom, Duinmaijer & Welbers 1989):

$$
\sigma(\Delta V_t) = \frac{A_{V_t}}{\sqrt{W L}}
$$

A rule of thumb is $A_{V_t} \approx 1$ mV·µm per nm of oxide thickness. SKY130's 1.8 V devices have
$t_{ox} \approx 4$ nm, so we use $A_{V_t}$ = 5 mV·µm for both device types. **This is an assumption
of the lab, not a SKY130 foundry number**; the PDK's own statistical models would be the reference.
We use the per-device form $\sigma_{V_t} = A_{V_t}/\sqrt{WL}$, so a minimum PG
(0.42 × 0.15 µm²) has $\sigma_{V_t}$ = 20 mV, and the PD at 0.84 µm has 14 mV. Week 2 decomposed
nanosheet variability into RDF, LER, thickness and work-function components. Pelgrom's area law
summarises all of them for circuit design.

### 4.2 Why plain Monte Carlo cannot reach high sigma

Draw $n$ samples of the six $\Delta V_t$, evaluate the cell, count failures $k$. Then
$\hat p = k/n$ and the relative standard error is

$$
\frac{\mathrm{se}(\hat p)}{p} = \sqrt{\frac{1 - p}{n\,p}} \approx \frac{1}{\sqrt{n p}}
$$

A 10 % relative error needs $n \approx 100/p$ samples. An array of $N$ cells with independent cell
failure probability $p$ has yield $Y = (1 - p)^N \approx e^{-Np}$. For a 1 Mb array ($N \approx 10^6$)
at $Y = 99.9\,\%$ without redundancy, $p \le 10^{-9}$ (about 6.0σ one-sided), and brute force would
need about $10^{11}$ cell simulations. With ECC and redundancy the requirement relaxes to about
$10^{-6}$–$10^{-7}$ (4.8–5.2σ), which is still $10^8$–$10^9$ samples. Our evaluator does roughly 700
cells per second for the write check, so $10^9$ samples would take about 16 days.

### 4.3 Sigma as a design variable

It is convenient to express failure probability as an equivalent sigma, $\beta = -\Phi^{-1}(p)$, and
to write the specification as $\beta \ge 6$. If the failure boundary were a hyperplane in the space
of normalised mismatch $z$ ($\Delta V_{t,i} = \sigma_i z_i$), then $p = \Phi(-\beta)$ exactly, where
$\beta$ is the distance from the origin to the plane. For curved boundaries $\Phi(-\beta)$ is the
first-order reliability method (FORM) approximation. Section 5 shows how to find $\beta$ and how
to correct FORM with importance sampling.

## 5. Importance sampling

### 5.1 The identity

Let $\varphi(z)$ be the standard normal density of the mismatch and $F$ the failure region. For any
density $q$ that is positive wherever $\varphi \mathbb{1}_F$ is:

$$
P_f = \int \mathbb{1}_F(z)\,\varphi(z)\,dz = \int \mathbb{1}_F(z)\,\frac{\varphi(z)}{q(z)}\,q(z)\,dz
= \mathbb{E}_q\!\left[\mathbb{1}_F(z)\,w(z)\right],\qquad w = \frac{\varphi}{q}
$$

Sampling $z_j \sim q$ gives the unbiased estimator $\hat P_f = \frac1n \sum_j \mathbb{1}_F(z_j)\,w(z_j)$
with variance $\frac1n\big(\mathbb{E}_q[\mathbb{1}_F w^2] - P_f^2\big)$. The ideal
$q^* \propto \mathbb{1}_F \varphi$ has zero variance but needs $P_f$ to normalise it. A good $q$ puts
its mass where $\mathbb{1}_F \varphi$ is large.

### 5.2 Mean shift

The simplest good choice is the standard normal shifted to a point $z^*$ on the failure boundary,
$q(z) = \varphi(z - z^*)$. Then

$$
w(z) = \frac{\varphi(z)}{\varphi(z - z^*)} = \exp\!\left(-z^\top z^* + \tfrac12 \lVert z^* \rVert^2\right)
$$

About half the samples now land in the failure region, and the weights correct for having pushed
them there. The best single shift is the **most probable failure point** (MPFP): the point of $F$
closest to the origin, i.e. with the largest $\varphi$. Its norm is $\beta$.

### 5.3 Finding the MPFP: the HL-RF iteration

With limit state $g(z) > 0$ for pass, the Hasofer–Lind / Rackwitz–Fiessler iteration linearises
$g$ at the current point and jumps to the closest point of the linearised boundary:

$$
z_{k+1} = \frac{\nabla g(z_k)^\top z_k - g(z_k)}{\lVert \nabla g(z_k) \rVert^2}\,\nabla g(z_k)
$$

Each step costs $d + 1 = 7$ evaluations with forward differences, batched into one vectorised
call. On smooth limit states it converges in 3–6 steps. SRAM limit states are not smooth in the
useful sense. The write margin is almost flat near the nominal point and then falls off a cliff
when the pull-up starts winning, so the linearisation at the origin points almost anywhere. In our
first version of the lab, plain HL-RF jumped between the origin and the 12σ cap. For a cell with
50 mV of negative bit line it returned $\beta_{write}$ = 0.06 instead of 6.9, and the optimisers
learned to avoid the assist for that reason alone. The lab now uses the HL-RF step only for a
**direction** $u_k$. A batched search along the ray $t\,u_k$ (49 points, 0–12σ) then puts the
iterate exactly on the boundary, steps after the first are damped by ½, and the closest boundary
point found is returned. On three test cells this matches a Nelder–Mead minimisation of the ray
distance to within 0.03σ. The cost is about 60 evaluations per step, still in two vectorised calls.
Treat any reliability index from a search as a claim to check. Monotone trends (more assist, larger
β) and a ray scan are cheap tests. The direction of $z^*$ is the physics of the failure. For
the write failure at 0.8 V the lab finds $z^* \approx$ (0.0, +2.4, −1.6, −0.1, 0.0, 0.0) in units of
σ, ordered (PD_L, PG_L, PU_L, PD_R, PG_R, PU_R). That reads: PG_L's $V_t$ up (weaker pass gate) and
PU_L's $|V_t|$ down (stronger pull-up), while the right half barely matters. That is the textbook
write failure, the pass gate losing the fight against the pull-up.

### 5.4 Two failure regions: mixtures

Read failure is symmetric: either lobe of the butterfly can collapse. The MPFP of lobe 2 is the
mirror image of lobe 1's (swap the halves). A single shift samples only one region and
underestimates $P_f$ by about 2×. The fix is a **mixture** proposal
$q = \tfrac12\varphi(z - z^*_1) + \tfrac12\varphi(z - z^*_2)$, with weight $w = \varphi/q$. Kanj,
Joshi and Nassif (2006) introduced mixture importance sampling for SRAM at DAC. Note that the SNM, being a
min over lobes, is **not differentiable** at the symmetric point. The lab searches for the MPFP on
lobe 1 alone (a smooth function) and mirrors it.

### 5.5 Numbers from the lab

| Case | β (HL-RF) | FORM $k\,\Phi(-\beta)$ | IS (n = 2000) | brute-force MC |
|---|---|---|---|---|
| A: write, Week-3 cell, 0.8 V | 2.89 | 1.9e-3 | 1.85e-3 ± 0.08e-3 | 1.6e-3 ± 0.2e-3 (n = 40,000, 65 fails) |
| B: read SNM < 160 mV, aggressive cell (0.42/0.84/0.42), 1.0 V | 2.22 | 2.6e-2 (k = 2) | 2.4e-2 ± 0.1e-2 | 2.3e-2 ± 0.12e-2 (n = 16,000, 372 fails) |
| C: write, Week-3 cell, 0.9 V (lab operating point) | 4.60 | 2.1e-6 | 2.0e-6 ± 0.10e-6 | would need ~1.9e8 samples |

In case A, IS with 2000 samples (2 s plus the MPFP search) has a 4 % relative error. MC with 20×
more samples (52 s) has a 12 % error. IS and MC agree within about one combined standard error in
both A and B. In case C, at the lab's operating point, brute force would need about
$1.9\times10^8$ samples for the 5 % relative error that IS reaches with 2000.

Here FORM is within 4–11 % of IS, because these boundaries are only mildly curved near $z^*$. That
agreement depends on having the right $\beta$. With the oscillating HL-RF of Section 5.3, our first
run reported $\beta$ = 2.04 for case B and 4.47 for case C, and FORM came out 1.7× and 1.9× too
high. IS was unaffected: it uses $z^*$ only to place samples, and a slightly wrong shift costs
variance, not bias. The sensitivity is easy to estimate. Since
$d\ln\Phi(-\beta)/d\beta \approx -\beta$, an error of 0.13σ at $\beta$ = 4.6 is already a factor
of 1.8 in probability.

## 6. Multi-agent patterns for sizing

### 6.1 Patterns

* **Proposer / critic** (self-refine, debate): one agent proposes a design, another critiques it
  against the spec, the first revises. It works when the critique is grounded in tool outputs, not
  in the critic's opinion (Madaan et al. 2023; Du et al. 2023).
* **Specialists per objective**: one agent per concern, each with only the tools and metrics it
  needs. The stability agent sees SNM, write margin and β. The area/leakage agent sees area, read
  current and leakage. Small tool sets suit small models (Week 8), and separation stops an agent
  from "trading" a metric it does not understand.
* **Arbiter / negotiation**: a third agent, or a deterministic rule, merges or chooses between
  proposals. Options include pick-best-feasible, split-the-difference, or ask for a compromise
  evaluation.
* **Blackboard**: all agents read and write a shared state (incumbent, history). The orchestrator
  owns it.

### 6.2 What goes wrong

* **Budget explosion**: every agent wants to "just check" a few designs. Count every evaluation
  against one shared budget, including the orchestrator's evaluations of proposals.
* **Deadlock / oscillation**: stability widens PD, area shrinks it again, round after round. The
  arbiter needs a monotone acceptance rule: never replace a feasible incumbent by an infeasible
  one.
* **Sycophancy and hallucinated agreement**: the arbiter "accepts" a proposal because the proposer
  sounded confident. Give the arbiter the **measured** metrics of every candidate, not the
  proposers' prose.
* **Silent non-compliance**: a small model forgets to call `propose`. The orchestrator must detect
  this (no proposal recorded) and fall back, and the run report must count how often it happened.

### 6.3 Fair comparison

A multi-agent system is a policy like any other (Week 9). Compare it with random search and GP-BO at
the same number of evaluations, over at least three seeds, and plot best-feasible-area against
evaluations. Report LLM calls and wall-clock time separately. In the lab, the multi-agent loop
starts from the Week 3 sizing. It is infeasible at 0.9 V ($\beta_{write}$ = 4.6 < 6). Our results at 24
evaluations, as best feasible area: GP-BO 4.84 µm² on 3/3 seeds, random search 5.78 µm² on 2/3, and
the Qwen3-4B team 5.95 µm² on 2/3. The team made zero tool-call errors in 148 LLM calls, and every
decision comes with a rationale next to measured numbers. It lost for three reasons visible in the
traces:

* An early structural choice, 50 mV of WL under-drive, was never revisited. It costs read current,
  and the team paid for that with a wider pass gate.
* One specialist (stability) wrote its tool call as text in 8 of 14 rounds, so its proposals were
  lost.
* The arbiter described infeasible designs as feasible.

The last point is why feasibility is computed by the orchestrator and never taken from an agent's
prose. Interpretability is real, but it is not a substitute for a good optimiser on a small
continuous problem.

## 7. Common pitfalls

* **Nominal-only sizing.** A cell with 211 mV nominal read SNM can still fail at 1e-6 if the SNM
  standard deviation is 25 mV. Always report β or $P_f$.
* **Mixing per-device and pair Pelgrom formulas.** $\sigma(\Delta V_t)$ of a *pair* is √2 larger
  than $\sigma(V_t)$ of one device. Be explicit about which one you use.
* **Single-shift IS on a symmetric problem.** It underestimates by the number of missed failure
  regions. Use mixtures, or check with a moderate-sigma MC.
* **Trusting FORM, or a single β.** FORM error grows exponentially with the error in β: an error
  of 0.13σ at β = 4.6 made FORM 1.9× off in our first run. On curved boundaries FORM is off even
  with the right β. FORM gives a direction, IS gives the number.
* **Verifying with the same model you optimised.** The fast evaluator is a table model built from
  SKY130 ngspice, but the final word comes from SPICE itself. The tutorial re-simulates every final
  design, and its most probable failure point, in one batched ngspice deck.
* **SKY130 library load time.** Each ngspice run spends 20–80 s loading models. Batch everything into
  one deck (the lab puts 7 half-cells per design × all designs on one swept input) and never put
  SPICE in the inner loop.

## 8. Connection to the physics half

The mismatch you sample is the variability of Week 2: random dopants, line-edge roughness, sheet
thickness and work-function granularity, summarised by one Pelgrom coefficient. The device currents
come from SKY130 BSIM4 models in ngspice (Week 3), tabulated over $V_{GS} \times V_{DS}$. This is the
same "compress the physics into a fast model, verify against the slow one" pattern as the VS model in
Week 3 and the calibrated nanosheet model in Week 9. The butterfly and SNM code is Week 3's. Finally,
the high-sigma tail depends on the subthreshold slope and DIBL that you extracted in Weeks 2 and 3:
at 0.9 V the SKY130 devices run close to threshold, and an extra 10 mV of $\Delta V_t$ changes the
nfet current by about 10 % at $V_{GS}$ = 0.9 V and by about 25 % near threshold ($V_{GS}$ = 0.6 V).

## Key references

* E. Seevinck, F. J. List, J. Lohstroh, "Static-noise margin analysis of MOS SRAM cells," *IEEE
  JSSC* 22(5), 748–754 (1987).
* M. J. M. Pelgrom, A. C. J. Duinmaijer, A. P. G. Welbers, "Matching properties of MOS transistors,"
  *IEEE JSSC* 24(5), 1433–1440 (1989).
* P. R. Kinget, "Device mismatch and tradeoffs in the design of analog circuits," *IEEE JSSC* 40(6),
  1212–1224 (2005).
* S. Mukhopadhyay, H. Mahmoodi, K. Roy, "Modeling of failure probability and statistical design of
  SRAM array for yield enhancement in nanoscaled CMOS," *IEEE TCAD* 24(12), 1859–1880 (2005).
* R. Kanj, R. Joshi, S. Nassif, "Mixture importance sampling and its application to the analysis of
  SRAM designs in the presence of rare failure events," DAC 2006.
* A. M. Hasofer and N. C. Lind, "Exact and invariant second-moment code format," *J. Eng. Mech.
  Div. (ASCE)* 100, 111–121 (1974); R. Rackwitz and B. Fiessler, "Structural reliability under
  combined random load sequences," *Computers & Structures* 9, 489–494 (1978).
* A. B. Owen, *Monte Carlo theory, methods and examples* (2013, online book), chapter 9 (importance
  sampling).
* S. Boyd, S.-J. Kim, D. Patil, M. Horowitz, "Digital circuit optimization via geometric
  programming," *Operations Research* 53(6), 899–932 (2005).
* J. M. Rabaey, A. Chandrakasan, B. Nikolić, *Digital Integrated Circuits: A Design Perspective*,
  2nd ed., Prentice Hall, 2003, chapter 12 (memories).
* N. H. E. Weste and D. M. Harris, *CMOS VLSI Design*, 4th ed., Addison-Wesley, 2010, chapter 12
  (SRAM).
* A. Madaan et al., "Self-Refine: iterative refinement with self-feedback," NeurIPS 2023.
* Y. Du, S. Li, A. Torralba, J. B. Tenenbaum, I. Mordatch, "Improving factuality and reasoning in
  language models through multiagent debate," arXiv:2305.14325 (2023).
* Q. Wu et al., "AutoGen: enabling next-gen LLM applications via multi-agent conversation,"
  arXiv:2308.08155 (2023).

## Review questions

1. Why does read stability favour a weak pass gate while write ability favours a strong one? Which
   assist resolves each side, and what does each cost?
2. A 4 Mb array without redundancy must reach 99 % yield. What cell failure probability and
   equivalent sigma does that require? How many brute-force MC samples would a 10 % relative error
   need?
3. Derive the mean-shift IS weight $w(z) = \exp(-z^\top z^* + \lVert z^*\rVert^2/2)$. What happens
   to the estimator if $z^*$ is far beyond the true MPFP (e.g. $2z^*$)?
4. The read-failure MPFP found by HL-RF is on lobe 1. Write the mixture proposal that also covers
   lobe 2, and its weight function.
5. A sense amplifier input pair has W/L = 1 µm/0.15 µm and $A_{V_t}$ = 5 mV·µm. Estimate
   $\sigma_{os}$ and the bit-line swing needed for a $10^{-9}$ failure rate.
6. In the multi-agent loop, list three guards the orchestrator applies that the agents cannot
   override. For each, describe the failure mode it prevents.
