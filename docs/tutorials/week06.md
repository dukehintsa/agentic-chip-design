# Lab 6 — `mac8` from RTL to GDSII with OpenROAD, magic and netgen

!!! info "Goal"
    Take the course's running design `labs/common/rtl/mac8.v` from Verilog to a DRC-clean,
    LVS-matched GDSII layout in SKY130 (`sky130_fd_sc_hd`) with open-source tools only, and
    understand every stage well enough to change it. The whole flow is one Python function,
    `run_flow()`, whose knobs and metrics are the interface the Week 12 PPA agent will use.

    **Time:** 3 h · **Lecture:** [Week 6 notes](../lectures/week06.md) ·
    **Runtime of the full script:** about 6–9 min on an otherwise idle 4-thread machine (one flow
    run ≈ 1.5–2.5 min, most of it detailed routing); 2–3× longer if the CPU is shared.

## Prerequisites

- Course environment activated (see [Setup](../setup.md)): `yosys` 0.38, `openroad` 2.0,
  `magic` 8.3, `netgen`, `klayout` 0.28, Python 3 with matplotlib; SKY130A PDK under
  `$PDK_ROOT` (the lab finds it with `acd.eda.pdk()`).
- Lab 5 (synthesis + STA of `mac8`) done, so the netlist and timing reports are familiar.
- No network access and no LLM are needed for this lab.

```bash
cd agentic-chip-design
export OMP_NUM_THREADS=4
openroad -version          # 2.0-12381-g01bba3695 (or newer)
yosys -V; magic -dnull -noconsole --version; klayout -v
python -c "from acd.eda import pdk; print(pdk()['tlef'])"
```

## Step 0 — run everything once

```bash
bash labs/week06/run_all.sh          # add --quick for the baseline only (~1.5 min)
```

The script runs five flows (baseline, utilisation 0.25 and 0.55, one deliberate failure and a
5 ns clock; `--full` adds utilisation 0.70), prints a summary table, writes figures to `docs/assets/week06/` and ends with `PASS`.
Outputs go to `runs/week06/<tag>/`. The rest of this page walks through one run stage by stage.

## Step 1 — the flow in one call

`labs/week06/flow.py` is both a library and a CLI. A single run from Python:

```python
import sys; sys.path.insert(0, "labs/week06")
from flow import run_flow
m = run_flow("labs/common/rtl/mac8.v", "mac8", clock_ns=10.0,
             out_dir="runs/week06/try", core_util=0.40, place_density=0.60)
print(m["ok"], m["wns_ns"], m["route_wirelength_um"], m["drc_violations"], m["lvs_match"])
```

or from the shell (every knob is also a flag; `--help` lists them with defaults):

```bash
python labs/week06/flow.py --out runs/week06/try --core-util 0.4 --clock-ns 10
```

The stages, one OpenROAD process each, hand-off through `.odb` checkpoints:

| # | stage | tool | what happens |
|---|---|---|---|
| 0 | `synth` | yosys + ABC | RTL → sky130hd netlist (`synth.v`), `abc -D <period>` or an area script |
| 1 | `floorplan` | OpenROAD ifp/tap/ppl | die/core from utilisation + aspect, `make_tracks`, taps/endcaps, random pins |
| 2 | `pdn` | pdngen | met1 rails, met4/met5 straps + ring, global connections |
| 3 | `gpl` | RePlAce | place (`-skip_io`) → `place_pins` → place again, timing/routability driven |
| 4 | `dpl` | rsz + OpenDP | `repair_design`, tie cells, `detailed_placement`, mirroring |
| 5 | `cts` | TritonCTS + rsz | clock tree, propagated clock, `repair_timing -setup/-hold`, re-legalise |
| 6 | `grt` | FastRoute | global route, antenna repair, guides |
| 7 | `drt` | TritonRoute | detailed route, `check_antennas` |
| 8 | `finish` | OpenROAD | fillers/decaps, OpenRCX → SPEF, post-route STA, power, IR drop, DEF/Verilog out |
| 9 | `gds` | magic | DEF + PDK cell GDS → `mac8.gds`; layout extraction for LVS |
| 10 | `drc` | magic | `drc(full)` on the GDS |
| 11 | `lvs` | netgen | layout SPICE vs. `mac8_pwr.v` |
| 12 | `image` | KLayout | `mac8.png` in batch mode |

