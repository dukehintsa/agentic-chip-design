# Week 2: Device Physics and TCAD

!!! abstract "Learning objectives"
    By the end of this week you should be able to:

    1. Derive the drift–diffusion equations as the first two moments of the Boltzmann transport equation
       (BTE), and state exactly which assumptions break in a 15 nm channel.
    2. Use the ballistic / top-of-barrier (virtual-source) picture to estimate on-current from charge and
       injection velocity, and connect transmission to mobility.
    3. Compute quantum-confinement energies and threshold shifts in FinFET, GAA nanosheet and CFET
       geometries, and use the electrostatic scale length to predict SS, DIBL and $V_t$ roll-off.
    4. Quantify figures of merit ($V_t$, SS, DIBL, $I_{on}/I_{off}$, $C_{gg}$) and the effect of
       interface traps, random dopants, line-edge roughness, work-function granularity and self-heating.
    5. Tell a full TCAD simulation apart from a quasi-2-D compact-physics model, and choose the right one
       for a question.

## 1. Where we are in the device thread

Week 1 gave us, from first principles, the Si numbers that set carrier statistics and injection:
$m_l \approx 0.92$, $m_t \approx 0.19$, and a scissor-corrected $E_g = 1.12$ eV. This week those
numbers go into three tools of increasing abstraction:

| Tool (Lab 2) | equations | fidelity | runtime |
|---|---|---|---|
| **DEVSIM** (part b) | Poisson + electron/hole continuity, Scharfetter–Gummel FV discretization | real TCAD engine, minimal physics deck | ~1 s per bias sweep (1-D) |
| **1-D Poisson–Schrödinger** (part a) | self-consistent Poisson + effective-mass Schrödinger in the sheet thickness | teaching solver, exact within its assumptions | ~0.1 s per bias |
| **Quasi-2-D compact physics** (part c) | 2-D Laplace for barrier control + top-of-barrier transport | engineering model, not TCAD | ms per bias |

The output, Id–Vg and Cgg–Vg of a GAA nanosheet, goes to Week 3, which fits a compact model to it.

## 2. From the Boltzmann equation to drift–diffusion

The semiclassical distribution $f(\mathbf r,\mathbf k,t)$ obeys the BTE:

$$
\frac{\partial f}{\partial t} + \mathbf v\cdot\nabla_\mathbf r f - \frac{q\mathbf E}{\hbar}\cdot\nabla_\mathbf k f = \hat C[f]
\;\approx\; -\frac{f - f_0}{\tau_m}\quad\text{(relaxation-time approximation)} .
$$

Take **moments**: multiply by $1, \mathbf v, \tfrac12 m v^2, \dots$ and integrate over $\mathbf k$.

- *0th moment* gives continuity: $\partial_t n - \frac1q\nabla\cdot\mathbf J_n = G - R$.
- *1st moment*, with parabolic bands, gives
  $\partial_t\mathbf J_n + \mathbf J_n/\tau_m = \frac{q^2 n}{m^*}\mathbf E + \frac{q}{m^*}\nabla\!\cdot\!(n\,\overline{m^* \mathbf v\mathbf v})$.

Now assume (i) $\tau_m \ll$ the time scale of interest, so we drop $\partial_t\mathbf J$; (ii) carriers are
near equilibrium with the lattice, so $\overline{m^*v_x^2} = kT_L$ (no hot electrons); (iii) the field
varies slowly over a mean free path. This gives **drift–diffusion**:

$$
\mathbf J_n = q n\mu_n\mathbf E + qD_n\nabla n,\qquad \mu_n = \frac{q\tau_m}{m^*_{cond}},\qquad D_n = \frac{kT}{q}\mu_n\ \ (\text{Einstein}),
$$

closed by Poisson's equation $\nabla\cdot(\varepsilon\nabla\psi) = -q(p-n+N_D^+-N_A^-)$. Keeping the
2nd moment (energy) gives the **hydrodynamic / energy-balance** model with carrier temperature $T_n$.
Keeping all of $f$ means solving the BTE itself, by Monte Carlo or deterministically.

