# Week 1: Atomic Scale and Materials Physics (DFT)

!!! abstract "Learning objectives"
    By the end of this week you should be able to:

    1. State the many-body electronic-structure problem and explain how the Hohenberg–Kohn theorems and the
       Kohn–Sham construction turn it into a set of self-consistent single-particle equations.
    2. Choose an exchange–correlation functional for a task and explain **why LDA/PBE underestimate band gaps**
       and how hybrid functionals (HSE06) and GW fix it.
    3. Explain the numerical ingredients of a periodic DFT calculation: basis (plane waves vs Gaussians),
       pseudopotentials, k-point sampling, SCF convergence, and how each one shows up as an error bar.
    4. Read a band structure and density of states, and extract an indirect gap and effective masses from
       band curvature.
    5. Describe how dielectric constants (DFPT, Clausius–Mossotti), defect levels (supercells, formation
       energies) and band alignments are obtained, and what DFT can and cannot tell a device engineer about
       high-κ HfO<sub>2</sub> and 2-D MoS<sub>2</sub>.
    6. Pass DFT outputs ($E_g$, $m^*$, $\varepsilon$, $\chi$) upward to TCAD with explicit uncertainty labels.

## 1. Why a chip-design course starts with electrons in a crystal

Every number in a transistor model has a materials origin. The intrinsic carrier density in a Si channel,
$n_i = \sqrt{N_c N_v}\,e^{-E_g/2kT}$, depends on the gap $E_g$ and on the density-of-states masses in $N_c$
and $N_v$. The injection velocity of a ballistic nanosheet, $v_T=\sqrt{2kT/\pi m_t}$, depends on the
transverse electron mass. The gate capacitance depends on the permittivity of HfO<sub>2</sub>, and gate
leakage depends on the conduction-band offset between HfO<sub>2</sub> and Si. Threshold-voltage instability
comes from oxygen vacancies, which are defect levels in the HfO<sub>2</sub> gap.

For bulk Si, all of these are measured and tabulated. For a new channel material, such as a 2-D
transition-metal dichalcogenide, a strained SiGe nanosheet or a new ferroelectric, they often are not. The
practical first-principles tool for producing them is **density functional theory (DFT)**. In Part 2 of the
course (Week 9), an agent will run these calculations in a loop. This week you learn what the knobs mean
and how wrong the answers can be.

The device thread of the course starts here:

```text
W1  DFT (PySCF)  ->  Eg, m_l, m_t, m_h, eps, a0       runs/week01/si_params.json
W2  Poisson-Schroedinger + TCAD + compact physics    runs/week02/idvg.csv, cgg.csv
W3  compact-model fit + SPICE cells + Liberty         runs/week03/...
```

## 2. The many-body problem

For $N$ electrons in the field of nuclei at fixed positions $\{\mathbf R_I\}$ (the Born–Oppenheimer
approximation), the electronic Hamiltonian in Hartree atomic units ($\hbar = m_e = e = 4\pi\varepsilon_0 = 1$)
is

$$
\hat H = -\frac12\sum_{i=1}^{N}\nabla_i^2 \;+\; \sum_i v_\text{ext}(\mathbf r_i) \;+\; \frac12\sum_{i\neq j}\frac{1}{|\mathbf r_i-\mathbf r_j|},
\qquad v_\text{ext}(\mathbf r) = -\sum_I \frac{Z_I}{|\mathbf r-\mathbf R_I|}.
$$

The ground-state wavefunction $\Psi(\mathbf r_1,\dots,\mathbf r_N)$ lives in $3N$ dimensions. A Si
primitive cell has 8 valence electrons. Even on a coarse grid of 10 points per dimension, storing $\Psi$
would take $10^{24}$ numbers, and a 64-atom supercell is far beyond that. The electron–electron term
couples every coordinate to every other one, so the problem does not separate. Wavefunction methods
(Hartree–Fock, coupled cluster, quantum Monte Carlo) attack it directly at steep cost. DFT changes the
variable instead.

## 3. Hohenberg–Kohn and Kohn–Sham

**Hohenberg–Kohn (1964).** (i) The ground-state density $n(\mathbf r)$ determines $v_\text{ext}$ up to a
constant, so it determines everything. (ii) There is a universal functional $F[n]$ such that
$E[n] = F[n] + \int v_\text{ext} n\,d\mathbf r$ is minimized by the true ground-state density. The unknown
in the problem is now a function of 3 variables, not $3N$. The theorem does not say what $F[n]$ looks like.

