# Week 10 — Agentic Circuit Sizing & Macro Closure

Agentic Chip Design: Atoms to Systems

SRAM stability, high-sigma yield, and multi-agent sizing

Note: Week 9 did device loops. Today: circuits, where the spec is statistical and there are several owners of the objectives. Capstone proposals are due this week.

---

## Capstone proposal due this week

- 2 pages: spec, layers, tools, non-LLM baseline, metrics, risks (course site, Capstone page)
- Good building blocks from today: specialist agents, arbiter, equal-budget baseline, high-sigma verification

Note: Remind them that a proposal needs a measurable success criterion and a non-LLM baseline.

---

## Sizing is optimisation

- Digital gate sizing: delay and area are **posynomials** → geometric program → convex after $x = e^y$
- If it is convex, solve it. No agent needed.
- SRAM / analog: DC solutions (butterflies), tails of distributions, assist voltages → black box

$$\min_x \text{Area}(x)\ \ \text{s.t.}\ \ P_{f,read} \le p^*,\ P_{f,write} \le p^*,\ I_{read} \ge I_{min},\ I_{leak} \le I_{max}$$

Note: Boyd et al. 2005 for GP sizing. Everything after this slide is about the non-convex, statistical case.

---

## The 6T cell

```text
         VDD            VDD
          |              |
        PU_L           PU_R
BL -PG_L- Q  <------>  QB -PG_R- BLB
        PD_L           PD_R
          |              |
         GND            GND
```

- Read: PD must beat PG → cell ratio $CR = W_{PD}/W_{PG} \approx 1.5$–2.5
- Write: PG must beat PU → pull-up ratio $PR = W_{PU}/W_{PG} \lesssim 1$

Note: Read wants a weak pass gate, write wants a strong one. That conflict is why assists exist.

---

## Margins

- **Read SNM** (Seevinck 1987): largest square in the smaller butterfly lobe
  - rotate 45°, max vertical gap / √2 (Week 3 `snm_butterfly`)
- **Write margin** (static trip criterion):
  $$WM = V_{M,R} - V_{Q,w} > 0$$
- Week 3 cell at 0.9 V (our evaluator): SNM 211 mV, WM 423 mV, $I_{read}$ 8.1 µA, leak 7.3 pA

Note: The evaluator is built from SKY130 ngspice I-V tables and is within 20-30 mV of SPICE on SNM, slightly conservative.

---

## Assists

| Assist | Helps | Costs |
|---|---|---|
| WL under-drive | read SNM | read current |
| Negative BL | write | charge pump, energy, PG stress |
| Cell-VDD boost / collapse | read / write | extra supply, settling |

Lab toy area: NBL 0.3 µm² per 100 mV vs widening PG 0.42 → 0.60 µm: 0.43 µm²

Note: Assists change the shape of the trade-off. An optimiser should discover which knob is cheapest.

---

## Sense-amp offset → access time

$$\sigma_{os} \approx \sqrt2\,\frac{A_{V_t}}{\sqrt{WL}},\qquad \Delta V_{BL} \ge k\,\sigma_{os},\qquad t_{BL} = \frac{C_{BL}\Delta V_{BL}}{I_{read}}$$

- W/L = 2/0.3 µm, $A_{V_t}$ = 5 mV·µm → $\sigma_{os}$ = 9.1 mV
- $p = 10^{-9}$ → $k = 6$ → $\Delta V_{BL} \ge 55$ mV
- $C_{BL}$ = 100 fF, $I_{read}$ = 8 µA → $t_{BL}$ ≈ 0.69 ns

Note: The cell's read current is a macro timing number. Heavy WL under-drive slows the whole array.

---

## Pelgrom

$$\sigma(V_t) = \frac{A_{V_t}}{\sqrt{WL}}$$

- Rule of thumb $A_{V_t} \approx 1$ mV·µm per nm $t_{ox}$; lab assumes 5 mV·µm (not a foundry number)
- Min PG 0.42 × 0.15 µm²: 20 mV; PD 0.84 µm: 14 mV
- Pair mismatch: × √2

Note: Week 2 decomposed variability into RDF, LER, t_si and WFV. Pelgrom summarises all of them by area.

---

## Why brute-force MC fails at high sigma

