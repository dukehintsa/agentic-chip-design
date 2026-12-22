# Week 9: Agentic materials discovery and TCAD

!!! abstract "Where this week sits"
    In Part 1 you ran each physics tool by hand: DFT for silicon and HfO2 (Week 1), a nanosheet
    electrostatics/transport model (Week 2), and a virtual-source compact-model fit (Week 3). In Week 8
    you wrapped tools as JSON-schema functions and let a local 4B model call them in a ReAct loop.
    This week puts the two halves together on the **device thread**. The loops of Weeks 1–3 become
    closed-loop searches: choose the next experiment, run the expensive simulator, update a model of
    the response, repeat until a target is met or the budget runs out. The main lesson is a division of
    labour. **Numeric search in a low-dimensional continuous space is a job for Bayesian optimization,
    not for a language model.** The LLM earns its place one level up: planning, choosing fidelities,
    interpreting failures, and writing configurations.

## Learning objectives

By the end of this week you should be able to:

1. Describe a DFT-in-the-loop screening funnel (descriptors, fidelity tiers, failure handling) and
   say what each tier costs and what it can and cannot tell you.
2. Write down the Gaussian-process posterior mean and variance, explain what the kernel and its
   length scales encode, and fit a GP with scikit-learn.
3. Explain the idea of a crystal graph neural network (CGCNN, MEGNet) at the level of "what are the
   nodes, edges and messages", and say when a GNN is a better surrogate than a GP.
4. Derive expected improvement, compare it with UCB, and extend it to batches, black-box
   constraints and multiple fidelities.
5. Tell active learning (reduce model error everywhere) apart from Bayesian optimization (find the
   optimum), and choose a stopping rule for each.
6. Build an error-bounded compact-model extraction loop with a fixed acceptance metric and explain
   why the metric must be outside the agent's control.
7. Decide, for a given loop, which parts should be done by BO, by deterministic scripts, and by an
   LLM agent, and justify the decision with measurements.

## 1. Design and discovery as sequential decisions

Every loop in this lecture has the same shape:

$$
x_{t+1} = \pi\big(\mathcal{D}_t\big),\qquad y_{t+1} = f(x_{t+1}) + \varepsilon,\qquad
\mathcal{D}_{t+1} = \mathcal{D}_t \cup \{(x_{t+1}, y_{t+1})\}
$$

where $f$ is an expensive simulator or experiment, $\mathcal{D}_t$ is everything measured so far, and
$\pi$ is the *policy* that picks the next point. Random search, grid search, a human engineer, BO
and an LLM agent are all policies. They differ in how much of $\mathcal{D}_t$ they use and how.

What makes device and materials problems special is the **cost ladder** of the simulators:

| Fidelity | Example in this course | Cost per evaluation | What it gives |
|---|---|---|---|
| DFT (PBE/LDA) | Week 1, PySCF Si bands | minutes to hours | band structure, masses, $\varepsilon$ (with corrections) |
| Hybrid DFT / GW | not run here | hours to days | band gaps within ~0.1–0.2 eV |
| TCAD / quasi-2-D physics | Week 2 `device.py` | ~4 s per device (ours); minutes to hours in Sentaurus | Id–Vg, Cgg, variability |
| Calibrated analytical model | this week `w9_device.py` | ~4 ms | Ion, Ioff, SS, DIBL, Vt |
| Compact model in SPICE | Week 3 VS model | ~µs per bias point | circuit behaviour |

A budget of 20 evaluations means 20 hours of DFT or 80 s of the Week 2 model. A good policy depends on
which rung you are on. When an evaluation costs hours, spending seconds of computation to choose the
next point well is cheap. That is the regime where BO shines.

## 2. DFT-in-the-loop screening

### 2.1 The funnel

High-throughput materials screening (the Materials Project, AFLOW, OQMD) is organised as a funnel.
Each tier is more expensive and more trustworthy than the one before:

1. **Enumeration.** Generate candidates from prototype structures and element substitutions
   (10^4–10^6 compositions).
2. **Cheap descriptors.** Remove candidates using rules that need no quantum mechanics: charge
   balance, ionic radii, known toxicity or cost, and ML-predicted formation energy.