??? example "labs/week06/flow.py (click to expand, ~700 lines)"
    ```python
    --8<-- "labs/week06/flow.py"
    ```

Every generated script is saved in `runs/week06/<tag>/scripts/` and every log in
`runs/week06/<tag>/logs/NN_stage.log`, so you can re-run any stage by hand:
`openroad -exit runs/week06/base/scripts/cts.tcl`.

## Step 2 — synthesis and floorplan

```bash
python labs/week06/flow.py --out runs/week06/try --stop-after floorplan
grep -A3 "Chip area" runs/week06/try/synth_stat.txt
grep "Design area" runs/week06/try/logs/01_floorplan.log
```

You should see a netlist of **439 cells, 3,981 µm²** and, after taps and endcaps,
`Design area 4148 u^2 43% utilization.` The floorplan script (excerpt of
`scripts/floorplan.tcl`):

```tcl
initialize_floorplan -site unithd -utilization 40.0 -aspect_ratio 1.0 -core_space 12.0
make_tracks li1  -x_offset 0.23 -x_pitch 0.46 -y_offset 0.17 -y_pitch 0.34
make_tracks met1 -x_offset 0.17 -x_pitch 0.34 -y_offset 0.17 -y_pitch 0.34
...
make_tracks met5 -x_offset 1.7 -x_pitch 3.4 -y_offset 1.7 -y_pitch 3.4
tapcell -distance 13.0 -tapcell_master sky130_fd_sc_hd__tapvpwrvgnd_1 -endcap_master sky130_fd_sc_hd__decap_3
place_pins -hor_layers met3 -ver_layers met2 -random -random_seed 1
```

The track pitches/offsets are **parsed from the tech LEF** (`flow.tech_tracks()`), not typed in;
`tests/test_week06.py` checks them against the values in the lecture table.

!!! success "Checkpoint"
    Die = **123.8 µm × 123.8 µm = 15,318 µm²**, core ≈ 98.9 × 97.9 µm (36 rows).
    Check it against the floorplan formula of the lecture with $A_\text{cell}\approx 4.0\times10^3$ µm².

## Step 3 — power grid

`scripts/pdn.tcl`:

```tcl
acd_gc        ;# add_global_connection VPWR/VPB -> VPWR, VGND/VNB -> VGND; global_connect
set_voltage_domain -name CORE -power VPWR -ground VGND
define_pdn_grid -name stdcell -voltage_domains CORE
add_pdn_ring   -grid stdcell -layers {met4 met5} -widths {1.6 1.6} -spacings {1.7 1.7} -core_offsets {2 2}
add_pdn_stripe -grid stdcell -layer met1 -width 0.48 -followpins
add_pdn_stripe -grid stdcell -layer met4 -width 1.6 -pitch 27.2 -offset 13.60 -extend_to_core_ring
add_pdn_stripe -grid stdcell -layer met5 -width 1.6 -pitch 27.2 -offset 13.60 -extend_to_core_ring
add_pdn_connect -grid stdcell -layers {met1 met4}
add_pdn_connect -grid stdcell -layers {met4 met5}
pdngen
```

`check_power_grid` must report no unconnected nodes. At the end of the flow PDNSim
(`analyze_power_grid`) reports a worst static IR drop of **0.61 mV on VPWR** for the
baseline — tiny, as the hand estimate in the lecture predicts (PDNSim places a single supply
bump at the die centre because we give it no bump file).

## Step 4 — placement

