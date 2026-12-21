# Lab 2: Nanosheet Electrostatics, DEVSIM TCAD, and a GAA Compact-Physics Model

| | |
|---|---|
| **Goal** | (a) Write and use a self-consistent 1-D Poisson–Schrödinger solver for a nanosheet cross-section. (b) Run a real TCAD engine (DEVSIM) on a pn diode and a MOS capacitor and check it against theory. (c) Build Id–Vg, Id–Vd and Cgg–Vg curves of a GAA nanosheet n-FET from a quasi-2-D compact-physics model. Extract $V_t$, SS, DIBL, $I_{on}/I_{off}$, sweep $D_{it}$, and estimate $\sigma_{V_t}$ by Monte Carlo. |
| **Prerequisites** | [Setup](../setup.md) done (Python env with numpy/scipy/matplotlib and `devsim`). [Lecture 2](../lectures/week02.md). Lab 1 is optional: if `runs/week01/si_params.json` exists, its DFT masses are used automatically. |
| **Time** | 3 h including exercises. The automated run takes **about 1 min** on a quiet machine (61–67 s on the reference machine, 4 threads). The run below took 90 s on the shared machine at a load average of about 6, and 187 s at about 9. |
| **Code** | [`labs/week02/`](https://github.com/dukehintsa/agentic-chip-design/tree/main/labs/week02) |
| **Outputs** | `runs/week02/`: `idvg.csv`, `idvg.json`, `cgg.csv`, `idvd.csv`, `ps1d_sweep.csv`, `vt_vs_tsi.csv`, `devsim_*.csv`, `summary.json`, figures (also copied to `docs/assets/week02/`) |

!!! note "Offline by design, and honest about fidelity"
    Nothing here touches the network or an LLM. The three parts deliberately span three fidelities:

    - **(b) DEVSIM** is a real finite-volume TCAD engine solving the coupled Poisson and continuity PDEs,
      with a minimal physics deck (constant mobility, SRH, Boltzmann statistics).
    - **(a) Poisson–Schrödinger** is a teaching solver: exact within hard-wall, parabolic-band,
      electrons-only assumptions.
    - **(c) the nanosheet model** is a *quasi-2-D compact-physics model*. It uses 2-D Laplace electrostatics,
      charge from (a), and top-of-barrier transport. **It is not Sentaurus.** The Week 3 compact-model fit
      uses its output as "measured" data. For a real 2-D TCAD deck of a MOSFET, see the commercial variant
      below.

## 0. Run everything once

```bash
source setup/acd_env.sh
bash labs/week02/run_all.sh
```

Expected tail of the output (reference run):

```text
[check] PASS  SS in [58, 90] mV/dec
[check] PASS  DIBL in [5, 150] mV/V
[check] PASS  Ion/Ioff > 1e4
[check] PASS  idvg.csv written
[check] PASS  cgg.csv written
[w2] all outputs in .../runs/week02  (total 89.8 s)
```

The script exits non-zero if any check fails. The steps below walk through each part.

## Part (a): 1-D Poisson–Schrödinger for a nanosheet

### Step 1: The structure and where the parameters come from

The cross-section, perpendicular to the sheet and through both gates, is

```text
gate | 1.5 nm HfO2 (eps 20) | 0.6 nm SiO2 | Si sheet t_si = 5 nm | 0.6 nm SiO2 | 1.5 nm HfO2 | gate
```

EOT $= 0.6 + 1.5\times 3.9/20 = 0.89$ nm, so $C_{ox} = 3.87$ µF/cm² per gate. The work function is
4.50 eV (TiN-like), the channel is undoped ($N_A = 10^{15}$ cm⁻³), and $T = 300$ K.

`ps1d.load_si_params()` reads Week 1's JSON if it exists:

```text
[a] Si parameters from: Week 1 DFT (si_params.json)  (m_l=0.921, m_t=0.187, eps=11.7)
```

If you skipped Lab 1, you will see `textbook defaults` (0.916 / 0.191) instead. The results change by
less than 1 %, which is itself a useful sanity check of the DFT masses.

### Step 2: Read the solver

The solver is short enough to read in full. Two pieces matter. `density()` solves the Schrödinger
equation for both (100) valley ladders and fills the subbands with 2-D Fermi–Dirac statistics. `solve()`
is the predictor–corrector outer loop.

```python
--8<-- "labs/week02/ps1d.py:solve"
```

Things to notice:

- `valleys()` returns `(2, m_l, m_t)` and `(4, m_t, sqrt(m_l m_t))`: degeneracy, quantization mass,
  in-plane DOS mass.
- The sheet density of each subband is $g_v\,\frac{m_d kT}{\pi\hbar^2}\ln(1+e^{(E_F-E_i)/kT})$.
- The inner Newton loop solves a *nonlinear* Poisson equation in which the density responds
  exponentially to potential changes. That is the Trellakis predictor. Without it, plain
  Schrödinger ↔ Poisson alternation oscillates at high gate voltage.

### Step 3: Run part (a) only and inspect

```bash
cd labs/week02
python -c "
import numpy as np, ps1d
st = ps1d.Stack()
r = ps1d.PoissonSchroedinger(st).solve(0.8)
print('Ns = %.3e cm^-2, centroid = %.2f nm, outer iterations = %d' % (r['ns_cm2'], r['centroid_nm'], r['outer_iters']))
print('unprimed subbands - EF [meV]:', np.round(1e3*r['E_unprimed'][:3], 1))
print('primed   subbands - EF [meV]:', np.round(1e3*r['E_primed'][:2], 1))
"
```

Reference output:

```text
Ns = 1.034e+13 cm^-2, centroid = 1.52 nm, outer iterations = 11
unprimed subbands - EF [meV]: [-22.8   7.4  89.5]
primed   subbands - EF [meV]: [ 44.2 265.8]
```

Checkpoint: the lowest unprimed subband lies about 23 meV *below* $E_F$ (strong inversion), and the
lowest primed subband lies 44 meV above it. Most electrons are therefore in the two unprimed valleys:



![Poisson-Schroedinger band diagram and density](../assets/week02/ps1d_band_density.png)

The classical density (dashed) peaks at the Si/oxide interface. The quantum density is zero there (hard
wall) and peaks about 1.3 nm inside. The resulting capacitance penalty shows up directly in the C–V:

![Ns and C vs Vg](../assets/week02/ps1d_ns_cv.png)

Reference numbers:

```text
[a] stack: t_si=5.0 nm, IL 0.6 nm SiO2 + 1.5 nm HfO2 -> EOT = 0.892 nm, Cox/gate = 3.87 uF/cm^2
[a] Vg=0.8 V: Ns(QM) = 1.034e+13 cm^-2, Ns(classical) = 1.475e+13 cm^-2; centroid QM 1.52 nm vs classical 0.68 nm; C_QM/Cox = 0.642
```

The inversion capacitance is only about 64 % of $C_{ox}$. The quantum-mechanical charge centroid and the
finite 2-D density of states (quantum capacitance) each add a series capacitance.

### Step 4: Threshold shift vs sheet thickness

`vt_vs_thickness()` runs quantum and classical sweeps for $t_{Si}$ = 3–10 nm. It defines $V_t$ by a
constant-charge criterion, $N_s = 10^{11}$ cm⁻².

```text
[a] t_si =  3.0 nm: Vt(QM) = 0.403 V, Vt(cl) = 0.339 V, dVt =  63.3 mV, E1 = 45.4 meV
[a] t_si =  4.0 nm: Vt(QM) = 0.380 V, Vt(cl) = 0.332 V, dVt =  47.7 mV, E1 = 25.5 meV
[a] t_si =  5.0 nm: Vt(QM) = 0.363 V, Vt(cl) = 0.326 V, dVt =  36.9 mV, E1 = 16.3 meV
[a] t_si =  6.0 nm: Vt(QM) = 0.350 V, Vt(cl) = 0.322 V, dVt =  28.5 mV, E1 = 11.4 meV
[a] t_si =  8.0 nm: Vt(QM) = 0.333 V, Vt(cl) = 0.314 V, dVt =  18.8 mV, E1 = 6.4 meV
[a] t_si = 10.0 nm: Vt(QM) = 0.323 V, Vt(cl) = 0.309 V, dVt =  14.1 mV, E1 = 4.1 meV
```

![Vt shift vs thickness](../assets/week02/vt_vs_tsi.png)

Checkpoint: the solver's confinement energy `E1` equals the hard-wall formula
$\hbar^2\pi^2/(2m_lt^2)$ to within 0.1 % (column `E1_hardwall_eV` in `vt_vs_tsi.csv`). This is a
built-in verification of the Schrödinger discretization. $\Delta V_t$ is larger than $E_1/q$ because the
quantum 2-D DOS (about $10^{13}$ cm⁻² eV⁻¹ per valley ladder) is smaller than the classical 3-D DOS
integrated over the sheet.

## Part (b): DEVSIM, a real TCAD engine

### Step 5: pn diode I–V

`devsim_tcad.pn_diode()` builds a 2 µm 1-D abrupt junction ($N_A = N_D = 10^{17}$ cm⁻³) on a mesh that
is refined to 0.5 nm at the junction. It then solves (1) Poisson with equilibrium carriers for an initial
guess, then (2) the full coupled Poisson + electron + hole continuity system with Scharfetter–Gummel
fluxes and SRH ($\tau = 100$ ns), and finally ramps the anode bias.

```bash
python labs/week02/devsim_tcad.py --out /tmp/devsim_check
```
```text
[devsim] pn diode Na=Nd=1e17: J(0.6 V) = 3.020e-01 A/cm^2 (ideal Shockley 2.985e-01), ideality n = 1.034
[devsim] MOS-C (QS) Na=3e17, tox=2 nm: Cox = 1.727 uF/cm^2, C(-2V)/Cox = 0.963, C(+2V)/Cox = 0.962, Cmin/Cox = 0.095 at Vg = 0.50 V (depletion-limit analytic 0.088)
```

The DD result agrees with the ideal Shockley law (short-base form, $J_s = qn_i^2[D_n/(N_A W_p) + D_p/(N_D W_n)]$)
to about 1 %. The ideality factor of 1.03 rather than 1.00 comes from SRH recombination in the depletion
region, which the ideal law omits. In the figure below, the same effect dominates under 0.3 V. There the
DEVSIM current lies up to 100× above the Shockley line and follows the $n\approx2$ slope of
Sah–Noyce–Shockley recombination current. This is a real piece of physics that the ideal diode law misses.

### Step 6: MOS capacitor quasi-static C–V

```python
--8<-- "labs/week02/devsim_tcad.py:moscap"
```

Two regions (oxide, Si) share an interface with continuous potential. The gate is a contact on the oxide.
The silicon uses equilibrium (Boltzmann) carriers, so each bias point is an equilibrium solution, and
$C = dQ_G/dV_G$ is the **quasi-static (low-frequency) C–V**. Accumulation and inversion both return to
$\approx 0.96\,C_{ox}$. The 4 % shortfall is the classical accumulation/inversion-layer capacitance. The
minimum, $0.095\,C_{ox}$, sits just above the analytic depletion limit
$1/(1/C_{ox} + W_{d,max}/\varepsilon_{Si}) = 0.088\,C_{ox}$, as it should for LF C–V.

![DEVSIM diode and MOS-C](../assets/week02/devsim_diode_moscap.png)

!!! info "What DEVSIM is and is not doing here"
    It solves the real PDEs on a real mesh with Newton's method, which is the same mathematics as commercial
    TCAD. Missing: field-dependent mobility, bandgap narrowing, Fermi–Dirac statistics, quantum correction,
    work-function difference (the gate potential is referenced to the intrinsic level, which is why the
    C–V minimum sits at +0.5 V), and a high-frequency AC solve. Each one is a few lines of DEVSIM model
    equations. Exercise 3 adds one.

## Part (c): GAA nanosheet compact-physics model

### Step 7: 2-D electrostatics → SS, DIBL, roll-off

In subthreshold the undoped channel has negligible mobile charge, so the potential obeys Laplace's
equation. `laplace_2d()` solves it in the (gate-length × thickness) plane with gate, source and drain
boundary conditions:

```python
--8<-- "labs/week02/device.py:laplace"
```

The barrier is the minimum potential along the sheet center. Its sensitivity to gate and drain voltage
gives the electrostatic coefficients:

```text
[c] device: Lg=16.0 nm, W=30.0 nm, T=5.0 nm, W_eff=70 nm, EOT=0.892 nm, phi_m=4.5 eV, mu=250.0, Rsd=60.0 Ohm.um
[c] 2-D Laplace: alpha_G=0.955, alpha_D=0.0190 -> n_sc=1.047, electrostatic DIBL=19.9 mV/V, roll-off=41.6 mV, lambda_DG=2.59 nm (Lg/lambda=6.2)
```

### Step 8: Transport

The current is Lundstrom's top-of-barrier scattering model. $N_s$ comes from the Poisson–Schrödinger table
of part (a), shifted by roll-off and DIBL and with its subthreshold slope degraded by $n_{sc}(1+qD_{it}/C_{ox})$.

```python
--8<-- "labs/week02/device.py:transport"
```

```text
[c] transport: v_T=1.244e+07 cm/s (m_t=0.187), mean free path=10.4 nm, T(Vd=0.05)=0.59, T(Vd=0.7)=0.89
```

The thermal velocity uses Week 1's $m_t$. The critical length
$\ell = L_g\,(kT/(kT+qV_{DS}))^{0.75}$ is a phenomenological interpolation between $L_g$ at $V_{DS}\to0$
(drift–diffusion limit) and a few-nm "kT layer" at high $V_{DS}$. It is the least rigorous piece of the
model, and it is labeled as such in `device.py`.

### Step 9: Id–Vg, Id–Vd, Cgg–Vg and extraction

```text
[c] extracted: Vt_lin=0.222 V, Vt_sat=0.186 V (I=100 nA/um), SS=62.3 mV/dec, DIBL=55.4 mV/V, Ion=610 uA/um, Ioff=1.02e-10 A/um, Ion/Ioff=6.01e+06
```

![Id-Vg](../assets/week02/nanosheet_idvg.png)

![Id-Vd and Cgg](../assets/week02/nanosheet_idvd_cgg.png)

All currents are **per µm of $W_\text{eff} = 2(W+t) = 70$ nm** for one sheet. For a 3-sheet stack, the
current per µm of footprint is about 7 times larger.

Checkpoint: the extracted DIBL (55 mV/V) is larger than the electrostatic DIBL (20 mV/V). Explain why
before reading the answer in Lecture 2 §5.

**Files for Week 3** (documented in `idvg.json`):

| file | columns | units |
|---|---|---|
| `idvg.csv` | `vg, vd, id_A_per_um` | V, V, A per µm $W_\text{eff}$. Vd ∈ {0.05, 0.7}, Vg = 0…0.9 V in 20 mV steps |
| `cgg.csv` | `vg, vd, cgg_fF_per_um, cgg_F_per_cm2` | V, V (= 0), fF per µm $W_\text{eff}$ incl. 0.2 fF/µm assumed fringe, intrinsic F/cm² per gated face |
| `idvd.csv` | `vg, vd, id_A_per_um` | Vg ∈ {0.3, 0.5, 0.7} |
| `idvg.json` | `lg_nm`, `cinv_F_per_cm2` (= 2.36 µF/cm² at 0.7 V), geometry, FoMs, provenance | |

Week 3's `fit_compact.py` picks up `idvg.csv` and `idvg.json` automatically. As a compatibility test, we
fit the MIT VS model to this file with `vsmodel.fit_vs`. The fit reached an RMS log error of 0.09 decades
in subthreshold and a mean on-state error of 1.0 %.

### Step 10: Interface traps

```text
[c] Dit = 0e+00 cm^-2 eV^-1: m_it = 1.000, SS = 62.3 mV/dec (n*60 = 62.3), Ioff = 1.02e-10 A/um
[c] Dit = 1e+11 cm^-2 eV^-1: m_it = 1.004, SS = 62.5 mV/dec (n*60 = 62.6), Ioff = 1.06e-10 A/um
[c] Dit = 1e+12 cm^-2 eV^-1: m_it = 1.041, SS = 64.8 mV/dec (n*60 = 64.9), Ioff = 1.60e-10 A/um
[c] Dit = 3e+12 cm^-2 eV^-1: m_it = 1.124, SS = 69.9 mV/dec (n*60 = 70.1), Ioff = 3.58e-10 A/um
[c] Dit = 1e+13 cm^-2 eV^-1: m_it = 1.414, SS = 87.9 mV/dec (n*60 = 88.1), Ioff = 2.86e-09 A/um
```

![Dit sweep](../assets/week02/nanosheet_dit.png)

The SS extracted from the I–V curves matches $n_{sc}(1+qD_{it}/C_{ox})\times 59.6$ mV/dec to within
0.2 mV/dec. This is a consistency check of the extraction code, not an independent physics result: the
model was built with this slope factor.

### Step 11: Monte-Carlo variability

```text
[c] MC (400 samples): sigma_Vt RDF=0.00 mV (Na=1e15, 0.0024 dopants), LER=4.9 mV (dVt/dL=7.4 mV/nm), Tsi=3.6 mV (dVt/dT=-14.8 mV/nm), WFV=14.3 mV (45 grains), total=15.7 mV
[c] counterfactual Na=1e18 channel: RDF sigma_Vt = 5.4 mV (2.4 dopants on average)
[c] Pelgrom fit (Na=1e18 RDF only): A_Vt = 0.17 mV.um
```

![Variability](../assets/week02/nanosheet_variability.png)

How it works: the sensitivities $\partial V_t/\partial L$ (from the 2-D Laplace roll-off) and
$\partial V_t/\partial t_{Si}$ (from the Poisson–Schrödinger solver) are computed by finite differences.
They are then multiplied by random samples of the geometry: LER σ = 0.6 nm per edge, averaged over a
20 nm correlation length, and $t_{Si}$ σ = 0.25 nm. RDF draws Poisson dopant counts. WFV draws
binomial counts of 5 nm TiN grains with 4.6/4.4 eV work functions. This is a first-order (linear
sensitivity) estimate. Statistical 3-D TCAD would capture the correlations and nonlinearity that it misses.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `Poisson-Schroedinger did not converge at Vg=...` | You changed the stack to something extreme (e.g. `t_si=1`). Reduce the Vg step, or start the sweep closer to 0 V so the warm start works. |
| `ModuleNotFoundError: devsim` | `pip install devsim` in the course env, or run `bash labs/week02/run_all.sh --skip-devsim`. |
| DEVSIM prints `Searching DEVSIM_MATH_LIBS ... MISSING DLL` | Harmless. It falls back to LAPACK + UMFPACK. Set `ACD_VERBOSE=1` to see solver iterations. |
| `[check] FAIL SS in [58, 90]` after editing `Nanosheet` | Your device is not well tempered ($L/\lambda < 4$) or SS cannot be extracted (current never drops below 10 nA/µm in the Vg window). Raise `phi_m` or lengthen $L_g$. |
| Numbers differ slightly from this page | Expected if you skipped Lab 1 (textbook masses), or if Lab 1 used other settings. Differences should be < 1 %. |

!!! tip "Commercial-tool variant"
    On the department server (tr220), `labs/commercial/week02_sentaurus/` runs a 2-D Sentaurus nMOSFET
    deck (Id–Vg, $V_t$, SS) with calibrated mobility and quantum-correction models. See
    [Commercial tools](../commercial-tools.md). Compare its SS and DIBL with part (c), and decide which
    differences come from the device (bulk planar vs GAA) and which from the model.

## Exercises

1. **(25 pts) Valley physics.** Use `ps1d` to plot the fraction of electrons in the unprimed valleys
   (column `frac_unprimed` in `ps1d_sweep.csv`) vs $V_G$ for $t_{Si}$ = 3 and 8 nm. Explain the trend
   using $E_1 \propto 1/(m_z t^2)$. Then repeat with Week 1's PBE masses (`--xc pbe` in Lab 1), and
   report the change in $V_t$.
2. **(25 pts) Scale-length study.** Using `device.electrostatic_coefficients`, tabulate $n_{sc}$ and
   electrostatic DIBL for $L_g$ = 10, 12, 16, 20, 30 nm at $t_{Si}$ = 5 and 7 nm. Fit
   $\text{DIBL} \propto e^{-L/(2\lambda)}$ and compare the fitted λ with $\lambda_{DG}$. When does the
   simple formula fail?
3. **(25 pts) DEVSIM upgrade.** Add a field-dependent (Caughey–Thomas) mobility, or bandgap narrowing,
   to the diode in `devsim_tcad.py`. Show the effect on J(V) and say whether it moves the result towards or
   away from the ideal diode law, and why.
4. **(25 pts) Design for leakage.** Find the work function `phi_m` that gives $I_{off} = 1$ nA/µm at
   $V_{DD} = 0.7$ V with $D_{it} = 10^{12}$. Report $I_{on}$, and the intrinsic delay
   $C_{gg}V_{DD}/I_{on}$ in ps. This is the trade-off an agent will automate in Week 9.
