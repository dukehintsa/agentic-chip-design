# Week 7 — System-Level Integration & DTCO

!!! abstract "At a glance"
    **Part 1, week 7 of 7.** For six weeks we pushed information upward one layer at a time: band
    structure → transistor → compact model → cell → verified RTL → netlist → layout. This week we
    close the loop at the level where products are judged: **operations per second, energy per
    operation, area and watts per square centimetre** of a whole accelerator. We tile the `mac8`
    PE into an $N\times N$ systolic array, add on-chip SRAM, an off-chip memory interface and a
    package, and build a small analytical model whose every number is either *calibrated* from
    an earlier lab or an *assumption that is written down*. Then we ask the DTCO question: which
    knob, at which layer, moves the system metric the most?

!!! warning "Midterm"
    The midterm milestone (manual atom-to-GDSII mini-flow) is due this week. The reference chain
    is `labs/week07/midterm_flow.py`; the requirements and rubric are on the
    [Midterm page](../midterm.md).

## Learning objectives

After this week you should be able to:

1. Write the energy per operation of a CMOS block as dynamic $\alpha C V^2$ plus leakage
   $I_\text{leak} V T$, and compute both from a power report.
2. Use the alpha-power law to predict delay, energy and energy–delay product (EDP) versus
   $V_{DD}$, derive the EDP-optimal supply, and explain why a device-level fit can mislead.
3. Trace how $I_\text{on}$, $I_\text{off}$ and $C_{gg}$ from the device thread set FO4 delay,
   switching energy and leakage share at the system level.
4. Compute arithmetic intensity, draw a roofline, and decide whether a workload is compute- or
   memory-bound on a given machine.
5. Explain why data movement dominates compute energy (Horowitz, ISSCC 2014) and model SRAM
   access energy versus capacity.
6. Compare weight-, output- and row-stationary systolic dataflows, compute utilization, and
   read the TPU v1 as a case study.
7. Check a design against a thermal envelope and package constraints (TDP, $\theta_{JA}$, bump
   count, IR drop).
8. Run a DTCO study: sensitivity (tornado) analysis and Pareto fronts across layers.

## 1. Motivation: the system metric is not the sum of the layer metrics

By Week 6 the `mac8` PE was signed off: 4,516 µm² of standard cells, positive slack (+0.263 ns)
at a 10 ns clock, 1.04 mW, DRC-clean and LVS-matched. None of those numbers answers "how fast
and how efficiently does a chip made of these PEs multiply two 512×512 matrices?" Three things
stand in between:

- **Replication and dataflow.** A PE is useful only in an array that feeds it every cycle.
  Fill and drain bubbles, the order in which operands move and how often each byte is reused
  decide how many of the $N^2$ PEs do useful work.
- **Memory.** Operands come from SRAM buffers and, ultimately, DRAM. As we will see, fetching an
  operand from DRAM costs about 20× more energy than the MAC that consumes it, even in our
  130 nm technology.
- **Physical limits.** The whole thing has to fit in a power budget that the package can cool
  and deliver.

**Design–technology co-optimization (DTCO)** is the discipline of choosing technology knobs
(device, cell, interconnect, memory) and design knobs (architecture, clock, voltage, floorplan)
*together*, by evaluating them on the system metric. The technology roadmap itself is now driven
this way: a new transistor option is judged by what it does to a representative block's
power, performance and area (PPA), not by $I_\text{on}$ alone.

## 2. From device metrics to energy per operation

### 2.1 Dynamic and leakage energy

For a block that performs one operation per clock cycle of period $T$,

$$
E_\text{op} = \underbrace{\alpha\, C_\text{sw}\, V_{DD}^2}_{\text{dynamic}} \;+\;
\underbrace{I_\text{leak}\, V_{DD}\, T}_{\text{leakage}} \;(+\;E_\text{short-circuit}),
$$

where $C_\text{sw}$ is the total switchable capacitance (gate + diffusion + wire), $\alpha$ the
average fraction of it that charges per cycle, and $I_\text{leak}$ the total off-state current.
The supply delivers $CV^2$ per 0→1 transition of a node; half is dissipated while charging, half
when discharging. Short-circuit energy is usually a 5–15 % correction absorbed into Liberty's
internal power.