**When does drift–diffusion fail?** The momentum relaxation length is
$\lambda \approx v_T\tau_m \approx 10$–15 nm in a Si inversion layer. Lab 2 computes the related
back-scattering mean free path $\lambda_0 = 2\mu kT/(q v_T) = 10.4$ nm for $\mu = 250$ cm²/Vs. When
$L_g \lesssim$ a few $\lambda$, three things go wrong in DD. The field changes over less than a mean free
path (velocity overshoot appears, which DD misses). The diffusion coefficient is not local. Carriers cross
the channel with few collisions, so the current is limited by injection at the source, not by mobility.
Industrial TCAD keeps DD for robustness and patches it: field-dependent mobility, velocity saturation
($v_{sat}\approx 10^7$ cm/s), a density-gradient quantum correction, and calibrated "ballistic mobility"
models. It is checked against Monte Carlo or NEGF for critical decisions.

**Numerical note.** Discretizing $J_n$ naively on a grid is unstable when the potential drops by more than
$2kT/q$ between nodes. The **Scharfetter–Gummel** scheme integrates $J$ exactly along each edge, assuming
constant $J$ and $E$:

$$
J_{i+\frac12} = \frac{qD}{h}\Big[n_{i+1}B\!\Big(\frac{\psi_{i+1}-\psi_i}{V_T}\Big) - n_iB\!\Big(\frac{\psi_i-\psi_{i+1}}{V_T}\Big)\Big],\qquad B(x)=\frac{x}{e^x-1}.
$$

This is the `Bern01` model you will see inside DEVSIM's `simple_dd.py`.

## 3. Ballistic and top-of-barrier transport

At the top of the source-channel barrier (the "virtual source"), the gate controls the charge as in a
MOS capacitor: $Q(x_0) \approx C_{g}(V_{GS} - V_t)$ above threshold. The current is that charge times
how fast it leaves:

$$
I_D = W\,Q(x_0)\,v(x_0).
$$

**Ballistic limit (Natori, Lundstrom).** Electrons with $+k$ at the top of the barrier come from the
source and carry the source Fermi level. Electrons with $-k$ come from the drain and are suppressed by
$e^{-qV_{DS}/kT}$. For non-degenerate statistics,

$$
I_D^{ball} = W\,q\,N_s\,v_T\,\frac{1-e^{-qV_{DS}/kT}}{1+e^{-qV_{DS}/kT}},\qquad v_T = \sqrt{\frac{2kT}{\pi m_t}} .
$$

With Week 1's $m_t = 0.187\,m_0$, $v_T = 1.24\times10^7$ cm/s at 300 K. **Scattering** returns a fraction
$R$ of the injected flux. With transmission $T = 1-R = \lambda_0/(\lambda_0+\ell)$, where $\ell$ is the
critical length over which the potential drops by about $kT/q$:

$$
I_D = W q v_T N_s\,\frac{T\,(1-e^{-u})}{(2-T)+T e^{-u}},\qquad u = qV_{DS}/kT .
$$

Check the limits. For $T\to1$ the expression is ballistic. For $V_{DS}\to0$ and $\ell\to L$ it becomes
$I_D \to W q N_s \frac{\mu}{L} V_{DS}$, which is drift–diffusion, because
$\lambda_0 = 2\mu kT/(qv_T)$. At high $V_{DS}$, $\ell$ shrinks to a few nm and $T$ rises. Lab 2 gets
$T = 0.59$ at $V_{DS} = 50$ mV and $0.89$ at 0.7 V for $L_g = 16$ nm. Real Si nanosheets at this node are
believed to operate at a ballistic ratio of about 0.5–0.7. The MIT virtual-source model that Week 3 fits is
the compact descendant of this picture: it replaces $v_T T/(2-T)$ by a fitted $v_{x0}$ and the bracket by
an empirical saturation function.

## 4. Quantum confinement: FinFET → GAA nanosheet → CFET

A Si channel only a few nm thick is a quantum well. With infinite barriers and parabolic bands, the
subbands of each valley are

$$
E_{j} = \frac{\hbar^2\pi^2 j^2}{2 m_z t_{Si}^2},\qquad \frac{\hbar^2\pi^2}{2m_0} = 0.376\ \text{eV nm}^2 .
$$

On a (100) sheet, the two valleys with $m_z = m_l = 0.92$ (unprimed) have the lowest ladder:
$E_1 = 16$ meV at $t_{Si}=5$ nm and $45$ meV at 3 nm. The four valleys with $m_z = m_t = 0.19$ (primed)
sit $\approx 4\times$ higher. Consequences:

1. **$V_t$ increases** as the sheet thins, roughly by $E_1/q$ plus a DOS term. Lab 2's solver gives
   $\Delta V_t$(QM − classical) = 63 mV at 3 nm, 37 mV at 5 nm, and 14 mV at 10 nm. Sheet-thickness
   variation becomes a $V_t$ variation source of about 15 mV per nm at 5 nm.
