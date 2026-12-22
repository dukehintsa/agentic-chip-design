# Lab 7 — Systolic-array DTCO model and the midterm mini-flow

!!! info "Goal"
    (a) Build a **calibrated analytical model** of an $N\times N$ systolic array of `mac8` PEs:
    per-PE energy, area and clock from your Week 5/6 runs, $V_{DD}$ scaling from Week 3 device data
    (checked in ngspice), SRAM buffers from a CACTI-like model, DRAM traffic, a roofline, a package
    check, and a device what-if from the Week 2 nanosheet. (b) Run the **midterm mini-flow**
    `midterm_flow.py`, which chains every Part 1 reference implementation from DFT to DTCO and
    writes a per-layer `results.json`.

    **Time:** 3 h · **Lecture:** [Week 7 notes](../lectures/week07.md) ·
    **Runtime:** `run_all.sh` ≈ 4–6 min (first run adds ≈ 2 min of ngspice; all cached afterwards).

!!! warning "Midterm"
    This lab is the starting point of the midterm milestone. Read the [Midterm page](../midterm.md)
    first: you must change at least two knobs at different layers and explain how each propagates.

## Prerequisites

- Labs 1–6 done, so that these exist (anything missing falls back to documented constants and is
  flagged in the output, but your midterm should use your own runs):

    | File | From |
    |---|---|
    | `runs/week01/si_params.json` | Lab 1 (DFT) |
    | `runs/week02/idvg.json`, `idvg.csv`, `cgg.csv` | Lab 2 |
    | `runs/week03/cells.json`, `char.json`, `sky130_nfet_idvg.csv` | Lab 3 |
    | `runs/week04/summary.json` | Lab 4 |
    | `runs/week05/summary.json` | Lab 5 (the lab also calls `synth.flow()` itself, ≈ 5 s) |
    | `runs/week06/base/metrics.json` | Lab 6 (clock 10 ns, util 0.40) |

- Tools: `yosys`, `sta`, `ngspice` (optional, for the FO4 check), `openroad` + `magic` + `netgen`
  only if you re-run Week 6 with `--rerun w6`.
- No network and no LLM.

```bash
cd agentic-chip-design
source setup/acd_env.sh            # or: conda activate acd
ls runs/week0{1,2,3,4,5,6}/ >/dev/null && echo "inputs present"
python labs/week07/dtco.py --assumptions
```

The last command prints the assumption table. Read it now; every number you will see is either
calibrated from an earlier lab or appears in this table.

```text
workload           INT8 GEMM C[M,N] += A[M,K] B[K,N], M = N = K = 512 (1 GEMM = 2*512^3 ops)
dataflow           output-stationary: each PE owns one C element; A moves right, B moves down
tile               one n x n output tile per pass, streaming K; fill+drain skew 2(n-1) cycles
array_util         PE tiles abut at 70 % placement utilization (W6 macro used 40-47 %)
activity           OpenSTA default switching activity (W5/W6 report_power); random INT8 data toggles more
wire               inter-PE operand wires: 16 bits per PE per cycle over one PE pitch, 0.2 fF/um, toggle rate 0.25
sram_model         E_64b(C) = e0 + e1*sqrt(C/KB), least-squares fit to Horowitz 45 nm 8KB/32KB/1MB reads
sram_scaling       45 nm / 0.9 V -> 130 nm / VDD: E x (130/45) x (VDD/0.9)^2 (wire/bitline cap ~ feature size)
sram_buffers       A and B panel buffers 2 x n x K bytes each (double-buffered), C buffer 2 x n^2 x 4 B
sram_area          2.0 um^2 per 6T bit-cell (130 nm class), 60 % array efficiency (periphery)
dram               250 pJ/byte (Horowitz 64-bit DRAM access ~2 nJ), not scaled with the logic node
bandwidth          off-chip bandwidth 4 GB/s (e.g. 32-bit LPDDR-class interface at 1 GT/s)
vdd_scaling        alpha-power law delay ~ V/(V-Vt)^alpha fitted to the W3 SKY130 nfet; E_dyn ~ V^2; leakage current ~ 10^(DIBL*(V-V0)/SS)
dvfs               the array is clocked at the post-route critical-path period, scaled with VDD
package            theta_JA 40 C/W, T_amb 45 C, Tj_max 105 C, C4 bumps at 150 um pitch, 0.1 A/bump (EM)
nanosheet_whatif   same netlist re-targeted to the W2 nanosheet: f ~ Ion/(Cgg V), E_dyn ~ Cgg V^2, E_leak/E_dyn ~ Ioff/Ion (same logic depth and activity)
```

