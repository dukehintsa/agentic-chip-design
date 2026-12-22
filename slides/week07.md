# Week 7 — System-Level Integration & DTCO

Agentic Chip Design: Atoms to Systems

Part 1, last week: from one signed-off PE to an accelerator

Note: We tile mac8 into an N x N systolic array, add SRAM, DRAM and a package, and build a calibrated analytical model. The midterm mini-flow chains every Part 1 lab.

---

## Learning objectives

- Energy/op = $\alpha C V^2$ + $I_\text{leak} V T$, from a power report
- Alpha-power law, EDP and the optimal $V_{DD}$
- Device $I_\text{on}$, $I_\text{off}$, $C_{gg}$ → FO4 → system
- Arithmetic intensity and the roofline
- Data movement vs compute (Horowitz 2014)
- Systolic dataflows, TPU case study, thermal and package limits
- DTCO: sensitivity and Pareto fronts

---

## Where we are

| Layer | Week | Number we carry up |
|---|---|---|
| DFT | 1 | $m_t$ = 0.187, $E_g$ (corrected) 1.12 eV |
| Device | 2 | $I_\text{on}$ 610 µA/µm, $C_{gg}$ 0.578 fF/µm |
| Cells | 3 | FO4 75.3 ps (sky130 inv_1) |
| RTL | 4 | 2207 checks pass, 5 proofs |
| Synthesis | 5 | 4534 µm², 5.89 pJ/cycle |
| P&R | 6 | +0.263 ns @ 10 ns, 1.04 mW |

Note: None of these is a system metric yet.

---

## Energy per operation

$$E_\text{op} = \alpha C_\text{sw} V_{DD}^2 + I_\text{leak} V_{DD} T$$

- PE post-route: $1.04\ \text{mW} \times 10\ \text{ns} = 10.4$ pJ/cycle
- $\alpha C_\text{sw} = 10.4/1.8^2 \approx 3.2$ pF
- Leakage: 1.8 nW → $2\times10^{-6}$ of dynamic (sky130, 25 °C)
- Pre-route was 5.89 pJ: post-route is **1.77×** higher

Note: Default OpenSTA activity, not real INT8 data. Calibrate on post-route numbers.

---

## Delay: CV/I and FO4

$$\tau = \frac{C V_{DD}}{I_\text{on}}$$

- sky130 FO4 = 75.3 ps; mac8 path 9.74 ns ≈ 130 FO4
- Nanosheet (W2): $0.578\ \text{fF/µm} \times 0.7\ \text{V} / 610\ \text{µA/µm}$ = 0.663 ps
- Same netlist re-targeted: $f \propto 1/\tau$, $E \propto C_{gg} V^2$

---

## Alpha-power law

$$I_D = K (V_{GS}-V_t)^\alpha,\qquad t_d \propto \frac{V_{DD}}{(V_{DD}-V_t)^\alpha}$$

$$\text{EDP} \propto \frac{V^3}{(V-V_t)^\alpha}\;\Rightarrow\; V^\ast = \frac{3V_t}{3-\alpha}$$

- Sakurai & Newton, JSSC 1990
- $\alpha$ ≈ 2 long channel, → 1 velocity saturated

---

## Two fits, two answers

| Fit | $V_t$ | $\alpha$ | 1.2 V / 1.8 V delay |
|---|---|---|---|
| nfet $I_D$ (W3 data) | 0.763 | 1.17 | 1.84 |
| FO4 in ngspice | 0.904 | 1.41 | 3.19 |
| SPICE measured | | | **3.19** |

- Device fit: 0.7 % rms on its own data, 42 % wrong at the circuit
- $V^\ast = 3(0.904)/(3-1.413)$ = **1.71 V**; full model: 1.70 V

Note: pFET, slew, and VDS trajectory are missing from a single-device fit.

---

## VDD sweep (N = 16)

![vdd](../assets/week07/vdd_sweep.png)

Note: Squares: ngspice. Energy follows V^2 within 8 %.

---

## Device knobs → array (nanosheet what-if)

| Knob | $V_t$ | GOPS | TOPS/W |
|---|---|---|---|
| $t_{Si}$ 4 nm | 0.228 V | ×0.885 | ×0.998 |
| $t_{Si}$ 8 nm | 0.047 V | ×1.213 | ×1.011 |
| $\phi_m$ −0.1 eV | 0.086 V | ×1.213 | ×0.966 |
| $\phi_m$ +0.1 eV | 0.286 V | ×0.716 | ×1.056 |

- $E_\text{leak}/E_\text{dyn} \propto I_\text{off}/I_\text{on}$ at fixed depth
- At this activity, $V_t$ is a **throughput** knob

---

## Roofline

$$P = \min(P_\text{peak},\ I\cdot B),\qquad I = \frac{\text{ops}}{\text{DRAM bytes}}$$

- Tiled GEMM, tile $n$: $I = \dfrac{2n^2K}{2nK+4n^2} \approx n$
- 32×32 @ 102.7 MHz: peak 210 GOPS, ridge 52.6 ops/B at 4 GB/s
- $I(32)$ = 28.4 → **113.8 GOPS, memory-bound**

---

## Roofline: four arrays

![roofline](../assets/week07/roofline.png)

---

## Data movement dominates (45 nm, 0.9 V)

| Operation | Energy |
|---|---|
| INT8 add / mult | 0.03 / 0.2 pJ |
| FP32 mult | 3.7 pJ |
| 64-bit SRAM read 8 KB / 1 MB | 10 / 100 pJ |
| 64-bit DRAM access | 1.3–2.6 nJ |

Horowitz, ISSCC 2014. One DRAM access ≈ 10,000 INT8 MACs.

---

## CACTI-like SRAM model