$$\frac{\mathrm{se}(\hat p)}{p} \approx \frac{1}{\sqrt{np}}\quad\Rightarrow\quad n \approx \frac{100}{p}\ \text{for 10 \%}$$

- 1 Mb array, 99.9 % yield, no redundancy → $p \le 10^{-9}$ (6.0σ)
- With ECC/redundancy: $10^{-6}$–$10^{-7}$ (4.8–5.2σ)
- Our evaluator: ~700 cells/s → $10^9$ samples ≈ 16 days

Note: Yield Y = (1-p)^N ≈ exp(-Np).

---

## Importance sampling

$$P_f = \mathbb{E}_\varphi[\mathbb{1}_F] = \mathbb{E}_q\!\left[\mathbb{1}_F\,\frac{\varphi}{q}\right]$$

Mean shift $q(z) = \varphi(z - z^*)$:

$$w(z) = \exp\!\left(-z^\top z^* + \tfrac12\lVert z^*\rVert^2\right)$$

Best single shift: the **most probable failure point** $z^*$, with $\lVert z^*\rVert = \beta$

Note: Half the samples land in the failure region; the weights undo the bias.

---

## HL-RF: finding the MPFP

$$z_{k+1} = \frac{\nabla g(z_k)^\top z_k - g(z_k)}{\lVert\nabla g(z_k)\rVert^2}\,\nabla g(z_k)$$

- 7 evaluations per step (forward differences, batched), 3–6 steps on smooth $g$
- SRAM $g$ is flat, then a cliff: plain HL-RF oscillated (β_write = 0.06 instead of 6.9 at NBL = 50 mV)
- Fix: use the step only as a direction, ray-search onto the boundary, damp, keep the closest point
- Write failure at 0.8 V: $z^* \approx (0, +2.4, -1.6, -0.1, 0, 0)$ σ
  - PG_L weaker, PU_L stronger: the textbook write failure

```python
grad = (g(d, z + h*I) - g(d, z)) / h
z = (grad @ z - g0) / (grad @ grad) * grad
```

Note: The direction of z-star is the physics of the failure. Read it out loud. The oscillation bug is a real one from building this lab. We found it reading an agent trace: the stability agent added 50 mV of NBL and beta_write fell from 4.5 to 0.06, which is physically backwards.

---

## Two failure regions: mixtures

- Read SNM = min(lobe 1, lobe 2): **not differentiable** at the symmetric point
- Search on lobe 1 (smooth), mirror for lobe 2
- $q = \tfrac12\varphi(z - z_1^*) + \tfrac12\varphi(z - z_2^*)$, $w = \varphi/q$
- Single shift would under-estimate by ~2×

Note: Kanj, Joshi and Nassif, DAC 2006: mixture importance sampling for SRAM.

---

## IS vs brute force (lab numbers)

| Case | β | FORM | IS, n = 2000 | MC |
|---|---|---|---|---|
| A: write, 0.8 V | 2.89 | 1.9e-3 | 1.85e-3 ± 4 % | 1.6e-3 ± 12 % (n = 40k) |
| B: read < 160 mV, 1.0 V | 2.22 | 2.6e-2 | 2.4e-2 ± 4 % | 2.3e-2 ± 5 % (n = 16k) |
| C: write, 0.9 V | 4.60 | 2.1e-6 | 2.0e-6 ± 5 % | needs ~1.9e8 |

FORM gives the direction, IS gives the number

![IS vs MC](../assets/week10/w10_is_vs_mc.png)

Note: FORM is within 4-11 % here, but only because beta is right. With the buggy HL-RF (beta 2.04 and 4.47 instead of 2.22 and 4.60) FORM was 1.7-1.9x off while IS did not move: IS uses z-star only to place samples.

---

## The shifted density

![IS shift](../assets/week10/w10_is_shift.png)

Note: Same circuit, same evaluator; only the sampling density moved. About half the IS samples fail.

---

## Lab problem

- $V_{DD}$ = 0.9 V, SKY130 1.8 V devices, L = 0.15 µm
- Knobs: $W_{PD}$ 0.42–1.26, $W_{PG}$ 0.42–0.84, $W_{PU}$ 0.42–0.84 µm, WL under-drive 0–0.2 V, NBL 0–0.2 V
- Minimise area s.t. $\beta_{read} \ge 6$, $\beta_{write} \ge 6$, $I_{read} \ge 8$ µA, leak ≤ 10 pA
- Start: Week 3 sizing 0.84/0.42/0.42: **infeasible** ($\beta_{write}$ = 4.6)
- One evaluation = nominal metrics + two MPFP searches (about 1 s)