2. **The charge centroid moves off the interface** by about 1 nm. This adds roughly
   $\Delta x/\varepsilon_{Si}\cdot 3.9 \approx 0.3$–0.4 nm to the capacitance-equivalent thickness (CET),
   on top of EOT. Together with the finite 2-D density of states (quantum capacitance), this makes the
   inversion capacitance about $0.65\,C_{ox}$ at EOT 0.89 nm in Lab 2. **This is why EOT scaling
   below about 1 nm stopped paying off.**
3. **Valley repopulation.** At high $N_s$, more electrons sit in the unprimed valleys, which have the light
   transport mass $m_t$. This is part of why (100) nanosheets have good electron mobility.

Device architectures, in brief:

| | FinFET | GAA nanosheet | forksheet | CFET |
|---|---|---|---|---|
| gates on channel | 3 sides | 4 (all around) | 3 + dielectric wall | 4, nFET stacked on pFET |
| confinement | fin width 5–7 nm | sheet thickness 5–6 nm | sheet thickness | sheet thickness |
| width | quantized ($n_{fin}$) | continuous (W = 15–50 nm) | continuous | continuous |
| scale length | $\lambda \approx \sqrt{\varepsilon_{Si}t_{Si}t_{ox}/(2\varepsilon_{ox})}$ (double-gate-like) | smaller (≈ 4-gate) | | same as GAA |
| node | 22–5/3 nm | 3/2 nm and below | sub-2 nm | ≈ 1 nm-class (research) |

Effective width of one sheet: $W_\text{eff} = 2(W + t_{Si})$. A 3-sheet stack with $W = 30$ nm and
$t = 5$ nm gives $W_\text{eff} = 210$ nm in a footprint about 30 nm wide. This is the reason for GAA. Lab 2
normalizes current per µm of $W_\text{eff}$. Multiply by $3 \times 70/30 = 7$ to get per-µm-footprint
numbers.

## 5. Electrostatic integrity: scale length, SS, DIBL

In subthreshold, the undoped channel holds almost no mobile charge, so the potential satisfies **Laplace's
equation** with boundary conditions from gate, source and drain. Separation of variables in a double-gate
slice gives solutions decaying from source and drain as $e^{-x/\lambda}$, with **natural length**

$$
\lambda_{DG} = \sqrt{\frac{\varepsilon_{Si}\,t_{Si}\,t_{ox}}{2\,\varepsilon_{ox}}}\quad(\text{small-}t_{ox}\text{ approx}),\qquad
\text{e.g. } t_{Si}=5,\ \text{EOT}=0.89\text{ nm}: \ \lambda = 2.6\text{ nm}.
$$

Rules of thumb (Yan, Ourmazd and Lee; Frank, Taur and Wong):

$$
\Delta V_t^\text{roll-off}\ \propto\ e^{-L/2\lambda},\qquad \text{DIBL}\ \propto\ e^{-L/2\lambda},\qquad
SS = \frac{kT}{q}\ln 10\cdot n,\quad n \approx \frac{1}{1-2e^{-L/2\lambda}}\ (\text{one common fit}).
$$

A well-tempered design needs $L/\lambda \gtrsim 5$–6. Lab 2 solves the 2-D Laplace problem numerically
instead of trusting a formula. For $L_g = 16$ nm ($L/\lambda = 6.2$) it gets a gate coupling of the barrier
of $\alpha_G = 0.955$ (so $n_{sc} = 1.047$ and SS ≈ 62 mV/dec), an electrostatic DIBL of
$\alpha_D/\alpha_G \approx 20$ mV/V, and 42 mV of $V_t$ roll-off relative to a long channel.

**Subthreshold swing** in general:

$$
SS = \frac{\partial V_{GS}}{\partial\log_{10}I_D} = \ln 10\,\frac{kT}{q}\Big(1 + \frac{C_{dep}+C_{it}}{C_{ox}}\Big)\times(\text{short-channel factor}) \;\ge\; 59.6\ \text{mV/dec at 300 K}.
$$

The 60 mV/dec "Boltzmann tyranny" comes from thermionic injection over the barrier. Only a different
injection mechanism can beat it: band-to-band tunneling in TFETs, or the internal voltage gain of
negative-capacitance FETs.

**DIBL** is defined from the threshold shift between low and high $V_{DS}$:

$$
\text{DIBL} = -\frac{V_{t,sat}-V_{t,lin}}{V_{DS,sat}-V_{DS,lin}}\quad[\text{mV/V}] .
$$