## Step 1 — calibrate one PE

`dtco.calibrate()` combines two earlier labs:

- **Week 5**: `synth.flow(mac8, clock 10 ns, abc "delay")` (the same ABC script the Week 6 flow
  uses). The OpenSTA power report is split into internal, switching and leakage; the result is
  cached in `runs/week07/synth_delay_10ns/cal.json`.
- **Week 6**: the `metrics.json` whose knobs (clock, utilization) match best. From it come the
  post-route power (→ energy per cycle), the cell area (→ PE tile area at 70 % utilization) and the
  achieved critical path, `clock − WNS`.

```bash
python - <<'EOF'
import sys; sys.path.insert(0, "labs/week07")
import dtco
cal = dtco.calibrate(clock_ns=10.0)
print(cal.source)
print(f"tile {cal.area_um2:.0f} um^2, E_dyn {cal.e_dyn_pj:.2f} pJ/cycle, leak {cal.leak_mw*1e6:.2f} nW, "
      f"period {cal.period_ns:.3f} ns -> {cal.fmax_mhz:.1f} MHz")
print("pre-route:", cal.synth["area_um2"], "um^2,", round(cal.synth["e_dyn_pj"], 2), "pJ/cycle")
EOF
```

Observed:

```text
W5 synth (synth.flow (W5 API)) + W6 post-route (base, clock 10 ns)
tile 6451 um^2, E_dyn 10.40 pJ/cycle, leak 1.82 nW, period 9.737 ns -> 102.7 MHz
pre-route: 4534.3488 um^2, 5.89 pJ/cycle
```

!!! success "Checkpoint 1"
    - Post-route energy per cycle is **1.77×** the synthesis estimate (10.40 vs 5.89 pJ): clock
      tree, extracted wire capacitance and repair buffers. Calibrating a system model on
      synthesis numbers would be optimistic by that factor.
    - The PE is run at its post-route critical path, 9.74 ns (102.7 MHz), not at the Week 5
      estimate of 7.44 ns: the Week 6 flow had no reason to beat a 10 ns constraint.
    - Leakage (1.8 nW) is negligible at 1.8 V in this technology.

## Step 2 — the array model

The core of the lab is one function. Read it: every line is one equation from the lecture.

```python
--8<-- "labs/week07/dtco.py:array_metrics"
```

```bash
python - <<'EOF'
import sys; sys.path.insert(0, "labs/week07")
import dtco
cal, dev = dtco.calibrate(10.0), dtco.sky130_device()
for n in (4, 8, 16, 32):
    m = dtco.array_metrics(cal, n, dev=dev)
    print(n, round(m["gops"], 1), round(m["e_mac_chip_pj"], 2), round(m["tops_w_sys"], 3), m["mem_bound"])
EOF
```

You should see GOPS 3.2 / 12.8 / 49.7 / 113.8 and only the 32×32 array memory-bound
(`True`). The full lab (Step 4) prints the complete table.

!!! question "Before you go on"
    Why does the PE energy per MAC (`pe_dyn`) *increase* from 10.52 pJ at $N$=4 to 11.66 pJ at
    $N$=32 even though the PE is identical? (Hint: `utilization()`.)

## Step 3 — the device thread: VDD scaling and nanosheet knobs

### 3a. Alpha-power fits

```python
--8<-- "labs/week07/dtco.py:vdd"
```

`sky130_device()` fits $I_D = K(V_G-V_t)^\alpha$ to the Week 3 SKY130 nfet curve
($V_D$ = 1.8 V, $V_G \ge 0.9$ V). `spice_fo4_vs_vdd()` then runs **one** ngspice deck (one
SKY130 library load, `alterparam` + `reset` per supply) that measures the FO4 delay of `inv_1`
and the supply energy per cycle at 1.2, 1.4, 1.6, 1.8 and 1.95 V, and the same law is fitted to
those delays. When the SPICE data exist, the circuit-level fit is used for the array.

