# Week 9 — Agentic Materials Discovery & TCAD

Agentic Chip Design: Atoms to Systems

Surrogates, Bayesian optimization, and error-bounded extraction loops

Note: Part 2 meets Part 1. The Week 1-3 tools become closed loops. Theme of the day: LLM orchestrates, BO optimises, the simulator decides.

---

## The loop every week from now on

$$x_{t+1} = \pi(\mathcal{D}_t),\quad y_{t+1} = f(x_{t+1}),\quad \mathcal{D}_{t+1} = \mathcal{D}_t \cup \{(x_{t+1}, y_{t+1})\}$$

- $f$: expensive simulator (DFT, TCAD, SPICE)
- $\pi$: the policy: random, grid, human, BO, LLM agent
- Fixed **budget** of evaluations; compare policies at equal budget

Note: Everything today is a choice of policy. Make the students say which information each policy uses.

---

## The fidelity ladder

| Fidelity | Our course | Cost / eval |
|---|---|---|
| DFT (LDA/PBE) | W1 PySCF | min – h |
| Quasi-2-D TCAD | W2 `device.py` | ~4 s |
| Calibrated analytical | W9 `w9_device.py` | ~4 ms |
| Compact model | W3 VS | ~µs / bias |

20 evaluations = 20 h of DFT or 80 s of Week 2

Note: When an evaluation costs hours, spending seconds choosing the next point is free. That is BO territory.

---

## DFT screening funnel

1. Enumerate: prototypes × substitutions ($10^4$–$10^6$)
2. Cheap descriptors: charge balance, ML formation energy
3. PBE stability: $E_{hull} \lesssim 50$ meV/atom
4. Targets: $E_g$, $\kappa$ (DFPT), band offsets to Si
5. HSE/GW, then experiment

High-κ: need $\kappa \gtrsim 20$ **and** CBO, VBO $> 1$ eV. TiO2 fails, HfO2 passes.

Note: Kappa and gap are anticorrelated across oxides, so this is a constrained search, not maximise-kappa.

---

## DFT errors are a fidelity problem

- LDA Si gap: 0.43 eV (W1) vs 1.12 eV experiment
- PBE HfO2 ≈ 4 eV vs ≈ 5.7 eV experiment
- A naive cutoff $E_g > 4.5$ eV on PBE rejects HfO2
- Fix: scissor shift, or learn $E_g^{HSE} \approx \rho E_g^{PBE} + \delta$

Failures (SCF, k-mesh, wrong phase) need **error handlers**: a job for an LLM + retry budget

Note: Custodian-style handlers in the Materials Project are hand-written rules. An LLM reading the log is a natural replacement, with "did the rerun converge" as the check.

---

## Gaussian process posterior

$$\mu(x_*) = \mathbf{k}_*^\top (K + \sigma_n^2 I)^{-1}\mathbf{y}$$

$$\sigma^2(x_*) = k(x_*,x_*) - \mathbf{k}_*^\top (K + \sigma_n^2 I)^{-1}\mathbf{k}_*$$

- Mean interpolates, variance grows away from data
- Hyperparameters by max log marginal likelihood
- $O(n^3)$: fine for $n \le 10^3$

Note: Draw the 1-D picture: three points, the mean through them, the uncertainty band pinching at the data.

---

## Kernels encode assumptions

Matérn-5/2 with ARD length scales:

$$k(r) = s^2(1 + \sqrt5 r + \tfrac53 r^2)e^{-\sqrt5 r},\quad r^2 = \sum_d \frac{(x_d - x_d')^2}{\ell_d^2}$$

- Twice differentiable: fits turn-ons and kinks better than RBF
- One $\ell_d$ per input: learns which knob matters
- Scale inputs to $[0,1]^d$, normalise $y$, add a WhiteKernel

Note: Bounded length scales stop the optimiser from explaining every point with a spike.

---

## A GP far from data reverts to the mean

Ion vs φm (Lg 16 nm, t_si 5 nm, EOT 0.89 nm): 905, 661, 427 µA/µm at 4.40, 4.50, 4.60 eV

| φm | GP μ ± σ | true |
|---|---|---|
| 4.55 eV | 512 ± 59 | 543 |
| 4.70 eV | 528 ± 163 | 213 |

Only σ warns you. Never extrapolate a monotone physical trend with a zero-mean GP.

Note: Real numbers from the lab model. The mean at 4.70 is completely wrong, the uncertainty is honest.

---

## Crystal GNNs (conceptual)

- Nodes = atoms (element features); edges = neighbours within cutoff (distance in Gaussian basis)
- CGCNN gated message passing:
  $\mathbf{v}_i \leftarrow \mathbf{v}_i + \sum_j \sigma(\mathbf{z}_{ij}W_f)\odot g(\mathbf{z}_{ij}W_s)$
- MEGNet adds a global state (T, P)
- ~$10^4$+ DFT labels; formation energy ~30–40 meV/atom error
- No built-in uncertainty: ensembles for active learning

Note: GNNs are tier-2 filters in a screening funnel. For 4-6 continuous device knobs, a GP is the right tool.

---

## Bayesian optimization

```text
fit GP to D  ->  maximise acquisition a(x)  ->  run f(x)  ->  add to D
```

Expected improvement (maximisation):

$$\mathrm{EI} = (\mu - f^+ - \xi)\,\Phi(z) + \sigma\,\varphi(z),\quad z = \tfrac{\mu - f^+ - \xi}{\sigma}$$

UCB: $\mu + \sqrt{\beta_t}\,\sigma$

Note: First term exploitation, second exploration. EI was introduced as EGO by Jones, Schonlau and Welch in 1998.

---

## EI by hand

$f^+ = 700$ µA/µm

| | μ | σ | z | EI |
|---|---|---|---|---|
| A | 690 | 5 | −2 | 0.04 |
| B | 640 | 60 | −1 | 5.0 |

EI prefers the **uncertain** point B by ~100×

Note: Let students compute B: -60 times 0.159 plus 60 times 0.242.

---

## Batch, constraints, fidelities

- **Batch**: kriging believer: pretend $y = \mu(x_1)$, refit, pick $x_2$
- **Constraints** (cEI):
  $a(x) = \mathrm{EI}_f(x)\prod_k \Phi\!\big(-\mu_{c_k}/\sigma_{c_k}\big)$
- No feasible point yet: maximise $\prod_k \Pr[c_k \le 0]$
- **Multi-fidelity**: $f_{hi} = \rho f_{lo} + \delta$, $\delta \sim \mathcal{GP}$; cost-aware acquisition

Note: Model Ioff in decades, not amperes. Constraints should be smooth on the GP's scale.

---

## Our multi-fidelity recipe

1. 14 Week-2 runs (Latin hypercube) → fit 9 knobs of the fast model
2. Hold-out error: Vt 17 mV, SS 1.3 mV/dec, Ioff 0.31 dec, Ion 19 % rms
3. Optimise on the fast model (~4 ms/eval)
4. **Verify** final designs with Week 2

A design on the Ioff limit in lo-fi has a ±0.3 dec error bar in hi-fi: guard-band

Note: Numbers from w9_calibrate.py. The verification table in the tutorial shows which final designs survive.

---

## Active learning vs BO

| | Active learning | BO |
|---|---|---|
| Goal | accurate model everywhere | find the optimum |
| Query | $\arg\max \sigma(x)$, QBC | $\arg\max \mathrm{EI}(x)$ |
| Stop when | validation error < tol | EI negligible / budget |
| Example | calibrate a surrogate | design the device |

Note: Our calibration uses a fixed Latin hypercube; uncertainty sampling is an exercise.

---

## Lab (a): nanosheet design problem

- Knobs: Lg 10–24 nm, t_si 3–8 nm, EOT 0.6–1.2 nm, φm 4.35–4.75 eV
- Maximise Ion at VDD = 0.7 V
- s.t. Ioff ≤ 100 pA/µm (channel + gate tunnelling), SS ≤ 68 mV/dec, DIBL ≤ 60 mV/V
- Trade-offs: short Lg → Ion but SCE; thin EOT → electrostatics but gate leakage; thin t_si → SS but mobility

Note: The interior optimum is around Lg 14-20 nm, t_si 3-4 nm, EOT 0.78 nm, phi_m about 4.42 eV in the cheap model.

---

## Three policies, equal budget (20 evals, 3 seeds)

- Random search
- GP-BO with constrained EI (hand-written, scikit-learn GP)
- LLM agent with tools:
  - `simulate_device(lg_nm, t_si_nm, eot_nm, phi_m_eV)`
  - `get_history(last)`
  - `fit_surrogate_and_suggest(n)` → BO as a tool

![convergence](../assets/week09/w9_design_convergence.png)

Note: Best feasible Ion, fast model, mean over 3 seeds: random 553, GP-BO 674, scripted BO-tool loop 636, agent + BO tool 456, agent without BO 573 uA/um. GP-BO is also the only method whose three final designs all stay feasible in the Week 2 model with Ion above 550.

---

## The tool BO hands to the LLM

```python
@reg.tool
def fit_surrogate_and_suggest(n: int = 2) -> dict:
    """Fit Gaussian-process surrogates to all evaluations
    and return n promising designs (constrained EI)."""
    sug = bo.suggest(h, n, seed)          # kriging believer
    return {"suggestions": [...], "hint": "simulate these"}
```

LLM orchestrates, BO optimises, the simulator decides

Note: The tool is free: suggestions do not use the budget. Simulations do.

---

## Small-model failure modes we saw

- With BO tool: copies suggestions exactly (seed 0 identical to a scripted loop)
- Declares FINAL with budget left: "no design satisfies all constraints" (false)
  - orchestrator **resumes** up to 3 times; it stopped again (seed 1: 13/20 evals)
- Without the BO tool: one-at-a-time physics moves, never stops early, beats random on average
- Prompt grows each step → sliding window (`WindowedLLM`)

Note: Every guard is outside the LLM: budget accounting, validation, resumption. Resumes fired 0, 3 and 3 times with the BO tool and 1, 2 and 2 times without it. The model made zero tool-call errors in the six design runs (166 steps); its failure was judgement about when to stop, not syntax.

---

## Lab (b): error-bounded extraction

PASS ⟺ RMS log error (sub-Vt) < 0.05 dec **and** mean on-state error < 3 %

```text
initial guess -> fit stage -> check error -> PASS? stop
                     ^                       | FAIL
                     +-- free alpha/beta/cinv, bounds, weights
```

Tools change the **procedure**, never the data or the metric

Note: Region split fixed before the loop. Otherwise an agent can pass by relabelling the hard points.

---

## Three datasets, three lessons

| Data | Week 3 fit | Closed loop |
|---|---|---|
| reference (synthetic VS) | 0.015 dec PASS | PASS in 1 fit |
| W2 nanosheet | 0.073 dec, **n = 1.000** FAIL | free α → 0.013 dec PASS |
| SKY130 BSIM4 nfet | 0.157 dec FAIL | 0.152 dec FAIL (model-form error) |

"Unreachable" is a valid, honest result

![extraction](../assets/week09/w9_extraction.png)

Note: n pinned at its physical limit is the symptom; the missing degree of freedom is alpha. On SKY130 the GIDL floor and Vg-dependent SS are not in the VS equations.

---

## Where LLMs help, where BO wins

| Task | Best |
|---|---|
| next (Lg, t_si, EOT, φm) | BO |
| interpret failed SCF/TCAD log | LLM |
| write deck / input from spec | LLM + validator |
| which parameter to free | rules, LLM when rules run out |
| plan calibrate → optimise → verify | LLM / human |
| report numbers | LLM, checked against trace |

Note: The honest summary of the lab: the LLM did not beat BO at numeric search, and it should not be asked to.

---

## Common pitfalls

- Reporting lo-fi numbers as final
- Unscaled inputs; Ioff in amperes
- Ignoring length scales stuck at bounds
- Letting the agent edit the metric
- Not counting the orchestrator's evaluations
- One seed

Note: Each pitfall maps to a line in the lab code. Ask students to find it.

---

## Review

1. Posterior variance at a training point with $\sigma_n \to 0$?
2. EI for $f^+ = 650$, $\mu = 600$, $\sigma = 25$?
3. Why model $\log_{10} I_{off}$?
4. Guard-band for a 0.3-dec lo-fi error?
5. Why is $n = 1.000$ a symptom?

Lab 9: Tutorials → Week 9 on the course site

Note: Next week the same patterns go to circuits: multi-agent sizing of an SRAM cell under variability.
