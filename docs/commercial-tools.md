# Commercial tool track (department EDA server)

The course labs are built on open-source tools so that they run offline on a laptop. Industry uses
commercial tools for the same jobs. This page explains how the two map onto each other, how to run
the optional commercial versions of the labs on **the department EDA server (tr220 lab machines)**,
what we verified there, and how to wrap commercial tools as agent tools without wasting shared licenses.

!!! note "Optional"
    Nothing on this page is needed to pass the course. Its purpose is to show that the ideas carry
    over (TCAD deck → Id–Vg, SPICE → delay, simulation → PASS/FAIL, synthesis → area/slack, and an
    agent loop around all of them) and to give you practice with the batch interfaces that industrial
    flows use. All scripts are in `labs/commercial/` in the course repository (see its `README.md`).

## 1. Open-source ↔ commercial mapping

| Course step | Open-source tool used in the labs | Commercial counterparts (installed on the server) | Notes |
|---|---|---|---|
| Atomistic / DFT (W1) | PySCF, Quantum ESPRESSO | (none installed; QuantumATK, VASP elsewhere) | |
| Device TCAD (W2) | DEVSIM + our own 1-D Poisson/drift-diffusion solver | Synopsys **Sentaurus** (SDE, SDevice, SProcess, SVisual) | Sentaurus has calibrated mobility and quantum-correction models, a meshing engine, and process simulation |
| Atomistic reliability (W2/W9 extension) | none | Applied Materials **Ginestra** (defect-level simulation of oxides, RRAM, TDDB) | No open equivalent at the same level. We did not test it (GUI tool). |
| Circuit simulation (W3, W10) | ngspice-41 | Synopsys **HSPICE**, Cadence **Spectre** | Same BSIM4 (level 54) models; netlist dialects differ |
| Library characterization (W3) | our ngspice scripts | Synopsys Library Compiler / PrimeLib, Cadence Liberate | LC is installed but would not start (see the status table) |
| RTL simulation (W4) | Icarus Verilog (`iverilog`) | Synopsys **VCS**, Cadence **Xcelium**, Siemens **Questa** | Commercial simulators add SystemVerilog/UVM, coverage, and speed |
| Formal (W4) | Yosys `sat` / `equiv_*` | Cadence JasperGold, Synopsys VC Formal | not installed |
| Logic synthesis (W5) | Yosys + ABC | Synopsys **Design Compiler**, Cadence **Genus** | DC needs `.db` libraries; Genus reads Liberty `.lib` directly |
| Static timing (W5) | OpenSTA | Synopsys PrimeTime, Cadence Tempus | not installed on the server; Genus/Innovus have built-in timers |
| Place & route (W6) | OpenROAD | Cadence **Innovus** | |
| Parasitic extraction (W6) | OpenRCX (in OpenROAD) | Cadence **Quantus** | |
| DRC / LVS (W6) | Magic, KLayout, Netgen | Siemens **Calibre**, Cadence **PVS** | |
| DfT / ATPG | (outside the course scope) | Siemens **Tessent** | |
| Custom layout / schematic | Xschem, Magic, KLayout | Cadence **Virtuoso** (IC 6.1.8 / IC 23.1) | |

The algorithms behind each pair are the same ones taught in the lectures. The commercial tools are faster on
large designs, have more complete language support, and come with foundry-qualified decks. The open tools
are scriptable, can be inspected, and can be used offline without a license, which matters for agent experiments.

## 2. Logging in and setting up

1. Log in to the department EDA server (tr220 lab machines) with your department account, from campus or
   through the university VPN. Your instructor gives you the hostname:
   ```bash
   ssh <netid>@<tr220 lab machine>
   ```
   Use `ssh -X` only when you need a GUI. Everything on this page runs in batch mode.
2. **Do not work in your home directory.** Home space on the server is small and nearly full. Use a
   per-user scratch directory and delete large outputs when you are done:
   ```bash
   mkdir -p /tmp/acd_$USER && cd /tmp/acd_$USER
   git clone <course repo URL> repo
   ```