```text
[spice] FO4 inv_1 (ngspice, 98.7 s; cached after the first run): 1.20 V: 240.0 ps / 32.6 fJ, 1.40 V: 135.5 ps / 45.6 fJ, 1.60 V: 95.6 ps / 60.9 fJ, 1.80 V: 75.3 ps / 79.3 fJ, 1.95 V: 65.8 ps / 96.0 fJ
[dev] device-level alpha-power fit (W3 nfet Id, Vg >= 0.9 V): Vt = 0.763 V, alpha = 1.173, rms err 0.7 %; SS 90.7 mV/dec, DIBL 49.6 mV/V
[dev] circuit-level fit (ngspice FO4 vs VDD): Vt = 0.904 V, alpha = 1.413, rms err 0.2 %  <- used for VDD scaling
[dev]   VDD 1.20: FO4 delay ratio spice 3.189 | device fit 1.839 | circuit fit 3.185;  energy ratio spice 0.412 vs V^2 0.444
[dev]   VDD 1.40: FO4 delay ratio spice 1.800 | device fit 1.378 | circuit fit 1.793;  energy ratio spice 0.575 vs V^2 0.605
[dev]   VDD 1.60: FO4 delay ratio spice 1.270 | device fit 1.143 | circuit fit 1.270;  energy ratio spice 0.768 vs V^2 0.790
[dev]   VDD 1.80: FO4 delay ratio spice 1.000 | device fit 1.000 | circuit fit 1.000;  energy ratio spice 1.000 vs V^2 1.000
[dev]   VDD 1.95: FO4 delay ratio spice 0.874 | device fit 0.924 | circuit fit 0.871;  energy ratio spice 1.210 vs V^2 1.174
```

!!! success "Checkpoint 2"
    - The nfet-only fit is excellent on its own data (0.7 % rms) yet predicts a 1.84× slowdown at
      1.2 V where SPICE gives 3.19×. The inverter also has a pFET (weaker, larger $|V_t|$), its
      input slew degrades with $V_{DD}$, and its transistors do not sit at $V_{DS}=V_{DD}$.
    - The extracted Vt of the device fit (0.763 V) is close to the max-gm Vt that Lab 3 reported
      for the same device (0.756 V), not to the constant-current Vt (0.517 V). Know which Vt a
      formula wants.
    - Energy per cycle follows $V^2$ to within 8 % (the deviation is short-circuit current and
      voltage-dependent junction capacitance).
    - EDP check: $3V_t/(3-\alpha) = 3(0.904)/(3-1.413) = 1.71$ V; the array model's minimum EDP is
      at 1.70 V (next step).

![VDD sweep](../assets/week07/vdd_sweep.png)

### 3b. Nanosheet what-if

`nanosheet_fom()` builds the Week 2 compact nanosheet (`labs/week02/device.py`, ≈ 3 s each) for
a given sheet thickness and gate work function, and `nanosheet_ratio()` turns its $I_\text{on}$,
$I_\text{off}$ and $C_{gg}$ into three multipliers for the array:

```python
--8<-- "labs/week07/dtco.py:nsratio"
```

Observed (relative to $t_{Si}$ = 5 nm, $\phi_m$ = 4.50 eV, 16×16 array):