**Worked example (our PE).** The Week 6 post-route power at 10 ns is 1.04 mW, so

$$
E_\text{cycle} = P\,T = 1.04\ \text{mW} \times 10\ \text{ns} = 10.4\ \text{pJ},\qquad
\alpha C_\text{sw} = E/V^2 = 10.4\ \text{pJ}/(1.8\ \text{V})^2 \approx 3.2\ \text{pF}.
$$

OpenSTA reports a leakage of only 1.8 nW for the same PE, so leakage energy per cycle is
$1.8\ \text{nW} \times 9.74\ \text{ns} \approx 1.8\times 10^{-5}$ pJ — a ratio of about
$2\times 10^{-6}$ to the dynamic part. SKY130 high-density cells at 1.8 V and 25 °C have very
high thresholds by modern standards; in a 5 nm-class node at 0.7 V, at low activity, leakage
can be 20–40 % of the total. Section 2.4 shows how our nanosheet device would change that ratio.

Two caveats travel with these numbers:

- The power comes from OpenSTA's **default switching activity**, not from a simulation of real
  INT8 data. Random 8-bit operands toggle more; a VCD-annotated power analysis (Week 4's
  testbench can dump one) is the next refinement.
- Pre-route (Week 5) and post-route (Week 6) energy differ by a factor of 1.77
  (5.89 → 10.4 pJ/cycle): clock tree, real wire capacitance, buffers inserted by timing repair.
  System models calibrated on synthesis numbers are optimistic by roughly this factor.

### 2.2 Delay: CV/I and the FO4

The intrinsic delay of a gate is the time its on-current takes to move the charge on its load:

$$
\tau \approx \frac{C_\text{load}\, V_{DD}}{I_\text{on}}, \qquad
\tau_\text{int} = \frac{C_{gg}\, V_{DD}}{I_\text{on}} \;\;(\text{per µm of width, self-loaded}).
$$

The **fanout-of-4 (FO4) inverter delay** is the standard unit that normalizes a technology: an
inverter driving four copies of itself. For SKY130 `inv_1` at tt/1.8 V we measured 75.3 ps in
Week 3. Logic depth is often quoted in FO4: the `mac8` critical path of 9.74 ns post-route
corresponds to $9.74/0.0753 \approx 130$ FO4 (including I/O constraints and setup), a deep,
unpipelined multiply-accumulate.

For the Week 2 nanosheet at $V_{DD}=0.7$ V, $C_{gg} = 0.578$ fF/µm and
$I_\text{on} = 610$ µA/µm give $\tau_\text{int} = 0.663$ ps — roughly two orders of magnitude
faster intrinsically than SKY130. FO4 is a few τ (the exact factor includes the pFET, the fanout
and parasitics), so a re-targeted PE scales with τ if the logic depth is unchanged.

### 2.3 Voltage scaling and the alpha-power law

The long-channel square law $I_D \propto (V_{GS}-V_t)^2$ overestimates how strongly current
grows with gate drive in velocity-saturated devices. Sakurai and Newton's **alpha-power law**
replaces the exponent 2 by a fitted $\alpha$ (between 1 and 2):

$$
I_{D,\text{sat}} = K\,(V_{GS}-V_t)^{\alpha}
\quad\Rightarrow\quad
t_d \propto \frac{C V_{DD}}{(V_{DD}-V_t)^{\alpha}} .
$$

Combined with $E_\text{dyn}\propto V_{DD}^2$, the energy–delay product of a leakage-free block is

$$
\text{EDP} \propto \frac{V_{DD}^3}{(V_{DD}-V_t)^{\alpha}},\qquad
\frac{d\ln \text{EDP}}{dV} = \frac{3}{V} - \frac{\alpha}{V-V_t} = 0
\;\Rightarrow\; V^\ast_\text{EDP} = \frac{3\,V_t}{3-\alpha}.
$$

**Worked example — two fits, two answers.** The lab fits the alpha-power law twice:

| Fit | Data | $V_t$ [V] | $\alpha$ | Delay ratio 1.2 V / 1.8 V |
|---|---|---|---|---|
| Device-level | W3 SKY130 nfet $I_D(V_G)$ at $V_D$ = 1.8 V, $V_G\ge 0.9$ V | 0.763 | 1.17 | 1.84 |
| Circuit-level | ngspice FO4 delay of `inv_1` at 1.2…1.95 V | 0.904 | 1.41 | 3.19 (SPICE: 3.19) |