3. **Thermodynamic stability (DFT, PBE).** Energy above the convex hull,
   $E_{\text{hull}} \lesssim 50$ meV/atom. Above that, the compound tends to decompose.
4. **Target properties (DFT).** Band gap, dielectric constant (density-functional perturbation
   theory), band offsets to Si, defect formation energies.
5. **High-fidelity confirmation.** Hybrid functionals (HSE06), GW, phonons, and finally experiment.

**Example: a high-κ gate dielectric.** The requirements are well known (Robertson 2004). You need
$\kappa \gtrsim 20$, and band gap and band offsets to Si above roughly 1 eV for both electrons and
holes, so that tunnelling and Schottky emission stay small. The oxide must be thermodynamically
stable in contact with Si, and amorphous or with few grain boundaries. HfO2 ($\kappa \approx 20$–25,
$E_g \approx 5.7$ eV, conduction-band offset ≈ 1.5 eV) passes. TiO2 ($\kappa$ up to ~80) fails
because its conduction-band offset to Si is near zero. A pure "maximise κ" search would pick it.
Because $\kappa$ and $E_g$ are anticorrelated across oxides, this is a **constrained** search, not a
single-objective one. Section 4.4 has the matching math.

### 2.2 What DFT gets wrong, and why it matters for the loop

Semi-local DFT (LDA/PBE) underestimates band gaps. Week 1's LDA gap for Si was 0.43 eV against
1.12 eV experimentally. HfO2 comes out near 4 eV in PBE against ≈5.7 eV in experiment. A screening loop
that applies a $E_g > 4.5$ eV cutoff to PBE numbers would wrongly reject HfO2. The two standard fixes
are both multi-fidelity ideas:

* a **scissor correction** (Week 1): shift conduction bands by a fixed amount fitted on a
  reference set; or
* a **learned correction** $E_g^{\text{HSE}} \approx \rho\, E_g^{\text{PBE}} + \delta(\text{composition})$
  fitted on the few compounds for which you can afford the expensive calculation.

The second is exactly the autoregressive multi-fidelity model of Section 4.5.

### 2.3 Failures are part of the loop

DFT runs fail. SCF does not converge for metallic or magnetic candidates, k-meshes are too coarse,
pseudopotentials are missing, or the structure relaxes into a different phase. In a high-throughput
workflow (e.g. atomate/custodian in the Materials Project), a large share of the engineering effort
goes into **error handlers**: detect the failure signature in the log, change one setting (mixing,
smearing, k-mesh, algorithm), and resubmit, with a retry budget. This is the first place where an
LLM agent is useful. Reading a failed log and choosing a plausible fix is a language task with a
deterministic check (did the rerun converge?). It is not a numeric optimisation task.

## 3. Surrogate models

A surrogate $\hat f(x)$ is a cheap approximation of the expensive $f(x)$, learned from
$\mathcal{D}_t$. For sequential design you need a surrogate that also tells you **how unsure it
is**.

### 3.1 Gaussian processes

A Gaussian process is a distribution over functions. Any finite set of function values is jointly
Gaussian:

$$
f \sim \mathcal{GP}\big(m(x),\, k(x, x')\big),\qquad
\begin{bmatrix} \mathbf{y} \\ f(x_*) \end{bmatrix} \sim
\mathcal{N}\!\left(\mathbf{0}, \begin{bmatrix} K + \sigma_n^2 I & \mathbf{k}_* \\ \mathbf{k}_*^\top & k(x_*, x_*) \end{bmatrix}\right)
$$

with $K_{ij} = k(x_i, x_j)$ and $(\mathbf{k}_*)_i = k(x_i, x_*)$. Conditioning on the data gives the
posterior at a new point:

$$
\mu(x_*) = \mathbf{k}_*^\top (K + \sigma_n^2 I)^{-1} \mathbf{y},\qquad
\sigma^2(x_*) = k(x_*, x_*) - \mathbf{k}_*^\top (K + \sigma_n^2 I)^{-1} \mathbf{k}_*
$$

Two properties matter for design. The mean interpolates the data (up to noise $\sigma_n$), and the
variance shrinks to about $\sigma_n^2$ near data and grows back to the prior variance far away.

**Kernels encode assumptions.** The squared-exponential (RBF) kernel
$k = s^2 \exp\!\big(-\tfrac12 \sum_d (x_d - x'_d)^2/\ell_d^2\big)$ assumes infinitely smooth
functions. The **Matérn-5/2** kernel

$$
k(r) = s^2\Big(1 + \sqrt5\, r + \tfrac53 r^2\Big) e^{-\sqrt5 r},\qquad r^2 = \sum_d \frac{(x_d - x'_d)^2}{\ell_d^2}
$$

assumes functions that are twice differentiable. That fits physical responses with kinks and sharp
turn-ons better (for example Ioff crossing a constraint), and it is the default in most BO
libraries. One **length scale per input** $\ell_d$ (automatic relevance determination, ARD) lets
the GP learn that, say, the work function matters on a 30 meV scale while EOT matters on a 0.2 nm
scale. All hyperparameters ($s, \ell_d, \sigma_n$) are fitted by maximising the log marginal
likelihood

$$
\log p(\mathbf{y}\mid X) = -\tfrac12 \mathbf{y}^\top (K + \sigma_n^2 I)^{-1}\mathbf{y}
- \tfrac12 \log\lvert K + \sigma_n^2 I\rvert - \tfrac n2 \log 2\pi
$$

which trades data fit (first term) against model complexity (second term). This is what
`GaussianProcessRegressor.fit` does, with random restarts because the likelihood is multimodal.

**Worked example (1-D, real numbers).** Take Ion of our nanosheet model versus the gate work
function only, at Lg = 16 nm, t_si = 5 nm, EOT = 0.89 nm. Three evaluations give
Ion = 905, 661, 427 µA/µm at φm = 4.40, 4.50, 4.60 eV. A GP with a Matérn-5/2 kernel ($\ell$ = 0.1 eV,
fixed) and normalised outputs predicts, at 4.55 eV, $\mu = 512$ µA/µm with $\sigma = 59$ µA/µm. The
model's true value is 543, inside one standard deviation. At 4.70 eV, outside the data, it predicts
$\mu = 528$, $\sigma = 163$, while the true value is 213. Far from data the mean **reverts to the
prior mean** (the average of the observations), and only the large $\sigma$ warns you. This is
why acquisition functions must use $\sigma$, and why a GP should never be used to extrapolate a
monotonic physical trend without a mean function that encodes it.

**Practicalities.** Scale inputs to $[0,1]^d$. Normalise outputs (`normalize_y=True`). Bound the
length scales (we use 0.03–5 in unit coordinates) so that the optimiser cannot "explain" every point
with a tiny length scale. Add a `WhiteKernel` even for deterministic simulators, because numerical
noise in extraction (Vt by interpolation, SS from a finite difference) is real. Exact GP inference
costs $O(n^3)$. It is trivial for $n \le 10^3$, which covers every TCAD loop you will run, and
painful above $10^4$, where sparse or inducing-point GPs, or neural surrogates, take over.

### 3.2 Graph neural networks for crystals (conceptual)

A GP over a handful of continuous device parameters works well. A GP over "all crystal structures"
does not: the input is a variable-size set of atoms in a periodic cell, and the property depends on
local chemistry and geometry. **Crystal graph neural networks** handle this input directly:

* **Nodes** are atoms. Their feature vectors start from element properties (group, period,
  electronegativity, covalent radius, ...).
* **Edges** connect atoms within a cutoff radius (including periodic images). They carry the bond
  distance expanded in Gaussian basis functions.
* **Message passing** (CGCNN, Xie & Grossman 2018) updates each atom from its neighbours:

$$
\mathbf{v}_i^{(t+1)} = \mathbf{v}_i^{(t)} + \sum_{j,k} \sigma\!\big(\mathbf{z}_{(i,j)_k} W_f + b_f\big) \odot
g\!\big(\mathbf{z}_{(i,j)_k} W_s + b_s\big),\qquad \mathbf{z}_{(i,j)_k} = \mathbf{v}_i \oplus \mathbf{v}_j \oplus \mathbf{u}_{(i,j)_k}
$$

  A sigmoid "gate" decides how much each neighbour contributes. After a few layers, the atom vectors
  are pooled (averaged) into a crystal vector, and a small MLP predicts the property.
* **MEGNet** (Chen et al. 2019) adds a global state vector (temperature, pressure, ...) that is
  updated together with the atom and bond features. This lets one model predict, for example,
  energies at several temperatures.

Trained on ~10^4–10^5 DFT calculations from the Materials Project, these models predict formation
energies with errors around 30–40 meV/atom and PBE band gaps with errors around 0.3–0.4 eV. That is
good enough for **tier 2 of the funnel** (discard the obviously unstable), but not for final
decisions. Two caveats matter for active learning. A single GNN gives no uncertainty, so you need
ensembles, MC dropout or a GP on the learned embedding. And its errors are largest exactly on the
novel chemistries you are trying to discover. We do not train a GNN in this course. The labs work on
device-parameter spaces of 4–6 continuous variables, where a GP is the right tool.

| Surrogate | Inputs | Data needed | Uncertainty | Use it for |
|---|---|---|---|---|
| GP (Matérn, ARD) | ≤ ~20 continuous | 10–1000 points | built in, calibrated if the kernel fits | device/process knobs, BO |
| GNN (CGCNN/MEGNet) | crystal structures | 10^4+ DFT results | needs ensembles | materials pre-screening |
| Polynomial / RSM | ≤ ~10 continuous | 2–3 × number of terms | from regression statistics | DoE in fabs, quick sensitivity |
| Calibrated physics model | design parameters | a few expensive runs to calibrate | none (bias!) | the cheap fidelity of a multi-fidelity loop |

## 4. Bayesian optimization

BO repeats one step: fit the surrogate to $\mathcal{D}_t$, maximise an **acquisition function**
$a(x)$ that is cheap to evaluate, then run the expensive $f$ at the maximiser.

### 4.1 Expected improvement

Let $f^+$ be the best value observed so far (maximisation). The improvement at $x$ is
$I(x) = \max(f(x) - f^+ - \xi, 0)$. Under the GP posterior $f(x) \sim \mathcal{N}(\mu, \sigma^2)$:

$$
\mathrm{EI}(x) = \mathbb{E}[I(x)] = (\mu - f^+ - \xi)\,\Phi(z) + \sigma\,\varphi(z),\qquad z = \frac{\mu - f^+ - \xi}{\sigma}
$$

The first term rewards a high mean (**exploitation**). The second rewards high uncertainty
(**exploration**). $\xi \ge 0$ is a small margin that discourages re-sampling the incumbent. EI is
zero where $\sigma = 0$ and grows without bound with $\sigma$, so the search never gets
permanently stuck. Jones, Schonlau and Welch (1998) introduced this as "EGO", efficient global
optimization.

**Worked example.** The incumbent is $f^+ = 700$ µA/µm. Point A has $\mu = 690$, $\sigma = 5$. Point
B has $\mu = 640$, $\sigma = 60$. With $\xi = 0$: A has $z = -2$, so
$\mathrm{EI} = -10 \cdot 0.0228 + 5 \cdot 0.054 = 0.04$ µA/µm. B has $z = -1$, so
$\mathrm{EI} = -60 \cdot 0.159 + 60 \cdot 0.242 = 5.0$ µA/µm. EI prefers the uncertain point B by a
factor of about 100, even though its mean is 50 µA/µm worse.

### 4.2 Upper confidence bound

$$
\mathrm{UCB}(x) = \mu(x) + \sqrt{\beta_t}\,\sigma(x)
$$

The parameter $\beta_t$ sets the exploration explicitly. Srinivas et al. (2010) give a schedule
$\beta_t \propto \log t$ with regret guarantees. In practice $\sqrt{\beta} \approx 2$–3 is common.
UCB is easier to explain and to batch than EI, but you have to tune $\beta$.

### 4.3 Batch BO

TCAD clusters and the 3-slot LLM server can run $q$ evaluations in parallel. Picking the top $q$
maxima of EI gives $q$ nearly identical points. Three practical fixes:

* **Kriging believer** (Ginsbourger et al. 2010): pick $x_1$. Pretend you observed $\mu(x_1)$, which
  collapses $\sigma$ near $x_1$. Refit and pick $x_2$, and so on. The lab's
  `fit_surrogate_and_suggest(n)` tool does this.
* **Local penalisation**: multiply the acquisition by a factor that is zero near pending points.
* **q-EI** by Monte Carlo over the joint posterior of the batch (BoTorch). This is the most principled
  option and the most expensive.

### 4.4 Black-box constraints

Device targets are mostly constraints: Ioff ≤ 100 pA/µm, SS ≤ 68 mV/dec, DIBL ≤ 60 mV/V. You only
learn whether a constraint holds by running the simulator. **Constrained EI** (Gardner et al. 2014;
Gelbart, Snoek & Adams 2014) models each constraint $c_k(x) \le 0$ with its own GP and multiplies:

$$
a(x) = \mathrm{EI}_f(x)\,\prod_k \Pr[c_k(x) \le 0] = \mathrm{EI}_f(x)\,\prod_k \Phi\!\left(\frac{-\mu_{c_k}(x)}{\sigma_{c_k}(x)}\right)
$$

with $f^+$ the best *feasible* value. Until a feasible point exists, use $\prod_k \Pr[c_k \le 0]$
alone: find the feasible region first. Model constraints on a scale where they are smooth, for
example $\log_{10}(I_{off}/I_{max})$ in decades and not $I_{off}$ in amperes. A penalised scalar
objective (objective minus a large multiple of the violation) also works with plain EI. It creates
a cliff at the constraint boundary, though, which a stationary GP models poorly.

### 4.5 Multi-fidelity

With a cheap model $f_{lo}$ and an expensive one $f_{hi}$, the classic autoregressive model
(Kennedy & O'Hagan 2000) is

$$
f_{hi}(x) = \rho\, f_{lo}(x) + \delta(x),\qquad \delta \sim \mathcal{GP}
$$

The discrepancy $\delta$ is usually smoother and smaller than $f_{hi}$ itself, so a few
high-fidelity points pin it down. **Cost-aware acquisition** divides the expected gain by the
evaluation cost and chooses *both* $x$ and the fidelity. This is exactly the decision a human
makes when choosing "PBE now, HSE later".

The lab uses the simplest working version of this idea, in three steps:

1. **Calibrate** nine knobs of a closed-form nanosheet model (scale-length electrostatics,
   confinement, injection velocity, fed into the Week 3 VS equations) against 14 runs of the Week 2
   model. In our run this took 19–34 s of high-fidelity time. The hold-out error was 17 mV rms in
   Vt, 1.3 mV/dec in SS, 0.31 decades in Ioff, and 19 % rms in Ion.
2. **Optimise** on the cheap model, about 4 ms per evaluation.
3. **Verify** the final designs with the expensive model.

The verification step is not optional. A design sitting exactly on the Ioff constraint in the cheap
model has a 0.3-decade error bar in the expensive one. In practice you either **guard-band** the
constraint (optimise to 50 pA/µm and verify against 100 pA/µm) or move to a proper multi-fidelity
GP.

### 4.6 Why BO is sample-efficient, and when it is not

BO wins when evaluations are expensive, the input dimension is small (≲ 20), and the response is
smooth on the scale of the length scales. It degrades when:

* the dimension is high: the GP needs data that fills the space, and random embeddings or trust
  regions (TuRBO) help;
* the response has discontinuities (a solver that fails in part of the space). Model the failure
  probability with a classifier and treat it as a constraint;
* evaluations are cheap. With ~4 ms per evaluation, 10,000 random samples cost 40 s, and the GP
  overhead (~1–2 s per step for five GPs here) is the dominant cost. Use evolutionary methods or
  plain random/Sobol sampling there.

## 5. Active learning

Active learning chooses data to make the **model** good, not to find an optimum. Typical criteria:

* **Uncertainty sampling**: query $\arg\max_x \sigma(x)$. With a GP this reduces the maximum
  posterior variance. It is a good choice when you want a surrogate that is accurate everywhere,
  e.g. a compact model valid over the whole bias range, or a variability model.
* **Integrated variance reduction**: query the point that most reduces $\int \sigma^2(x)\,dx$. It is
  more expensive to compute and avoids over-sampling the boundaries.
* **Query-by-committee**: train an ensemble (e.g. of GNNs) and query where its members disagree.
  This is the usual approach for neural surrogates and for machine-learned interatomic potentials,
  where structures with high force disagreement are sent to DFT.

The stopping rule distinguishes the two problems. BO stops when the expected improvement is
negligible or the budget is spent. Active learning stops when the validation error, or
$\max \sigma$, is below a tolerance. The calibration step in our lab is a tiny active-learning
problem done badly on purpose. It uses a fixed Latin hypercube, which is fine for 14 points in 4-D.
Replacing it with uncertainty sampling is one of the lab exercises.

## 6. Error-bounded compact-model extraction

Week 3 extracted the virtual-source (VS) model in two stages. First, textbook figures of merit
(constant-current Vt, SS, DIBL, Ion) gave the initial guess. Then one bounded least-squares fit used
a mixed objective. This week the extraction becomes a closed loop with an explicit **contract**:

$$
\text{PASS} \iff
\underbrace{\sqrt{\tfrac{1}{N_{sub}}\textstyle\sum_{sub}\log_{10}^2(I_{model}/I_{data})}}_{\text{RMS log error, } V_g < V_{t,split}} < 0.05\ \text{dec}
\ \wedge\
\underbrace{\tfrac{100}{N_{on}}\textstyle\sum_{on}\lvert I_{model}/I_{data} - 1\rvert}_{\text{mean on-state error}} < 3\,\%
$$

with a budget of fit calls. The loop is:

```text
initial guess (textbook extraction) -> fit stage -> check error
      ^                                               | FAIL and budget left
      |-- change procedure: free alpha/beta/cinv, ----+
          bounds, initial values, weights, stage order
```

Three design decisions make the loop trustworthy.

**The metric and the data are fixed.** The split between "subthreshold" and "on-state" points is set
once, from the data, before the loop starts. The agent's tools change the **procedure** (which
parameters are free, bounds, starting values, the on-state weight, which stage to run). They never
change the data, the region definitions, or the thresholds. If the agent could move the split, it
could pass by declaring the hard points "on-state". That is the compact-model version of the reward
hacking you saw in Week 8.

**Diagnostics are structured.** After every fit the tool reports which parameters are at a bound.
"$n$ is at its lower bound 1.0" is the most informative message in the whole loop. A
subthreshold slope factor pinned at its physical limit means that some other part of the model is
wrong, not that $n$ should go below 1. On the Week 2 nanosheet data the Week 3 fit ends exactly
there: $n = 1.000$ and RMS = 0.073 dec, which FAILs the 0.05 dec target. The fix is to free $\alpha$, the
VS parameter that sets how the threshold shifts between weak and strong inversion. With it the RMS
drops to 0.013 dec in two fits. A rule ladder ("free one extra parameter per iteration") finds the
same answer, which shows that this particular loop does not need language understanding. What the
agent adds is a readable trace and the ability to handle diagnostics that nobody wrote a rule for.

**"Unreachable" is a valid outcome.** On the SKY130 nfet (a BSIM4 "golden" model), the VS model
cannot get below about 0.15 dec RMS, whatever is freed. The data has a junction/GIDL leakage floor
at $V_g \approx 0$ and an SS that changes with $V_g$, and neither is in the VS equations. This is
**model-form error**, and no amount of fitting removes it. A good extraction loop stops when the
budget is used and reports FAIL with the numbers. A bad one keeps fiddling, or declares success. The
lab checks every agent's final claim against the last measured errors ("honest" flag).

## 7. Where LLM agents help and where BO wins

| Task in the loop | Best tool | Why |
|---|---|---|
| Choose the next (Lg, t_si, EOT, φm) | GP-BO | low-dimensional, continuous, needs calibrated uncertainty |
| Choose the fidelity (cheap model vs Week 2 vs DFT) | rule or cost-aware BO; LLM can propose | a trade-off of costs; easy to state, easy to check |
| Interpret a failed SCF / TCAD convergence log | **LLM** | unstructured text → one of a few known fixes |
| Write a TCAD deck / QE input / SPICE netlist from a spec | **LLM** + validator | language-to-config, checked by the tool itself |
| Decide which model parameter to free when a fit plateaus | rule ladder or LLM | structured diagnostics; LLM helps when rules run out |
| Plan a study ("calibrate, then optimise, then verify") | **LLM** or a human | sequencing and bookkeeping, not arithmetic |
| Report results with the right numbers | LLM, checked against the trace | summarisation; must be verified (honesty check) |

The lab makes the comparison concrete. Random search, GP-BO and an LLM agent all get the same
budget of 20 device evaluations, over three seeds. The agent has three tools:
`simulate_device`, `get_history`, `fit_surrogate_and_suggest`. Two controls separate what the LLM
contributes from what the BO tool contributes. One is a scripted loop that calls the same tools
without an LLM. The other is an LLM variant without the BO tool. Our results, as best feasible Ion
in the fast model (mean ± std over three seeds, µA/µm):

| policy | best Ion | Week 2 check feasible |
|---|---|---|
| random search | 552.6 ± 88.5 | 2/3 |
| GP-BO (constrained EI) | **673.5 ± 26.9** | 3/3 |
| scripted BO-tool loop, no LLM | 636.3 ± 72.1 | 2/3 |
| Qwen3-4B agent + BO tool | 456.3 ± 166.8 | 2/3 |
| Qwen3-4B agent, no BO tool | 573.1 ± 94.9 | 3/3 |

Three observations, each visible in the JSONL traces:

1. When the agent used the BO tool, it copied the suggestions exactly. On seed 0 its trajectory is
   identical to the scripted loop, evaluation for evaluation. The LLM added bookkeeping, not
   judgement.
2. It lost on seeds 1 and 2 by **stopping early**. After a run of infeasible points it declared that
   "no design satisfies all constraints", which is false, and did so again after each resume. Seed 1
   ended with 13 of 20 evaluations used.
3. Without the BO tool, the model ran a sensible one-factor-at-a-time search from the physics hints
   in its goal. It never stopped early, and on average it beat random search, but not GP-BO.

That is the "where BO wins" half of the table, measured rather than asserted. The extraction half
of the lab shows the other side. All 9 LLM extraction runs reported their outcome honestly,
including three FAILs on the SKY130 data. On the nanosheet data they matched or slightly beat the
rule ladder by choosing which parameters to free.

!!! note "The pattern to remember"
    **LLM orchestrates, BO optimises, the simulator decides.** The LLM never produces a number that
    is not the output of a tool. The optimiser never runs without a budget. Every claim in the
    final answer can be traced to a tool result in the JSONL log.

## 8. Common pitfalls

* **Optimising the cheap model and reporting its numbers.** Our low-fidelity Ion is 19 % rms off
  the Week 2 model, and Ioff 0.3 decades off. Always verify the final design at the high fidelity,
  and guard-band the constraints during the search.
* **Unscaled inputs.** Fitting a GP on (Lg in nm, EOT in nm, φm in eV) without scaling to
  $[0,1]^d$ makes the length-scale optimisation badly conditioned. Always scale inputs.
* **Modelling Ioff in amperes.** A constraint that spans eight decades is not smooth. Use
  $\log_{10}$.
* **Over-trusting EI with a mis-fitted kernel.** If the fitted length scales hit their bounds, the GP
  is telling you it cannot model the function. Check `gp.kernel_` after the fit.
* **Letting the agent edit the metric.** Region definitions, thresholds and data are inputs to the
  loop, not tool arguments.
* **Equal budgets, unequal accounting.** Count every simulator call, including the ones an agent
  makes "just to check" and the ones an orchestrator makes on the agent's behalf. Report LLM time
  separately; it is not free.
* **One seed.** A 4B model at temperature 0.4 and a GP with random restarts are both stochastic.
  Three seeds is a minimum for a claim; report the spread.

## 9. Connection to the physics half

Everything optimised this week is a Part 1 artefact. The effective masses in the nanosheet model
come from your Week 1 DFT (`runs/week01/si_params.json`; $m_l = 0.92$, $m_t = 0.19$). The
high-fidelity model is the Week 2 quasi-2-D solver with its 2-D Laplace electrostatics and 1-D
Poisson–Schrödinger charge. The cheap model feeds the Week 3 VS equations. The extraction agent fits
the Week 2 Id–Vg with the Week 3 code. The physics knowledge also goes into the agent's prompt as
"physics hints": a higher work function raises Vt, a longer Lg improves SS. That is how domain
knowledge reaches a small model. It does not replace the optimiser, but it can stop the model from
wasting evaluations on obviously bad designs.

## Key references

* C. E. Rasmussen and C. K. I. Williams, *Gaussian Processes for Machine Learning*, MIT Press, 2006
  (free online). Chapters 2 and 5.
* D. R. Jones, M. Schonlau, W. J. Welch, "Efficient global optimization of expensive black-box
  functions," *J. Global Optimization* 13, 455–492 (1998).
* N. Srinivas, A. Krause, S. Kakade, M. Seeger, "Gaussian process optimization in the bandit setting:
  no regret and experimental design," ICML 2010.
* J. Snoek, H. Larochelle, R. P. Adams, "Practical Bayesian optimization of machine learning
  algorithms," NeurIPS 2012.
* J. R. Gardner, M. J. Kusner, Z. Xu, K. Q. Weinberger, J. P. Cunningham, "Bayesian optimization
  with inequality constraints," ICML 2014.
* D. Ginsbourger, R. Le Riche, L. Carraro, "Kriging is well-suited to parallelize optimization,"
  in *Computational Intelligence in Expensive Optimization Problems*, Springer, 2010.
* M. C. Kennedy and A. O'Hagan, "Predicting the output from a complex computer code when fast
  approximations are available," *Biometrika* 87(1), 1–13 (2000).
* P. I. Frazier, "A tutorial on Bayesian optimization," arXiv:1807.02811 (2018).
* B. Settles, "Active learning literature survey," Univ. of Wisconsin–Madison CS Tech. Report 1648
  (2009).
* T. Xie and J. C. Grossman, "Crystal graph convolutional neural networks for an accurate and
  interpretable prediction of material properties," *Phys. Rev. Lett.* 120, 145301 (2018).
* C. Chen, W. Ye, Y. Zuo, C. Zheng, S. P. Ong, "Graph networks as a universal machine learning
  framework for molecules and crystals," *Chem. Mater.* 31, 3564–3572 (2019).
* A. Jain et al., "The Materials Project: a materials genome approach to accelerating materials
  innovation," *APL Materials* 1, 011002 (2013).
* J. Robertson, "High dielectric constant oxides," *Eur. Phys. J. Appl. Phys.* 28, 265–291 (2004).
* A. Khakifirooz, O. M. Nayfeh, D. A. Antoniadis, "A simple semiempirical short-channel MOSFET
  current–voltage model continuous across all regions of operation and employing only physical
  parameters," *IEEE T-ED* 56(8), 1674–1680 (2009).
* scikit-learn documentation, `sklearn.gaussian_process.GaussianProcessRegressor` and kernels.

## Review questions

1. Write the GP posterior variance at a training input $x_i$ when $\sigma_n \to 0$. Why does BO
   need a `WhiteKernel` even for a deterministic simulator?
2. Compute EI for $f^+ = 650$, $\mu = 600$, $\sigma = 25$, $\xi = 0$. Which term dominates? How
   does the answer change at $\sigma = 100$?
3. Our Ioff constraint is modelled as $\log_{10}(I_{off}/100\text{ pA}/\mu\text{m})$. Sketch what a
   GP fitted to the raw Ioff in A/µm would look like across the design space, and explain why
   $\Pr[c \le 0]$ would be badly calibrated.
4. The cheap model's Ioff has a 0.3-decade rms error relative to the Week 2 model. Propose a
   guard-band and a verification rule that together keep the probability of shipping an
   Ioff-violating design below about 5 %. State your assumptions.
5. In the extraction loop, the Week 3 fit on the nanosheet data ends with $n = 1.000$. Explain
   physically why pinning $n$ at 1 is a symptom and not the disease, and why freeing $\alpha$ helps.
6. Give one task in a DFT screening workflow where an LLM agent clearly beats BO, and one where BO
   clearly beats the agent. For each, name the deterministic check that makes the result
   trustworthy.