Lab 2 extracts 55 mV/V from its Id–Vg curves, even though the purely electrostatic barrier lowering is only
20 mV/V. The difference is transport: transmission $T$ increases with $V_{DS}$, which raises the current
at fixed barrier height. Constant-current DIBL extraction lumps the two together. Remember this when you
compare measured and simulated DIBL.

## 6. Figures of merit and capacitance

| FoM | definition used in Lab 2 | typical N3/N2 nanosheet (per $W_\text{eff}$) |
|---|---|---|
| $V_{t,lin}$, $V_{t,sat}$ | constant current, $I_D = 100$ nA/µm at $V_{DS} = 0.05$ / 0.7 V | 0.2–0.35 V |
| SS | max slope at least a decade below the $V_t$ current | 63–70 mV/dec |
| DIBL | above | 20–50 mV/V |
| $I_{on}$ | $I_D(V_{GS}=V_{DS}=V_{DD}=0.7$ V) | 0.5–1 mA/µm |
| $I_{off}$ | $I_D(V_{GS}=0, V_{DS}=V_{DD})$ | 0.1–10 nA/µm |
| $C_{gg}$ | $\partial Q_G/\partial V_G$ | ≈ 0.6–1 fF/µm incl. parasitics |

Gate capacitance is the series combination of oxide, centroid and quantum capacitance, in parallel with
fringe and overlap terms:

$$
C_{gg} = \Big(\frac{1}{C_{ox}} + \frac{1}{C_{centroid}} + \frac{1}{C_q}\Big)^{-1}\!\cdot W_\text{eff}L_g \;+\; C_{f}\,W_\text{eff}, \qquad C_q = q^2\,\frac{\partial N_s}{\partial E_F}.
$$

Intrinsic $C_{gg}$ of a 16 nm gate is only about 0.4 fF/µm. Parasitic capacitance, from the gate to the
contacts and epitaxial S/D, is comparable or larger, and it is a key reason why intrinsic-device
improvements do not translate one-to-one into circuit speed. Week 7's DTCO model will make this
quantitative. The intrinsic delay figure of merit is $\tau = C_{gg}V_{DD}/I_{on}$.

## 7. Non-idealities with numbers

**Interface traps.** $D_{it}$ (cm⁻² eV⁻¹) at each Si/oxide interface acts like a capacitance
$C_{it} = qD_{it}$ in parallel with the depletion capacitance, so

$$
SS \approx 60\,\text{mV/dec}\times n_{sc}\Big(1 + \frac{qD_{it}}{C_{ox}}\Big)\quad(\text{thin fully depleted body}).
$$

With $C_{ox} = 3.87$ µF/cm²: $D_{it} = 10^{11}$ adds 0.4 %. $10^{12}$ adds 4 % (SS 62 → 65 mV/dec).
$10^{13}$ adds 41 % (SS 88 mV/dec, $I_{off}$ up about 30×). Good HfO<sub>2</sub>/SiO<sub>x</sub>/Si stacks
achieve about $10^{11}$. Traps also add charge, which shifts $V_t$, and they respond with a characteristic
time, which causes frequency dispersion in C–V (Lab 2 ignores both).

**Random dopant fluctuation (RDF).** The number of dopants in the channel volume is Poisson distributed,
$\sigma_N = \sqrt{\bar N}$. For a doped planar device:

$$
\sigma_{V_t}^{RDF} \approx \frac{q}{C_{ox}}\sqrt{\frac{N_A W_{dep}}{3\,W L}}\ \Rightarrow\ \sigma_{V_t} = \frac{A_{V_t}}{\sqrt{WL}}\ \ (\text{Pelgrom}).
$$

A nanosheet doped at $10^{18}$ cm⁻³ would have only $\bar N = 2.4$ dopants in its
$16 \times 30 \times 5$ nm³ channel. Lab 2's Monte Carlo gives $\sigma_{V_t} = 5.4$ mV from RDF alone,
and the reason channels are left undoped. At $10^{15}$ the expected count is 0.002, and RDF vanishes.

**Line-edge roughness (LER).** Gate edges have about 1–2 nm (3σ) roughness with about 20 nm correlation
length. Through $V_t$ roll-off this becomes $\sigma_{V_t} = |\partial V_t/\partial L|\,\sigma_{L,eff}$. Lab 2
computes $\partial V_t/\partial L = 7.4$ mV/nm at $L_g = 16$ nm from the 2-D Laplace solution. This yields
about 5 mV of σ.