```bash
grep -E "GPL-0019|overflow|HPWL" runs/week06/base/logs/03_gpl.log | tail -5
grep -A8 "Placement Analysis" runs/week06/base/logs/04_dpl.log
```

The `gpl` stage places once ignoring IOs, then runs `place_pins` (which now knows where the
cells are), then places again with `-timing_driven -routability_driven -density 0.6`.
The `dpl` stage runs `repair_design` (slew/cap/fanout), legalises and mirrors.

!!! warning "Target density must exceed utilisation"
    The lab's `fail_demo` run asks for `core_util=0.55` but keeps `place_density=0.60`. With
    taps the real utilisation is 0.594+, so RePlAce refuses:

    ```
    [ERROR GPL-0302] Use a higher -density or re-floorplan with a larger core area.
    Given target density: 0.60
    Suggested target density: 0.61
    ```

    `run_flow()` returns `{"ok": false, "failed_stage": "gpl", "error_tail": "[ERROR GPL-0302] ..."}`
    in about 6 s — exactly the kind of structured observation a small agent can act on.
    The sweep therefore sets `place_density = max(0.6, util + 0.15)`.

## Step 5 — clock tree synthesis

```bash
grep -E "CTS-00(18|12|13|17)|CTS-0101" runs/week06/base/logs/05_cts.log
grep -B1 -A4 "Latency" runs/week06/base/logs/08_finish.log | head
```

Expected (baseline): 36 sinks, **5 clock buffers, 2 levels**, average sink wire 127 µm; after
routing the clock latency is **0.28 ns** and skew **0.01 ns**. TritonCTS used
`clkbuf_16` for both levels on this tiny tree even though `-buf_list` offers `clkbuf_4`; try
`--cts-root-buf sky130_fd_sc_hd__clkbuf_4` as an exercise and compare clock power.

## Step 6 — routing

```bash
grep -A10 "Final congestion report" runs/week06/base/logs/06_grt.log
grep -E "Number of violations|Total wire length =" runs/week06/base/logs/07_drt.log | tail -3
```

Global routing has **0 overflow** with plenty of spare capacity; the global estimate
(14,883 µm) is about 1.6× the detailed-route wirelength (**9,386 µm**) because
GCell-level paths are coarse. TritonRoute converges to `Number of violations = 0` and
`check_antennas` reports 0 net/pin violations.

!!! note "Routing layers: why the default stops at met3"
    `max_route_layer` defaults to **met3**. See Step 9 for the DRC finding behind this choice.
    met4/met5 still carry the power grid.

## Step 7 — finishing, extraction and post-route STA

The `finish` stage inserts `decap_*`/`fill_*` cells, re-runs `global_connect`, extracts
parasitics with OpenRCX using the PDK's rule deck
(`libs.tech/librelane/rules.openrcx.sky130A.nom.calibre`), writes `mac8.spef`, and reports:

```bash
grep -E "^wns|^tns|worst slack|^Total " runs/week06/base/logs/08_finish.log
sed -n '/Startpoint: [ab]\[/,/slack/p' runs/week06/base/sta_max.rpt | head -40
```

!!! success "Checkpoint — baseline (10 ns clock, util 0.40)"
    | metric | your run should show |
    |---|---|
    | worst setup slack (`wns_ns`) | **+0.263 ns** (met) |
    | TNS | 0.00 ns |
    | worst hold slack | **+0.407 ns** |
    | total power (vectorless) | **1.04 mW** |
    | parasitics | `rcx` (OpenRCX + SPEF) |

The critical path is `b[*]` (input delay 2 ns) → a 16-deep chain of `maj3` cells (the
multiplier/accumulator carry chain) → `acc` flop. Placement cannot shorten that chain — see
the 5 ns run in Step 10.

## Step 8 — GDS, DRC and LVS

```bash
cat runs/week06/base/magic_drc.rpt          # empty = no errors
grep "Final result" runs/week06/base/lvs.rpt
```

