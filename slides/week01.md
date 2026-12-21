# Week 1 — Atomic Scale & Materials Physics (DFT)

Agentic Chip Design: Atoms to Systems

From the many-body Schrödinger equation to $E_g$, $m^*$ and $\varepsilon$ for TCAD

Note: Today starts the device thread. By Friday every student has computed Si bands on a laptop, offline, and written the numbers that Week 2 will consume.

---

## Why start with electrons in a crystal?

- $n_i \propto e^{-E_g/2kT}$: the gap sets leakage and intrinsic density
- $v_T = \sqrt{2kT/\pi m_t}$: the mass sets ballistic current
- $\varepsilon_{HfO_2}$: sets gate capacitance and EOT
- defect levels in HfO<sub>2</sub>: set BTI and $D_{it}$
- New materials (2-D, SiGe, ferroelectrics) have **no tables**: DFT produces the numbers

Note: Every parameter in a TCAD deck has a materials origin. For Si it was measured decades ago; for new materials we compute it.

---

## The device thread

| Week | Tool | Output |
|---|---|---|
| **1** | PySCF periodic DFT | `si_params.json`: $E_g$, $m_l$, $m_t$, $m_h$, $a_0$, $\varepsilon$ |
| 2 | Poisson–Schrödinger, DEVSIM, nanosheet model | `idvg.csv`, `cgg.csv` |
| 3 | VS compact model, ngspice, Liberty | `.va`, `.lib` |
| 9 | agent + BO drive the same tools | |

Note: Emphasize provenance: every number carries where it came from.

---

## The many-body problem

$$\hat H = -\tfrac12\sum_i\nabla_i^2 + \sum_i v_{ext}(\mathbf r_i) + \tfrac12\sum_{i\ne j}\frac{1}{|\mathbf r_i-\mathbf r_j|}$$

- $\Psi(\mathbf r_1,\ldots,\mathbf r_N)$ lives in $3N$ dimensions
- Si cell: 8 valence electrons → 24-D function
- 10 grid points per dimension → $10^{24}$ numbers
- The $1/r_{ij}$ term couples everything

Note: Wavefunction methods attack this directly at steep cost. DFT changes the variable.

---

## Hohenberg–Kohn (1964)

1. Ground-state density $n(\mathbf r)$ determines $v_{ext}$, so it determines **everything**
2. $E[n] = F[n] + \int v_{ext}\,n$ is minimized by the true $n$

- Unknown: a function of **3** variables, not $3N$
- $F[n]$ is universal, but unknown

Note: The theorem is an existence proof. All practical content is in how we approximate F.

---

## Kohn–Sham (1965)

Non-interacting electrons with the **same density**:

$$\Big[-\tfrac12\nabla^2 + v_{ext} + v_H[n] + v_{xc}[n]\Big]\phi_i = \varepsilon_i\phi_i,\quad n=\sum_i^{occ}|\phi_i|^2$$

- $T_s$ exact from the orbitals; all ignorance goes into $E_{xc}$
- Self-consistent: $v$ depends on $n$, $n$ depends on $\phi$
- KS eigenvalues are **not** quasiparticle energies (only the HOMO is exact)

Note: Band structures are plots of KS eigenvalues, a useful approximation without a formal guarantee.

---

## Jacob's ladder and the gap

| functional | Si gap (eV) | cost |
|---|---|---|
| LDA | ≈ 0.5 | 1× |
| PBE | ≈ 0.6 | 1× |
| SCAN | ≈ 0.8 | 2× |
| HSE06 | ≈ 1.2 | 10–100× |
| $G_0W_0$ | ≈ 1.1–1.2 | 100–1000× |
| expt | 1.17 (0 K) / 1.12 (300 K) | |

Note: Representative plane-wave literature values, ±0.05 eV depending on pseudopotential.

---

## Why LDA/PBE gaps are too small

- **Self-interaction**: each electron repels itself in $E_H$; semi-local XC cancels it only partially
- **Derivative discontinuity** $\Delta_{xc}$: exact $v_{xc}$ jumps at integer $N$; a smooth local functional cannot
- $E_g = \varepsilon_{CBM}-\varepsilon_{VBM}+\Delta_{xc}$
- Fixes: hybrids (exact exchange), GW (self-energy)
- Cheap fix: **scissor**, a rigid CB shift (must be labeled!)

Note: The error is nearly k-independent in sp semiconductors, which is why the scissor works for Si and why curvatures (masses) are fine.

---

## Bloch, k-points, symmetry

$$n(\mathbf r) \approx \sum_{\mathbf k\in MP} w_\mathbf k\sum_n f_{n\mathbf k}|\phi_{n\mathbf k}(\mathbf r)|^2$$