**Kohn–Sham (1965).** Introduce a fictitious system of *non-interacting* electrons that has the same density
as the real one. Its kinetic energy $T_s[n]$ is known exactly from its orbitals. Everything we do not know
goes into the exchange–correlation energy:

$$
E[n] = T_s[n] + \int v_\text{ext}\,n\,d\mathbf r + \underbrace{\frac12\iint\frac{n(\mathbf r)n(\mathbf r')}{|\mathbf r-\mathbf r'|}d\mathbf r\,d\mathbf r'}_{E_H[n]} + E_{xc}[n].
$$

Minimizing with respect to the orbitals gives the **Kohn–Sham equations**:

$$
\Big[-\tfrac12\nabla^2 + v_\text{ext}(\mathbf r) + v_H(\mathbf r) + v_{xc}(\mathbf r)\Big]\phi_i(\mathbf r) = \varepsilon_i\,\phi_i(\mathbf r),
\qquad n(\mathbf r) = \sum_i^\text{occ} |\phi_i(\mathbf r)|^2,
\qquad v_{xc} = \frac{\delta E_{xc}}{\delta n}.
$$

The potential depends on $n$, and $n$ depends on the orbitals, so the equations are solved to
self-consistency (Section 6). Two facts matter for device work:

- With the exact $E_{xc}$, the total energy and density are exact. The **Kohn–Sham eigenvalues
  $\varepsilon_i$ are not quasiparticle energies**, with one exception: the highest occupied eigenvalue equals
  minus the ionization energy. Plotting $\varepsilon_{n\mathbf k}$ as a "band structure" is a very useful
  approximation, but it has no formal guarantee.
- Even the exact KS gap differs from the true gap by the **derivative discontinuity** $\Delta_{xc}$:
  $E_g = \varepsilon_\text{CBM}-\varepsilon_\text{VBM} + \Delta_{xc}$. Semi-local functionals have
  $\Delta_{xc}=0$.

## 4. Exchange–correlation functionals and the band-gap problem

| Rung | Example | Ingredients | Si gap (eV) | Cost |
|---|---|---|---|---|
| LDA | PW92, Padé | $n$ | ≈ 0.5 | 1× |
| GGA | PBE | $n, \nabla n$ | ≈ 0.6 | ~1× |
| meta-GGA | SCAN | $+\tau$ | ≈ 0.8 | ~2× |
| hybrid | HSE06 (25 % short-range exact exchange) | + nonlocal $K$ | ≈ 1.2 | 10–100× |
| many-body | $G_0W_0$@PBE | self-energy $\Sigma = iGW$ | ≈ 1.1–1.2 | 100–1000× |
| experiment | | | 1.17 (0 K), 1.12 (300 K) | |

The values are representative literature numbers from plane-wave calculations. They vary by about
±0.05 eV with pseudopotential and code.

**Why LDA/PBE gaps are too small.** There are two related pictures.

1. *Self-interaction.* In $E_H$, each electron repels its own density. Exact exchange cancels this
   self-repulsion exactly, but the semi-local approximation cancels it only partly. Occupied states are
   pushed up too far, and the gap shrinks.
2. *Missing derivative discontinuity.* The exact $v_{xc}$ jumps by a constant $\Delta_{xc}$ when the
   electron number crosses an integer. A smooth functional of the local density cannot jump.

The error is not small. LDA gives Ge as a metal, underestimates the HfO<sub>2</sub> gap by roughly 1.5 eV
(≈ 4 eV vs ≈ 5.7 eV), and gets the MoS<sub>2</sub> monolayer gap roughly right only through error
cancellation. **Hybrids** mix in a fraction of nonlocal Fock exchange, which reduces the self-interaction.
HSE06 screens the exchange at long range, which keeps metals and small-gap systems tractable. **GW**
computes the quasiparticle self-energy explicitly. It is the reference method for band gaps and band
offsets.

**Scissor operator.** For sp semiconductors the LDA error is nearly rigid: conduction bands are too low by
an almost $\mathbf k$-independent amount, while band shapes and curvatures are reasonable. A common cheap
fix shifts all conduction bands up by $\Delta = E_g^\text{ref} - E_g^\text{DFT}$. The reference is either
experiment or a single HSE/GW calculation. This is an *empirical correction*, and your data file must say
so (Lab 1 does).

## 5. Numerics: basis sets, pseudopotentials, k-points

### 5.1 Bloch's theorem and k-points

In a crystal, $\phi_{n\mathbf k}(\mathbf r) = e^{i\mathbf k\cdot\mathbf r}u_{n\mathbf k}(\mathbf r)$, with
$u$ periodic. The density is a Brillouin-zone (BZ) average:

$$
n(\mathbf r) = \frac{1}{\Omega_{BZ}}\int_{BZ} \sum_n f_{n\mathbf k}\,|\phi_{n\mathbf k}(\mathbf r)|^2\,d\mathbf k
\;\approx\; \sum_{\mathbf k\in\text{mesh}} w_\mathbf k \sum_n f_{n\mathbf k}\,|\phi_{n\mathbf k}|^2 .
$$

The Monkhorst–Pack (MP) mesh $n_1\times n_2\times n_3$ replaces the integral by a weighted sum. Symmetry
reduces the mesh to the irreducible wedge. In Lab 1, the $4\times4\times4$ mesh of diamond Si (48 point
operations plus time reversal) reduces to **8 irreducible points**. Insulators converge exponentially with
mesh density, while metals need smearing and much denser meshes. Total energies converge faster than band
energies at arbitrary $\mathbf k$. Bands along a path come from a **non-self-consistent (NSCF)** step:
freeze the converged potential and diagonalize $H(\mathbf k)$ at any $\mathbf k$ you like.

!!! warning "Convergence is a property of what you measure"
    In Lab 1, going from a $3^3$ to a $4^3$ $\Gamma$-centred mesh lowers the total energy of Si by 17 mHa
    (0.46 eV) per cell, while the minimum of $E(a)$ moves by only about 0.02 Å and the band gap by
    about 0.05 eV. Check convergence separately for every quantity you report.

### 5.2 Plane waves vs localized (Gaussian) bases

| | Plane waves (QE, VASP, ABINIT) | Gaussian-type orbitals (PySCF, CP2K, CRYSTAL) |
|---|---|---|
| Convergence knob | one number: cutoff $E_\text{cut}$ | basis family (SZV → DZVP → TZV2P …), not systematic |
| Completeness | systematic, variational in $E_\text{cut}$ | incomplete. BSSE, linear dependence in dense solids |
| Vacuum | expensive (you pay for empty space) | free (good for slabs, molecules, 2-D) |
| Exact exchange | expensive ($N_k^2$ FFTs) | cheaper with density fitting |
| Conduction bands | well described with enough bands | need diffuse/polarization functions |

A minimal basis such as `gth-szv` has one $s$ and three $p$ functions per Si atom. It cannot represent the
antibonding conduction states. In the lab, `gth-szv` gives an indirect gap of 1.7–2.2 eV (depending on the
k-mesh) with the CB minimum in the wrong place, which is badly wrong. `gth-dzvp` (13 functions per atom, including $d$ polarization) gives 0.43 eV, which is close to the
LDA plane-wave limit of ≈ 0.45–0.5 eV. This is the clearest demonstration you will see of a "basis-set
error that looks like physics".

### 5.3 Pseudopotentials

Core electrons (1s–2p of Si) are chemically inert, but their wavefunctions oscillate rapidly near the
nucleus. A plane-wave basis would need huge cutoffs to describe them. A **pseudopotential** replaces nucleus
plus core with a smooth effective potential acting on valence electrons only. The main families are:

- **Norm-conserving** (Hamann, Troullier–Martins, ONCV, and the analytic **Goedecker–Teter–Hutter, GTH**,
  used by PySCF and CP2K).
- **Ultrasoft** (Vanderbilt), which allows lower cutoffs.
- **PAW** (Blöchl, used in VASP), which reconstructs all-electron quantities.

A pseudopotential is generated with one functional and should be used with that same functional: `gth-pade`
for LDA and `gth-pbe` for PBE. Mixing them is a classic error.

### 5.4 The SCF loop

```text
guess n0 -> build v_H[n] + v_xc[n] -> diagonalize H(k) for all k -> occupy -> new n
         ^                                                                   |
         +------------------ mix (DIIS / Pulay / Broyden) <------------------+
```

Plain substitution $n_{i+1} = n_\text{out}$ diverges through "charge sloshing". Codes mix old and new
densities and extrapolate (DIIS). Typical thresholds are $10^{-8}$ Ha in energy for bands and $10^{-10}$ Ha
for phonons and dielectrics. Metals need Fermi–Dirac or Marzari–Vanderbilt smearing. Spin, magnetism and
DFT+U add their own convergence traps. Unconverged SCF results should never be passed downstream. Lab 1's
`run_scf` raises an exception if PySCF reports non-convergence.

## 6. Band structure, DOS and effective mass

The band structure plots $\varepsilon_n(\mathbf k)$ along high-symmetry lines. For the fcc BZ these are
$L=(\tfrac12,\tfrac12,\tfrac12)$, $\Gamma=(0,0,0)$ and $X=(0,1,0)$ in units of $2\pi/a$. In Si:

- the **valence-band maximum (VBM)** is at $\Gamma$, triply degenerate without spin–orbit (heavy, heavy and
  light hole; spin–orbit splits off a third band by 44 meV);
- the **conduction-band minimum (CBM)** is on the $\Delta$ line, at about $0.85\,X$. There are 6 equivalent
  valleys, so Si is **indirect**.

The **density of states** is $g(E) = \frac{2}{N_k}\sum_{n\mathbf k}\delta(E-\varepsilon_{n\mathbf k})$
(states per eV per cell, spin included), broadened with Gaussians.

**Effective mass.** Near an extremum, expand $E(\mathbf k) \approx E_0 + \frac{\hbar^2}{2}\sum_{ij}(k-k_0)_i\,[M^{-1}]_{ij}(k-k_0)_j$.
For the Si CB valleys the tensor is diagonal in the valley frame: longitudinal $m_l$ along $\Delta$ and
transverse $m_t$ in the two perpendicular directions. Numerically, sample 5 points along each direction and
fit $E = E_0 + b\,\delta k + c\,\delta k^2$. Then $m^*/m_0 = \hbar^2/(2c)$, which in atomic units is simply
$1/(2c)$ when $E$ is in Ha and $k$ in bohr<sup>−1</sup>.

Device models use combinations of the masses:

$$
m_{dos,e} = 6^{2/3}(m_l m_t^2)^{1/3} \approx 1.08\,m_0,\qquad
m_{cond,e} = \frac{3}{1/m_l + 2/m_t} \approx 0.26\,m_0 .
$$

For quantum confinement on a (100) surface, the two valleys with $m_l$ along the confinement direction
(the "unprimed" ladder) lie lowest. Their in-plane DOS mass is $m_t$. The other four valleys confine with
$m_t$ and have in-plane DOS mass $\sqrt{m_l m_t}$. Week 2's Poisson–Schrödinger solver uses exactly these
DFT-derived masses.

Holes are harder. The three top valence bands are degenerate at $\Gamma$ and **warped**: the heavy-hole
mass is about 0.28 along [100] but about 0.7 along [111] (Luttinger parameters without spin–orbit). A single
"$m_h^*$" is therefore always some average. The lab reports the directional values and a DOS-type average,
and labels them as such.

!!! example "Worked example: what Lab 1 produces (LDA, gth-dzvp, 4×4×4)"
    | quantity | Lab 1 (this model) | experiment / reference | comment |
    |---|---|---|---|
    | indirect $E_g$ | 0.43 eV | 1.12 eV (300 K) | LDA band-gap problem, −62 % |
    | CBM position | 0.84 $X$ | 0.85 $X$ | good |
    | direct gap at $\Gamma$ | 2.53 eV | 3.4 eV | |
    | $m_l$ / $m_t$ | 0.92 / 0.19 | 0.916 / 0.191 | curvature is good even though the gap is not |
    | $m_{hh}[100]$ / $m_{lh}[100]$ | 0.25 / 0.16 | ≈ 0.28 / 0.20 | LDA bands slightly too light |
    | $a_0$ / $B_0$ | 5.535 Å / 79 GPa | 5.431 Å / 98 GPa | Gaussian-basis error. Plane-wave LDA gives ≈ 5.40 Å |

    The lesson is that **band curvatures are much more reliable than band gaps** in semi-local DFT. This is
    why it is reasonable to pass $m^*$ from LDA to TCAD while scissor-correcting $E_g$. The exact numbers
    from your own run are in the [tutorial](../tutorials/week01.md).

## 7. Dielectric response

The static dielectric constant enters every electrostatic equation in Week 2. It has an electronic part
$\varepsilon_\infty$ (11.7 for Si, ≈ 4–5 for HfO<sub>2</sub>) and, in polar materials, an ionic part from
infrared-active phonons. For HfO<sub>2</sub> the ionic part raises $\varepsilon$ from ≈ 5 to 16–25 in the
monoclinic phase, and to ≈ 30–40 in the tetragonal phase:

$$
\varepsilon_0^{\alpha\beta} = \varepsilon_\infty^{\alpha\beta} + \frac{4\pi}{\Omega}\sum_m \frac{S_m^{\alpha\beta}}{\omega_m^2},
\qquad S_m^{\alpha\beta} = \Big(\sum_{\kappa} Z^*_{\kappa,\alpha\gamma} U_{m,\kappa\gamma}\Big)\Big(\sum_{\kappa'} Z^*_{\kappa',\beta\delta}U_{m,\kappa'\delta}\Big).
$$

The ingredients are the Born effective charges $Z^*$, the phonon frequencies $\omega_m$ and the eigenvectors
$U_m$. All of them come from **density-functional perturbation theory (DFPT)**, the linear response of the
KS system to a uniform field and to atomic displacements, or from finite differences with Berry-phase
polarization. Quantum ESPRESSO's `ph.x` and VASP's `LEPSILON` do this routinely. PySCF has no production
DFPT for periodic systems, so Lab 1 uses the literature $\varepsilon=11.7$ and labels it.

**Clausius–Mossotti** gives the classical intuition. For isotropic point polarizabilities $\alpha_i$ at
number density $N_i$,

$$
\frac{\varepsilon-1}{\varepsilon+2} = \frac{1}{3\varepsilon_0}\sum_i N_i\alpha_i ,
$$

so $\varepsilon$ diverges as $\sum N\alpha \to 3\varepsilon_0$. This is the "polarization catastrophe" that
makes dense, highly polarizable oxides high-κ. Shannon's ionic polarizabilities used in this formula predict
oxide permittivities to within about 10 %. The **Penn model**,
$\varepsilon_\infty \approx 1+(\hbar\omega_p/E_P)^2$, with $\hbar\omega_p=16.6$ eV from the 4 valence
electrons per Si atom and an average gap $E_P\approx 4.8$ eV, gives ≈ 13. Lab 1 computes this as a sanity
estimate.

There is a trade-off: **$\varepsilon$ and $E_g$ are anticorrelated** across oxides (Robertson's plot). SiO<sub>2</sub> has
$\varepsilon=3.9$ and $E_g=9$ eV, while TiO<sub>2</sub> has $\varepsilon\approx 80$ but $E_g=3$ eV and a
conduction-band offset to Si of nearly zero. HfO<sub>2</sub> ($\varepsilon\approx 20$, $E_g\approx 5.7$ eV,
CBO ≈ 1.4–1.5 eV) is the compromise that won.

## 8. Defects: supercells and formation energies (conceptual)

A point defect (oxygen vacancy $V_\text{O}$ in HfO<sub>2</sub>, a dangling bond $P_b$ at Si/SiO<sub>2</sub>)
breaks periodicity. It is modeled in a **supercell** of 64–216 atoms, large enough that periodic images
interact weakly. The formation energy of defect $X$ in charge state $q$ is

$$
E^f[X^q] = E_\text{tot}[X^q] - E_\text{tot}[\text{bulk}] - \sum_i n_i\mu_i + q\,(E_F + E_\text{VBM}) + E_\text{corr}.
$$

Here $n_i$ is the number of atoms of species $i$ added ($>0$) or removed ($<0$), $\mu_i$ are the chemical
potentials (O-rich vs O-poor growth conditions), $E_F$ is the Fermi level relative to the VBM, and
$E_\text{corr}$ is an electrostatic finite-size correction such as Freysoldt–Neugebauer–Van de Walle.
**Charge-transition levels** $\varepsilon(q/q')$ are the Fermi levels at which two charge states have
equal formation energy. When such a level lies inside the Si gap and is aligned via the HfO<sub>2</sub>/Si
band offset, the defect becomes an electrically active trap. Such traps cause PBTI, RTN and the $D_{it}$
that Week 2 shows degrading SS.

The band-gap problem returns here with a vengeance. If the host gap is 40 % too small, transition levels
can fall into the wrong band. Defect studies in oxides are therefore done with hybrid functionals. This is
far beyond a laptop lab, but it is precisely the kind of expensive, multi-step workflow that an agent with
good bookkeeping can run (Week 9).

## 9. Beyond Si: high-κ HfO<sub>2</sub> and 2-D channels

**HfO<sub>2</sub>.** Monoclinic ground state ($P2_1/c$, 12 atoms per cell), plus tetragonal and cubic
high-temperature phases with higher $\varepsilon$, and an orthorhombic $Pca2_1$ phase that is
**ferroelectric** in thin Zr- or Si-doped films (the basis of FeFETs). Questions that DFT answers well:
relative phase energies (meV per formula unit), $\varepsilon$ via DFPT, band offsets via interface
supercells plus HSE, and $V_\text{O}$ levels. The interfacial SiO<sub>x</sub> layer, about 0.5 nm thick,
sets the EOT floor. Week 2's gate stack (0.6 nm SiO<sub>2</sub> + 1.5 nm HfO<sub>2</sub>, EOT 0.89 nm)
reflects this.

**MoS<sub>2</sub> and other TMDs.** A monolayer is 0.65 nm thick with no dangling bonds and a direct gap
at $K$ (≈ 1.8–1.9 eV optical, ≈ 2.4 eV quasiparticle, with a large exciton binding energy). Its
$m^*\approx 0.45$–0.5 $m_0$ is heavy but isotropic, and its natural scale length is tiny, which is good for
$L_g < 10$ nm. DFT subtleties include van der Waals corrections (D3) for multilayers, spin–orbit splitting
at $K$ (≈ 150 meV in the VB), the dielectric environment (the gap renormalizes with substrate screening),
and contact Schottky barriers, which are dominated by Fermi-level pinning and metal-induced gap states
(interface DFT). A small Gaussian-basis monolayer calculation is possible in PySCF with a vacuum gap. It is
left as an exercise because it takes well over the 10-minute budget of a laptop lab.

## 10. Bridging upward: what TCAD needs from DFT

| TCAD parameter | DFT route | trust level for semi-local DFT |
|---|---|---|
| $E_g(T)$ | HSE/GW gap (or LDA + scissor) + empirical Varshni $T$-dependence | LDA gap **not** usable; corrected gap OK |
| $m_l, m_t, m_h$ (and nonparabolicity) | band curvature, $\mathbf k\cdot\mathbf p$ fit | good (±10 %) |
| valley degeneracy, splitting under strain | band structure under strain, deformation potentials | good |
| $\varepsilon_s$ | DFPT ($\varepsilon_\infty$ + ionic) | good for $\varepsilon_\infty$ with care; local fields matter |
| electron affinity $\chi$, band offsets | slab / interface supercell + vacuum alignment, preferably HSE | LDA offsets error-prone |
| mobility | electron–phonon coupling (EPW), BTE | research-grade, expensive |
| trap levels, $D_{it}$ | defect supercells, hybrid functionals | qualitative only with LDA |

!!! tip "Rule for the course's data files"
    Every number passed upward carries its **source** (computed, corrected, literature) and its **method**.
    `si_params.json` has `eps_source: "literature ... (NOT computed here)"` and a `scissor_shift_eV`
    field. When an agent reads this file in Week 9 it must not mistake a literature constant for a
    computed result. Provenance is a safety property.

## Common pitfalls

- **Reporting the LDA/PBE gap as "the band gap"** without a correction or caveat.
- **Mixing a pseudopotential and a functional** (`gth-pbe` with LDA).
- **k-point units.** PySCF wants absolute $\mathbf k$ in bohr<sup>−1</sup>. Passing Å<sup>−1</sup> (or
  fractional coordinates) silently samples the wrong points. In the lab's first prototype this made the
  $X$ point look like it had a 2.4 eV gap. Always check a known point, for example
  $|X| = 2\pi/a = 1.157$ Å<sup>−1</sup>.
- **Minimal basis for conduction bands.** `gth-szv` gives Si a gap of about 2 eV. This is a basis artifact, not a
  better functional.
- **Fitting effective masses with too large a $\delta k$** (non-parabolicity) or too small a one
  (numerical noise). Use 2–5 % of the BZ and check that a quadratic fits the points.
- **Equating "converged SCF" with "converged answer".** SCF convergence is a necessary condition;
  basis-set and k-mesh convergence are separate.
- **Ignoring spin–orbit** for heavy elements (Hf, Mo, W): it changes VB ordering and masses.

## Connection to the agentic half

In Week 9 an agent will call a wrapped version of this lab as a tool:
`compute_band_params(material, xc, kmesh) -> JSON`. Three properties of the lab make that safe and useful.
First, it is **deterministic and offline**. Second, it reports **units, provenance and convergence
settings** in the JSON. Third, it **fails loudly**: an unconverged SCF raises, it does not return a number.
The cost structure (seconds for the GTH-SZV smoke test, minutes for production settings, hours for HSE) is
what motivates the surrogate models and Bayesian optimization of Week 9. An agent that proposes "use HSE
with an 8×8×8 mesh" without checking the budget fails the governance gate of Week 8.

## Key references

- P. Hohenberg and W. Kohn, "Inhomogeneous electron gas," *Phys. Rev.* 136, B864 (1964).
- W. Kohn and L. J. Sham, "Self-consistent equations including exchange and correlation effects,"
  *Phys. Rev.* 140, A1133 (1965).
- R. M. Martin, *Electronic Structure: Basic Theory and Practical Methods*, Cambridge Univ. Press (2nd ed. 2020).
- J. P. Perdew, K. Burke, M. Ernzerhof, "Generalized gradient approximation made simple," *PRL* 77, 3865 (1996).
- J. Heyd, G. E. Scuseria, M. Ernzerhof, "Hybrid functionals based on a screened Coulomb potential,"
  *J. Chem. Phys.* 118, 8207 (2003).
- M. S. Hybertsen and S. G. Louie, "Electron correlation in semiconductors and insulators: band gaps and
  quasiparticle energies," *Phys. Rev. B* 34, 5390 (1986).
- S. Goedecker, M. Teter, J. Hutter, "Separable dual-space Gaussian pseudopotentials," *PRB* 54, 1703 (1996).
- H. J. Monkhorst and J. D. Pack, "Special points for Brillouin-zone integrations," *PRB* 13, 5188 (1976).
- S. Baroni, S. de Gironcoli, A. Dal Corso, P. Giannozzi, "Phonons and related crystal properties from
  density-functional perturbation theory," *Rev. Mod. Phys.* 73, 515 (2001).
- C. Freysoldt et al., "First-principles calculations for point defects in solids," *Rev. Mod. Phys.* 86, 253 (2014).
- J. Robertson, "High dielectric constant oxides," *Eur. Phys. J. Appl. Phys.* 28, 265 (2004).
- Q. Sun et al., "Recent developments in the PySCF program package," *J. Chem. Phys.* 153, 024109 (2020);
  PySCF documentation, `pyscf.pbc` module.
- P. Giannozzi et al., "QUANTUM ESPRESSO: a modular and open-source software project for quantum
  simulations of materials," *J. Phys.: Condens. Matter* 21, 395502 (2009).
- S. M. Sze and K. K. Ng, *Physics of Semiconductor Devices*, 3rd ed., Wiley (2007), Ch. 1 and Appendix
  for Si parameters.

## Review questions

1. The exact Kohn–Sham gap of Si differs from the true gap even with the exact functional. Why? Which
   eigenvalue *does* have a rigorous meaning?
2. Your LDA calculation gives an indirect Si gap of 0.43 eV with `gth-dzvp` and about 2 eV with `gth-szv`.
   Which error is "physics" and which is "numerics"? Propose one test that separates them.
3. Derive $m_{cond}=3/(1/m_l+2/m_t)$ for the 6 Si valleys under a small field along [100]. Evaluate it with
   your Lab 1 masses.
4. Using Clausius–Mossotti, explain why $\varepsilon$ of HfO<sub>2</sub> depends strongly on its crystal
   phase, and why the tetragonal phase is attractive but hard to stabilize.
5. Write the formation-energy expression for an oxygen vacancy in charge state +2. Which terms change
   between O-rich and O-poor conditions, and why must the result be plotted versus $E_F$?
6. A colleague hands you DFT masses and gap for a new 2-D channel material computed with PBE and no
   spin–orbit coupling. List three things you would ask before putting them into TCAD.