The `gds` stage runs magic with the PDK cell GDS read first (`gds readonly true`), then the
DEF, so the stream-out contains real transistor-level cells, not LEF abstracts. It also
extracts the layout (`extract all; ext2spice lvs`) for netgen. Expected:

```
ACD_METRIC magic_drc=0
Final result: Circuits match uniquely.
```

![mac8 final layout](../assets/week06/mac8_layout.png)

*Final mac8 layout (123.8 µm square), rendered with KLayout in batch mode (`flow.render_gds`).
met4/met5 ring and straps, met1 rails on every row, IO pins on met2 (top/bottom) and met3 (sides).*

![zoom](../assets/week06/mac8_layout_zoom.png)

*20 µm × 20 µm at the die centre: cells, met1 rails, met2 (vertical) and met3 (horizontal) routes.*

!!! bug "Two real problems we hit while building this lab"
    **1. LVS: 40 `_noconnect_` nets.** The first end-to-end run failed LVS with

    ```
    (no matching net)  |Net: _noconnect_1_
                       |  sky130_fd_sc_hd__clkbuf_16/VGND = 1
    (no matching net)  |Net: _noconnect_21_
                       |  sky130_fd_sc_hd__decap_12/VGND = 1
    ```

    CTS buffers and the filler/decap cells were added after `pdngen`, so their power pins were
    never connected in the netlist (the layout was fine — abutment connects the rails). Fix:
    re-run `global_connect` (our Tcl proc `acd_gc`) before every checkpoint.

    **2. DRC: met3 minimum area (met3.6).** With signal routing allowed up to met5, TritonRoute
    reported 0 violations but magic found `Metal3 minimum area < 0.24um^2 (met3.6)` errors:
    **8** in an early baseline run, **20** at util 0.55 and **5** at util 0.70 (observed in this
    environment with the same OpenROAD build). The culprit is always the same pattern, e.g. in the DEF:

    ```
    ( * 71740 ) M2M3_PR ( 51060 * ) M3M4_PR
    ```

    a 0.23 µm met3 jog from a met2 track (x = 50.83 µm, pitch 0.46) to the nearest met4 track
    (x = 51.06 µm, pitch 0.92). The merged met3 shape of the two via pads plus the jog is
    0.585 × 0.33 µm = 0.19 µm² < 0.24 µm², which the router in this OpenROAD build does not
    patch. Limiting signal routing to met1–met3 removes all M3M4 vias and gave 0 magic DRC
    errors in every run we tried (util 0.25–0.70, 5 ns and 10 ns), at no measurable timing cost
    for mac8 (global-route met3 usage stays below 4 % even at util 0.70; detailed routing gets
    slower, though — 447 s for util 0.70 on a loaded machine). For larger designs you would instead add min-area
    patches or use a newer OpenROAD. Reproduce it in Exercise 3.

## Step 9 — the sweep

`run_lab.py --full` runs the baseline plus three utilisations, the failure demo and a 5 ns clock.
Observed in our environment (`runs/week06/summary.json`, `max_route_layer="met3"`):

| run | util target / achieved | density | die (µm²) | inst. | WNS (ns) | TNS (ns) | hold WS (ns) | power (mW) | IR VPWR (mV) | routed WL (µm) | DRC | LVS | time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| util25 | 0.25 / 0.3 | 0.6 | 22,559 | 655 | 0.204 | 0 | 0.411 | 1.05 | 0.6 | 10,350 | 0 | match | 155 |
| base (10 ns) | 0.4 / 0.466 | 0.6 | 15,318 | 577 | 0.263 | 0 | 0.407 | 1.04 | 0.61 | 9,386 | 0 | match | 144 |
| util55 | 0.55 / 0.647 | 0.7 | 11,898 | 540 | 0.233 | 0 | 0.41 | 1.04 | 0.59 | 9,185 | 0 | match | 278 |
| util70 | 0.7 / 0.806 | 0.85 | 9,883 | 516 | 0.163 | 0 | 0.404 | 1.06 | 0.87 | 9,867 | 0 | match | 500 |
| fail_demo | 0.55 / 0.594 | 0.6 | 11,898 | 535 | **failed at `gpl`** (GPL-0302) | | | | | | | | 9.7 |
| clk5 (5 ns) | 0.4 / 0.479 | 0.6 | 15,318 | 581 | -2.758 | -15.06 | 0.408 | 2.14 | 1.29 | 9,547 | 0 | match | 419 |

