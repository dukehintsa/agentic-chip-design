# Lab 1 - Bulk Si band structure with periodic DFT (PySCF, offline)

Full instructions: `docs/tutorials/week01.md` (course site: Tutorials -> Lab 1).

```bash
bash labs/week01/run_all.sh            # ~5-8 min on 4 threads; --fast for a ~2 min smoke run
cat runs/week01/si_params.json         # Eg, m*, a0, eps ... consumed by Week 2
```

| path | what |
|---|---|
| `si_dft.py` | E(a) scan, SCF, NSCF bands (L-Gamma-X), DOS, effective-mass fits, writes `si_params.json` |
| `si_plots.py` | figures -> `runs/week01/` and `docs/assets/week01/` |
| `run_all.sh` | non-interactive driver (exit code != 0 on failure) |

Needs: Python 3.11, numpy, scipy, matplotlib, PySCF >= 2.3 (ships the GTH pseudopotentials and basis sets,
so nothing is downloaded). Quantum ESPRESSO is the plane-wave alternative (see the tutorial).