```text
[ns] nominal nanosheet (t_si 5 nm, phi_m 4.50 eV, 0.7 V): Ion 610 uA/um, Ioff 1.02e-10 A/um, Cgg 0.578 fF/um, tau = CV/I 0.663 ps
[ns] alpha-power fit of the nanosheet Id(Vg, Vd=0.7): Vt 0.333 V, alpha 1.23 (rms 0.8 %)
[ns] t_si  4.0 nm: Vt_sat 0.228 V, Ion  541 uA/um, Ioff 1.89e-11, Cgg 0.579 -> GOPS x0.885, TOPS/W(PE) x0.998, leak share 0.0 %
[ns] t_si  5.0 nm: Vt_sat 0.186 V, Ion  610 uA/um, Ioff 1.02e-10, Cgg 0.578 -> GOPS x1.000, TOPS/W(PE) x1.000, leak share 0.0 %
[ns] t_si  6.0 nm: Vt_sat 0.143 V, Ion  675 uA/um, Ioff 5.74e-10, Cgg 0.573 -> GOPS x1.117, TOPS/W(PE) x1.009, leak share 0.0 %
[ns] t_si  8.0 nm: Vt_sat 0.047 V, Ion  817 uA/um, Ioff 2.02e-08, Cgg 0.565 -> GOPS x1.213, TOPS/W(PE) x1.011, leak share 1.2 %
[ns] phi_m 4.40 eV: Vt_sat 0.086 V, Ion  814 uA/um, Ioff 4.09e-09 -> GOPS x1.213, TOPS/W(PE) x0.966, leak share 0.2 %
[ns] phi_m 4.45 eV: Vt_sat 0.136 V, Ion  711 uA/um, Ioff 6.44e-10 -> GOPS x1.145, TOPS/W(PE) x0.982, leak share 0.0 %
[ns] phi_m 4.50 eV: Vt_sat 0.186 V, Ion  610 uA/um, Ioff 1.02e-10 -> GOPS x1.000, TOPS/W(PE) x1.000, leak share 0.0 %
[ns] phi_m 4.55 eV: Vt_sat 0.236 V, Ion  511 uA/um, Ioff 1.60e-11 -> GOPS x0.857, TOPS/W(PE) x1.023, leak share 0.0 %
[ns] phi_m 4.60 eV: Vt_sat 0.286 V, Ion  414 uA/um, Ioff 2.52e-12 -> GOPS x0.716, TOPS/W(PE) x1.056, leak share 0.0 %
```

![nanosheet sensitivity](../assets/week07/nanosheet_sensitivity.png)

!!! note "What this what-if is, and is not"
    It keeps the `mac8` netlist, its logic depth and its activity and swaps the transistor. It does
    **not** re-characterize cells in the nanosheet technology, model its wires, or change area. The
    leakage share is calibrated on SKY130 (OpenSTA leakage/dynamic = $1.7\times10^{-6}$) and
    transferred with $I_\text{off}/I_\text{on}$. The ratios are meaningful; absolute nanosheet
    GOPS would need a nanosheet cell library (a good capstone).

## Step 4 — the whole part (a)

```bash
python labs/week07/dtco.py          # add --no-spice to skip the ngspice check
```

Observed (abridged; runtime 3–4 min on a loaded 16-thread machine, most of it the nine
nanosheet builds; the ngspice deck adds ≈ 100 s on the first run only):

```text
[cal] W5 synth (synth.flow (W5 API)) + W6 post-route (base, clock 10 ns); synth point reused
[cal] PE: tile area 6451 um^2 (cells/0.7), E_dyn 10.40 pJ/cycle, leak 1.8 nW, critical period 9.74 ns -> 102.7 MHz
[mem] SRAM fit (45 nm): E64 = 1.96 + 3.07 sqrt(C/KB) pJ -> sky130 @1.8 V: 8 KB 15.4 pJ/B, 64 KB 38.3 pJ/B; DRAM 250 pJ/B
  N  f MHz  util peakGOPS    GOPS    AI bound pJ/MAC pe   sram   dram TOPS/W pe   chip    sys    mm2 SRAM KB      mW  W/cm2
  4  102.7 0.988      3.3     3.2   3.9  comp     10.52  11.75  127.0     0.190  0.089  0.013   0.33     8.1    36.5  11.23
  8  102.7 0.973     13.1    12.8   7.8  comp     10.68   7.77   64.5     0.187  0.107  0.024   0.86    16.5   119.4  13.83
 16  102.7 0.945     52.6    49.7  15.1  comp     11.01   5.28   33.2     0.182  0.121  0.040   2.58    34.0   409.7  15.88
 32  102.7 0.892    210.3   113.8  28.4   mem     11.66   3.73   17.6     0.172  0.128  0.060   8.57    72.0   887.0  10.35
[pkg] N= 4: Tj 46.5 C (TDP limit 1.50 W), I 20 mA, bumps needed 2 / available 14, IR est 1.49 mV
[pkg] N= 8: Tj 49.8 C (TDP limit 1.50 W), I 66 mA, bumps needed 2 / available 38, IR est 1.83 mV
[pkg] N=16: Tj 61.4 C (TDP limit 1.50 W), I 228 mA, bumps needed 6 / available 114, IR est 2.1 mV
[pkg] N=32: Tj 80.5 C (TDP limit 1.50 W), I 493 mA, bumps needed 10 / available 380, IR est 1.37 mV
[vdd] N=16: f 32.2 MHz @1.20 V ... 118.0 MHz @1.95 V; E/MAC(chip) 7.33 .. 19.36 pJ; min EDP at 1.70 V; min energy at 1.20 V
[sens] N=32, +-20 % one-at-a-time -> system TOPS/W: off-chip bandwidth -0.0/+0.0 % (GOPS -20.0/+20.0 %); DRAM energy/byte +11.9/-9.6 % (GOPS +0.0/+0.0 %); PE energy/cycle +7.6/-6.6 % (GOPS +0.0/+0.0 %); SRAM energy +2.3/-2.2 % (GOPS +0.0/+0.0 %); wire cap/um +0.1/-0.1 % (GOPS +0.0/+0.0 %); PE area +0.1/-0.1 % (GOPS +0.0/+0.0 %); PE critical path +0.0/+0.0 % (GOPS +0.0/+0.0 %)
[pareto] GOPS vs system TOPS/W front: N=32@1.2V (58.9, 0.082), N=32@1.3V (82.0, 0.078), N=32@1.4V (104.6, 0.074), N=32@1.5V (113.8, 0.070)
[done] runs/week07/dtco.json, runs/week07/array.csv, 16 figure files
[check] PASS: metrics finite and peak throughput grows with N
```