*util70 is only run with `run_lab.py --full`. Runtimes were measured while other jobs shared the CPU (load average 6–7 on 16 threads); a single baseline run takes 1.5–3 min depending on load (86 s with routing up to met5 on a quiet machine, 165 s with the met3 default under load average 11). The default 5-run script was re-run after the --full run and reproduced every number in this table exactly (the flow is deterministic).*

![utilisation sweep](../assets/week06/util_sweep.png)

What to notice:

- **Die area** falls almost as $1/u$ — from 22,559 µm² at 0.25 to 9,883 µm² at 0.70.
- **Achieved** utilisation (cells incl. taps and repair buffers / core) is higher than the
  target: 0.30 → 0.81.
- **Wirelength** does *not* fall monotonically: the sparse 0.25 floorplan has the longest wires,
  but at 0.70 the router detours around congested regions again.
- **Slack** moves by at most 0.1 ns (0.16–0.26 ns): mac8's timing is set by logic depth, not by wires.
- **Power** is nearly constant (~1.0 mW at 100 MHz): wire capacitance is a small part of mac8's
  switched capacitance.
- **Instance count** falls with utilisation because there are fewer tap cells in a smaller core.

## Step 10 — tightening the clock to 5 ns

The `clk5` run synthesizes with `abc -D 5000` and runs the same physical flow:
**WNS -2.76 ns, TNS -15.06 ns** after `repair_timing` (which resized 35 cells and added
4 buffers, then gave up with `RSZ-0062 Unable to repair all setup violations`). Power roughly
doubles to 2.14 mW (twice the frequency). Physical optimisation closes the last few
percent; a 55 % miss needs architecture (pipelining the multiplier, a faster adder, or
removing the 2 ns input delay budget) — that is the job of Weeks 11–12.

![stage runtimes](../assets/week06/stage_runtime.png)

## Step 11 — the API for Week 12

```python
run_flow(rtl, top, clock_ns=10.0, out_dir=None, *,
         core_util=0.40, aspect=1.0, place_density=0.60,
         cts_buf="sky130_fd_sc_hd__clkbuf_4", cts_root_buf="sky130_fd_sc_hd__clkbuf_16",
         synth_abc="delay", timing_driven=True, routability_driven=True,
         repair_timing=True, grt_adjust=0.30, pdn_pitch_um=27.2,
         core_margin_um=12.0, tapcell_dist_um=13.0, io_delay_frac=0.20,
         drt_end_iter=64, max_route_layer="met3", clock_port="clk",
         signoff=True, start_from=None, stop_after=None, threads=None,
         stage_timeout_s=900, verbose=False) -> dict
```

- `flow.KNOBS` maps each tunable knob to `(default, range_or_choices, description)`;
  a test checks it agrees with the signature.
- The returned dict is flat and JSON-serialisable (also saved as `metrics.json`):
  `ok, failed_stage, error_tail, stages{name:{status,seconds}}, die_area_um2, core_area_um2,
  core_util, cell_area_um2, instances, wns_ns, tns_ns, hold_wns_ns, power_mw,
  ir_drop_vpwr_mv, ir_drop_vgnd_mv, route_wirelength_um, grt_wirelength_um, grt_overflow,
  drt_violations, drc_violations, antenna_violations, lvs_match, lvs_summary,
  clock_latency_ns, clock_skew_ns, parasitics, timing_met, signoff_clean, runtime_s,
  files{def,gds,spef,png,...}, knobs{...}`.