**Metal-gate work-function variation (WFV).** A TiN gate consists of grains of a few nm with
orientation-dependent work function (≈ 4.6 / 4.4 eV). A gate of $16 \times 70$ nm² contains only about
45 grains of 5 nm, which gives $\sigma_{V_t} \approx 14$ mV. **WFV dominates in undoped GAA devices.**
Lab 2's total Monte-Carlo σ is about 16 mV, of which 14 mV is WFV.

**Sheet-thickness variation.** $\partial V_t/\partial t_{Si} \approx -15$ mV/nm at 5 nm, from
confinement. With σ = 0.25 nm this gives about 4 mV.

**Self-heating.** A nanosheet is surrounded by oxide ($\kappa_{SiO_2} = 1.4$ W/m·K vs 148 for bulk Si, and
thin-film Si is further reduced to about 10–30 W/m·K by boundary scattering). The thermal resistance per
device is $R_{th} \sim 10^5$–$10^6$ K/W. At $P = I_{on}V_{DD} = 0.6\ \text{mA/µm} \times 0.07\ \text{µm} \times 0.7\ \text{V} \approx 30$ µW,
$\Delta T = PR_{th} \approx 3$–30 K in DC. Mobility falls roughly as $T^{-1.5}$, so DC $I_{on}$ is
underestimated, and reliability (BTI, HCI, electromigration) degrades with $T$. Under digital switching the
duty cycle and the thermal time constant (ns) reduce the effect. TCAD includes this through a lattice-heat
equation coupled to DD.

**Reliability preview.** BTI (charge trapping in the HfO<sub>2</sub> defect levels of Week 1), HCI (hot
carriers near the drain, which DD cannot even describe without an energy-balance model) and TDDB. Week 7
returns to these as guard-bands in DTCO.

## 8. Full TCAD vs simplified models: be honest about which is which

| Question | Right tool |
|---|---|
| "What is SS/DIBL vs $L_g$ for this stack?" | 2-D/3-D electrostatics is enough (Laplace in subthreshold), or scale-length theory |
| "What is $I_{on}$?" | calibrated DD with quantum correction, or Monte Carlo / NEGF for $L < 15$ nm. Our ToB model gives the right order of magnitude |
| "What is $C_{gg}$ including parasitics?" | 3-D TCAD (field solver) |
| "What is $\sigma_{V_t}$?" | statistical 3-D TCAD (thousands of runs) or impedance-field method; our sensitivities × Monte Carlo give a first estimate |
| "Does this junction leak?" | DD with band-to-band tunneling, trap-assisted tunneling, SRH |

The three parts of Lab 2 map to this table. The DEVSIM part solves the real coupled PDEs (Poisson +
continuity with SG fluxes and SRH) on two simple 1-D structures and is checked against analytic theory: the
Shockley diode law and the MOS-C depletion limit. The Poisson–Schrödinger solver is exact within its stated
approximations: hard walls, parabolic bands, no holes, no exchange–correlation. The nanosheet model is a
**quasi-2-D compact-physics model**. Its electrostatics are 2-D but linear (Laplace), its charge comes from
the 1-D quantum solver, and its transport is the top-of-barrier formula with a phenomenological critical
length. It is fast enough to be called thousands of times by an optimizer or an agent, and it is tied to
physics at each step. It is not Sentaurus or Victory Device, and the labels in `idvg.json` say so.

## Common pitfalls

- **Per-what?** Nanosheet currents are quoted per µm of $W_\text{eff}$, per µm of footprint, or per sheet
  stack. Always state the normalization. The factor between conventions here is about 7.
