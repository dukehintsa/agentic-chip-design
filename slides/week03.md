# Week 3 — Compact Models & Cell Characterization

Agentic Chip Design: Atoms to Systems

From Id–Vg data to Verilog-A, SPICE cells, and Liberty tables

Note: The device thread continues. Week 2 produced Id–Vg from TCAD. Today we compress that into a compact model, then use industrial SKY130 models to build cells and compress those into Liberty.

---

## The abstraction ladder

| Level | Cost per evaluation | Consumer |
|---|---|---|
| DFT (W1) | minutes–hours | TCAD parameters |
| TCAD (W2) | seconds per bias | compact-model extraction |
| **Compact model** | ~µs per bias | SPICE |
| **Liberty NLDM** | ~ns per lookup | synthesis, STA |

Each step trades physics for speed.

Note: Ask: what gets lost at each step? That is the theme of the lecture.

---

## Why compact models?

- About $10^8$–$10^9$ model evaluations per transient of a mid-size block
- Closed form, **smooth** (Newton needs derivatives)
- **Charge-conserving**: $\sum Q_{terminals} = 0$
- **Symmetric** in source/drain (Gummel test)
- Scales with W, L, NFIN, T; supports corners and mismatch

Note: Kinks between regions cause convergence failures and fake harmonics in analog simulation.

---

## Three model families

| | core variable | examples |
|---|---|---|
| $V_t$-based | $V_{gs}-V_t$, smoothed regions | BSIM3/4 |
| charge-based | $q_i$ at source/drain | EKV, ACM, MIT VS |
| surface-potential | $\psi_s$ (implicit) | PSP, HiSIM, BSIM-CMG core |

EKV: $I_D = I_{spec}\left[\ln^2(1+e^{(V_P-V_S)/2\phi_t}) - \ln^2(1+e^{(V_P-V_D)/2\phi_t})\right]$

Note: Point out the softplus function, which interpolates exponential and polynomial behavior. It returns in the VS model.

---

## BSIM-CMG structure

- **Core**: long-channel multi-gate Poisson, giving charge at source and drain
- **Real-device effects** added on top:
  - SCE, DIBL, $V_t$ roll-off; QM confinement
  - mobility degradation, velocity saturation
  - series R, CLM, self-heating, leakage (GIDL, gate)
  - parasitic caps, temperature, binning, statistics
- Hundreds of parameters, extracted **group by group**

Note: SKY130 uses BSIM4 (planar), not BSIM-CMG. The structure (core plus separable corrections) is what matters for extraction.

---

## MIT virtual-source model

$$\frac{I_D}{W} = Q_{ix0}\,v_{x0}\,F_s$$

$$Q_{ix0} = C_{inv} n\phi_t \ln\!\left[1+e^{(V_{gs}'-(V_{t0}-\delta V_{ds}'-\alpha\phi_t F_f))/n\phi_t}\right]$$

$$F_s = \frac{V_{ds}'/V_{dsat}}{[1+(V_{ds}'/V_{dsat})^\beta]^{1/\beta}},\quad V_{dsat} = \tfrac{v_{x0}L_g}{\mu}(1-F_f)+\phi_t F_f$$

$V_{gs}' = V_{gs}-I_DR_s$: implicit in $I_D$

Note: Khakifirooz, Nayfeh, Antoniadis, T-ED 2009. Six fitted parameters, all physical.

---

## Worked example: $I_{on}$

$C_{inv}=1.8\,\mu$F/cm², $V_{t0}=0.42$, $\delta=0.1$, $v_{x0}=9\times10^6$ cm/s, $R_s=80\,\Omega\mu$m

1. Guess 740 µA/µm, so $V_{gs}'=0.841$, $V_{ds}'=0.582$
2. $V_t = 0.362$ V, so $Q_{ix0}=0.86\,\mu$C/cm²
3. $V_{dsat}=0.135$ V, so $F_s=0.96$
4. $I_D/W = 745$ µA/µm (lab data: 739)

Without $R_s$: about 890 µA/µm, i.e. **17 % lost** to 80 Ω·µm

Note: Series resistance is a first-class DTCO knob.

---

## Extraction strategy

| step | data | parameter |
|---|---|---|
| 1 | low $V_d$, sub-$V_t$ | $n$ from SS |
| 2 | low $V_d$, near $V_t$ | $V_{t0}$ (max-$g_m$ or const. current) |
| 3 | two $V_d$ | $\delta$ (DIBL) |
| 4 | low $V_d$, strong inv. | $\mu$, $R_s$ (needs several L) |
| 5 | high $V_d$ | $v_{x0}$, $\beta$ |
| 6 | all | bounded global refinement |

Note: Staged extraction gives a physics-based initial guess. The global fit only polishes it.

---

## The fitting objective

