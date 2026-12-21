# Week 2 — Device Physics & TCAD

Agentic Chip Design: Atoms to Systems

Drift–diffusion, ballistic transport, quantum confinement, and a GAA nanosheet from DFT masses

Note: Week 1 gave us m_l, m_t and a corrected gap. Today those numbers become Id–Vg and Cgg–Vg curves that Week 3 will compress into a compact model.

---

## Three tools, three fidelities

| Lab 2 part | equations | fidelity |
|---|---|---|
| (b) DEVSIM | Poisson + continuity, SG fluxes, SRH | **real TCAD engine**, minimal deck |
| (a) 1-D Poisson–Schrödinger | self-consistent, effective mass | exact within its assumptions |
| (c) nanosheet model | 2-D Laplace + top-of-barrier | **quasi-2-D compact physics** |

Note: Always say which tool produced a number. The JSON metadata says it too.

---

## BTE → drift–diffusion

$$\partial_t f + \mathbf v\cdot\nabla_r f - \tfrac{q\mathbf E}{\hbar}\cdot\nabla_k f = -\frac{f-f_0}{\tau_m}$$

- 0th moment: continuity
- 1st moment + ($\tau_m$ small, $T_n = T_L$, slow fields):

$$\mathbf J_n = qn\mu_n\mathbf E + qD_n\nabla n,\quad \mu=\frac{q\tau_m}{m^*},\ D=\frac{kT}{q}\mu$$

- 2nd moment → hydrodynamic / energy balance

Note: Each truncation drops information about the distribution. DD assumes carriers stay at lattice temperature.

---

## When DD breaks

- mean free path $\lambda_0 = 2\mu kT/(qv_T) \approx$ **10 nm** (μ = 250)
- $L_g = 16$ nm: only a few scattering events
- velocity overshoot, non-local diffusion, injection-limited current
- TCAD patches: $v_{sat}$, density gradient, "ballistic mobility"
- Check against Monte Carlo / NEGF for critical calls

Note: DD remains the industrial workhorse because it is robust and calibratable.

---

## Scharfetter–Gummel

$$J_{i+\frac12}=\frac{qD}{h}\Big[n_{i+1}B\big(\tfrac{\Delta\psi}{V_T}\big)-n_iB\big(-\tfrac{\Delta\psi}{V_T}\big)\Big],\quad B(x)=\frac{x}{e^x-1}$$

- Exact for constant $J$, $E$ along an edge
- Stable for any potential drop
- DEVSIM: `Bern01` edge model in `simple_dd.py`

Note: Naive central differences oscillate when the drop per cell exceeds 2kT/q.

---

## DEVSIM: diode and MOS-C

![DEVSIM results](../assets/week02/devsim_diode_moscap.png)

- pn diode: J(0.6 V) = 0.302 A/cm² vs Shockley 0.299; n = 1.03
- MOS-C (QS): Cmin/Cox = 0.095 vs depletion-limit 0.088

Note: A real engine checked against analytic theory. That is how you trust TCAD: start where you know the answer.

---

## Top-of-barrier picture

$$I_D = W\,Q(x_0)\,v(x_0),\qquad Q(x_0)\approx C_g(V_{GS}-V_t)$$

Ballistic (Natori/Lundstrom):

$$I = Wq N_s v_T\frac{1-e^{-u}}{1+e^{-u}},\quad v_T=\sqrt{\frac{2kT}{\pi m_t}}=1.24\times10^7\ \text{cm/s}$$

with $m_t = 0.187$ from **Week 1 DFT**

Note: The source injects +k states; the drain's -k states are suppressed by exp(-qVds/kT).

---

## Scattering: transmission

$$I = Wqv_TN_s\frac{T(1-e^{-u})}{(2-T)+Te^{-u}},\qquad T=\frac{\lambda_0}{\lambda_0+\ell}$$

- $V_{DS}\to0$, $\ell = L$: recovers $WqN_s\frac{\mu}{L}V_{DS}$ (DD)
- high $V_{DS}$: $\ell$ → kT-layer, $T$ ↑
- Lab: $T$ = 0.59 (50 mV) → 0.89 (0.7 V)
- VS model (Week 3) = compact version of this

Note: Show the limit on the board: T small, exp(-u) about 1 - u.

---

## Quantum confinement

$$E_j = \frac{\hbar^2\pi^2j^2}{2m_zt_{Si}^2},\qquad \frac{\hbar^2\pi^2}{2m_0}=0.376\ \text{eV nm}^2$$

