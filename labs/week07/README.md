# Week 7 lab: system-level integration, DTCO and the midterm mini-flow

Full instructions: `docs/tutorials/week07.md` (course site: *Tutorials -> Lab 7*).

```bash
bash labs/week07/run_all.sh            # (a) + (b) in fast mode, ~3-6 min (first run adds ~2 min of ngspice)
python labs/week07/dtco.py --assumptions
python labs/week07/midterm_flow.py --help
```

| File | Part | What it does |
|------|------|--------------|
| `dtco.py` | a | calibrated analytical model of an N x N systolic array of `mac8` PEs: PE calibration from W5/W6, alpha-power VDD scaling (W3 data + ngspice FO4 check), CACTI-like SRAM model (Horowitz ISSCC 2014 anchors), roofline, package check, nanosheet (W2) what-if, sensitivity, Pareto front |
| `midterm_flow.py` | b | the midterm "atom-to-GDSII" reference chain W1 -> W7 with knobs (`--tsi-nm`, `--phi-m`, `--mt`, `--clock-ns`, `--core-util`, `--vdd`, `--array-n`), `--rerun stage,...`, writes `runs/week07/results.json`, `--diff` prints a propagation table |
| `run_all.sh` | a+b | runs both (fast mode) |

Inputs it reuses: `runs/week01/si_params.json`, `runs/week02/idvg.json`, `runs/week03/{cells,char}.json`,
`runs/week03/sky130_nfet_idvg.csv`, `runs/week04/summary.json`, `runs/week05/` (or a fresh `synth.flow` call),
`runs/week06/*/metrics.json`. Missing inputs fall back to documented constants and are flagged in the output.