$$\min_\theta \sum_{all}\Big[\log_{10}\tfrac{I_m}{I_k}\Big]^2 + w^2\!\!\sum_{on}\Big[\tfrac{I_m-I_k}{I_{max}}\Big]^2$$

- Linear only: subthreshold invisible
- Log only: 5 % on-state error ≈ 0.02 dec, also invisible
- Report **RMS log error (sub-$V_t$)** and **% error (on-state)**

```python
r1 = np.log10(im / id_)                          # all points
r2 = w_lin * (im[on] - id_[on]) / imax[on]       # on-state
```

Note: Exercise 2 sweeps w_lin.

---

## Lab 3a result: parameter recovery

| | $V_{t0}$ | $n$ | $\delta$ | $v_{x0}$ | $\mu$ | $R_s$ |
|---|---|---|---|---|---|---|
| init | 0.465 | 1.33 | 0.120 | 7.9e6 | 300 | 50 |
| fit | 0.421 | 1.301 | 0.101 | 9.03e6 | 205 | 84 |
| true | 0.42 | 1.30 | 0.10 | 9.0e6 | 200 | 80 |

RMS 0.015 dec sub-$V_t$; 2.6 % on-state; $I_{on}$ +0.6 %

![](../assets/week03/fig_vs_fit.png)

Note: mu and Rs are both high together. They are degenerate with one gate length.

---

## Good fit does not mean physical parameters

VS fit to SKY130 BSIM4 nfet (W/L = 1/0.15 µm):

- 0.145 dec sub-$V_t$, 1.6 % on-state
- but $\mu = 672$ cm²/Vs and $V_{t0}=0.92$ V
- The model form absorbs missing physics into "effective" values

![](../assets/week03/fig_sky130_idvg.png)

Note: Bounds, TCAD priors and multi-geometry data keep extraction honest. Week 9 revisits this with agents.

---

## Verilog-A: how models reach simulators

```verilog
analog begin
  qix0 = Cinv * n0 * phit * ln(1.0 + limexp(eta));
  ids  = W * qix0 * vx0 * fs;
  I(di, si) <+ ids;
  I(d, di)  <+ V(d, di) / Rs;
end
```

- Compiler generates currents, charges **and Jacobian** (automatic differentiation)
- Open source: OpenVAF produces OSDI, loaded by ngspice with `pre_osdi` (not installed here)
- Lab emits `runs/week03/vs_nfet.va`

Note: Best practices (McAndrew 2015): limexp, no bias-dependent ifs, charges rather than capacitors.

---

## SKY130 in ngspice: gotchas

```text
* .spiceinit (in the working directory)
set ngbehavior=hsa
set skywaterpdk
```

- `.lib ".../sky130.lib.spice" tt` (or ss, ff, ...)
- Devices are **subcircuits**: `XM d g s b sky130_fd_pr__nfet_01v8 W=1 L=0.15`
- W/L in µm; cell netlists write `w=650000u` (= 0.65)
- Library load takes 20–80 s, so batch analyses per deck

Note: Missing .spiceinit is the number one failure mode.

---

## SPICE analyses

- `dc`: Newton on $f(V)=0$; Id–Vg, VTC, butterflies
- `ac`: $(G+j\omega C)v=b$ at the operating point; gain, $C_{gg}$
- `tran`: $\dot q(v)+i(v)=0$, trapezoidal/Gear, adaptive step
- Bound the step for ps-accurate delays: `tran 1p 3.4n 0 1p`

Note: AC is not used in the lab, but C-V extraction in industry uses it.

---

## Inverter VTC and noise margins

$NM_L = V_{IL}-V_{OL}$, $NM_H = V_{OH}-V_{IH}$ (unity-gain points)

SKY130 `inv_1` (tt, 1.8 V): $V_M = 0.790$ V, $NM_L = 0.642$ V, $NM_H = 0.885$ V, gain 18.6

NAND2 $V_M$: 0.796 V (A only), 0.866 V (A = B)

![](../assets/week03/fig_vtc.png)

Note: VM is below VDD/2 because the hvt pfet is weak even at 1.54x the nfet width.

---

## FO4 delay and effective R

- `inv_1` FO4: $t_{pLH}=88.9$ ps, $t_{pHL}=61.6$ ps (avg 75.3 ps)
- `nand2_1` FO4: avg 83.3 ps
- From the PDK table slope: $R_{eq,p}\approx 8.1$ kΩ, $R_{eq,n}\approx 4.8$ kΩ

![](../assets/week03/fig_fo4.png)

Note: t_p = 0.69 R C. NLDM tables are tabulated versions of this picture, including slew effects.

---

## 6T SRAM: butterflies and SNM