3. Load the environment (bash):
   ```bash
   source /tmp/acd_$USER/repo/labs/commercial/env.sh
   ```
   `env.sh` adds the tool `bin` directories to `PATH` and imports the license settings from the department's
   own setup scripts (`/opt/scripts/*`), so no license server names are stored in this public repository. If
   you use tcsh, `source /opt/scripts/setup_all_csh.sh` sets up Cadence and Mentor/Siemens. For Synopsys,
   use `/opt/scripts/sentaurus_setup.sh` and add the tool `bin` directories listed in `env.sh` yourself.
   Check the result:
   ```bash
   env | grep -E 'LM_LICENSE_FILE|SNPSLMD_LICENSE_FILE|CDS_LIC_FILE' | sed 's/=.*/=<set>/'
   which sde sdevice hspice vcs dc_shell genus innovus xrun spectre vlog vsim calibre
   ```
4. Open-PDK files. The server has no SKY130 installation. Copy the few open SKY130 files you need
   (Apache-2.0) from your laptop's `$PDK_ROOT/sky130A`:
   ```bash
   # on your laptop
   labs/commercial/week03_hspice/prepare_models.sh $PDK_ROOT/sky130A /tmp/sky130_models
   scp -r /tmp/sky130_models <netid>@<server>:/tmp/acd_<netid>/
   scp $PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib <netid>@<server>:/tmp/acd_<netid>/
   ```
   Never copy foundry (non-open) PDK files, vendor libraries or license files into the course repository.

Install versions found on the server (December 2026): Sentaurus W-2024.09-SP1, HSPICE U-2023.03,
VCS W-2024.09-SP2-1, Design Compiler U-2022.12-SP7-1, Library Compiler W-2024.09-SP3,
Genus 21.19-s055_1, Innovus v21.18-s099_1, Xcelium 22.03, Spectre 23.1.0.802.isr17, Questa 2024.3_2,
Calibre v2024.4_12.9 (and 2026.3), Tessent 2024.4, Virtuoso IC 6.1.8 / IC 23.1, Quantus 24.1, PVS 24.1,
Ginestra 6.2.1.

## 3. Verification status

Verified on **2026-12-21** by the course staff, in batch mode, using `labs/commercial/env.sh`. The categories are:

* **ran**: the mini-lab ran end to end and produced the numbers shown.
* **license OK**: the tool started and checked out a license for a trivial batch job, but the mini-lab was not completed.
* **no license**: the tool started but license checkout failed.
* **broken**: the tool did not start, for a non-license reason.
* **not tested**.

| Tool | Version | Status | Evidence |
|---|---|---|---|
| Sentaurus SDE + SDevice | W-2024.09-SP1 | **ran** | Week 2 deck: 4,142-vertex mesh, Id–Vg in 28 s wall time |
| HSPICE | U-2023.03 | **ran** | Week 3 inverter; `lic: Checkout 1 hspice` appears in the `.lis` |
| VCS | W-2024.09-SP2-1 | **ran** | `RESULT: PASS checks=2130 errors=0` |
| Xcelium (`xrun`) | 22.03 | **ran** | `RESULT: PASS checks=2129 errors=0` |
| Spectre | 23.1.0.802.isr17 | **license OK** | RC transient: `spectre completes with 0 errors`; sky130 inverter not attempted |
| Design Compiler | U-2022.12-SP7-1 | **license OK** (start-up only) | `dc_shell -x "puts DC_OK; exit"` ran. A `.db` library is needed for synthesis, and Library Compiler is broken (next row), so mac8 was not synthesized with DC |
| Library Compiler (`lc_shell`) | W-2024.09-SP3 | **broken** | exits at start-up: `symbol lookup error: /lib64/libkrb5.so.3: undefined symbol krb5int_c_deprecated_enctype` (system library conflict, not a license problem) |
| Genus | 21.19-s055_1 | **ran** | Week 5 mac8 synthesis: 421 cells, 3,493 µm², slack 0.000 ns (met) at 5 ns |
| Innovus | v21.18-s099_1 | **ran** (with caveats) | Week 6 mac8 place and route to GDS, post-route WNS +0.031 ns. The power grid has opens (VPWR/VGND only), so the layout is not signoff-clean |
| Questa (`vlog`/`vsim`) | 2024.3_2 | **no license** | `vlog` compiled the testbench; `vsim -batch` stopped with "Unable to checkout a license". The Mentor license port listed in the department scripts refused connections on the test date. `vsim -c` also needs `libXext.so.6`, which is not installed |
| Calibre | v2024.4_12.9 | **not tested** (version only) | `calibre -version` works. A DRC run would probably fail for the same reason as Questa (same license server) |
| Tessent, PVS, Quantus, Virtuoso, Ginestra | | **not tested** | |