- **Constant-current $V_t$ vs linear-extrapolation $V_t$.** They differ by 0.1–0.2 V. Use one consistently
  and record the criterion (Lab 2: 100 nA/µm; Week 3's extractor also computes the $g_m$-max method).
- **Extracting SS too close to threshold.** The local slope there includes the onset of strong inversion.
  Extract at least a decade below.
- **DD with $\mu$ from bulk tables in a 5 nm sheet.** Surface roughness and phonon scattering in thin
  bodies drop $\mu$ to about 200–300 cm²/Vs, and in the ballistic regime mobility is not even the right
  parameter.
- **Forgetting the centroid.** Using $C_{ox}$ from EOT overestimates inversion charge by about 30–50 % at
  EOT ≈ 0.9 nm.
- **DEVSIM's sign conventions.** Contact currents are reported with sign. 1-D devices give A/cm².

## Connection to the agentic half

The compact nanosheet model is deliberately a pure function: `(Lg, W, t_si, EOT, phi_m, mu, Rsd, Dit) ->
{Vt, SS, DIBL, Ion, Ioff, Cgg}` in milliseconds, with sanity checks that fail loudly. In Week 9 an agent
explores this design space (for example, "maximize $I_{on}$ subject to $I_{off} < 1$ nA/µm and
SS < 70 mV/dec") against a Bayesian-optimization baseline. DEVSIM appears as a slower,
higher-fidelity "verification tool" the agent can call sparingly. That is the multi-fidelity pattern of
real DTCO flows. The honest labeling of which model produced which number is what lets an agent, or a
reviewer, decide how much to trust a result.

## Key references

- M. Lundstrom, *Fundamentals of Carrier Transport*, 2nd ed., Cambridge Univ. Press (2000); and
  M. Lundstrom and J. Guo, *Nanoscale Transistors: Device Physics, Modeling and Simulation*, Springer (2006).
- M. Lundstrom, "Elementary scattering theory of the Si MOSFET," *IEEE Electron Device Lett.* 18, 361 (1997).
- K. Natori, "Ballistic metal-oxide-semiconductor field effect transistor," *J. Appl. Phys.* 76, 4879 (1994).
- A. Khakifirooz, O. M. Nayfeh, D. Antoniadis, "A simple semiempirical short-channel MOSFET current–voltage
  model continuous across all regions of operation," *IEEE T-ED* 56, 1674 (2009).
- D. L. Scharfetter and H. K. Gummel, "Large-signal analysis of a silicon Read diode oscillator,"
  *IEEE T-ED* 16, 64 (1969).
- R.-H. Yan, A. Ourmazd, K. F. Lee, "Scaling the Si MOSFET: from bulk to SOI to bulk," *IEEE T-ED* 39,
  1704 (1992).
- D. J. Frank, Y. Taur, H.-S. P. Wong, "Generalized scale length for two-dimensional effects in MOSFETs,"
  *IEEE EDL* 19, 385 (1998).
- Y. Taur and T. H. Ning, *Fundamentals of Modern VLSI Devices*, 3rd ed., Cambridge Univ. Press (2021).
- F. Stern, "Self-consistent results for n-type Si inversion layers," *Phys. Rev. B* 5, 4891 (1972).
- A. Trellakis et al., "Iteration scheme for the solution of the two-dimensional Schrödinger–Poisson
  equations in quantum structures," *J. Appl. Phys.* 81, 7880 (1997).
- M. J. M. Pelgrom, A. C. J. Duinmaijer, A. P. G. Welbers, "Matching properties of MOS transistors,"
  *IEEE JSSC* 24, 1433 (1989).
- A. Asenov, "Random dopant induced threshold voltage lowering and fluctuations in sub-0.1 µm MOSFETs,"
  *IEEE T-ED* 45, 2505 (1998).
- N. Loubet et al., "Stacked nanosheet gate-all-around transistor to enable scaling beyond FinFET,"
  *VLSI Technology Symp.* (2017).
- DEVSIM documentation, <https://devsim.org> (J. E. Sanchez, DEVSIM LLC).

## Review questions

1. Starting from the BTE in the relaxation-time approximation, list the assumptions needed to arrive at
   $J = qn\mu E + qD\nabla n$. For a 16 nm channel, which assumption fails first, and what does the
   failure do to the predicted $I_{on}$?
2. Show that the scattering-model current reduces to the drift–diffusion linear-region current when
   $V_{DS}\to 0$ and $T = \lambda_0/(\lambda_0+L)$ with $L \gg \lambda_0$.
3. For a (100) Si sheet of 4 nm, compute $E_1$ for the unprimed and primed valleys using your Week 1
   masses. Which valley holds most electrons at threshold? At $N_s = 10^{13}$ cm⁻²?
4. A design has $t_{Si} = 6$ nm, EOT = 1.0 nm, and $L_g = 14$ nm. Estimate $\lambda_{DG}$ and $L/\lambda$.
   Is it well tempered? What would you change first, and what does each change cost?
5. Why does $D_{it} = 10^{12}$ cm⁻²eV⁻¹ hurt a 22 nm-node planar bulk device (EOT 1.2 nm) more or less than a
   GAA sheet with EOT 0.89 nm? Use $SS \propto 1 + qD_{it}/C_{ox}$.
6. Rank RDF, LER, WFV and $t_{Si}$ variation for an undoped nanosheet. Which one is reduced by
   (a) amorphous metal gates, (b) better lithography, (c) epitaxial thickness control?