The device fit is excellent on its own data (0.7 % rms) and still predicts the inverter slowdown
at 1.2 V wrong by 42 %. The inverter's pull-up is a pFET with a larger $|V_t|$ and a
DIBL-sensitive drive, the input slew degrades as $V_{DD}$ drops, and in an inverter the device
does not sit at $V_{DS}=V_{DD}$ throughout the transition. The circuit-level fit absorbs all of
that. With the circuit fit, $V^\ast_\text{EDP} = 3(0.904)/(3-1.413) = 1.71$ V, and the full
array model (which also scales the SRAM energy) finds its EDP minimum at 1.70 V. In SKY130 the
EDP optimum sits close to nominal because $V_t/V_{DD}$ is large; in a 0.7 V nanosheet node with
$V_t\approx 0.2$ V the same formula pushes the optimum much further below nominal.

The supply also enters leakage through DIBL: $I_\text{off}\propto 10^{\eta V_{DD}/SS}$, with
$\eta$ the DIBL coefficient. For the SKY130 nfet ($\eta$ = 49.6 mV/V, SS = 90.7 mV/dec), going
from 1.8 to 1.2 V lowers $I_\text{off}$ by only $10^{0.0496\cdot 0.6/0.0907}\approx 2.1\times$.

![VDD sweep](../assets/week07/vdd_sweep.png)

*Figure 1. Left: PE clock vs. $V_{DD}$ from the circuit-level alpha-power fit, with the ngspice
FO4 points scaled to the 102.7 MHz post-route clock. Middle: chip energy per MAC; squares are the
SPICE-measured supply energy per inverter cycle, which follows $V^2$ to within 8 %. Right: EDP
per MAC with its minimum at 1.70 V.*

### 2.4 From the nanosheet to the array: what a $t_{Si}$ or $V_t$ knob does

If we keep the `mac8` netlist and its logic depth and only change the transistor, three ratios
carry the device thread to the system:

$$
\frac{f'}{f} = \frac{\tau}{\tau'},\qquad
\frac{E'_\text{dyn}}{E_\text{dyn}} = \frac{C'_{gg}V'^2}{C_{gg}V^2},\qquad
\frac{E_\text{leak}}{E_\text{dyn}} = \frac{I_\text{off}\,V\,T}{\alpha C V^2}
\;\propto\; \frac{I_\text{off}}{I_\text{on}} .
$$

The last relation follows from $T\propto CV/I_\text{on}$: at fixed logic depth and activity, the
leakage-to-dynamic ratio is set by $I_\text{off}/I_\text{on}$ alone. The lab calibrates the
proportionality constant on the SKY130 PE (OpenSTA leakage over dynamic energy, divided by the
SKY130 $I_\text{off}/I_\text{on}$ = $4.0\times10^{-9}$) and transfers it to the nanosheet.

Results for a 16×16 array re-targeted to the Week 2 nanosheet (0.7 V), relative to
$t_{Si}$ = 5 nm and $\phi_m$ = 4.50 eV:

| Knob | $V_{t,\text{sat}}$ [V] | $I_\text{on}$ [µA/µm] | $I_\text{off}$ [A/µm] | GOPS | TOPS/W (PE) | leakage share |
|---|---|---|---|---|---|---|
| $t_{Si}$ = 4 nm | 0.228 | 541 | 1.9e-11 | ×0.885 | ×0.998 | 0.0 % |
| $t_{Si}$ = 5 nm (nominal) | 0.186 | 610 | 1.0e-10 | ×1 | ×1 | 0.0 % |
| $t_{Si}$ = 8 nm | 0.047 | 817 | 2.0e-8 | ×1.213 | ×1.011 | 1.2 % |
| $\phi_m$ = 4.40 eV ($\Delta V_t\approx -100$ mV) | 0.086 | 814 | 4.1e-9 | ×1.213 | ×0.966 | 0.2 % |
| $\phi_m$ = 4.60 eV ($\Delta V_t\approx +100$ mV) | 0.286 | 414 | 2.5e-12 | ×0.716 | ×1.056 | 0.0 % |

The thinner sheet raises $V_t$ by quantum confinement (Week 2) and costs 11.5 % throughput;
energy per operation barely moves because $C_{gg}$ hardly changes. A lower-$V_t$ work function
buys 21 % throughput at a few percent of efficiency. At this activity factor leakage stays
small, so here **$V_t$ is mainly a throughput knob**. At low activity (an idle-dominated
accelerator, a clock-gated array), the $I_\text{off}/I_\text{on}$ term grows in proportion to
the idle time and the same knob becomes an energy knob. This is the trade-off that a multi-$V_t$
cell library offers.

![nanosheet sensitivity](../assets/week07/nanosheet_sensitivity.png)

*Figure 2. Device knobs propagated to the 16×16 array: sheet thickness (left) and work-function
$V_t$ shift (right).*

## 3. Arithmetic intensity and the roofline model

The **roofline model** (Williams, Waterman and Patterson, 2009) bounds attainable throughput by
two ceilings:

$$
P_\text{attainable} = \min\bigl(P_\text{peak},\; I \cdot B\bigr),\qquad
I = \frac{\text{operations}}{\text{bytes moved to/from memory}} .
$$

$I$ is the **arithmetic intensity** of the workload *on this memory hierarchy* and $B$ the
memory bandwidth. The **ridge point** $I^\ast = P_\text{peak}/B$ separates memory-bound
($I<I^\ast$) from compute-bound kernels.

**GEMM intensity with tiling.** $C_{M\times N} \mathrel{+}= A_{M\times K} B_{K\times N}$
performs $2MNK$ operations (multiply and add). With an $n\times n$ output tile held in the array
and $K$ streamed, each tile reads $nK$ bytes of A and $nK$ bytes of B (INT8) and writes $n^2$
32-bit results:

$$
I(n) = \frac{2n^2K}{2nK + 4n^2} \approx n \quad (K \gg n).
$$

A bigger array is also a bigger reuse window: every byte fetched is used $n$ times.

**Worked example.** At 102.7 MHz, a 32×32 array peaks at
$2 \cdot 1024 \cdot 0.1027 = 210$ GOPS. With 4 GB/s off-chip, the ridge is at
$210/4 = 52.6$ ops/byte, but $I(32) = 28.4$ ops/byte for $K$ = 512. The achieved throughput is
$\min(210 \times 0.892,\ 28.4 \times 4) = 113.8$ GOPS: **memory-bound**, with 46 % of the peak
left on the table. The 16×16 array ($I$ = 15.1, ridge 13.1) is just compute-bound.

![roofline](../assets/week07/roofline.png)

*Figure 3. Roofline for 4 GB/s with the four array sizes. Dots are the tiled 512³ GEMM.*

Two remedies exist and both are DTCO decisions: more bandwidth (wider/faster interface, HBM,
3-D stacking — a packaging and technology decision) or more on-chip SRAM so that larger tiles,
and hence higher $I$, fit (an area and memory-technology decision).

## 4. The memory hierarchy: data movement dominates

### 4.1 The Horowitz numbers

Horowitz's ISSCC 2014 keynote tabulated energies in a 45 nm process at 0.9 V:

| Operation (45 nm, 0.9 V) | Energy |
|---|---|
| 8-bit integer add | 0.03 pJ |
| 8-bit integer multiply | 0.2 pJ |
| 32-bit integer add / multiply | 0.1 pJ / 3.1 pJ |
| 32-bit float add / multiply | 0.9 pJ / 3.7 pJ |
| 64-bit read, 8 KB SRAM | 10 pJ |
| 64-bit read, 32 KB SRAM | 20 pJ |
| 64-bit read, 1 MB SRAM | 100 pJ |
| 64-bit DRAM access | 1.3–2.6 nJ |

A DRAM access costs roughly 10,000 INT8 MACs. The ratios, more than the absolute values, survive
across nodes: wires and memory arrays scale worse than logic.

### 4.2 A CACTI-like SRAM model

Tools such as CACTI model an SRAM as banks of sub-arrays with H-tree routing; to first order,
the bitline and wordline lengths grow as $\sqrt{\text{capacity}}$, so

$$
E_\text{access}(C) \approx e_0 + e_1\sqrt{C}.
$$

A least-squares fit to the three Horowitz SRAM points gives
$E_{64}(C) = 1.96 + 3.07\sqrt{C/\text{KB}}$ pJ, within 13 % of each anchor. To move it to
SKY130 we scale capacitance with feature size and energy with $V^2$:
$\times (130/45)(1.8/0.9)^2 = 11.6$, giving 15.4 pJ/byte for an 8 KB buffer and 38.3 pJ/byte
for 64 KB at 1.8 V. This is an *assumption*, not a characterization: a real SKY130 SRAM macro
(OpenRAM or the foundry's) should replace it in a capstone project. Area: 2.0 µm² per bit cell
and 60 % array efficiency.

![SRAM energy](../assets/week07/sram_energy.png)

*Figure 4. Energy per 64-bit access versus capacity: the square-root fit, Horowitz's anchors,
a DRAM access and eight INT8 MACs for scale (all 45 nm).*

### 4.3 Where our array's energy goes

Per MAC, the output-stationary array reads $2/n$ bytes from the A/B buffers (and writes the
same amount when the buffers are filled from DRAM) and fetches $2/I$ bytes per MAC from DRAM at
an assumed 250 pJ/byte. From the lab:

| N | PE (dyn+leak) | SRAM | DRAM | chip pJ/MAC (PE + wires + SRAM) | system pJ/MAC | TOPS/W chip | TOPS/W system |
|---|---|---|---|---|---|---|---|
| 4 | 10.5 | 11.8 | 127.0 | 22.5 | 149 | 0.089 | 0.013 |
| 8 | 10.7 | 7.8 | 64.5 | 18.7 | 83 | 0.107 | 0.024 |
| 16 | 11.0 | 5.3 | 33.2 | 16.5 | 50 | 0.121 | 0.040 |
| 32 | 11.7 | 3.7 | 17.6 | 15.6 | 33 | 0.128 | 0.060 |

The PE energy *rises* slightly with $N$ (fill/drain bubbles: utilization falls from 98.8 % to
89.2 %), yet total energy per MAC falls 4.5× from $N$ = 4 to 32, because the memory terms scale
as $1/n$. Even at $N$ = 32, DRAM is 53 % of the system energy. The inter-PE wires
(16 bits over an 80 µm pitch at 0.2 fF/µm, toggle rate 0.25) cost 0.21 pJ/MAC — 2 % of the PE
energy, because the PE itself is large. In a 5 nm-class accelerator the PE energy falls by more
than an order of magnitude while wire capacitance per µm does not, so the same wires become a
much larger share.

![energy breakdown](../assets/week07/energy_breakdown.png)

*Figure 5. Energy per MAC by component versus array size.*

## 5. Systolic arrays and dataflows

### 5.1 The idea

A **systolic array** (Kung and Leiserson, 1978; Kung, 1982) is a grid of identical PEs that
pass data only to their neighbours in lock-step, like blood pumped by the heart. Every operand
fetched from memory is reused as it marches across the array, and only nearest-neighbour wires
are needed, so the clock frequency does not degrade as $N$ grows. Our `mac8` was designed for
this: `a_out` and `b_out` are registered copies of `a` and `b`.

### 5.2 Dataflows: which value stays put?

A GEMM has three operands; a dataflow keeps one of them *stationary* in each PE:

| Dataflow | Stationary in PE | Moves | Typical reuse captured | Example |
|---|---|---|---|---|
| Weight-stationary (WS) | weight $B_{kj}$ | activations stream across, partial sums flow down | weight reuse across the batch/spatial dimension | TPU v1 matrix unit |
| Output-stationary (OS) | partial sum $C_{ij}$ (accumulator) | A flows right, B flows down | partial sums never leave the PE until done | our `mac8` (20-bit `acc`) |
| Row-stationary (RS) | a row of filter weights and of inputs (1-D convolution primitive) | partial sums accumulate vertically | balances all three reuse types for convolutions | Eyeriss (Chen, Emer, Sze 2016) |

`mac8` keeps its 20-bit accumulator local, so the natural mapping is **output-stationary**: each
PE computes one element of an $n\times n$ output tile; A enters from the left skewed by one cycle
per row, B from the top skewed by one cycle per column.

### 5.3 Utilization

With skewed injection, the last PE starts $2(n-1)$ cycles after the first. For a tile with a
reduction length $K$:

$$
u = \frac{K}{K + 2(n-1)} .
$$

For $K$ = 512: $u$ = 98.8 % at $n$ = 4 and 89.2 % at $n$ = 32. Overlapping the drain of one tile
with the fill of the next (double-buffered accumulators) recovers most of this; small or
irregular layers (small $K$, small batch) are where large arrays lose. Utilization is also why
TOPS on a datasheet (peak) and TOPS on a workload differ.

### 5.4 Case study: the TPU v1 (Jouppi et al., ISCA 2017)

- 256×256 = 65,536 INT8 MACs at 700 MHz → 92 TOPS peak, 28 nm, weight-stationary matrix unit.
- 24 MiB unified buffer for activations + 4 MiB of accumulators on chip; weights from 8 GiB
  DDR3 at 34 GB/s.
- Ridge point: 92 TOPS / 34 GB/s ≈ 2,700 ops per weight byte. On the paper's roofline the
  MLP and LSTM workloads sit under the slanted, memory-bound roof; only the CNNs approach the
  flat compute roof.
- Reported performance per watt was tens of times higher than the contemporary CPU and GPU.

The lessons map directly onto this week's model: (i) a huge array is cheap per MAC only if
weights are reused enough; (ii) memory bandwidth, not MAC count, limited most production
workloads; (iii) the next generations added HBM — a packaging decision — to move the slanted
roof.

## 6. Thermal envelope, power density and package

### 6.1 Thermal

Steady-state junction temperature follows the thermal resistance from junction to ambient:

$$
T_j = T_a + \theta_{JA}\,P \quad\Rightarrow\quad P_\text{max} = \frac{T_{j,\max}-T_a}{\theta_{JA}} .
$$

With assumed $\theta_{JA}$ = 40 °C/W (a small plastic package without a heat sink),
$T_a$ = 45 °C and $T_{j,\max}$ = 105 °C, $P_\text{max}$ = 1.5 W. The 32×32 array at 1.8 V
dissipates 0.89 W on chip ($T_j$ ≈ 80.5 °C). A 64×64 array at the same voltage (memory-bound
at 205 GOPS) would dissipate 1.64 W and exceed the envelope without a heat sink or a lower
$V_{DD}$.

**Power density** of our arrays is 10–16 W/cm². For comparison, high-end CPUs and GPUs run at
around 50–100 W/cm² on average with local hot spots well above that, which is why they need
heat sinks or liquid cooling. Since the end of Dennard scaling (constant-field scaling would
keep power density constant; leakage stopped $V_{DD}$ and $V_t$ from scaling after about 2005),
power density, not transistor count, limits how much of a chip can be active at once
("dark silicon").

### 6.2 Power delivery

- **Current:** $I = P/V_{DD}$; 0.89 W at 1.8 V is 0.49 A, at 0.7 V it would be 1.3 A for the
  same power. Low-voltage nodes need many more power bumps.
- **Bumps:** C4 flip-chip bumps at about 150–200 µm pitch, each limited by electromigration to
  roughly 0.1–0.2 A (assumed 0.1 A here); micro-bumps at 40–55 µm and hybrid bonding below 10 µm
  increase the count for 2.5-D/3-D integration. The 32×32 array needs 10 VDD/VSS bumps, and its
  8.6 mm² die offers about 380 sites at 150 µm pitch.
- **IR drop:** Week 6's PDNSim reported 0.61 mV for the single PE fed from one point. Scaling by
  power density and by the area each bump feeds gives an estimated 1–2 mV for the arrays,
  far below a typical 5 % (90 mV) budget. SKY130's thick top metal and low current density make
  this easy; at 0.7 V and 100 W/cm² the same budget is 35 mV and much harder.
- **TDP** (thermal design power) is the sustained power the cooling solution is designed for;
  the chip's power manager (DVFS) keeps the average below it.

## 7. DTCO methodology

### 7.1 A model you can trust is a calibrated model

The analytical model is useful only if each term is tied to something measured:

| Term | Calibrated from | Assumed |
|---|---|---|
| PE energy/cycle, area, critical path | W6 post-route (OpenROAD + OpenRCX + OpenSTA) | 70 % tile utilization; default activity |
| PE leakage | W5 OpenSTA leakage | scaled by post-route cell area |
| $V_{DD}$ scaling | ngspice FO4 vs. $V_{DD}$ (W3 setup) | same law for the whole PE |
| Device knobs | W2 compact nanosheet model | same logic depth after re-targeting |
| SRAM, DRAM | Horowitz (45 nm) anchors | √C law; node scaling ×11.6; 250 pJ/B DRAM |
| Bandwidth, package | — | 4 GB/s; $\theta_{JA}$ 40 °C/W; 0.1 A/bump |

Write the assumptions down (the lab prints them with `--assumptions`), and validate at least
one scaling law with a higher-fidelity tool, as we did with SPICE for $V_{DD}$.

### 7.2 Sensitivity analysis

A **one-at-a-time (tornado) sensitivity** perturbs each input by ±20 % and records the change of
each output. For the memory-bound 32×32 array:

| Input ±20 % | system TOPS/W | GOPS |
|---|---|---|
| DRAM energy/byte | +11.9 % / −9.6 % | 0 |
| PE energy/cycle | +7.6 % / −6.6 % | 0 |
| SRAM energy | +2.3 % / −2.2 % | 0 |
| off-chip bandwidth | 0 | −20 % / +20 % |
| PE critical path, PE area, wire cap | < 0.2 % | 0 |

Two lessons. First, *efficiency* is governed by memory energy and *throughput* by bandwidth;
making the PE faster changes neither for this configuration. Second, the sensitivities change
with the operating point — at $N$ = 16 the array is compute-bound and the critical path matters
for GOPS again. Normalized sensitivities $S = \partial\ln y/\partial\ln x$ make different knobs
comparable; local derivatives miss interactions, which is why global methods (Sobol indices,
design of experiments) and the Bayesian optimization of Week 9 exist.

![tornado](../assets/week07/tornado.png)

*Figure 6. ±20 % sensitivity of system TOPS/W (left) and GOPS (right) for N = 32.*

### 7.3 Pareto fronts across layers

With more than one objective there is no single optimum, only the **Pareto front**: designs
that no other design beats in every objective. Sweeping array size × $V_{DD}$ (1.2–1.95 V)
and plotting achieved GOPS against system TOPS/W, every point on the front is a 32×32 array —
a larger array is better on both axes because it amortizes DRAM traffic — and the front is
traced by $V_{DD}$: 1.2 V gives 58.9 GOPS at 0.082 TOPS/W, 1.5 V gives 113.8 GOPS at
0.070 TOPS/W, and above 1.5 V the array is memory-bound, so a higher supply only costs energy.
The memory-bound knee is exactly where a DVFS controller should stop raising the voltage.

![pareto](../assets/week07/pareto.png)

*Figure 7. Design space of array size × VDD; the black line is the Pareto front.*

### 7.4 The DTCO loop

1. Choose a representative workload and system metrics (here a 512³ INT8 GEMM; GOPS, pJ/MAC,
   TOPS/W, mm², W/cm²).
2. Build the cheapest model that captures the dominant terms, and calibrate it on a few
   expensive runs (SPICE, P&R).
3. Rank knobs by sensitivity; prune those that do not matter.
4. Explore the remaining knobs jointly and extract Pareto fronts.
5. Re-validate the chosen points with the expensive tools, and update the calibration.

Steps 2–5 are a loop with expensive inner evaluations and many knobs — the setting in which the
Part 2 agents earn their keep.

## 8. Common pitfalls

- **Peak versus achieved.** Quoting $2N^2f$ as throughput ignores utilization and the roofline;
  our 32×32 array achieves 54 % of peak on a 512³ GEMM.
- **Calibrating on pre-route numbers.** Synthesis-level energy was 1.77× lower than post-route
  here. Always state which level a number comes from.
- **Mixing nodes and voltages.** The Horowitz table is 45 nm at 0.9 V; using it unscaled next to
  SKY130 PE energies would make memory look 12× cheaper than it is.
- **Trusting a device-level fit for a circuit-level prediction.** The nfet-only alpha-power fit
  mispredicted FO4 slowdown at 1.2 V by 42 %.
- **Forgetting the idle time.** Leakage per operation scales with the time per operation
  ($T/u$ and memory stalls), not just with $I_\text{off}$.
- **TOPS/W without a scope.** "PE", "chip" and "system incl. DRAM" differ by 4.5× for $N$ = 16
  (0.182, 0.121, 0.040 TOPS/W). Always say what is inside the box.
- **Extrapolating the model.** The alpha-power fit covers 1.2–1.95 V; near threshold it is not
  valid (subthreshold conduction, exponential delay).

## 9. Connection to the agentic half

- **Week 8** turns tools into JSON-schema functions. `dtco.array_metrics()` is already one:
  plain inputs, a flat dictionary out, no side effects. It is a millisecond-cost surrogate an
  agent can call hundreds of times.
- **Week 9** replaces the one-at-a-time sweep with Bayesian optimization over device knobs, and
  the device what-if of Section 2.4 becomes the objective.
- **Week 12** lets a PPA agent drive `run_flow()`; the calibration step of Section 7.1 is what
  connects its post-route numbers to the system metric.
- **Week 13** splits this week's model across agents (device, circuit, architecture,
  package), each owning a layer and negotiating through the shared metrics in
  `results.json`. The midterm flow is the hand-written version of that multi-agent pipeline,
  and it is the baseline the agents must beat.

## Key references

- M. Horowitz, "Computing's energy problem (and what we can do about it)," *IEEE ISSCC*, 2014.
- S. Williams, A. Waterman, D. Patterson, "Roofline: An insightful visual performance model for
  multicore architectures," *Communications of the ACM* 52(4), 2009.
- N. P. Jouppi et al., "In-datacenter performance analysis of a tensor processing unit,"
  *ISCA*, 2017.
- H. T. Kung, "Why systolic architectures?" *IEEE Computer* 15(1), 1982.
- Y.-H. Chen, J. Emer, V. Sze, "Eyeriss: A spatial architecture for energy-efficient dataflow
  for convolutional neural networks," *ISCA*, 2016.
- V. Sze, Y.-H. Chen, T.-J. Yang, J. Emer, "Efficient processing of deep neural networks: A
  tutorial and survey," *Proceedings of the IEEE* 105(12), 2017.
- T. Sakurai, A. R. Newton, "Alpha-power law MOSFET model and its applications to CMOS inverter
  delay and other formulas," *IEEE JSSC* 25(2), 1990.
- R. H. Dennard et al., "Design of ion-implanted MOSFET's with very small physical dimensions,"
  *IEEE JSSC* 9(5), 1974.
- H. Esmaeilzadeh et al., "Dark silicon and the end of multicore scaling," *ISCA*, 2011.
- N. Muralimanohar, R. Balasubramonian, N. P. Jouppi, "CACTI 6.0: A tool to model large
  caches," HP Laboratories technical report HPL-2009-85, 2009.
- J. M. Rabaey, A. Chandrakasan, B. Nikolić, *Digital Integrated Circuits: A Design
  Perspective*, 2nd ed., Prentice Hall, 2003 (chapters on power and interconnect).
- N. H. E. Weste, D. M. Harris, *CMOS VLSI Design*, 4th ed., Pearson, 2010 (power, FO4, and
  package/power-delivery chapters).

## Review questions

1. The `mac8` PE uses 10.4 pJ per cycle at 1.8 V post-route. Using the circuit-level fit
   ($V_t$ = 0.904 V, $\alpha$ = 1.413), estimate its energy per cycle and clock frequency at
   1.4 V, and verify that the EDP-optimal supply is $3V_t/(3-\alpha)$.
2. A 32×32 array at 102.7 MHz is fed by 4 GB/s. What bandwidth makes it compute-bound for the
   512³ GEMM? Alternatively, what tile size (and therefore SRAM capacity) would be needed at
   4 GB/s?
3. Explain why the leakage-to-dynamic energy ratio of a fixed-depth logic block scales as
   $I_\text{off}/I_\text{on}$, and identify two situations where that argument breaks down.
4. Compare weight-stationary and output-stationary mappings of a GEMM with $M$ = 1 (a single
   input vector, as in an LSTM step). Which wastes more of a 256×256 array, and why did TPU v1
   suffer on such workloads?
5. Moving the same accelerator from 1.8 V to 0.7 V at constant power, how do the supply current,
   the number of power bumps and the absolute IR-drop budget (5 % of $V_{DD}$) change?
6. In the tornado of Figure 6, the PE critical path has no effect on GOPS. Name the operating
   condition under which it would dominate, and the knob you would change to get there.