!!! warning "Status changes"
    License pools, expiry dates and server ports change. Some Synopsys runs print
    `Error: License feature sde_all already expired` and then continue normally, because the tool falls back
    to another feature. Judge success by the exit status and by the outputs, not by searching the log for "Error".

## 4. Per-week commercial variants

All commands assume `source labs/commercial/env.sh` and a scratch working directory under `/tmp`.

### Week 2: Sentaurus 2-D nMOSFET, Id–Vg, Vt and SS

Files: `labs/commercial/week02_sentaurus/`

* `nmos2d_sde.scm` (SDE/Scheme): a 2-D bulk nMOSFET with Lg = 150 nm, 4 nm SiO2, Na = 5×10^17 cm^-3 p-substrate,
  Gaussian n+ (10^20 cm^-3) source/drain with Xj ≈ 50 nm, a metal gate, and mesh refinement in the channel and oxide.
* `nmos2d_idvg_des.cmd` (SDevice): drift-diffusion with doping-dependent, high-field-saturation and Lombardi
  (surface) mobility, Slotboom band-gap narrowing and SRH recombination. The drain is ramped to 50 mV,
  then the gate is swept from −0.3 V to 1.8 V. Gate work function is 4.10 eV (n+-poly-like).
* `extract_vt_ss.py`: parses the DF-ISE `.plt` file with the standard library only (the server's python3 has
  no numpy) and prints JSON.

```bash
cd /tmp/acd_$USER && repo/labs/commercial/week02_sentaurus/run.sh /tmp/acd_$USER/week02
# equivalent to:
sde -e -l nmos2d_sde.scm              # -> nmos2d_msh.tdr  (~4 s)
sdevice nmos2d_idvg_des.cmd           # -> idvg_lin_des.plt (~30 s, 1 core)
python3 extract_vt_ss.py idvg_lin_des.plt --lg 0.15 --vd 0.05
```

Observed output (2026-12-21, run time 34 s):

```json
{"points": 52, "vd_V": 0.05, "Vt_cc_V": 0.3118, "Vt_gm_V": 0.3306, "SS_mV_per_dec": 79.2943,
 "Ion_A_per_um_at_vgmax": 7.08e-05, "Ioff_A_per_um_at_vg0": 1.37e-10}
```

Vt from the constant-current method (Id = 10^-7 A·W/L) is 0.31 V. The max-gm extrapolated Vt is 0.33 V.
SS = 79 mV/dec is above the 60 mV/dec room-temperature limit, which is expected for a 150 nm bulk device with
a 4 nm oxide: depletion and interface capacitance give a body factor $m = 1 + C_{dep}/C_{ox} \approx 1.3$.
Currents are per µm of width, because a 2-D simulation assumes a unit width.

!!! tip "Compare with the open-source lab"
    Week 2 uses DEVSIM and a 1-D Poisson solver. Put the same Na, tox and work function into the open lab and
    compare Vt. The two results differ because of short-channel effects (2-D) and the mobility models. List which
    physics each tool includes before deciding which number to trust.

### Week 3: HSPICE sky130 inverter

Files: `labs/commercial/week03_hspice/`

The open SKY130 models are written for ngspice. HSPICE reads the BSIM4 (level 54) model cards after two
mechanical edits, which `prepare_models.sh` makes in your copy:

1. ngspice brace expressions `{expr}` are changed to HSPICE quoted expressions `'expr'`.
2. Mismatch terms `MC_MM_SWITCH*AGAUSS(...)` are replaced by `0`. HSPICE does not accept `AGAUSS` inline in a
   model card, and the switch is 0 for the nominal corner anyway.

`sky130_tt_hspice.inc` includes only the six files that `nfet_01v8`/`pfet_01v8` need, instead of the ngspice
`sky130.lib.spice` chain (about 60 files). It keeps `.option scale=1.0u`, so `w=0.65` means 0.65 µm.

```bash
./prepare_models.sh $PDK_ROOT/sky130A sky130_models      # on the laptop, then scp sky130_models to the server
./run.sh /tmp/acd_$USER/sky130_models /tmp/acd_$USER/week03
#   hspice inv_sky130.sp -o inv ; python3 parse_hspice.py inv
```

Observed (inverter with inv_1 sizes Wn = 0.65 µm, Wp = 1.0 µm, L = 0.15 µm, 5 fF load, 20 ps input edges, tt, 27 °C):

```json
{"errors": [], "license_checkout": true, "vm": 0.8531, "tphl": 2.32e-11, "tplh": 3.643e-11,
 "tpd": 2.982e-11, "gain_max": 12.4, "vil": 0.7125, "vih": 0.9675}
```

Cross-check: the same netlist in ngspice-41 with `sky130.lib.spice tt` gives VM = 0.8531 V (identical),
tpHL = 23.7 ps and tpLH = 37.1 ps, within 2 % of HSPICE. The small delay difference comes from time-step
control and integration settings. The device models are the same.

### Week 4: VCS / Xcelium / Questa simulation of mac8

Files: `labs/commercial/week04_sim/` (`tb_mac8.v`, `run.sh`)

`tb_mac8.v` is a plain Verilog-2001 self-checking testbench. It contains a reference model, directed corner cases
(extremes, clr-over-en priority, 20-bit wrap-around, asynchronous reset during operation) and 2,000 random cycles
with a fixed seed. It runs unchanged on iverilog, VCS, Xcelium and Questa. A mutation test (clr priority broken
on purpose) gave `RESULT: FAIL ... errors=1542`, so the checker catches real bugs.

```bash
./run.sh all /tmp/acd_$USER/week04      # or: vcs | xrun | questa
# VCS:     vcs -full64 -q +v2k -timescale=1ns/1ps mac8.v tb_mac8.v -o simv && ./simv
# Xcelium: xrun -q -64bit -timescale 1ns/1ps mac8.v tb_mac8.v -top tb_mac8
# Questa:  vlib work && vlog mac8.v tb_mac8.v && vsim -64 -batch tb_mac8 -do "run -all; quit -f"
```

Observed: `SIM vcs PASS RESULT: PASS checks=2130 errors=0` (compile + run under 5 s) and
`SIM xrun PASS RESULT: PASS checks=2129 errors=0`. iverilog also gives 2129 checks. VCS counts one more check
because it orders the final `@(negedge clk)` and `$finish` events differently. It is not an error.
Questa: `TOOL_ERROR` (no license, see the status table).