The columns are: clock, utilization, peak and achieved GOPS, arithmetic intensity (ops per
DRAM byte), compute- or memory-bound, energy per MAC of the PE, SRAM and DRAM, TOPS/W for three
scopes (PE only; chip = PE + wires + SRAM; system = chip + DRAM), area, total SRAM, chip power and
power density.

![array scaling](../assets/week07/array_scaling.png)

![energy breakdown](../assets/week07/energy_breakdown.png)

![roofline](../assets/week07/roofline.png)

!!! success "Checkpoint 3 — interpret"
    - **Data movement dominates.** At $N$=4 SRAM (11.8 pJ) already exceeds the PE (10.5 pJ), and
      DRAM (127 pJ) is 85 % of the total. Both memory terms fall as $1/N$; at $N$=32 DRAM is still
      53 % of system energy.
    - **Roofline.** Only the 32×32 array is memory-bound: its arithmetic intensity (28.4 ops/B) is
      below the ridge (210.3/4 = 52.6 ops/B), so it achieves 113.8 of 210.3 GOPS.
    - **Tornado.** For $N$=32, TOPS/W responds to DRAM energy and PE energy; GOPS only to
      bandwidth. A faster PE (shorter critical path) buys nothing here.
    - **Pareto.** All front points are 32×32 arrays; along the front $V_{DD}$ trades throughput
      for efficiency, and above 1.5 V the array is memory-bound, so a higher supply only costs
      energy.
    - **Package.** All four arrays are within a 1.5 W, 40 °C/W envelope; the 32×32 one reaches
      $T_j$ ≈ 80 °C. IR drop is not a concern in SKY130 at these currents.

![tornado](../assets/week07/tornado.png)

![pareto](../assets/week07/pareto.png)

![SRAM energy](../assets/week07/sram_energy.png)

## Step 5 — the midterm mini-flow (part b)

```bash
python labs/week07/midterm_flow.py --help
python labs/week07/midterm_flow.py                     # fast mode, nominal knobs
```

Each stage reuses existing outputs (fast mode, the default) and only computes what is cheap:

| Stage | Fast mode | `--rerun` |
|---|---|---|
| w1 DFT | reads `runs/week01/si_params.json` | `si_dft.py --fast --out runs/week07/midterm/w1` (smoke-test k-mesh) |
| w2 device | compact nanosheet at the knob values (≈ 3–20 s); checks the nominal against `runs/week02/idvg.json` | same |
| w3 compact + cells | VS fit of the w2 Id–Vg (≈ 3 s); reuses `runs/week03/cells.json`, `char.json` | re-runs `cells.py` and `characterize.py` (ngspice, minutes) |
| w4 verification | reads `runs/week04/summary.json` | `labs/week04/run_lab.py --quick` |
| w5 synth + STA | `synth.flow()` at `--clock-ns`, cached | forces a new synthesis |
| w6 P&R | the Week 6 `metrics.json` with matching knobs; if none matches, the nearest run is used and the status says so | `run_flow()` at `--clock-ns`, `--core-util` (≈ 6–8 min) |
| w7 DTCO | `dtco.calibrate()` + `array_metrics()` + `package_check()` + nanosheet what-if | same |

