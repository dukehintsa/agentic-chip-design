# Week 3: Compact modeling and cell characterization

!!! abstract "Where this week sits"
    Week 1 gave us material parameters from DFT, and Week 2 turned them into an Id–Vg curve of a transistor
    from an electrostatics/TCAD model. Those simulations take seconds to hours per bias point, and a
    circuit simulator needs a current at every node, every Newton iteration, every time step. This
    week we compress the device into a **compact model** (a few closed-form equations with tens of
    parameters), then use the industrial SKY130 compact models in ngspice to build **cells**
    (inverter, NAND2, 6T SRAM) and compress *those* again into **Liberty** timing tables that
    synthesis and STA (Week 5) consume. Each step trades physics for speed. Knowing exactly what each
    abstraction throws away is the main point of this lecture.

## Learning objectives

By the end of this week you should be able to:

1. Explain why circuit simulation needs compact models, and tell threshold-voltage-based,
   charge-based and surface-potential-based models apart.
2. Describe the structure of BSIM-CMG (core model plus real-device effects) and of the MIT
   virtual-source (VS) model, and write the VS current equation from memory.
3. Design a parameter-extraction strategy: extract Vt, SS, DIBL, mobility, series resistance and
   velocity saturation in the right order, and choose a fitting objective that weights subthreshold
   and on-state data correctly.
4. Read a Verilog-A model and explain how a simulator (for example ngspice with OpenVAF/OSDI) uses it.
5. Use SPICE DC, AC and transient analyses to obtain inverter VTCs and noise margins, NAND2
   behavior, FO4 delay, and the read/hold/write static noise margins of a 6T SRAM cell.
6. Explain NLDM Liberty tables (input slew × output load → delay and transition), setup/hold
   constraints, LEF abstracts and PVT corners. You should also be able to produce a small Liberty
   table yourself and judge its accuracy.

## 1. Why compact models?

A SPICE transient of a 10k-transistor block evaluates each transistor's current and charges on the
order of $10^4$ (time steps) × 3–5 (Newton iterations) times. That is roughly $10^8$–$10^9$ model
evaluations. Each one must:

* take **microseconds or less**, so the model must be closed-form or need only a few scalar iterations;
* be **continuous and smooth**, with continuous first (and ideally second) derivatives in all
  terminal voltages. Newton–Raphson needs a Jacobian, and kinks between operating regions cause
  convergence failures and non-physical harmonic distortion;
* be **charge-conserving**. Capacitances must come from terminal charges $Q_g, Q_d, Q_s, Q_b$
  with $\sum Q = 0$, not from ad-hoc capacitors, otherwise transient charge is created or destroyed;
* be **symmetric** under source/drain exchange ($I_d(V_{ds}) = -I_d(-V_{ds})$ with source and drain
  swapped). This is the Gummel symmetry test;
* **scale** with geometry (W, L, NFIN, number of nanosheets) and temperature, and support
  statistical variants (corners, mismatch).

TCAD (Week 2) satisfies none of the speed requirements. A compact model is the contract between
the foundry, which fits it to silicon, and the designer, who simulates with it.

### Three families

| Family | Core variable | Examples | Strength | Weakness |
|---|---|---|---|---|
| Threshold-voltage based | $V_{gs}-V_t$ with region-wise equations, smoothed | BSIM3, BSIM4 | Mature, fast, huge parameter ecosystem | Smoothing functions are empirical; moderate inversion and symmetry are hard |
| Charge based | Inversion charge $q_i$ at source and drain, solved from a charge–voltage relation | EKV, ACM, MIT VS (semi-empirical) | Natural continuity from weak to strong inversion; good for analog | Some effects bolted on |
| Surface-potential based | $\psi_s$ at source and drain from the implicit Poisson/Gauss equation | PSP, HiSIM, BSIM-CMG (core solves potential), BSIM-BULK | Most physical, best symmetry and higher derivatives | Implicit equation, more costly; more parameters |

The surface-potential equation for a bulk MOSFET is the 1-D Gauss law at the surface:

$$
V_{gb} - V_{fb} - \psi_s = \gamma\sqrt{\psi_s + \phi_t\, e^{(\psi_s - 2\phi_F - V_{ch})/\phi_t}},
\qquad \gamma = \frac{\sqrt{2 q \varepsilon_{si} N_A}}{C_{ox}},
$$