Note: Fast evaluator for the inner loop, SKY130 ngspice only for verification.

---

## Fast evaluator: SPICE tables

- One ngspice run: $I_D(V_{GS}, V_{DS})$ for nfet W = 0.42/0.84/1.26, pfet W = 0.42/0.84 µm
- Bilinear interpolation of $\log_{10} I_D$; terminal swap for reverse $V_{DS}$
- KCL per half-cell by vectorised bisection; batched Seevinck SNM
- $\Delta V_t$ = gate-series source, identical in evaluator and SPICE

Note: This is the gm/Id lookup-table idea from analog design applied to a bitcell. One ngspice run of 1-4 min builds them; shipped with the repo.

---

## Multi-agent patterns

- **Proposer / critic**: works if the critique is grounded in tool output
- **Specialists**: one agent per objective, own tool subset
- **Arbiter**: rule or agent that merges or chooses
- **Blackboard**: shared state owned by the orchestrator

Note: Self-Refine, multi-agent debate, AutoGen are the references. Our version is deliberately small.

---

## Our team

| Agent | Tools | Sees |
|---|---|---|
| Stability | `evaluate_stability`, `propose` | SNM, WM, β_read, β_write |
| Area/Leakage | `evaluate_cost`, `propose` | area, leak, I_read |
| Arbiter | `try_design`, `accept` | full metrics of every candidate |

Python orchestrator: shared budget, evaluates proposals, enforces "never accept infeasible over feasible"

Note: Separate tool subsets: the area agent cannot see beta, so it cannot argue it away.

---

## What goes wrong in multi-agent loops

- Budget explosion → one shared counter, orchestrator evaluations included
- Oscillation → monotone acceptance rule
- Sycophancy → arbiter sees measured metrics, not prose
- Silent non-compliance (no `propose`) → detect, fall back, count

Note: Report fallbacks per run. They are the multi-agent analogue of malformed tool calls.

---

## Equal-budget comparison (24 evaluations, 3 seeds)

![sizing convergence](../assets/week10/w10_sizing_convergence.png)

| method | best feasible area | seeds feasible |
|---|---|---|
| GP-BO | 4.84 µm² | 3/3 |
| random | 5.78 µm² | 2/3 |
| 3-agent team (Qwen3-4B) | 5.95 µm² | 2/3 |

Note: The team kept 50 mV WL under-drive from round 1 and bought the lost read current back with a wider pass gate. The stability agent wrote propose() as text in 8 of 14 rounds. The arbiter called infeasible designs feasible. Zero tool-call errors in 148 calls. The point is the method, not the winner.

---

## Verify with real SKY130

- All final designs in **one** ngspice deck: nominal read/write/trip + both halves at $t\,z^*$, $t$ = 0.7 … 1.5
- Where does SPICE cross the failure boundary along the ray? $\beta_{SPICE} \approx t_0\,\beta$
- GP-BO designs: β_write 6.3–6.9 (evaluator) vs 6.1–7.6 (SPICE); β_read 7.3–7.6 vs 8.6–9.5
- Nominal read SNM within 21 mV, write margin within 17 mV (9 designs, 251 half-cells, one deck)

Note: SKY130 library load is 20-80 s, so we pay it exactly once (251 half-cells: 47 s on a quiet machine, about 5 min on a busy one). The write node near the boundary is high-gain (pull-up fighting the pass gate): its voltage at z* is not a robust check, the crossing position is. The evaluator is conservative on read by about 2 sigma.

---

## Pitfalls

- Nominal-only sizing
- Pair vs single-device Pelgrom
- Single-shift IS on symmetric failures
- Trusting FORM, or a single β (exponential sensitivity)
- Verifying with the model you optimised
- SPICE in the inner loop

Note: Each has a concrete example in today's lab output.

---

## Review

1. Why does read favour a weak PG and write a strong one?
2. 4 Mb, 99 % yield: required $p$ and sigma?
3. Derive the mean-shift weight
4. Mixture proposal for two lobes
5. SA offset for W/L = 1/0.15 µm

Lab 10: Tutorials → Week 10 on the course site

Note: Next week: agents that write RTL from specs.
