# Lab 2 - Nanosheet electrostatics, DEVSIM TCAD and a compact-physics GAA model

Full instructions: `docs/tutorials/week02.md` (course site: Tutorials -> Lab 2).

```bash
bash labs/week02/run_all.sh            # ~1 min; uses runs/week01/si_params.json if present
```

| path | what | fidelity |
|---|---|---|
| `ps1d.py` | self-consistent 1-D Poisson-Schroedinger solver for an oxide/Si/oxide sheet | teaching solver (hard walls, parabolic bands) |
| `devsim_tcad.py` | DEVSIM drift-diffusion pn diode I-V and MOS-C quasi-static C-V | real TCAD engine, minimal physics deck |
| `device.py` | 2-D Laplace scale-length + top-of-barrier transport model of a GAA nanosheet, Dit sweep, Monte-Carlo variability | quasi-2-D compact physics, not full TCAD |
| `run_lab.py` | runs (a)-(c), writes `runs/week02/` (idvg.csv, cgg.csv for Week 3) and figures | |

Output columns: `idvg.csv` = `vg, vd, id_A_per_um` (A per um of W_eff = 2(W+T));
`cgg.csv` = `vg, vd, cgg_fF_per_um, cgg_F_per_cm2`. Metadata in `idvg.json`.
