# Week 3 lab: compact models and cell characterization

Full instructions: `docs/tutorials/week03.md` (course site: *Tutorials -> Lab 3*).

```bash
bash labs/week03/run_all.sh      # ~3-5 min; needs ngspice + SKY130 PDK; outputs in runs/week03/
```

| File | Part | What it does |
|------|------|--------------|
| `vsmodel.py` | a | MIT virtual-source model, extraction helpers, least-squares fit, Verilog-A emitter |
| `fit_compact.py` | a | fits Week 2 `runs/week02/idvg.csv` if present, else `data/idvg_reference.csv` |
| `spice.py` | b, c | ngspice runner (`.spiceinit` for SKY130), wrdata reader, VTC/SNM/delay measurements |
| `cells.py` | b | Id-Vg, inverter VTC + noise margins, NAND2, 6T SRAM butterflies, FO4 delay |
| `characterize.py` | c | 4x4 slew x load NLDM of `sky130_fd_sc_hd__inv_1` at tt and ss, Liberty writer, PDK comparison |
| `data/idvg_reference.csv` | a | synthetic Id-Vg from the VS model with known parameters + 3 % noise |

Each script accepts `--reuse` (where applicable) to re-analyse existing ngspice output without re-simulating.