- (100) sheet: unprimed valleys ($m_z = m_l$, 2×) lowest
- $t = 5$ nm: $E_1$ = 16 meV; $t = 3$ nm: 45 meV
- primed ($m_z = m_t$, 4×) about 4× higher
- Consequences: $V_t$ ↑, centroid off the interface, $C_{inv} < C_{ox}$

Note: These are exactly the masses from si_params.json.

---

## Poisson–Schrödinger (Lab 2a)

![band diagram](../assets/week02/ps1d_band_density.png)

Note: Hard-wall Si/oxide, two valley ladders, Fermi–Dirac 2-D occupation, predictor–corrector iteration (Trellakis 1997).

---

## Charge and capacitance

![Ns and C](../assets/week02/ps1d_ns_cv.png)

- Vg = 0.8 V: Ns = 1.03e13 (QM) vs 1.48e13 cm⁻² (classical)
- centroid 1.5 nm (QM) vs 0.7 nm (classical)
- $C/C_{ox} \approx 0.64$ at EOT 0.89 nm

Note: This is why EOT scaling below about 1 nm stopped paying off: the centroid and quantum capacitance add series terms.

---

## Vt vs sheet thickness

![Vt vs tsi](../assets/week02/vt_vs_tsi.png)

| $t_{Si}$ (nm) | 3 | 5 | 10 |
|---|---|---|---|
| $\Delta V_t$ (QM − cl.) | 63 mV | 37 mV | 14 mV |

$\partial V_t/\partial t_{Si} \approx -15$ mV/nm at 5 nm → variability source

Note: dVt exceeds E1 because the 2-D DOS and the classical reference also differ.

---

## Architectures

| | FinFET | GAA nanosheet | CFET |
|---|---|---|---|
| gates | 3 sides | all around | all around, n over p |
| width | quantized fins | continuous W | continuous |
| confinement | fin width | sheet thickness | sheet thickness |
| node | 22 → 3 nm | 3/2 nm | ≈ 1 nm-class |

$W_{eff} = 2(W+t)$: 3 sheets × 70 nm in a 30 nm footprint

Note: Normalization matters: per W_eff vs per footprint differs by about 7 here.

---

## Scale length

$$\lambda_{DG}=\sqrt{\frac{\varepsilon_{Si}t_{Si}t_{ox}}{2\varepsilon_{ox}}}=2.6\ \text{nm}\quad(t=5,\ \text{EOT}=0.89)$$

- roll-off, DIBL ∝ $e^{-L/2\lambda}$
- need $L/\lambda \gtrsim 5$–6
- Lab: solve **2-D Laplace** numerically (subthreshold → no mobile charge)
- $L_g$ = 16 nm: $\alpha_G$ = 0.955 → SS ≈ 62; DIBL$_{es}$ = 20 mV/V

Note: Laplace is the right equation in subthreshold for an undoped channel; the superposition makes it cheap.

---

## SS and DIBL

$$SS=\ln10\frac{kT}{q}\Big(1+\frac{C_{dep}+C_{it}}{C_{ox}}\Big)\times n_{sc}\ \ge 60\ \text{mV/dec}$$

$$\text{DIBL} = -\frac{V_{t,sat}-V_{t,lin}}{V_{D,sat}-V_{D,lin}}$$

- Extracted DIBL = 55 mV/V ≠ electrostatic 20 mV/V
- Difference = transport ($T$ rises with $V_{DS}$)

Note: Constant-current DIBL lumps barrier lowering and transmission together. Keep this in mind when comparing to measurements.

---

## Nanosheet Id–Vg (Lab 2c)

![IdVg](../assets/week02/nanosheet_idvg.png)

Vt,sat 0.19 V (100 nA/µm) · SS 62 mV/dec · DIBL 55 mV/V · Ion 0.61 mA/µm · Ioff 0.1 nA/µm

Note: Per micron of W_eff. Lg 16 nm, W 30, t 5, EOT 0.89, phi_m 4.5, mu 250, Rsd 60 Ohm um.

---

## Id–Vd and Cgg

![IdVd and Cgg](../assets/week02/nanosheet_idvd_cgg.png)

$$C_{gg}=\Big(\tfrac1{C_{ox}}+\tfrac1{C_{centroid}}+\tfrac1{C_q}\Big)^{-1}W_{eff}L + C_fW_{eff}$$

- Intrinsic ≈ 0.4 fF/µm; fringe 0.2 fF/µm (assumed) → parasitics matter