solved at $V_{ch}=V_{sb}$ and $V_{ch}=V_{db}$. The drift–diffusion current then follows (Pao–Sah, or
the charge-sheet approximation) as an integral over $\psi_s$ between source and drain. In the
**charge-based** formulation the same physics is written in terms of the normalized inversion
charge; for EKV,

$$
I_D = I_{spec}\left[\,\ln^2\!\left(1+e^{(V_P - V_S)/2\phi_t}\right) - \ln^2\!\left(1+e^{(V_P - V_D)/2\phi_t}\right)\right],
\qquad I_{spec} = 2 n \mu C_{ox}\frac{W}{L}\phi_t^2 ,
$$

which is exponential in weak inversion and quadratic in strong inversion through a single smooth
function. The forward/reverse form ($I_F - I_R$) makes source/drain symmetry automatic. This
$\ln(1+e^x)$ ("softplus") interpolation shows up again in the VS model.

## 2. BSIM-CMG at a conceptual level

BSIM-CMG (Common Multi-Gate) is the industry-standard model for FinFETs and, with extensions, for
gate-all-around nanosheets. It is maintained by the BSIM group at UC Berkeley and standardized by the
Si2 Compact Model Coalition. Its structure is worth remembering because most modern compact models
follow the same pattern:

1. **Core model** of a long-channel, undoped or lightly doped multi-gate body. A 1-D Poisson
   solution across the fin gives an implicit equation for the surface potential, or equivalently the
   inversion charge, at source and drain. It is solved with a fast, accurate analytical
   approximation plus one or two Newton corrections. Current is computed from drift–diffusion
   in terms of the source and drain charges, and terminal charges from the same quantities, so
   charge conservation and symmetry hold by construction.
2. **Real-device effects** added as modifications of the core:
    * short-channel effects: $V_t$ roll-off, DIBL, subthreshold-slope degradation, written as
      modifications of the effective potential/charge with characteristic length $\lambda$;
    * quantum-mechanical confinement (threshold shift and charge-centroid, which reduces effective $C_{ox}$);
    * mobility degradation by vertical field ($\mu_{eff} = \mu_0/(1 + U_A E_{eff} + U_D/E_{eff}^{...})$-type forms);
    * velocity saturation and velocity overshoot / ballistic correction ($v_{sat}$, $\mathrm{KSATIV}$);
    * series resistance (bias-dependent $R_{s}, R_{d}$, optionally as internal nodes);
    * channel-length modulation, output conductance, self-heating (thermal node);
    * gate and junction leakage (GIDL/GISL, gate tunneling), junction diodes and capacitances;
    * parasitic fringe and overlap capacitances;
    * temperature scaling, geometry binning, and statistical parameters for corners and mismatch.
3. **Geometry instance parameters** such as `L`, `TFIN`, `HFIN`, `NFIN`, `NF`, layout-dependent
   effects (stress, well proximity) through instance parameters set by extraction.

A full BSIM-CMG card has several hundred parameters. Foundries extract them hierarchically on
hundreds of test structures. In this course we do not run BSIM-CMG (it is not part of the SKY130
open PDK, which uses BSIM4 for its planar devices). You should still recognise the structure:
**a physics-based long-channel core, plus a list of separable corrections, each with its own
small parameter group.** That separability is what makes stepwise extraction (Section 4) possible.

## 3. The MIT virtual-source (VS) model

For short channels the drift–diffusion picture with a "saturation velocity" is a poor description.
Carriers are injected over the source–channel barrier at a top-of-barrier point called the
**virtual source**, travel quasi-ballistically, and the current is simply

$$
\frac{I_D}{W} = Q_{ix0}\, v_{x0}\, F_s ,
$$

where $Q_{ix0}$ is the inversion charge at the virtual source, $v_{x0}$ the injection velocity, and
$F_s$ a function that takes the current from the linear to the saturation regime. Khakifirooz,
Nayfeh and Antoniadis (IEEE T-ED, 2009) wrote down a semi-empirical model that needs only a handful
of physically meaningful parameters:

$$
Q_{ix0} = C_{inv}\, n\phi_t \ln\!\left[1 + \exp\!\left(\frac{V_{gs}' - (V_{t0} - \delta V_{ds}' - \alpha\phi_t F_f)}{n\phi_t}\right)\right]
$$