!!! warning "Re-running w3 or w4"
    `--rerun w3` and `--rerun w4` call the Week 3 and Week 4 lab scripts, which also refresh those
    weeks' figures in `docs/assets/`. Do it in your own fork, not on a shared checkout.

Observed (fast mode, 27.5 s):

```text
[w1] reused (4.2 s)
[w2] computed (compact model, 19.0 s) (19.1 s)
[w3] VS fit computed (3.0 s); SKY130 cells reused (3.4 s)
[w4] reused (0.1 s)
[w5] reused (0.1 s)
[w6] reused (0.3 s)
[w7] computed (0.4 s)

Per-layer summary
  W1 DFT      m_t 0.187 m0, Eg(DFT) 0.432 eV (corrected 1.12 eV)
  W2 device   t_si 5 nm: Vt 0.186 V, SS 62.3 mV/dec, Ion 6.103e-04 A/um, Ioff 1.02e-10 A/um, CV/I 0.663 ps
  W3 compact  VS fit rms 0.092 dec, Ion err +2.2 %; sky130 FO4 75.3 ps
  W4 verify   TB PASS (2207 checks), formal {'p1_clr': 'PROVEN', 'p2_fwd': 'PROVEN', 'p3_hold': 'PROVEN', 'p4_acc': 'PROVEN', 'p5_rst': 'PROVEN'}
  W5 synth    4534 um^2, WNS +0.000 ns @ 10 ns, 5.89 pJ/cycle
  W6 PnR      die 15318 um^2, WNS +0.263 ns, 1.04 mW, DRC 0, LVS True
  W7 DTCO     N=16 @ 1.80 V: 102.7 MHz, 49.7 GOPS, 16.50 pJ/MAC chip (49.7 with DRAM), 0.121 TOPS/W chip, 15.9 W/cm^2
  W7 what-if  nanosheet re-target vs nominal: GOPS x1.000, TOPS/W(PE) x1.000, leakage share 0.01 %

[midterm] wrote runs/week07/results.json in 27.5 s: OK
```

!!! success "Checkpoint 4"
    - `runs/week07/results.json` has one block per layer (`W1` … `W7`), each with `ok`, `status`
      (reused / computed / re-run / nearest) and the key numbers with units in the key names.
    - The W2 block contains `w2_lab_check.match: true`: the compact model rebuilt here reproduces
      Lab 2's $I_\text{on}$ to better than 2 %.
    - The W5 WNS is reported as 0.000 because Week 5 clips WNS at zero when timing is met; the
      signed slack is in `runs/week07/synth_delay_10ns/cal.json`.
    - The W1 band gap is the raw LDA value (0.43 eV); the device layers use the scissor-corrected
      1.12 eV. Your midterm report must discuss this (rubric item 1).

## Step 6 — change two knobs and propagate them

```bash
python labs/week07/midterm_flow.py --vdd 1.5 --tsi-nm 4 \
       --out runs/week07/results_knobs.json --diff runs/week07/results.json
```

Observed (39.5 s; the w2 stage builds two nanosheets, the knob device and the nominal reference):

```text
Knob propagation vs runs/week07/results.json (knobs there: {'tsi_nm': 5.0, 'phi_m': 4.5, 'mt': None, 'clock_ns': 10.0, 'core_util': 0.4, 'vdd': 1.8, 'array_n': 16})
layer metric                               baseline     this run    change
W2    vt_sat_V                               0.1864       0.2277    +22.2%
W2    ion_A_per_um                        0.0006103     0.000541    -11.3%
W2    ioff_A_per_um                       1.015e-10     1.89e-11    -81.4%
W2    tau_ps                                 0.6634       0.7495    +13.0%
W3    vs_rms_log_sub_dec                    0.09206       0.1066    +15.8%
W5    area_um2                                 4534         4534     +0.0%
W5    wns_ns                                      0            0       n/a
W5    e_dyn_pj                                5.892        5.892     +0.0%
W6    wns_ns                                 0.2634       0.2634     +0.0%
W6    power_mw                                 1.04         1.04     +0.0%
W6    die_area_um2                        1.532e+04    1.532e+04     +0.0%
W7    f_mhz                                   102.7        69.29    -32.5%
W7    gops                                    49.67        33.51    -32.5%
W7    e_mac_chip_pj                            16.5        11.46    -30.6%
W7    e_mac_sys_pj                             49.7        44.66    -10.1%
W7    tops_w_chip                            0.1212       0.1746    +44.0%
W7    tops_w_sys                            0.04024      0.04478    +11.3%
W7    power_density_w_cm2                     15.88         7.44    -53.1%
W7    nanosheet_whatif.gops_rel                   1       0.8851    -11.5%
W7    nanosheet_whatif.tops_w_pe_rel              1       0.9984     -0.2%
```

