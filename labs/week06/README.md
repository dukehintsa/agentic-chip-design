# Week 6 lab — mac8 from RTL to GDSII (OpenROAD + magic + netgen)

Full instructions, expected output and exercises: `docs/tutorials/week06.md`
(published as *Lab 6 · OpenROAD to GDSII* on the course site).

```bash
bash labs/week06/run_all.sh            # baseline + utilisation sweep + 5 ns run, ~7 min
python labs/week06/run_lab.py --quick  # baseline only, ~1.5 min
python labs/week06/flow.py --help      # one flow run from the command line, all knobs
```

Python API (used by the Week 12 PPA agent):

```python
from flow import run_flow, KNOBS
m = run_flow("labs/common/rtl/mac8.v", "mac8", clock_ns=10.0, out_dir="runs/week06/try",
             core_util=0.4, place_density=0.6, synth_abc="delay")
print(m["ok"], m["failed_stage"], m["wns_ns"], m["drc_violations"], m["lvs_match"])
```

Files: `flow.py` (staged flow, knobs, parsers), `run_lab.py` (driver + figures), `run_all.sh`.
Outputs go to `runs/week06/<tag>/` (per-stage `.odb`, logs, `mac8.def/.gds/.spef`, reports,
`metrics.json`).