$$
F_f = \frac{1}{1+\exp\!\left(\dfrac{V_{gs}' - (V_{t0} - \delta V_{ds}' - \alpha\phi_t/2)}{\alpha\phi_t}\right)}, \qquad
F_s = \frac{V_{ds}'/V_{dsat}}{\left[1 + (V_{ds}'/V_{dsat})^{\beta}\right]^{1/\beta}}
$$

$$
V_{dsat} = \frac{v_{x0} L_g}{\mu}(1 - F_f) + \phi_t F_f, \qquad
V_{gs}' = V_{gs} - I_D R_s,\quad V_{ds}' = V_{ds} - I_D (R_s + R_d).
$$

Read it term by term:

* The **softplus** in $Q_{ix0}$ gives $C_{inv}(V_{gs}-V_t)$ in strong inversion and
  $C_{inv}n\phi_t e^{(V_{gs}-V_t)/n\phi_t}$ in weak inversion. The subthreshold swing is therefore
  $SS = n\phi_t\ln 10$ (59.6 mV/dec × n at 300 K).
* $\delta$ is **DIBL** in V/V. The threshold drops linearly with drain bias.
* $F_f$ is a Fermi-like switch that shifts $V_t$ by $\alpha\phi_t$ between weak and strong inversion.
  It also makes $V_{dsat}$ go from $\phi_t$ (diffusion-limited, subthreshold) to $v_{x0}L_g/\mu$
  (strong inversion).
* $F_s$ is the empirical linear-to-saturation transition with exponent $\beta \approx 1.4$–$2$.
* $R_s, R_d$ make the equation **implicit** in $I_D$. Our lab solves it per bias point by bisection,
  because $f(I) = I - I_{int}(V_{gs}-IR_s, V_{ds}-2IR_s)$ is monotonic.

The model has about 6 fitted parameters ($V_{t0}, n, \delta, v_{x0}, \mu, R_s$) plus fixed
geometry ($L_g$, $C_{inv}$). It also has a charge model, omitted here. Its value for this course is that
every parameter has a physical meaning that you can compare with Week 2 TCAD and, later, hand to an
agent (Week 9) as a search space with physical bounds.

