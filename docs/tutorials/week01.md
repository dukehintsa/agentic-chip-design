# Lab 1: Si Band Structure, Band Gap and Effective Masses with Periodic DFT

| | |
|---|---|
| **Goal** | Run a periodic Kohn–Sham DFT calculation of bulk Si entirely offline with PySCF. Produce an $E(a)$ curve, the band structure along L–Γ–X, the DOS, the indirect gap, and electron/hole effective masses. Write them, with provenance, to `runs/week01/si_params.json` for Week 2. |
| **Prerequisites** | [Setup](../setup.md) done (Python env with `pyscf` ≥ 2.3, numpy, scipy, matplotlib). [Lecture 1](../lectures/week01.md). |
| **Time** | 2–3 h including exercises. The automated run takes **about 6–8 min** with `OMP_NUM_THREADS=4` on a quiet 4-core machine. On the shared reference machine it took 431 s at a load average of about 5, 971 s at about 9 (the run shown below), and 1548 s when memory was also short (a local LLM server held 7.5 GB of the 11 GB) and the system was swapping. `--nk-scan 3` saves roughly a third of the time and moves $a_0$ by about 0.02 Å. `--fast` takes about 2 min. |
| **Code** | [`labs/week01/`](https://github.com/dukehintsa/agentic-chip-design/tree/main/labs/week01) |
| **Outputs** | `runs/week01/`: `si_params.json`, `si_bands_LGX.csv`, `si_dos.csv`, `si_eos.csv`, `si_dft.log`, figures (also copied to `docs/assets/week01/`) |

!!! note "Offline check"
    PySCF ships the GTH pseudopotentials (`gth-pade`, `gth-pbe`) and the GTH Gaussian basis sets inside the
    Python package, so this lab needs no downloads and no network. To verify, disconnect, or run under
    `unshare -n` on Linux, and execute `pytest tests/test_week01.py`. The tiny Γ-point SCF test exercises the
    same data files. No LLM is used this week.

## 0. Run everything once

```bash
source setup/acd_env.sh
export OMP_NUM_THREADS=4
bash labs/week01/run_all.sh          # or: --fast (smoke run, writes to runs/week01/fast/)
```

Reference output (LDA, `gth-dzvp`, 4×4×4 k-mesh):

```text
[w1] PySCF periodic DFT: xc=lda basis=gth-dzvp pseudo=gth-pade OMP_NUM_THREADS=4
[w1] scan a = 5.360 A   E = -7.539778 Ha/cell   (92 s)
[w1] scan a = 5.420 A   E = -7.542015 Ha/cell   (76 s)
[w1] scan a = 5.480 A   E = -7.543250 Ha/cell   (94 s)
[w1] scan a = 5.540 A   E = -7.543612 Ha/cell   (167 s)
[w1] scan a = 5.600 A   E = -7.543157 Ha/cell   (189 s)
[w1] Birch-Murnaghan: a0 = 5.535 A (exp 5.431), B0 = 79 GPa (exp ~98)
[w1] SCF at a = 5.431 A, 4x4x4 mesh (8 irreducible k): E = -7.542312 Ha (194 s)
[w1] NSCF bands at 90 k-points (153 s)
[w1] VBM at Gamma; CBM along Gamma-X at k = 0.84 (2pi/a)  (exp ~0.85)
[w1] indirect gap Eg = 0.432 eV   direct gap at Gamma = 2.533 eV   (exp 1.12 / 3.4 eV)
[w1] X1c - VBM = 0.578 eV,  L1c - VBM = 1.397 eV
[w1] electron: m_l = 0.921, m_t = 0.187  (exp 0.916 / 0.191);  m_dos = 1.051 (exp 1.08), m_cond = 0.255 (exp 0.26)
[w1] holes: m_hh[100] = 0.253, m_hh[111] = 0.624, m_lh[100] = 0.159, m_lh[111] = 0.094;  m_h,dos ~ 0.483 (exp ~0.55 at 4 K, 0.81 at 300 K)
[w1] wrote /mnt/d/ECE999/agentic-chip-design/runs/week01/si_params.json  total runtime 971 s
```

Then work through the steps to understand what each line means.

## Step 1: Build the cell

Diamond Si is an fcc lattice with a two-atom basis. `si_cell()` uses the primitive vectors
$\mathbf a_1 = \tfrac a2(0,1,1)$, $\mathbf a_2 = \tfrac a2(1,0,1)$, $\mathbf a_3 = \tfrac a2(1,1,0)$,
with atoms at $(0,0,0)$ and $(\tfrac a4,\tfrac a4,\tfrac a4)$. Each Si contributes 4 valence electrons,
so the cell has 8 electrons and 4 doubly occupied bands. Try it interactively:

```python
import sys; sys.path.insert(0, "labs/week01")
import si_dft
cell = si_dft.si_cell(5.431, basis="gth-dzvp", xc="lda")
print(cell.nelectron, cell.nao, cell.mesh)      # 8 26 [36 36 36]: 13 Gaussian functions per Si
```

Checkpoint: `cell.nao` is 26 for `gth-dzvp` and 8 for `gth-szv` (one $s$ + three $p$ per atom).

## Step 2: SCF with symmetry and density fitting

```python
--8<-- "labs/week01/si_dft.py:scf"
```

- `space_group_symmetry=True` reduces the 64-point 4×4×4 mesh to 8 irreducible k-points. Lab time
  drops by roughly 5×.
- `.density_fit()` (Gaussian density fitting, GDF) approximates the Coulomb integrals with an auxiliary
  basis. It is much faster than the default FFT-based integrals for this cell size.
- `run_scf` **raises** if the SCF did not converge. Never pass an unconverged number downstream.
- `band_energies()` performs the **NSCF** step. It unfolds the orbitals to the full mesh, builds the
  converged Kohn–Sham potential once, and diagonalizes $H(\mathbf k)$ at arbitrary k-points: 90 of them
  in one call (path + mass stencils + DOS mesh).

!!! warning "k-point units"
    PySCF expects **absolute k in bohr⁻¹**. The lab keeps k in Cartesian units of $2\pi/a$ and converts
    with `to_abs()`. If you pass Å⁻¹ (or fractional coordinates), you get eigenvalues at the wrong k with
    no error. While developing this lab we got an "X-point gap" of 2.4 eV this way. Sanity check:
    $|X| = 2\pi/a = 1.157$ Å⁻¹ $= 0.612$ bohr⁻¹.

## Step 3: Lattice constant from E(a)

The lab computes the total energy at 5 lattice constants (4×4×4 mesh) and fits a third-order
Birch–Murnaghan equation of state:

$$
E(V) = E_0 + \frac{9V_0B_0}{16}\Big\{\big[(V_0/V)^{2/3}-1\big]^3B_0' + \big[(V_0/V)^{2/3}-1\big]^2\big[6-4(V_0/V)^{2/3}\big]\Big\}.
$$

![E(a)](../assets/week01/si_eos.png)

Reference result: $a_0 = 5.535$ Å and $B_0 = 79$ GPa, against experimental values of 5.431 Å (+1.9 %) and
98 GPa (−20 %). The five scan points (5.36–5.60 Å) bracket the minimum, and the energies are in
`si_eos.csv`.

!!! info "Is that an LDA error?"
    Not mainly. Plane-wave LDA gives $a_0 \approx 5.40$ Å for Si, 0.5 % *below* experiment. Our larger value
    comes from the incomplete Gaussian basis (and, to a lesser extent, density fitting). A k-mesh test shows
    how sensitive the scan is: a 3×3×3 mesh puts the minimum at about 5.56 Å, and the total energy at
    5.43 Å changes by 17 mHa going from 3×3×3 to 4×4×4. **For this reason we compute bands at the
    experimental lattice constant**, which is standard practice whenever the equilibrium value from a given
    setup is known to be off.

## Step 4: Band structure and DOS

![Si bands and DOS](../assets/week01/si_bands_dos.png)

Read the figure:

- **VBM at Γ** (three degenerate bands without spin–orbit coupling).
- **CBM on the Δ line at 0.84 $X$** (experiment: 0.85). Six equivalent valleys, so Si is indirect.
- The lowest CB at L sits 1.40 eV above the VBM, and at X 0.58 eV.
- The valence band is 12.1 eV wide (experiment ≈ 12.5 eV).
- The dashed lines show the conduction bands after the **scissor** shift of +0.69 eV that sets the
  indirect gap to 1.12 eV.

`si_bands_LGX.csv` contains the band energies (relative to the VBM) along the path, and `si_dos.csv` the
Gaussian-broadened DOS (σ = 0.25 eV) on the 8×8×8 irreducible mesh.

## Step 5: Effective masses

```python
--8<-- "labs/week01/si_dft.py:mass"
```

The lab finds the CBM along Γ–X (parabolic refinement of the path minimum). It then evaluates five
points with $\delta k = 0.03\cdot 2\pi/a$ along (longitudinal) and perpendicular to (transverse) the
valley axis, and five points from Γ along [100] and [111] for the holes.

![Mass fits](../assets/week01/si_mass_fits.png)

| quantity | Lab 1 (LDA, DZVP, 4×4×4) | experiment / reference | |
|---|---|---|---|
| $m_l$ | 0.921 | 0.916 | cyclotron resonance |
| $m_t$ | 0.187 | 0.191 | |
| $m_{dos,e}=6^{2/3}(m_lm_t^2)^{1/3}$ | 1.051 | 1.08 | |
| $m_{cond,e}=3/(1/m_l+2/m_t)$ | 0.255 | 0.26 | |
| $m_{hh}$ [100] / [111] | 0.253 / 0.624 | ≈ 0.28 / 0.72 | from Luttinger parameters, no SOC |
| $m_{lh}$ [100] / [111] | 0.159 / 0.094 | ≈ 0.20 / 0.14 | |
| $m_{h}^*$ (parabolic DOS average) | 0.483 | ≈ 0.55 (4 K), 0.81 (300 K, incl. non-parabolicity) | |

Checkpoint: the electron masses agree with experiment to within 3 %, even though the gap is off by
60 %. The hole masses are 10–30 % too light. That is expected from LDA: the too-small gap strengthens the
$\mathbf k\cdot\mathbf p$ coupling between valence and conduction bands, which lightens the bands.
Spin–orbit coupling, which is not included here, also matters for holes.

## Step 6: What goes into `si_params.json`

```json
{
  "material": "Si (diamond)",
  "method": {"code": "PySCF pbc", "xc": "LDA", "basis": "gth-dzvp", "pseudo": "gth-pade", "kmesh_scf": [4, 4, 4], "kmesh_scan": [4, 4, 4], "kmesh_dos": [8, 8, 8], "density_fitting": "GDF", "fast_mode": false},
  "lattice_constant_A": 5.5353,
  "lattice_constant_exp_A": 5.431,
  "bulk_modulus_GPa": 78.6,
  "bands_computed_at_a_A": 5.431,
  "Eg_dft_eV": 0.4322,
  "Eg_direct_Gamma_dft_eV": 2.533,
  "Eg_exp_eV": 1.12,
  "Eg_corrected_eV": 1.12,
  "scissor_shift_eV": 0.6878,
  "Eg_correction_note": "Scissor operator: conduction bands rigidly shifted so the indirect gap equals the experimental 1.12 eV (300 K). Justification: LDA/PBE underestimate gaps by a nearly k-independent amount in sp semiconductors; HSE06 (~1.2 eV) or GW (~1.1-1.2 eV) would give this without empirical input.",
  "k_cbm_2pi_over_a": 0.84,
  "m_e_l": 0.9207,
  "m_e_t": 0.1871,
  "m_e_dos": 1.0508,
  "m_e_cond": 0.2548,
  "m_e_star": 0.2548,
  "m_e_star_note": "conductivity mass 3/(1/ml+2/mt); use m_e_t (~0.19) for (100) confinement quantization",
  "m_hh_100": 0.2535,
  "m_hh_111": 0.6245,
  "m_lh_100": 0.1586,
  "m_lh_111": 0.0936,
  "m_h_star": 0.483,
  "m_h_star_note": "parabolic DOS mass (m_hh^1.5+m_lh^1.5)^(2/3), direction-averaged, no spin-orbit",
  "eps": 11.7,
  "eps_source": "literature static dielectric constant of Si (NOT computed here)",
  "eps_penn_estimate": 12.95,
  "eps_penn_note": "Penn model 1+(hbar*wp/E_P)^2 with DFT-free inputs: 4 valence e per atom (32 per cubic cell), E_P=4.8 eV",
  "chi_eV": 4.05,
  "chi_source": "literature electron affinity of Si (needs a slab calculation; exercise)",
  "runtime_s": 965.9
}
```

Notice the provenance fields: `eps_source` says the dielectric constant is a **literature** value, and
`Eg_correction_note` explains the scissor. Week 2's Poisson–Schrödinger solver reads `m_e_l`, `m_e_t`,
`eps`, `Eg_corrected_eV` and `chi_eV` from this file. The Penn-model estimate `eps_penn_estimate`
(≈ 13) is a sanity check, not an input.

## Step 7: Basis-set error that looks like physics

Run the fast mode with a minimal basis and compare:

```bash
python labs/week01/si_dft.py --fast --basis gth-szv --out /tmp/w1_szv
```

Reference output (excerpt; `--fast` uses a 2×2×2 mesh, so compare with the `--fast` DZVP run, not the full one):

```text
[w1] indirect gap Eg = 1.712 eV   direct gap at Gamma = 2.781 eV   (exp 1.12 / 3.4 eV)
[w1] X1c - VBM = 2.728 eV,  L1c - VBM = 2.179 eV
[w1] VBM at Gamma; CBM along Gamma-X at k = 0.64 (2pi/a)  (exp ~0.85)
```

For comparison, `--fast` with `gth-dzvp` gives a gap of 0.24 eV with the CBM at 0.84 $X$. On a 3×3×3 mesh
the SZV conduction band at 0.85 $X$ lies about 2.2 eV above the VBM. The minimal basis gets both the gap
*and* the position of the CB minimum wrong (0.64 instead of 0.85 $X$, and X lies above L).

A minimal basis cannot describe the antibonding conduction states, so the "gap" is several times too
large. Notice that this number lies closer to experiment than the correct LDA answer, for entirely the wrong
reason. Always converge the basis before interpreting a gap.

## Quantum ESPRESSO: the plane-wave alternative

Quantum ESPRESSO's `pw.x` is installed in the course environment (`which pw.x`), but **no
pseudopotential files are shipped**, so it cannot run offline here. With network access once, you would
download an LDA or PBE norm-conserving set (e.g. PseudoDojo or SSSP) and run:

```text
&control  calculation='scf', prefix='si', pseudo_dir='./pseudo' /
&system   ibrav=2, celldm(1)=10.263, nat=2, ntyp=1, ecutwfc=30 /
&electrons conv_thr=1e-10 /
ATOMIC_SPECIES
 Si 28.086 Si.pz-vbc.UPF
ATOMIC_POSITIONS crystal
 Si 0.00 0.00 0.00
 Si 0.25 0.25 0.25
K_POINTS automatic
 8 8 8 0 0 0
```

followed by `calculation='bands'` along L–Γ–X and `bands.x`. In plane waves you converge a single number
(`ecutwfc`) instead of choosing a basis family. That is the main practical difference from Step 7. The
plane-wave LDA gap is about 0.47–0.52 eV, depending on the pseudopotential. Our Gaussian result of
0.43 eV is within about 0.1 eV of that.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| Runs for > 15 min | `OMP_NUM_THREADS` unset (oversubscription on a shared machine) or another heavy job. Check `top`. Use `--fast` to check the pipeline first. |
| `RuntimeError: SCF did not converge` | Usually a bad initial guess after editing the scan range. Lower `conv_tol` or start nearer 5.43 Å. |
| `MemoryError` / killed | The 4×4×4 GDF tensors need about 1–2 GB. Close other jobs, or use `--nk 3 --nk-scan 3` and report the lower accuracy. |
| Gap ≈ 2 eV | You are using `gth-szv` (Step 7). |
| Gap negative / weird bands | k-point units (Step 2 warning), or a pseudopotential/functional mismatch (`gth-pbe` with `xc=lda`). |

## Exercises

1. **(25 pts) k-mesh and basis convergence.** Tabulate $E_g$, $m_l$ and $m_t$ for `--nk 3` and `--nk 4`
   (and `--nk 5` if your machine allows), with `gth-dzvp` and `gth-tzvp`. Which quantity converges
   fastest? Report wall times, and estimate the cost of `--nk 6` with `gth-tzv2p` from the scaling you
   observe.
2. **(25 pts) LDA vs PBE.** Run `--xc pbe` (it automatically switches to the `gth-pbe` pseudopotential).
   Compare $E_g$, $a_0$ and the masses with LDA. Then rerun Lab 2 with the PBE file and report the change in
   the nanosheet $V_t$.
3. **(25 pts) Strain.** Apply a 1 % biaxial tensile strain in the (001) plane (scale $x$ and $y$ of the
   lattice vectors by 1.01 and $z$ by $1-2\nu/(1-\nu)\times0.01$, with ν = 0.28). Compute the splitting
   between the [001] (Δ2) and in-plane (Δ4) valleys. Literature deformation potentials give about 67 meV
   per 1 % strain. Explain why this is good for nanosheet electron mobility.
4. **(25 pts, extension) A cheap 2-D or high-κ calculation.** Either (a) a monolayer MoS<sub>2</sub>
   (3 atoms, 15–20 Å vacuum, `gth-szv-molopt-sr`, Γ-centred 6×6×1 mesh) gap at K, or (b) cubic HfO<sub>2</sub>
   (3-atom fluorite cell) gap. Budget at most 30 min of CPU time. Compare with the literature value, and
   explain the size and sign of the discrepancy (functional, basis, missing spin–orbit coupling for Mo/Hf).