- SNM = side of the largest square in the smaller lobe (Seevinck 1987)
- Read: PG/PD divider lifts the "0" node; needs **CR** = $W_{PD}/W_{PG}\gtrsim 1.5$–2
- Write: PG must beat PU; needs **PR** = $W_{PU}/W_{PG}\lesssim 1$
- Lab: hold 708 mV, read 417 mV, write monostable

![](../assets/week03/fig_sram_butterfly.png)

Note: Read stability and write-ability pull W_PG in opposite directions. Week 10 agents size this under mismatch.

---

## SNM by 45° rotation

```python
ua, wa = (v1 - f1)/s2, (v1 + f1)/s2   # curve A
ub, wb = (f2 - v2)/s2, (f2 + v2)/s2   # mirrored curve B
d = interp(u, ua, wa) - interp(u, ub, wb)
snm = min(max(d), max(-d)) / s2       # < 0 means monostable
```

Note: In rotated coordinates both curves are functions of u. The diagonal of the square is the vertical separation.

---

## NLDM Liberty tables

```text
cell_rise ("del_1_7_7") {
  index_1("0.01, 0.023, 0.053, ...");   /* input slew, ns */
  index_2("0.0005, 0.0013, ...");       /* load, pF */
  values("0.0203, 0.0256, ...", ...);   /* delay, ns */
}
```

- Delay is 50 % to 50 %; transition is 20–80 % (library header)
- STA does a bilinear lookup in (slew, load)
- Also: pin capacitance, internal power, leakage per state

Note: Values from sky130_fd_sc_hd__tt_025C_1v80.lib, cell inv_1.

---

## Characterization procedure

1. Per arc, per (slew, load): ramp input, $C_L$ output, `tran`
2. Measure delay, transition, input charge, energy
3. Sequential cells: bisect data-to-clock offset until clk→Q degrades by 10 %
4. Repeat for every PVT corner

`dfxtp_1` (tt, 10 ps slews): setup 103 / 51 ps, hold −47 / −29 ps

Note: Negative hold means data may change slightly before the clock edge. Values are from the PDK lib.

---

## PVT corners

| corner | VDD | T | used for |
|---|---|---|---|
| tt_025C_1v80 | 1.80 | 25 °C | nominal |
| ss_100C_1v60 | 1.60 | 100 °C | setup (slow) |
| ff_n40C_1v95 | 1.95 | −40 °C | hold (fast) |

Plus OCV derates or statistical (LVF) tables in modern flows

Note: One corner proves nothing about signoff.

---

## Lab 3c: our inv_1 vs the PDK

| corner | cell_rise | cell_fall | $C_{in}$ ours/PDK |
|---|---|---|---|
| tt | 12 % | 31 % | 2.18 / 2.30 fF |
| ss | 17 % | 20 % | 2.21 / 2.24 fF |

![](../assets/week03/fig_nldm_inv1.png)

Note: Trends match. Our fall is faster and our rise slower. Likely causes: pre-layout netlist without parasitics, plus a different driver and simulator setup. Not isolated. The largest relative errors are at tiny or negative delays.

---

## LEF: the physical abstract

```text
MACRO sky130_fd_sc_hd__inv_1
  CLASS CORE ;
  SIZE 1.380 BY 2.720 ;
  SITE unithd ;
  PIN A  DIRECTION INPUT ;
    PORT LAYER li1 ; RECT 0.320 1.075 0.650 1.315 ;
```

- Outline, pins, blockages: all P&R needs (Week 6)
- Views must agree: Liberty `area 3.7536` = 1.38 × 2.72 µm²

Note: Liberty, LEF, Verilog and GDS are four views of one cell.

---

## Common pitfalls

- Linear-only or log-only objective
- "Vt" without a definition: 0.215 / 0.465 / 0.42 V on one device
- Trusting fitted parameters that are unphysical
- No `.spiceinit`; `M` instead of `X`; W in metres
- Unbounded `tran` step
- Wrong slew thresholds (20–80 vs 10–90)

Note: Each of these has burned real tapeouts or papers.

---

## Connection to the agentic half

- `fit_vs` is a bounded, deterministic tool with a JSON result, used in W9
- SNM / VTC measurements become sizing tools for the W10 multi-agent SRAM lab
- A 1-minute characterization is the fast inner loop for DTCO agents (W7, W13)
- Agents must report **tool fidelity** (here 12–31 %), not just results

Note: The deterministic numbers from today are the baselines agents must beat.

---

## Lab 3 and review

```bash
bash labs/week03/run_all.sh    # about 1-5 min, offline
pytest tests/test_week03.py -q
```

1. Show the softplus limits of $Q_{ix0}$
2. Separate $\mu$ from $R_s$: which data?
3. Double $W_{PG}$: what happens to read SNM and to write?
4. Why setup at ss and hold at ff?

Note: Exercises: fit your own W2 data, sweep w_lin, size the SRAM, add the ff corner and a NAND2 arc.