Note: Cgg.csv goes to Week 3 along with idvg.csv.

---

## Interface traps

$$SS \approx 60\,n_{sc}\Big(1+\frac{qD_{it}}{C_{ox}}\Big)$$

![Dit](../assets/week02/nanosheet_dit.png)

$D_{it}$ = 1e12 → 65 mV/dec; 1e13 → 88 mV/dec, $I_{off}$ ×28

Note: Good HfO2/SiOx/Si stacks reach about 1e11. Trap charge and frequency dispersion are not modeled.

---

## Variability sources

- **RDF**: $\sigma\propto\sqrt{N}$; undoped sheet ≈ 0; doped 1e18: 2.4 dopants → 5.4 mV
- **LER**: $\partial V_t/\partial L$ = 7.4 mV/nm (2-D Laplace) → ≈ 5 mV
- **$t_{Si}$**: −15 mV/nm → ≈ 4 mV
- **WFV**: ≈ 45 TiN grains → **≈ 14 mV (dominant)**
- Pelgrom: $\sigma_{V_t}=A_{V_t}/\sqrt{WL}$

Note: The reason channels are undoped is visible in one histogram.

---

## Monte Carlo + Pelgrom

![variability](../assets/week02/nanosheet_variability.png)

Note: Sensitivities from the physical models times Monte-Carlo samples: a first-order estimate. Statistical 3-D TCAD is the real thing.

---

## Self-heating and reliability

- Sheet wrapped in oxide: $\kappa_{SiO_2}$ = 1.4 W/m·K; thin Si ≈ 10–30
- $R_{th}\sim10^5$–$10^6$ K/W, $P\approx 30$ µW → ΔT ≈ 3–30 K (DC)
- μ ∝ $T^{-1.5}$; BTI, HCI, EM accelerate
- AC: duty cycle and ns thermal time constants reduce it
- TCAD: lattice heat equation coupled to DD

Note: Reliability returns in Week 7 as guard-bands.

---

## Code: the transport core

```python
def id_intrinsic(self, vg, vd):
    ns = self.ns_top(vg, vd) / 2          # per gated face [cm^-2]
    u = vd / self.kT
    T = self.transmission(vd)             # lambda/(lambda + l)
    j = Q*ns*self.v_t*T*(1-exp(-u))/((2-T) + T*exp(-u))
    return j * 1e-4                       # A/um
```

Rs by monotone bisection; Dit via $m_{it}=1+qD_{it}/C_{ox}$

Note: Every parameter has a physics source: v_T from m_t, T from mu, Ns from Poisson–Schroedinger, n from Laplace.

---

## Which tool for which question?

| question | tool |
|---|---|
| SS, DIBL vs $L_g$ | 2-D electrostatics / scale length |
| $I_{on}$ | calibrated DD + QC; MC/NEGF < 15 nm |
| $C_{gg}$ with parasitics | 3-D TCAD |
| $\sigma_{V_t}$ | statistical 3-D TCAD; sensitivities × MC |
| junction leakage | DD + BTBT + TAT |

Note: The model hierarchy is the point. Agents later choose fidelity under a budget.

---

## Pitfalls

- Per-what normalization (W_eff vs footprint vs stack)
- Constant-current vs extrapolated $V_t$
- SS extracted too close to $V_t$
- Bulk mobility in a 5 nm sheet
- Ignoring the centroid: $C_{ox}$ overestimates charge by 30–50 %

Note: Every one of these shows up in published comparisons.

---

## Hand-off to Week 3 and the agentic half

- `runs/week02/idvg.csv`: `vg, vd, id_A_per_um`
- `runs/week02/cgg.csv`: `vg, vd, cgg_fF_per_um, cgg_F_per_cm2`
- `idvg.json`: Lg, Cinv, provenance, FoMs
- Week 9: agent + BO optimize $(L_g, t, \text{EOT}, \phi_m, \ldots)$ through the ms-fast model
- DEVSIM as the expensive "verification" fidelity

Note: Multi-fidelity is how real DTCO flows work.

---

## Review

1. Which DD assumption fails first at 16 nm?
2. Show the scattering model → DD at small $V_{DS}$
3. $E_1$ for 4 nm sheets, both valley ladders
4. $L/\lambda$ for $t$ = 6, EOT = 1.0, $L_g$ = 14 nm
5. Rank RDF, LER, WFV, $t_{Si}$ for an undoped sheet

Note: Question 4: lambda is about 3.0 nm, L/lambda about 4.7: marginal.