Xcelium stops with `*F,CUMSTS: Timescale directive missing` unless you pass `-timescale`, because `mac8.v` has no
`` `timescale `` line. Errors like this are why agent wrappers should return the first error line, not only "failed".

### Week 5: Genus (or DC) synthesis of mac8

Files: `labs/commercial/week05_synth/` (`genus_mac8.tcl`, `mac8.sdc`, `run.sh`)

The constraints are the same as in the open Week 5 lab: 5 ns clock, 20 % input and output delays, `inv_2` driving
cell, 5 fF output load, 0.1 ns clock uncertainty. Genus reads `sky130_fd_sc_hd__tt_025C_1v80.lib` directly and
uses the same don't-use list (`*lpflow*`, `*probe*`).

```bash
./run.sh /tmp/acd_$USER/sky130_fd_sc_hd__tt_025C_1v80.lib /tmp/acd_$USER/week05
#   genus -no_gui -batch -files genus_mac8.tcl   (reports/area.rpt, reports/timing.rpt, mac8_genus.v)
```

Observed (2026-12-21, Genus 21.19-s055_1, medium effort, about 30 s, reproduced twice):

| Metric (tt, 25 °C, 1.80 V, 5 ns clock) | Genus | Open flow (Yosys + ABC, OpenSTA; Week 5 lab) |
|---|---|---|
| Cells | 421 | 448 |
| Cell area | 3,493 µm² | 4,075 µm² |
| Worst setup slack | 0.000 ns (met; critical path b[1] → acc_reg[19]/D, data path 3.72 ns) | −2.42 ns |
| Power (vectorless, default activity) | 1.11 mW (60 % internal, 40 % switching, leakage ≈ 1.5 nW) | (not reported in the same form) |

Genus meets 5 ns with about 14 % less area. Its critical path is a carry-save multiplier tree (`csa_tree_*`
instances, full adders `fa_1`, `maj3_1`), which Genus builds for the `acc + a*b` operator. Yosys/ABC maps a
generic multiplier and an adder separately. Do not over-read the comparison, for three reasons. (1) Genus
optimizes until slack is exactly zero and then stops, so "0.000 ns" means "just met", not margin.
(2) Genus times with the library's default wire-load model ("Small"), while OpenSTA in the Week 5 lab uses no
wire load. (3) The two timers model slew and the input driving cell in slightly different ways. To compare
cleanly, load `mac8_genus.v` into OpenSTA with the Week 5 SDC (Exercise idea: do this, then do the reverse and
time the Yosys netlist in Genus with `read_netlist`).

!!! note "Design Compiler"
    Design Compiler would need the Liberty file compiled to `.db` with Library Compiler (`read_lib` /
    `write_lib`), and `lc_shell` does not start on the server at the moment (see the status table).

### Week 6: Innovus place and route (runs; power grid not clean)

Files: `labs/commercial/week06_innovus/` (`innovus_mac8.tcl`, `mmmc.tcl`, `run.sh`)

The flow is: one tt MMMC view, then `init_design` with `sky130_fd_sc_hd__nom.tlef` + `sky130_fd_sc_hd.lef` and the
Genus netlist, then floorplan (aspect 1, 55 % utilization), met5/met4 ring, met4 stripes, `sroute`,
`place_opt_design`, `ccopt_design` (CTS), `routeDesign`, `optDesign -postRoute`, and finally reports and GDS.

```bash
./run.sh /tmp/acd_$USER/sky130_hd /tmp/acd_$USER/week05/mac8_genus.v /tmp/acd_$USER/week06
#   innovus -no_gui -batch -files innovus_mac8.tcl
```

Observed (2026-12-21, Innovus 21.18, about 2 min wall time, 4 threads):

* 437 standard cells after optimization and CTS, 3,577 µm² cell area, core 80.96 µm × 78.88 µm, 56 % density.
* Post-route setup WNS = +0.031 ns, TNS = 0 (reg-to-reg WNS +0.82 ns). Total signal wire length is 7,889 µm.
  Innovus reports 1.01 mW total power.
* `mac8.gds` was written.
* **Not clean.** `verify_connectivity` reports 530 opens, and all of them are on VPWR/VGND: the met1 follow-pins
  are not fully connected to the ring and stripes. No signal net is open. `verifyGeometry` reports 521 `OVERLAP`
  items between li1 obstructions of abutting cells, which is a known artifact of the sky130 cell LEF obstructions
  rather than a routing error. No Calibre DRC/LVS was run. The power-grid fix (follow-pin generation with
  `sroute -connect {corePin}` and the right via rules for sky130) was outside our 20-minute time box.
* There is no sky130 QRC tech file, so extraction uses Innovus's LEF-based estimates. Post-route timing here is
  less accurate than OpenROAD + OpenRCX with the open sky130 RC rules.

The two necessary fixes we hit are useful examples for agent wrappers. `addRing -width 1.0` fails with IMPPP-135
(the sky130 met5 minimum width is 1.6 µm). `optDesign -postRoute` stops with IMPOPT-6080 unless you first run
`setAnalysisMode -analysisType onChipVariation`.

## 5. Wrapping commercial tools as agent tools (Week 8 onward)

The Week 8 pattern (JSON-schema tools, structured observations, a budget, a governance gate) works for commercial
tools too. These tools differ from open-source ones in four ways that matter to an agent:

1. **Batch only.** Every tool has a non-GUI mode: `sde -e -l file.scm`, `sdevice file.cmd`, `hspice deck -o base`,
   `spectre -64 deck +log f`, `vcs ... && ./simv`, `xrun -q`, `vsim -batch -do`, `dc_shell -f script.tcl`,
   `genus -no_gui -batch -files script.tcl`, `innovus -no_gui -batch -files script.tcl`, `calibre -drc -hier rules`.
   The agent must never start a GUI: a GUI holds a license while waiting for input that never comes.
2. **Large logs.** An HSPICE `.lis` or a Genus log can be megabytes long. The tool wrapper must parse it and return
   a few numbers (`parse_hspice.py`, `extract_vt_ss.py`), plus the first few error lines if something failed.
   A 4B local model cannot read the raw log.
3. **License checkout failure is a tool error, not a design result.** The wrapper must classify the outcome as
   `OK`, `LICENSE_UNAVAILABLE` (retry later; do not change the design), `TOOL_ERROR` (fix the deck or script),
   or `TIMEOUT`. Otherwise an agent that sees "failed" will start changing transistor widths to work around an
   empty license pool. As noted above, some "license expired" messages are harmless fallbacks, so classify using
   the exit status as well as the text.
4. **Seats are shared and finite.** On the test date, HSPICE reported "10 (in use) / 50 (total) floating licenses",
   and those seats are shared by the whole department. An agent that launches 16 parallel sweeps can lock out your
   classmates. Limit concurrency per license feature, not per CPU.

`labs/commercial/week08_wrap/eda_tool.py` implements these points using the standard library only:

```bash
python3 eda_tool.py --feature hspice --slots 2 --cwd /tmp/acd_$USER/w3 --timeout 300 -- hspice inv_sky130.sp -o inv
# {"status": "OK", "rc": 0, "seconds": 0.9, "detail": [], "log": ".../tool.log", "tail": []}
./selftest.sh      # fake tools: OK / LICENSE_UNAVAILABLE / TOOL_ERROR / TIMEOUT / expired-but-fallback -> all pass
```

`SeatLock` is a counting lock built from `flock` on N lock files per feature. All of a user's agents on the
machine share it, so `--slots 2` means at most two hspice seats for that user, however many agents are running.
In an `acd.tools.ToolRegistry`, do not expose `run_eda` directly. Expose narrow, typed tools such as
`simulate_inverter(wn_um, wp_um)` or `synth_mac8(clock_ns)`. Each one writes the deck from a template, calls
`run_eda`, parses the result, and returns at most about ten numbers. Agents in this course run on a local LLM.
Keep it that way in the commercial track: the agent loop runs on your laptop or on the server, and only the
tool calls use the licensed binaries. Do not send logs or proprietary libraries to a cloud service.

## 6. License etiquette

* Use batch mode. Close GUIs (Sentaurus Workbench, Virtuoso, Verdi, Innovus GUI) as soon as you are done.
  An idle GUI still holds a seat.
* Always set a timeout (`timeout 900 ...` or the wrapper's `--timeout`). A killed process releases its license.
  Check for leftover processes with `ps -u $USER`.
* Limit agent parallelism to one or two seats per tool per student. Run large sweeps at night and tell the
  instructor beforehand.
* Do not request more cores or tokens than you need. For example, `setMultiCpuUsage` in Innovus can check out
  additional licenses.
* Work in `/tmp/acd_$USER`, delete meshes, `.tdr` and waveform files when done (`rm -rf /tmp/acd_$USER/week02`),
  and never fill the shared home file system.
* Never copy license files, license server names, vendor libraries, foundry PDK files or vendor documentation into
  your repository or into an LLM prompt. The course repository is public.