- Monkhorst–Pack $n\times n\times n$ mesh
- Si 4×4×4 → **8 irreducible** k-points (48 ops + time reversal)
- Insulators: exponential convergence; metals: smearing + dense meshes
- Bands on a path: **NSCF**: freeze $v$, diagonalize $H(\mathbf k)$

Note: In the lab, 3×3×3 vs 4×4×4 changes the total energy by 0.46 eV per cell but the gap by about 0.05 eV.

---

## Plane waves vs Gaussians

| | plane waves (QE, VASP) | Gaussians (PySCF, CP2K) |
|---|---|---|
| knob | $E_{cut}$ (systematic) | SZV → DZVP → TZV2P |
| vacuum | expensive | free |
| exact exchange | expensive | cheaper (density fitting) |
| CB quality | good with enough bands | needs polarization functions |

Lab: Si gap ≈ **2 eV** (gth-szv, CBM misplaced) vs **0.43 eV** (gth-dzvp)

Note: The minimal-basis number looks closer to experiment, which is exactly why it's dangerous. It's a basis artifact.

---

## Pseudopotentials

- Replace nucleus + 1s2s2p core by a smooth potential
- Norm-conserving (GTH, ONCV), ultrasoft, PAW
- PySCF ships **GTH** analytic pseudopotentials: fully offline
- Match the functional: `gth-pade` ↔ LDA, `gth-pbe` ↔ PBE
- QE `pw.x` is installed but has **no** pseudopotential files here

Note: Mixing pseudopotential and functional is a classic, silent error.

---

## The SCF loop

```text
n0 -> v_H + v_xc -> diag H(k) -> occupy -> n_out
 ^                                          |
 +------------- DIIS / Pulay mixing <-------+
```

- Plain substitution diverges ("charge sloshing")
- Thresholds: $10^{-8}$ Ha (bands), $10^{-10}$ (phonons)
- Lab: `run_scf` **raises** if not converged

Note: Unconverged numbers must never flow downstream, especially when an agent is the consumer.

---

## Si band structure (Lab 1)

![Si bands and DOS](../assets/week01/si_bands_dos.png)

Note: VBM at Gamma (3-fold without SOC), CBM at about 0.85 X on the Delta line: indirect. Dashed lines show the scissor-shifted CB.

---

## Effective mass from curvature

$$E(\mathbf k)\approx E_0 + \frac{\hbar^2}{2}\,\delta\mathbf k^T M^{-1}\delta\mathbf k\quad\Rightarrow\quad \frac{m^*}{m_0}=\frac{1}{2c}\ \ (\text{a.u.})$$

- 5-point parabola, $\delta k = 3\%$ of $2\pi/a$
- CB valley: $m_l$ along Δ, $m_t$ transverse
- $m_{dos}=6^{2/3}(m_lm_t^2)^{1/3}$, $m_{cond}=3/(1/m_l+2/m_t)$

![mass fits](../assets/week01/si_mass_fits.png)

Note: In atomic units with E in Hartree and k in inverse bohr, m*/m0 is simply 1/(2c).

---

## What we got vs experiment

| | Lab 1 (LDA, DZVP) | experiment |
|---|---|---|
| indirect $E_g$ | 0.43 eV | 1.12 eV |
| CBM | 0.84 X | 0.85 X |
| $m_l$ / $m_t$ | 0.92 / 0.19 | 0.916 / 0.191 |
| $m_{hh}[100]$ / $m_{lh}[100]$ | 0.25 / 0.16 | ≈ 0.28 / 0.20 |

**Curvatures are reliable; gaps are not.**

Note: Masses within a few percent; gap off by 60 percent. That is why we pass m* from LDA but scissor-correct Eg.

---

## Holes are anisotropic

- Three degenerate VBs at Γ (no SOC), **warped**
- $m_{hh}$: ≈ 0.28 along [100], ≈ 0.7 along [111]
- A single "$m_h^*$" is always an average: **say which one**
- SOC splits off a band by 44 meV in Si; ≫ for Ge, Hf, Mo, W

Note: The JSON reports directional values and a DOS-type average with a note.

---

## Dielectric constant

$$\varepsilon_0 = \varepsilon_\infty + \frac{4\pi}{\Omega}\sum_m\frac{S_m}{\omega_m^2}\quad(\text{DFPT: } Z^*, \omega_m)$$

$$\frac{\varepsilon-1}{\varepsilon+2}=\frac{1}{3\varepsilon_0}\sum_i N_i\alpha_i\quad(\text{Clausius–Mossotti})$$