Read the table from top to bottom:

1. **$t_{Si}$ 5 → 4 nm (device layer).** Stronger confinement raises $V_t$ by 41 mV, which
   lowers $I_\text{on}$ by 11 % and $I_\text{off}$ by 5.4×. $C_{gg}$ hardly changes, so
   $\tau=C_{gg}V/I_\text{on}$ grows 13 %, and the re-targeted array loses 11.5 % of its
   throughput at essentially unchanged energy per operation. The VS compact model fits the
   thinner device slightly worse (0.107 vs 0.092 decades rms).
2. **$V_{DD}$ 1.8 → 1.5 V (system layer, SKY130).** The circuit-level alpha-power law predicts
   a 1.48× longer period (−32.5 % clock and GOPS); energy per MAC on chip falls as $V^2$
   (−30.6 %), so chip TOPS/W rises 44 %. *System* TOPS/W rises only 11 % because DRAM energy
   (250 pJ/B, an off-chip interface) does not scale with the core supply: Amdahl's law for
   energy.
3. The digital layers (W5, W6) do not move: neither knob enters there. A `--clock-ns` or
   `--core-util` knob would (next step).

!!! tip "Knobs that enter at W5/W6"
    `--clock-ns 8 --core-util 0.5` changes the synthesis target and the floorplan. In fast mode the
    W6 stage then uses the *nearest* existing P&R run and says so in its status; add
    `--rerun w6` to run OpenROAD for the exact knobs (≈ 6–8 min).

Observed with a full re-run of w1, w5 and w6 at 8 ns / 0.50 utilization:

```bash
python labs/week07/midterm_flow.py --clock-ns 8 --core-util 0.5 --rerun w1,w5,w6 \
       --out runs/week07/results_rerun_clk8.json --diff runs/week07/results.json
```

Observed (33 min on a heavily shared machine: the `--fast` DFT took 950 s instead of the
≈ 1–5 min it needs on an idle laptop, and OpenROAD 962 s):

```text
[w1] re-run (--fast, 950.3 s) (955.3 s)
[w2] computed (compact model, 18.0 s) (32.4 s)
[w3] VS fit computed (6.4 s); SKY130 cells reused (6.7 s)
[w4] reused (0.7 s)
[w5] computed (19.1 s)
[w6] re-run (run_flow, 962.41 s) (968.3 s)
[w7] computed (2.8 s)

Per-layer summary
  W1 DFT      m_t 0.180 m0, Eg(DFT) 0.237 eV (corrected 1.12 eV)
  W2 device   t_si 5 nm: Vt 0.188 V, SS 62.3 mV/dec, Ion 6.135e-04 A/um, Ioff 9.69e-11 A/um, CV/I 0.659 ps
  W5 synth    4534 um^2, WNS +0.000 ns @ 8 ns, 5.89 pJ/cycle
  W6 PnR      die 12822 um^2, WNS -0.378 ns, 1.33 mW, DRC 0, LVS True
  W7 DTCO     N=16 @ 1.80 V: 119.4 MHz, 57.7 GOPS, 16.75 pJ/MAC chip (50.0 with DRAM), 0.119 TOPS/W chip, 18.7 W/cm^2

layer metric                               baseline     this run    change
W2    vt_sat_V                               0.1864       0.1877     +0.7%
W2    ion_A_per_um                        0.0006103    0.0006135     +0.5%
W2    ioff_A_per_um                       1.015e-10    9.689e-11     -4.6%
W6    wns_ns                                 0.2634      -0.3775   -243.3%
W6    power_mw                                 1.04         1.33    +27.9%
W6    die_area_um2                        1.532e+04    1.282e+04    -16.3%
W7    f_mhz                                   102.7        119.4    +16.2%
W7    gops                                    49.67        57.73    +16.2%
W7    e_mac_chip_pj                            16.5        16.75     +1.5%
W7    tops_w_chip                            0.1212       0.1194     -1.5%
W7    power_density_w_cm2                     15.88        18.67    +17.5%
```