$$E_{64}(C) = e_0 + e_1\sqrt{C} = 1.96 + 3.07\sqrt{C/\text{KB}}\ \text{pJ}$$

- Fit to the three Horowitz points (within 13 %)
- To sky130: $\times(130/45)(1.8/0.9)^2 = 11.6$ (assumption)
- 8 KB: 15.4 pJ/B; 64 KB: 38.3 pJ/B; DRAM 250 pJ/B

![sram](../assets/week07/sram_energy.png)

---

## Where the energy goes

![breakdown](../assets/week07/energy_breakdown.png)

Note: PE energy is flat; memory terms fall as 1/n. DRAM is still 53 % at N=32.

---

## Array scaling

| N | GOPS | pJ/MAC chip | TOPS/W chip | TOPS/W sys | mm² |
|---|---|---|---|---|---|
| 4 | 3.2 | 22.5 | 0.089 | 0.013 | 0.33 |
| 8 | 12.8 | 18.7 | 0.107 | 0.024 | 0.86 |
| 16 | 49.7 | 16.5 | 0.121 | 0.040 | 2.58 |
| 32 | 113.8 | 15.6 | 0.128 | 0.060 | 8.57 |

Note: chip = PE + wires + SRAM; system adds DRAM.

---

## Systolic arrays

```
        b0   b1   b2          (B flows down, skewed)
   a0 → [PE]→[PE]→[PE]→
   a1 →→[PE]→[PE]→[PE]→       (A flows right, skewed)
   a2 →→→[PE]→[PE]→[PE]→
          each PE: acc += a*b ; a_out<=a ; b_out<=b
```

- Kung & Leiserson 1978; Kung, IEEE Computer 1982
- Nearest-neighbour wires only: $f$ independent of $N$
- mac8's `a_out`/`b_out` are the forwarding registers

---

## Dataflows

| | Stationary | Example |
|---|---|---|
| Weight-stationary | weights | TPU v1 |
| Output-stationary | partial sums | our mac8 (20-bit acc) |
| Row-stationary | filter + input rows | Eyeriss (ISCA 2016) |

$$u = \frac{K}{K+2(n-1)}:\quad 98.8\,\%\ (n{=}4),\ 89.2\,\%\ (n{=}32)$$

---

## Case study: TPU v1 (ISCA 2017)

- 256×256 INT8 MACs, 700 MHz, 92 TOPS, 28 nm
- 24 MiB unified buffer + 4 MiB accumulators
- Weights from DDR3 at 34 GB/s → ridge ≈ 2,700 ops/B
- MLPs and LSTMs memory-bound; CNNs near the flat roof
- Next generations: HBM (a packaging decision)

---

## Thermal envelope

$$T_j = T_a + \theta_{JA} P\quad\Rightarrow\quad P_\text{max} = \frac{105-45}{40} = 1.5\ \text{W}$$

- 32×32 @ 1.8 V: 0.89 W, $T_j$ ≈ 80.5 °C
- 64×64: 1.64 W → needs a heat sink or lower $V_{DD}$
- Our power density 10–16 W/cm²; high-end CPUs/GPUs ~50–100 W/cm²
- Post-Dennard: power density limits active area

---

## Package and power delivery

- $I = P/V$: 0.89 W @ 1.8 V = 0.49 A; @ 0.7 V = 1.3 A
- C4 bumps ~150 µm pitch, ~0.1 A each (EM) → 10 VDD/VSS bumps
- Micro-bumps 40–55 µm, hybrid bonding < 10 µm
- IR: W6 PDNSim 0.61 mV → arrays ≈ 1–2 mV (budget 5 % = 90 mV)

---

## Sensitivity (tornado), N = 32

![tornado](../assets/week07/tornado.png)

- TOPS/W: DRAM energy > PE energy > SRAM
- GOPS: only bandwidth (memory-bound)

---

## Pareto front: array size × VDD

![pareto](../assets/week07/pareto.png)

Note: Every front point is N=32. Above 1.5 V the array is memory-bound, so extra voltage only costs energy.

---

## The calibrated model (lab part a)

```python
cal = dtco.calibrate(clock_ns=10.0)   # W5 synth + W6 post-route
dev = dtco.sky130_device()            # alpha-power, FO4-checked
m = dtco.array_metrics(cal, n=16, vdd=1.5, dev=dev)
m["gops"], m["e_mac_chip_pj"], m["tops_w_sys"]
```

- Every term calibrated or a printed assumption (`--assumptions`)
- One scaling law checked in SPICE

---

## The midterm mini-flow (lab part b)

```bash
python labs/week07/midterm_flow.py --vdd 1.5 --tsi-nm 4 \
   --out runs/week07/results_knobs.json --diff runs/week07/results.json
```

- W1 → W2 → W3 → W4 → W5 → W6 → W7, fast mode reuses outputs
- `--rerun w5,w6` re-runs synthesis and OpenROAD
- VDD 1.8 → 1.5 V: TOPS/W chip +44 %, GOPS −32.5 %

---

## Common pitfalls

- Peak instead of achieved throughput
- Pre-route calibration (1.77× optimistic here)
- Unscaled 45 nm memory numbers next to sky130 logic
- Device fit used for a circuit prediction
- TOPS/W without saying PE / chip / system
- Extrapolating alpha-power toward threshold

---

## Connection to Part 2

- `array_metrics()` is already a JSON-in/JSON-out tool (W8)
- Device knobs → BO objective (W9)
- `run_flow()` + calibration → PPA agent (W12)
- Layers split across agents (W13); this flow is their baseline

---

## Midterm

- Change two knobs at different layers; explain the propagation
- Report: one section per layer, one figure each, a knob table
- Deliver `results.json` and a tagged repo state
- Details and rubric: Midterm page