- Sign convention: `wns_ns` is the **signed** worst setup slack (positive = met), `tns_ns ≤ 0`.
- `start_from="grt"` re-uses the checkpoints in `out_dir` (e.g. an agent changing only
  routing knobs skips synthesis and placement); `signoff=False` skips GDS/DRC/LVS/PNG
  (saves ≈ 15 s per run).

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `failed_stage: "gpl"`, GPL-0302 | `place_density` ≤ achieved utilisation; raise it or lower `core_util` |
| `failed_stage: "grt"`, GRT-0116 / overflow | too dense; lower `core_util`/`place_density`, raise `grt_adjust` headroom |
| `[ERROR GRT-0069] Diode cell ... not found` | `repair_antennas` wants the master name (`sky130_fd_sc_hd__diode_2`), not `cell/pin` |
| LVS: `_noconnect_*` nets on VPWR/VGND/VPB/VNB | `global_connect` not re-run after CTS/fillers |
| magic DRC `met3.6` errors, router says 0 | met2→met3→met4 jogs; keep `max_route_layer="met3"` (Step 8) |
| `image` stage status `warn` | KLayout missing or failed (it runs headless with `-zz`, no X server needed); see `logs/12_image.log`. The design itself is unaffected |
| `parasitics: "estimate"` in metrics | no OpenRCX rule deck found under `$PDK_ROOT/sky130A/libs.tech/{librelane,openlane}` |
| runtime ≫ 2 min per run | other jobs on the machine; set `OMP_NUM_THREADS`/`threads=` |

!!! tip "Commercial-tool variant"
    The same steps map one-to-one onto Cadence Innovus (`floorPlan`, `addRing/addStripe`,
    `place_opt_design`, `ccopt_design`, `routeDesign`, `extractRC`, `streamOut`) and Calibre
    DRC/LVS. See [Commercial tools](../commercial-tools.md) for what is installed on the
    server; the course labs only require the open flow.

## Exercises

1. **Aspect ratio (graded, 20 %).** Run `core_util=0.5, place_density=0.65` with
   `aspect` ∈ {0.5, 1, 2}. Tabulate die area, wirelength, WNS and DRC/LVS. Explain the
   wirelength trend from where the 56 IO pins end up.
2. **PDN pitch and IR drop (graded, 25 %).** Sweep `pdn_pitch_um` ∈ {13.6, 27.2, 54.4} and
   plot `ir_drop_vpwr_mv`. Compare with the hand formula $I R_\square L / (8w)$ using
   `power_mw` from the same run. Why is the measured drop dominated by something other than
   the met1 rails? (Hint: one bump at the die centre.)
3. **Router-clean vs. signoff-clean (graded, 25 %).** Re-run the util 0.55 point with
   `max_route_layer="met5"`. Count the magic `met3.6` errors, locate one in
   `magic_drc.rpt` (coordinates are in magic internal units of 5 nm), find the matching
   net in `mac8.def`, and explain the geometry. Then cross-check with KLayout's DRC deck
   (`klayout -b -r $PDK_ROOT/sky130A/libs.tech/klayout/drc/sky130A_mr.drc -rd input=mac8.gds -rd report=k.xml`).
4. **Area vs. delay synthesis (graded, 30 %).** Compare `synth_abc="delay"` and `"area"` at
   10 ns and 7.5 ns: synthesized area, routed wirelength, WNS, power. Then find the shortest
   clock period for which the flow is `signoff_clean` (bisection with `signoff=False` for the
   inner steps). Report the number of flow runs you needed — Week 12's agent will be graded on
   the same task.

!!! note "Offline check"
    Everything in this lab runs locally: no network, no LLM. The PDK, rule decks and all tools
    are local files; `flow.py` never downloads anything.