- Si: 11.7 (electronic only). HfO<sub>2</sub>: ≈ 5 electronic → 16–25 with phonons
- Lab uses **literature** 11.7, labeled; Penn estimate ≈ 13 as a sanity check

Note: PySCF has no production periodic DFPT; QE ph.x does. Honesty in the JSON.

---

## ε vs gap: why HfO<sub>2</sub>

| oxide | ε | $E_g$ (eV) | CBO to Si (eV) |
|---|---|---|---|
| SiO<sub>2</sub> | 3.9 | 9 | 3.2 |
| Al<sub>2</sub>O<sub>3</sub> | 9 | 8.8 | 2.8 |
| HfO<sub>2</sub> | ≈ 20 | ≈ 5.7 | ≈ 1.4 |
| TiO<sub>2</sub> | ≈ 80 | 3 | ≈ 0 |

High κ ↔ small gap ↔ leakage (Robertson)

Note: DFT band offsets need interface supercells plus hybrid functionals.

---

## Defects: formation energy

$$E^f[X^q] = E[X^q]-E[\text{bulk}]-\sum_i n_i\mu_i + q(E_F+E_{VBM}) + E_{corr}$$

- Supercells of 64–216 atoms; image-charge correction
- Transition levels $\varepsilon(q/q')$ → traps → BTI, RTN, $D_{it}$
- Needs hybrids: a 40 % gap error puts levels in the wrong band

Note: Conceptual this week; an expensive multi-step workflow that agents with bookkeeping can run later.

---

## 2-D channels: MoS<sub>2</sub>

- 0.65 nm monolayer, no dangling bonds, direct gap at K
- ≈ 1.9 eV optical, ≈ 2.4 eV quasiparticle (large exciton binding)
- $m^*\approx 0.45$–0.5, tiny scale length → $L_g<10$ nm
- DFT traps: vdW, SOC (≈ 150 meV VB split), substrate screening, contact pinning
- Lab: exercise (does not fit the 10-minute budget)

Note: Gaussian bases are good for 2-D because vacuum is free.

---

## Bridging to TCAD

| parameter | from DFT? | trust (LDA/PBE) |
|---|---|---|
| $E_g$ | HSE/GW or scissor | raw: **no** |
| $m_l, m_t, m_h$ | band curvature | good |
| $\varepsilon$ | DFPT | good, with care |
| $\chi$, offsets | slab/interface + HSE | risky |
| mobility | e–ph + BTE | research |
| traps | defect supercells | qualitative |

Note: si_params.json carries source fields for each.

---

## Lab 1 in one command

```bash
source setup/acd_env.sh
bash labs/week01/run_all.sh     # ~5-8 min, 4 threads, offline
cat runs/week01/si_params.json
```

```python
cell = si_cell(5.431, "gth-dzvp", "lda")      # GTH pseudo, fcc primitive
mf, kp = run_scf(cell, nk=4)                  # symmetry + density fitting
e = band_energies(mf, kp, cell, kpts_abs)     # NSCF at any k (1/bohr!)
```

Note: k-point units are the number one bug: PySCF wants absolute k in inverse bohr.

---

## E(a): lattice constant

![E(a)](../assets/week01/si_eos.png)

- Birch–Murnaghan fit → $a_0$, $B_0$
- Lab: $a_0$ = 5.535 Å (+1.9 %), $B_0$ = 79 GPa (exp 98)
- Gaussian-basis error; LDA plane-wave ≈ 5.40 Å
- Basis + k-mesh error, not "LDA physics"

Note: We compute bands at the experimental lattice constant, standard practice when the equilibrium a0 is known to be off.

---

## Common pitfalls

- Reporting the LDA gap as "the gap"
- Pseudopotential/functional mismatch
- k in Å⁻¹ instead of bohr⁻¹
- Minimal basis for conduction bands
- $\delta k$ too large (non-parabolic) or too small (noise)
- Converged SCF ≠ converged answer

Note: Each of these happened while building this lab.

---

## Connection to the agentic half

- Week 9: `compute_band_params(material, xc, kmesh) -> JSON`
- Deterministic, offline, **fails loudly**
- Units, provenance, convergence settings in every output
- Cost ladder (s → min → h) motivates surrogates and BO
- Governance: "HSE with 8×8×8" must pass a budget gate

Note: Good tool design for agents is the same as good tool design for humans, only more so.

---

## Review

1. Which KS eigenvalue has a rigorous meaning?
2. 0.43 eV (DZVP) vs ≈ 2 eV (SZV): physics or numerics?
3. Derive $m_{cond}$ for six valleys
4. Why does HfO<sub>2</sub> ε depend on phase?
5. What would you ask before using PBE masses of a new 2-D material?

Note: Answers discussed in recitation; question 3 appears on the problem set.
