# labs/commercial: commercial-tool variants of the course labs

These are optional versions of the labs that use the commercial EDA tools installed on the department EDA
server (tr220 lab machines). The main labs (`labs/weekNN/`) use only open-source tools and run on a laptop.
You do not need anything in this folder to pass the course.

Full instructions, the open-source/commercial mapping, the verification status and license etiquette are in
[`docs/commercial-tools.md`](../../docs/commercial-tools.md).

| Folder | Week | Tool(s) | What it does | Status (2026-12-21) |
|---|---|---|---|---|
| `env.sh` | all | | bash environment: tool paths, license variables imported from the department setup scripts | used for every run below |
| `week02_sentaurus/` | 2 | Sentaurus SDE + SDevice | 2-D bulk nMOSFET (Lg = 150 nm, tox = 4 nm), Id–Vg at Vd = 50 mV, Vt / SS extraction | verified end to end |
| `week03_hspice/` | 3 | HSPICE | sky130 tt inverter (inv_1 sizes): VTC, VM, VIL/VIH, gain, tpHL/tpLH into 5 fF | verified end to end; matches ngspice |
| `week04_sim/` | 4 | VCS, Xcelium, Questa | self-checking testbench for `labs/common/rtl/mac8.v` | VCS and Xcelium PASS; Questa compiles, but `vsim` gets no license |
| `week05_synth/` | 5 | Genus | mac8 synthesis to sky130_fd_sc_hd tt, 5 ns clock | verified: 421 cells, 3,493 µm², slack 0 ns (met) |
| `week06_innovus/` | 6 | Innovus | place and route of the Genus netlist to GDS | runs: WNS +0.031 ns post-route; power grid has opens, not signoff-clean |
| `week08_wrap/` | 8+ | any | `eda_tool.py`: batch wrapper with license-aware seat locks and failure classification | self-test passes (no commercial tool needed) |

Quick start on the server (work in `/tmp`, not your home directory):

```bash
git clone <course repo> /tmp/acd_$USER/repo && cd /tmp/acd_$USER/repo/labs/commercial
source env.sh
./week04_sim/run.sh vcs            # ~5 s, prints "SIM vcs PASS  RESULT: PASS checks=2130 errors=0"
./week02_sentaurus/run.sh          # ~35 s, prints Vt/SS as JSON
```

The open SKY130 model/Liberty files are not stored in this folder. `week03_hspice/prepare_models.sh` and
`week05_synth/run.sh` explain which files to copy from `$PDK_ROOT/sky130A` (Apache-2.0). Do not commit
vendor libraries, foundry PDK files, tool logs that contain license server names, or license files.