!!! success "Checkpoint 5 — what the re-run teaches"
    - **W1.** The smoke-test DFT (2×2×2 k-mesh) gives a raw LDA gap of 0.237 eV instead of 0.432 eV
      and $m_t$ = 0.180 instead of 0.187. Because the device layer uses the scissor-corrected gap and
      only $m_t$ enters the transport, the device moves by < 1 % (Vt +1.3 mV, Ion +0.5 %): a coarse
      DFT run is good enough for this particular chain, but not for the band gap itself.
    - **W5.** At an 8 ns target the `delay` script returns the same 4,534 µm² netlist; energy per
      cycle is unchanged (power scales exactly with frequency at fixed activity).
    - **W6.** Post-route the 8 ns clock is **missed** by 0.378 ns. The model does not pretend
      otherwise: it runs the array at the achieved period, 8.378 ns (119.4 MHz), still 16 % faster
      than the 10 ns implementation, for 1.5 % more energy per MAC (more buffering and a denser
      clock tree at 0.50 utilization).

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `[cal] W5 synth only (...); pre-route` | no Week 6 `metrics.json` with `ok: true`. Run Lab 6 (or `--rerun w6`). The model then uses synthesis energy (≈ 1.8× optimistic). |
| `source: fallback constants` | neither yosys/sta nor `runs/week05/summary.json` were found; numbers are the course's reference values, not yours. |
| `[spice] ngspice not available: skipped` | the VDD scaling falls back to the device-level fit (underestimates low-voltage slowdown, see Step 3a). |
| `ValueError: VDD ... too close to Vt` | the alpha-power law is not valid near threshold; stay at $V_{DD} \ge 1.2$ V in SKY130. |
| W6 status `NEAREST run used` | no P&R run matches your `--clock-ns`/`--core-util`; pass `--rerun w6`. |
| w2 stage slow (20 s+) | the Poisson–Schrödinger table is rebuilt per device; machine is loaded. Normal. |
| `run_flow failed at gpl` | utilization too high for the placement density; the flow uses `place_density = max(0.60, util + 0.15)`. Lower `--core-util`. |

!!! tip "Commercial-tool variant"
    The calibration inputs can come from Genus/Innovus/Voltus (post-route power with a VCD,
    `report_power`), and CACTI or a foundry memory compiler can replace the √C SRAM model. See
    [Commercial tools](../commercial-tools.md).

## Exercises (graded)

1. **(25 %) Real activity.** Replace OpenSTA's default activity with a VCD from the Week 4
   testbench driven by random INT8 operands (`read_vcd` in OpenSTA on the Week 6 netlist), and
   recalibrate `e_dyn_pj`. By how much do energy per MAC and chip TOPS/W change for $N$=16? Which
   conclusions of Checkpoint 3 survive?
2. **(25 %) Fix the memory wall.** For $N$=32 at 4 GB/s, (a) find the off-chip bandwidth at which
   the array becomes compute-bound, and (b) alternatively, modify `arithmetic_intensity()` to use
   an output tile of $t\cdot n$ (several passes per DRAM fetch, more SRAM). Find the smallest $t$
   that makes the array compute-bound and report the SRAM area and energy cost. Which option has
   the better system TOPS/W?
3. **(25 %) Weight-stationary.** Add a `dataflow="ws"` option to `array_metrics()` for a
   batch-$B$ inference GEMM (weights loaded once per tile, activations streamed). Derive its
   utilization and SRAM traffic per MAC, and compare OS and WS for $B$ = 1 and $B$ = 256.
4. **(25 %) Pipelined PE.** Using your Week 5 exercise (`mac8_pipe`), calibrate a pipelined PE
   (`calibrate()` on its synthesis + a Week 6 run) and plot the new Pareto front. Does the
   front still consist only of 32×32 arrays?