!!! example "Worked example: on-current from the VS equation"
    Take the shipped reference device: $C_{inv}=1.8\,\mu\mathrm{F/cm^2}$, $V_{t0}=0.42$ V,
    $\delta=0.10$, $v_{x0}=9\times10^6$ cm/s, $\mu=200$ cm²/Vs, $L_g=30$ nm, $R_s=R_d=80\,\Omega\,\mu$m,
    at $V_{gs}=0.9$ V, $V_{ds}=0.7$ V.

    1. Guess $I_D \approx 740\,\mu$A/µm. Then $I_D R_s = 0.059$ V, so $V_{gs}'=0.841$ V and
       $V_{ds}'=0.582$ V.
    2. $V_t = 0.42 - 0.1\times0.582 = 0.362$ V. Strong inversion gives $Q_{ix0}\approx C_{inv}(V_{gs}'-V_t)
       = 1.8\times10^{-6}\times0.479 = 0.86\,\mu$C/cm².
    3. $V_{dsat} = 9\times10^6 \times 3\times10^{-6}/200 = 0.135$ V, so $V_{ds}'/V_{dsat}=4.3$ and
       $F_s = 4.3/(1+4.3^{1.8})^{1/1.8} = 0.96$.
    4. $I_D/W = 0.86\times10^{-6}\times 9\times10^{6}\times 0.96 = 7.45$ A/cm $= 745\,\mu$A/µm,
       consistent with the guess. The lab's "measured" value (model plus 3 % noise) is 739 µA/µm.

    Without $R_s$ the same device would give about 890 µA/µm. A source/drain resistance of only
    80 Ω·µm costs about 17 % of the on-current. This is why series resistance is a first-class
    DTCO knob.

## 4. Parameter extraction strategy

Fitting all parameters at once to all data with a plain least-squares objective usually fails. The
problem is ill-conditioned (several parameters trade off against each other) and the data span
eight decades of current. Practitioners use a **staged strategy** in which each parameter group is
extracted from the data where it dominates:

| Step | Data | Parameter(s) | Method |
|---|---|---|---|
| 1 | Low-$V_{ds}$ Id–Vg, subthreshold | $n$ (SS) | min of $dV_g/d\log_{10}I_d$ |
| 2 | Low-$V_{ds}$ Id–Vg, around threshold | $V_{t0}$ | max-$g_m$ linear extrapolation $V_t = V_g^* - I_d^*/g_m^* - V_{ds}/2$, or constant current $I_d(V_t) = I_{cc}$ |
| 3 | Two $V_{ds}$ values | $\delta$ (DIBL) | $\Delta V_t/\Delta V_{ds}$ at constant current |
| 4 | Low-$V_{ds}$ strong inversion | $\mu$, $R_s$ | $R_{tot}$ vs $1/(V_{gs}-V_t)$ for several $L$ (the "$R_{tot}$–$L$" method); with one $L$ the two are partly degenerate |
| 5 | High-$V_{ds}$ strong inversion | $v_{x0}$ (or $v_{sat}$), $\beta$ | Fit $I_{on}$ and the knee |
| 6 | Everything | all | Global refinement with physically bounded parameters |

**Constant-current Vt.** In the lab we use $I_{cc} = 1\,\mu$A/µm for the 30 nm reference device and
$100$ nA/µm for SKY130. Industrial practice is often $I_{cc}=100\,\mathrm{nA}\times W/L$. Different
definitions give different "Vt" numbers. The VS parameter $V_{t0}$ is a strong-inversion
extrapolated threshold and is always larger than a constant-current Vt. Always state your definition.

### The fitting objective

A least-squares residual on linear current ignores subthreshold entirely, because a 1 nA error is
invisible next to 1 mA. A residual on $\log I$ ignores on-state accuracy, because 5 % at 700 µA is
only 0.02 decades. The standard compromise is a **mixed objective**:

$$
\min_{\theta}\;\sum_{k\in\text{all}} \Big[\log_{10}\tfrac{I_m(\theta)}{I_k}\Big]^2
\;+\; w^2 \sum_{k\in\text{on}} \Big[\tfrac{I_m(\theta)-I_k}{\max_{V_d} I}\Big]^2 ,
$$

with bounds on every parameter and parameters scaled to $O(1)$. We report two numbers that a
model user cares about: the **RMS log error in subthreshold** (in decades: 0.05 dec ≈ 12 %) and the
**mean percentage error in the on-state** plus the $I_{on}$ error.

!!! example "What our fit produced (Lab 3a, reference data)"
    | | $V_{t0}$ [V] | $n$ | $\delta$ | $v_{x0}$ [cm/s] | $\mu$ [cm²/Vs] | $R_s$ [Ω·µm] |
    |---|---|---|---|---|---|---|
    | staged initial guess | 0.465 | 1.33 | 0.120 | 7.9e6 | 300 | 50 |
    | least-squares fit | 0.4206 | 1.301 | 0.1008 | 9.03e6 | 205 | 84.1 |
    | true (generator) | 0.42 | 1.30 | 0.10 | 9.0e6 | 200 | 80 |

    Fit error: 0.015 dec RMS in subthreshold, 2.6 % mean on-state, $I_{on}$ +0.6 %. $V_{t0}$, $n$,
    $\delta$ and $v_{x0}$ are recovered to about 1 %. $\mu$ and $R_s$ are each off by 3–5 % in a
    correlated way. With a single gate length they are not separately identifiable.

The same code fitted to the **SKY130 BSIM4 nfet** (W/L = 1/0.15 µm, generated in ngspice) reaches
0.145 dec RMS in subthreshold and 1.6 % on-state error. The parameters are $V_{t0}=0.92$ V,
$n=1.58$, $\delta=0.052$, $v_{x0}=7.6\times10^6$ cm/s, $\mu=672$ cm²/Vs, $R_s=182\,\Omega\,\mu$m.
The mobility is clearly unphysical for silicon, about twice the universal-mobility value. The VS
form, built for quasi-ballistic short channels, absorbs the missing physics of a 150 nm device
into "effective" parameters. **A good fit does not imply physical parameters.** Bounds, priors
from TCAD, and multi-geometry data are what keep extraction honest. Week 9 returns to this as
"error-bounded compact-model extraction".

## 5. Verilog-A: how models get into simulators

Modern compact models are distributed as **Verilog-A** source. Verilog-A is the analog subset of
Verilog-AMS, in which branch currents and charges are written as functions of node voltages:

```verilog
analog begin
  vgsi  = V(g, si);   vdsi = V(di, si);
  ...
  qix0  = Cinv * n0 * phit * ln(1.0 + limexp(eta));
  ids   = W * qix0 * vx0 * fs;
  I(di, si) <+ ids;              // contribution operator
  I(d, di)  <+ V(d, di) / Rs;    // series resistance via internal node
end
```

A Verilog-A compiler turns this into C or machine code that returns, for each bias point, the
residual currents and charges **and their derivatives** (the Jacobian stamps). Derivatives are
generated by automatic differentiation, which is one reason why continuous, smooth model equations
matter. Commercial simulators (Spectre, HSPICE, Eldo, AFS) have built-in compilers. In the
open-source world, **OpenVAF** compiles Verilog-A into an **OSDI** shared library that ngspice
(≥ 39) loads with `pre_osdi model.osdi`. Devices are then instantiated as `N1 d g s b mymodel`.
OpenVAF is **not installed** in our environment. Lab 3a emits `runs/week03/vs_nfet.va` from the
fitted parameters as text only, ready to compile where OpenVAF is available.

Best practices for Verilog-A models (McAndrew et al., 2015) include:

* use `limexp` rather than `exp`;
* avoid `if` on bias-dependent quantities, which creates derivative discontinuities;
* do not use internal nodes for zero resistances;
* make temperature dependence explicit through `$temperature`;
* write charges, not capacitors.

## 6. SPICE analyses you need this week

* **DC operating point (`op`) and DC sweep (`dc`)** solve $f(V)=0$ by Newton iteration with
  capacitors open. Use them for Id–Vg, VTCs and butterflies. Nested sweeps (`dc VG 0 1.8 0.02 VD 0.05 1.8 1.75`)
  give Id–Vg families.
* **AC (`ac`)** linearizes around the operating point and solves $(G + j\omega C)\,v = b$. Use it
  for gain, bandwidth and $C_{gg}(V_g)$ (via the imaginary gate current). It is not used in our lab,
  but $C$–$V$ extraction in industry is done this way.
* **Transient (`tran`)** integrates $\frac{d}{dt}q(v) + i(v) = 0$ with trapezoidal or Gear
  methods, adapting the timestep to local truncation error. Use it for delays and transitions.
  Always bound the maximum step (`tran 1p 3.4n 0 1p`) when you measure picosecond delays.

**SKY130 in ngspice, practical notes.** The model library (`sky130.lib.spice`) is written for
HSPICE-compatible syntax. ngspice needs a `.spiceinit` in the working directory containing
`set ngbehavior=hsa` (HSPICE compatibility) and `set skywaterpdk` (skips slow checks). Devices
such as `sky130_fd_pr__nfet_01v8` are **subcircuits** wrapping BSIM4 models with binning, so
instances start with `X`, and W/L are given in microns (`W=1 L=0.15`). The standard-cell netlists
(`sky130_fd_sc_hd.spice`) write the same widths as `w=650000u`, which is 0.65 in model units. Loading the
library takes 20–80 s on a laptop, so batch many analyses into one deck.

## 7. Static CMOS cells

### Inverter VTC and noise margins

The voltage-transfer characteristic $V_{out}(V_{in})$ has two **unity-gain points**
$dV_{out}/dV_{in} = -1$ at $V_{IL}$ and $V_{IH}$. The output levels there are $V_{OH}=V_{out}(V_{IL})$ and
$V_{OL}=V_{out}(V_{IH})$. Noise margins are

$$
NM_L = V_{IL} - V_{OL}, \qquad NM_H = V_{OH} - V_{IH},
$$

and the switching threshold $V_M$ (where $V_{out}=V_{in}$) follows from equating the nfet and pfet
currents. For velocity-saturated devices it is approximately

$$
V_M \approx \frac{V_{tn} + r\,(V_{DD} - |V_{tp}|)}{1+r},\qquad r = \sqrt{\frac{k_p v_{sat,p}}{k_n v_{sat,n}}}\;\text{(long-channel: } r=\sqrt{k_p/k_n}\text{)}.
$$

SKY130's `inv_1` (nfet W = 0.65 µm, high-Vt pfet W = 1.0 µm, both L = 0.15 µm) has, in our ngspice run at tt/1.8 V/25 °C:
$V_M = 0.790$ V, $V_{IL}=0.688$ V, $V_{IH}=0.872$ V, $NM_L = 0.642$ V, $NM_H = 0.885$ V, peak gain 18.6.
$V_M$ is below $V_{DD}/2$ because the hvt pfet is weaker than the nfet even at 1.54× the width.

![inverter and NAND2 VTCs](../assets/week03/fig_vtc.png)

### NAND2

In a NAND2 the two series nfets make the pull-down weaker. The VTC also depends on **which input
switches**. When both inputs switch together, two parallel pfets fight two series nfets, so $V_M$ rises
(0.866 V vs 0.796 V for input A alone in our run). Input A (near the output) and input B (near
ground) also differ slightly, through the body effect and the internal node charge. Liberty captures
this with separate timing arcs per input pin. For timing, the worst-case pull-down is two series
devices. Logical effort uses $g_{NAND2} = 4/3$.

### FO4 delay and the RC view

The **fan-out-of-4 (FO4)** delay of an inverter driving four copies of itself is a
technology-normalized unit of speed. Our ngspice run gives $t_{pLH}=88.9$ ps, $t_{pHL}=61.6$ ps,
average 75.3 ps for `inv_1` at tt. The input is driven by a realistic FO4 waveform from a preceding
stage. A first-order model is $t_p = 0.69\,R_{eq}(C_{par} + C_{load})$. Reading the PDK Liberty table
for `inv_1` at 10 ps input slew, the cell_rise slope between 25 fF and 68 fF is
$(0.402-0.163)\,\text{ns}/(42.5\,\text{fF}) = 5.6\,\text{k}\Omega$, i.e. $R_{eq,p}\approx 8.1$ kΩ. The fall slope gives
$R_{eq,n}\approx 4.8$ kΩ. These "effective resistances" are exactly what NLDM tables encode in
tabulated form.

![FO4 transient](../assets/week03/fig_fo4.png)

## 8. 6T SRAM: butterfly curves and static noise margin

A 6T cell is two cross-coupled inverters (pull-up PU, pull-down PD) plus two access transistors (PG)
gated by the word line. Stability is characterized by the **static noise margin (SNM)**: the side of
the largest square that fits inside the smaller lobe of the **butterfly** formed by one inverter's VTC
and the mirrored VTC of the other (Seevinck, List and Lohstroh, 1987). We compute it by rotating
coordinates by 45°. In $u=(x-y)/\sqrt2$ both curves are single-valued, and the largest diagonal
separation in each lobe divided by $\sqrt2$ is the square's side.

* **Hold** (WL = 0): two isolated inverters, large SNM.
* **Read** (WL = 1, both bit lines precharged to $V_{DD}$): the PG transistor pulls the "0" node up
  through a resistive divider with PD. The VTC's low level rises and the lobe shrinks. Read stability
  needs a strong PD relative to PG: **cell ratio** $CR = W_{PD}/W_{PG} \gtrsim 1.5$–2.
* **Write** (WL = 1, one bit line at 0): PG must overpower PU to flip the "1" node. Write-ability
  needs a weak PU relative to PG: **pull-up ratio** $PR = W_{PU}/W_{PG} \lesssim 1$. A successful
  write is seen as a **monostable** butterfly: one lobe disappears.

Read stability and write-ability pull the PG size in opposite directions. This is the central sizing
trade-off that the multi-agent lab in Week 10 explores under variability. With
$W_{PD}/W_{PG}/W_{PU} = 0.84/0.42/0.42$ µm (CR = 2, PR = 1) and SKY130 tt models we measured
**hold SNM = 708 mV**, **read SNM = 417 mV** (0.23 $V_{DD}$), and a monostable (successful) write
butterfly.

![SRAM butterflies](../assets/week03/fig_sram_butterfly.png)

!!! note "Margins are statistical"
    A real SRAM array is designed to a yield target over millions of cells. Read SNM must exceed
    zero at about $6\sigma$ of local $V_t$ mismatch, where $\sigma_{V_t} = A_{V_t}/\sqrt{WL}$ (Pelgrom). For the
    minimum-size devices above, $\sigma_{V_t}$ is tens of mV, so a 417 mV nominal SNM is much less
    comfortable than it looks. Week 10 adds Monte-Carlo.

## 9. From transistors to Liberty: NLDM characterization

Static timing analysis (Week 5) does not simulate transistors. It looks up **cell delay** and
**output transition** in tables indexed by **input transition** (slew) and **output load
capacitance**. This is the Non-Linear Delay Model (NLDM):

```text
cell_rise ("del_1_7_7") {
  index_1("0.01, 0.0230506, 0.0531329, 0.122474, 0.282311, 0.650743, 1.5");      /* input slew, ns */
  index_2("0.0005, 0.00133517, 0.00356533, 0.00952062, 0.0254232, 0.0678883, 0.181284"); /* load, pF */
  values("0.0203433, 0.0255806, ...", ...);                                       /* delay, ns */
}
```

(from `sky130_fd_sc_hd__tt_025C_1v80.lib`, cell `sky130_fd_sc_hd__inv_1`). The library header
fixes the measurement conventions. Delay is measured from 50 % of input to 50 % of output, and
transition between 20 % and 80 % (`slew_lower/upper_threshold_pct_*`, `slew_derate_from_library : 1.0`).

**Characterization procedure** (what commercial tools like Liberate, SiliconSmart or the open-source
CharLib automate):

1. For each arc (input pin → output pin, unateness, `when` condition), for each (slew, load):
   drive the input with a ramp or a realistic driver waveform of that 20–80 % slew; load the output
   with $C_L$; simulate; measure delay and transition.
2. Measure pin capacitance (charge drawn from the input source / $V_{DD}$), internal power (energy
   minus $\tfrac12 C_L V_{DD}^2$), and leakage per input state.
3. For sequential cells, find **setup** and **hold** by bisection on the data-to-clock offset until
   the clock-to-Q delay degrades by a set percentage (`violation_delay_degrade_pct : 10` in
   SKY130). The result is a table indexed by clock slew × data slew. For `sky130_fd_sc_hd__dfxtp_1` at tt,
   with 10 ps slews, setup is 103 ps (D falling) and 51 ps (D rising), and hold is −47 ps and
   −29 ps. A negative hold means data may change slightly *before* the clock edge.
4. Repeat at every **PVT corner** (process, voltage, temperature). SKY130 ships, among others,
   `tt_025C_1v80`, `ss_100C_1v60` and `ff_n40C_1v95`. Setup checks use slow corners and hold checks
   use fast corners. Modern flows add on-chip-variation derates or statistical LVF tables.

In Lab 3c we characterize `sky130_fd_sc_hd__inv_1` on a 4×4 subset of the PDK's own index grid at
tt and ss, and write a Liberty file that OpenSTA reads. Delays agree with the PDK's tables to
**12 % (rise) and 31 % (fall) mean absolute error at tt**, and 17 % / 20 % at ss. Our input pin
capacitance is 2.18 fF against the PDK's 2.30 fF. Our fall delays are systematically faster and rise delays slower
than the PDK. Likely reasons are that the published Liberty was characterized with layout parasitics
and a different simulator/driver setup, while our pre-layout netlist has none; we have not
verified which dominates. The largest relative errors are at the smallest delays (slow input, tiny
load), where the delay even goes negative. A 10 ps absolute error there is a large percentage.

![NLDM comparison](../assets/week03/fig_nldm_inv1.png)

### LEF: the physical abstract

Place-and-route (Week 6) needs only the cell's outline, pin shapes and blockages, not its
transistors. That is the **LEF** abstract:

```text
MACRO sky130_fd_sc_hd__inv_1
  CLASS CORE ;
  SIZE 1.380 BY 2.720 ;        # 3 tracks wide (0.46 um site) x 2.72 um row height
  SITE unithd ;
  PIN A
    DIRECTION INPUT ;
    ANTENNAGATEAREA 0.247500 ;
    PORT
      LAYER li1 ;
        RECT 0.320 1.075 0.650 1.315 ;
    END
  END A
  ...
```

The technology LEF (`sky130_fd_sc_hd__nom.tlef`) describes routing layers, pitches, vias and
design rules. Liberty, LEF, Verilog netlist and GDS are four **views** of the same cell, and keeping
them consistent is part of PDK quality assurance. For example, Liberty `area : 3.7536` equals the LEF
`1.38 × 2.72` µm².

## 10. Common pitfalls

* **Fitting linear current only** (or log only). Use a mixed objective and report both error metrics.
* **Reporting "Vt" without a definition.** Constant-current, max-$g_m$ extrapolation and model
  $V_{t0}$ can differ by 200–300 mV on the same device. Ours: 0.215 V, 0.465 V and 0.42 V.
* **Trusting physically meaningless fitted parameters.** If $\mu$ comes out at 670 cm²/Vs for a Si
  nfet, the model form is wrong for that device, or two parameters are degenerate.
* **Forgetting `.spiceinit` for SKY130 in ngspice.** Without `set ngbehavior=hsa` the library fails to
  parse. Using `M` instead of `X` for SKY130 devices, or W in metres instead of µm, are the next most common errors.
* **Unbounded transient time steps.** A default `tran` may take 50 ps steps and quantize your delays.
* **Mixing threshold conventions.** Liberty transition is 20–80 % here, but other libraries use 10–90 % or
  30–70 % with a `slew_derate` factor. Convert the input ramp accordingly (we use full ramp = slew/0.6).
* **One corner only.** Setup closes at ss and hold at ff. A table at tt alone proves nothing about signoff.

## 11. Connection to the agentic half

Every artifact this week becomes a **tool** later:

* `vsmodel.fit_vs` is a deterministic, bounded optimizer with a JSON-serializable result
  (`FitResult.as_dict()`). In Week 9 an agent proposes TCAD settings or initial parameters and the
  fitter scores them. The **error metrics we defined** (RMS log error, on-state %) are its reward.
* The ngspice decks are templates with a few numeric holes (W, L, corner). In Week 10, multiple
  agents size the 6T cell, calling the SNM measurement as a tool. Our deterministic numbers
  (hold 708 mV, read 417 mV) are the baseline to beat.
* Liberty tables are the interface between physics and logic. When an agent proposes a DTCO change
  (Weeks 7 and 13), it must re-characterize. The 1-minute, 16-point characterization in this lab is the
  kind of fast, approximate loop such agents need, and its 12–31 % error against the signoff
  library shows why an agent must report the fidelity of its tool, not only its result.

## Key references

* A. Khakifirooz, O. M. Nayfeh, D. A. Antoniadis, "A simple semiempirical short-channel MOSFET
  current–voltage model continuous across all regions of operation and employing only physical
  parameters," *IEEE Trans. Electron Devices*, 56(8), 2009.
* C. C. Enz, F. Krummenacher, E. A. Vittoz, "An analytical MOS transistor model valid in all
  regions of operation and dedicated to low-voltage and low-current applications," *Analog
  Integrated Circuits and Signal Processing*, 8, 1995.
* G. Gildenblat et al., "PSP: An advanced surface-potential-based MOSFET model for circuit
  simulation," *IEEE Trans. Electron Devices*, 53(9), 2006.
* Y. S. Chauhan et al., *FinFET Modeling for IC Simulation and Design: Using the BSIM-CMG
  Standard*, Academic Press, 2015.
* Y. Tsividis, C. McAndrew, *Operation and Modeling of the MOS Transistor*, 3rd ed., Oxford, 2011.
* C. C. McAndrew et al., "Best practices for compact modeling in Verilog-A," *IEEE J. Electron
  Devices Society*, 3(5), 2015.
* E. Seevinck, F. J. List, J. Lohstroh, "Static-noise margin analysis of MOS SRAM cells," *IEEE J.
  Solid-State Circuits*, 22(5), 1987.
* J. M. Rabaey, A. Chandrakasan, B. Nikolić, *Digital Integrated Circuits*, 2nd ed., 2003, chapters on the
  inverter, combinational gates and memories.
* N. Weste, D. Harris, *CMOS VLSI Design*, 4th ed., 2010, chapters on delay, logical effort and
  characterization.
* ngspice User's Manual (version 41), sections on `.spiceinit`, `wrdata` and OSDI; OpenVAF documentation.
* SkyWater SKY130 PDK documentation (skywater-pdk.readthedocs.io); Liberty file format reference (Synopsys / OpenSTA
  documentation).

## Review questions

1. Show that the VS $Q_{ix0}$ expression reduces to $C_{inv}(V_{gs}-V_t)$ in strong inversion and to an
   exponential with slope $n\phi_t\ln10$ per decade in weak inversion. What does $F_f$ change?
2. Why does a least-squares fit on linear $I_D$ produce a poor subthreshold slope? Propose a weighting
   and explain how you would choose $w$.
3. With a single gate length, $\mu$ and $R_s$ trade off in the fit. Which additional measurement
   would separate them, and why?
4. In the 6T cell, what happens to read SNM and to write-ability if you double $W_{PG}$? Sketch the
   butterfly for each case.
5. An NLDM table gives cell_rise = 0.163 ns at (10 ps, 25.4 fF) and 0.402 ns at (10 ps, 67.9 fF).
   Estimate the effective pull-up resistance and the delay at 40 fF. Why does STA interpolate rather
   than extrapolate, and what does `max_capacitance` protect against?
6. Why are setup times checked at the ss corner and hold times at the ff corner? Give a scenario where
   a hold violation appears only at ff/−40 °C.
