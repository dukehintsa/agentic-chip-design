# Week 6 — Physical Design & Signoff (RTL → GDSII)

Agentic Chip Design: Atoms to Systems

Part 1 · Week 6 of 7

Note: Last week mac8 became a netlist. Today it becomes polygons, and we prove the polygons are manufacturable (DRC) and are the circuit we meant (LVS).

---

## Where we are

- W4: `mac8` verified · W5: synthesized, STA with wire-load guesses
- **W6: floorplan → PDN → place → CTS → route → extract → signoff → GDSII**
- W7: tile mac8 into a systolic array (energy / throughput)
- W12: an agent tunes this week's flow through `run_flow(**knobs)`

Note: Emphasise that every step today becomes a tool call in Part 2.

---

## The open flow we use

| Step | Tool |
|---|---|
| Synthesis | Yosys + ABC |
| Floorplan, PDN, place, CTS, route, RCX, STA | OpenROAD (ifp, pdn, gpl, dpl, cts, grt, drt, rcx, sta) |
| GDS merge, DRC, extraction | magic + `sky130A.tech` |
| LVS | netgen + `sky130A_setup.tcl` |
| Pictures | KLayout batch mode |

Note: Commercial analogues: Innovus / ICC2, Tempus / PrimeTime, Quantus / StarRC, Calibre / Pegasus.

---

## LEF, DEF, sites, tracks

- **LEF**: technology (layers, pitches, rules, vias) + cell abstracts
- **DEF**: the design (die, rows, placed cells, pins, routed wires)
- sky130hd site `unithd` = 0.46 × 2.72 µm (row height = 8 met1 tracks)

| layer | dir | pitch (µm) |
|---|---|---|
| li1 | V | 0.46 / 0.34 |
| met1 / met2 | H / V | 0.34 / 0.46 |
| met3 / met4 | H / V | 0.68 / 0.92 |
| met5 | H | 3.40 |

Note: The flow parses these from the tech LEF and calls make_tracks; wrong offsets give unroutable pins.

---

## Floorplan arithmetic

$$A_\text{core} = \frac{A_\text{cell}}{u},\quad W = \sqrt{A_\text{core}/r},\quad H = rW$$

- mac8: ≈ 4.0k µm² of cells (incl. taps), $u = 0.40$, $r = 1$
- → core ≈ 99 × 98 µm (36 rows), + 12 µm margin → die 123.8 µm square
- die area **15 318 µm²** (0.0153 mm²)

Note: Achieved utilisation reported by the flow is 0.466 because taps, endcaps and timing-repair buffers add area after the floorplan is sized.

---

## Why not 90 % utilisation?

- routability: pins need track access, nets need free tracks
- timing repair needs room for buffers / upsizing
- RePlAce needs target density > utilisation
- but: lower $u$ → longer wires, more area (= money)

Note: In the lab, util 0.55 with place_density 0.60 fails in global placement with GPL-0302 - a structured failure we exploit later.

---

## Pins, macros, taps, endcaps

- `place_pins`: assign IOs to boundary tracks near their cells
- place → pins → place again (`-skip_io` first)
- macros first in SoCs: halos, channels, pins facing the core
- tap cells tie n-well/p-sub (latch-up), every ≤ 13 µm in sky130hd
- endcaps (`decap_3`) close the wells at row ends

Note: mac8 has no macros; Week 7 brings SRAMs into the picture.

---

## Power delivery network

- met1 rails follow every row (0.48 µm)
- met4 vertical / met5 horizontal straps, 1.6 µm, pitch 27.2 µm
- met4/met5 ring around the core
- via stacks met1→met4, met4↔met5
- decaps supply fast current transients

```tcl
add_pdn_stripe -grid stdcell -layer met1 -width 0.48 -followpins
add_pdn_stripe -grid stdcell -layer met4 -width 1.6 -pitch 27.2 -offset 13.6
add_pdn_connect -grid stdcell -layers {met1 met4}
pdngen
```

Note: These are the exact lines the lab generates.

---

## IR drop and EM

$$G\,v = i,\qquad \Delta V_\text{rail} \approx \frac{I R_\square L}{8w}$$

- met1: $R_\square \approx 0.125\,\Omega/\square$; 27.2 µm segment, 50 µA → ≈ 44 µV
- budget: ≈ 5 % of $V_{DD}$ static + dynamic
- Black: $\text{MTTF} = A J^{-n} e^{E_a/k_BT}$
- met3 DC limit 6.8 mA/µm (tech LEF, 90 °C)

Note: Tiny for mac8, decisive for a large SoC. Strap pitch is a knob (pdn_pitch_um).

---

## Global placement: electrostatics

- minimise smoothed wirelength + λ · density "energy"
- cells = charges, density solved by FFT Poisson: $\nabla^2\psi = -\rho$
- Nesterov steps; raise λ until overflow < 10 %
- `-density` = target density (knob `place_density`)
- `-timing_driven`, `-routability_driven`

$$\text{HPWL}(e) = \Delta x_e + \Delta y_e$$

Note: ePlace (Lu et al. 2015) and RePlAce (Cheng et al. 2019).

---

## Legalisation & detailed placement

- snap to rows/sites with minimum displacement
- local swaps, shifts, `optimize_mirroring`
- `repair_design`: slew / cap / fanout fixes (buffers, sizing)
- `check_placement` must be clean

Note: In our mac8 run legalisation after CTS moved cells 0.2 µm on average, max 8.7 µm.

---

## Clock tree synthesis

$$t_{cq} + t_\text{max} + t_\text{su} \le T + s - t_\text{unc}$$
$$t_{cq} + t_\text{min} \ge t_\text{h} + s + t_\text{unc}$$

- goals: low skew, bounded latency & slew, low power
- H-tree, DME; TritonCTS clusters sinks then builds a tree
- after CTS: `set_propagated_clock`, `repair_timing -setup/-hold`

Note: mac8: 36 sinks, 5 buffers, 2 levels, latency 0.28 ns, skew 0.01 ns.

---

## Global routing

- die split into GCells; capacity = free tracks per edge
- `grt_adjust` reserves capacity for the detailed router
- overflow > 0 → detailed routing will struggle
- produces route guides and better RC estimates
- antenna repair: diodes or layer hopping

Note: Global wirelength (14.9 mm) overestimates the detailed result (9.4 mm) because GCell-level paths are coarse.

---

## Detailed routing (TritonRoute)

- pin access → track assignment → search & repair
- converges to `Number of violations = 0`
- **router-clean ≠ signoff-clean**

Note: With routing up to met5, magic found 8 / 20 / 5 met3 minimum-area (met3.6) errors (baseline early run / util 0.55 / util 0.70) that TritonRoute had not flagged: 0.23 um met3 jogs between a met2 and a met4 track. Limiting signal routing to met3 removed them.

---

## Finishing

- fillers + decaps in every empty site
- re-run `global_connect` so late cells get VPWR/VGND
- OpenRCX extraction → SPEF (PDK ships `rules.openrcx.sky130A.*`)
- post-route STA with propagated clock
- `report_power` (vectorless, default activity)

$$\tau_k = \sum_i R_i\,C_{\text{down}(i)}$$

Note: If no RCX deck exists, the flow falls back to estimate_parasitics -global_routing and says so in metrics.

---

## Signoff

- **DRC**: magic `drc(full)` on the final GDS
- **LVS**: magic extract → SPICE vs. `write_verilog -include_pwr_gnd`, netgen
- **Antenna**: OpenROAD `check_antennas`
- **Density**: chip-level fill later
- **GDS**: magic merges real cell layouts (not LEF abstracts)

Note: "Circuits match uniquely" is the LVS pass string.

---

## A real LVS failure we hit

```
(no matching net)  |Net: _noconnect_1_
                   |  sky130_fd_sc_hd__clkbuf_16/VGND = 1
(no matching net)  |Net: _noconnect_21_
                   |  sky130_fd_sc_hd__decap_12/VGND = 1
```

- cause: CTS buffers and fillers added *after* `pdngen`
- fix: re-run `global_connect` before every save

Note: 40 floating supply pins; the layout was fine, the netlist was not.

---

## mac8 final layout

![mac8 layout](../assets/week06/mac8_layout.png)

Note: 123.8 µm square. Ring and straps on met4/met5, pins on met2 (top/bottom) and met3 (left/right).

---

## Zoom: cells, rails, wires

![mac8 zoom](../assets/week06/mac8_layout_zoom.png)

Note: 20 × 20 µm window at the die centre: met1 rails, li1 inside cells, met2 vertical, met3 horizontal routes.

---

## Baseline numbers (10 ns, util 0.40)

| metric | value |
|---|---|
| die area | 15 318 µm² |
| instances (no fillers) | 577 |
| WNS / TNS / hold WS | +0.263 / 0 / +0.407 ns |
| power (vectorless) | 1.04 mW |
| routed wirelength | 9 386 µm (met1–met3) |
| static IR drop (VPWR) | 0.61 mV |
| DRT / magic DRC / antenna | 0 / 0 / 0 |
| LVS | match |

Note: 144 s on a shared machine; detailed routing is about 75 % of it.

---

## Utilisation sweep

![util sweep](../assets/week06/util_sweep.png)

Note: Die area 22.6k -> 9.9k um2 from util 0.25 to 0.70. Wirelength is U-shaped (10.35 mm, 9.39, 9.19, 9.87 mm). Slack moves by at most 0.1 ns because mac8 is dominated by its carry chain.

---

## Where the time goes

![stage runtimes](../assets/week06/stage_runtime.png)

Note: Detailed routing dominates. Checkpoints per stage (start_from=) let an agent rerun only what changed.

---

## Tighter clock: 5 ns

- WNS −2.76 ns, TNS −15.1 ns after `repair_timing`
- critical path: input → 16 × `maj3` carry chain → acc
- placement & sizing cannot remove a ripple carry chain
- fix is architectural: pipeline or a fast adder (W5/W11/W12)

Note: Physical design closes the last 10-20 %, not a 55 % miss.

---

## The flow as a function

```python
from flow import run_flow
m = run_flow("labs/common/rtl/mac8.v", "mac8", clock_ns=10.0,
             out_dir="runs/week06/try", core_util=0.4,
             place_density=0.6, synth_abc="delay")
m["ok"], m["failed_stage"], m["wns_ns"], m["lvs_match"]
```

- knobs + ranges in `flow.KNOBS`
- flat JSON metrics; `failed_stage` + `error_tail` on failure

Note: This is the reward/observation interface for the Week 12 agent.

---

## Structured failure example

```json
{"ok": false, "failed_stage": "gpl",
 "error_tail": "[ERROR GPL-0302] Use a higher -density or
   re-floorplan with a larger core area.
   Given target density: 0.60  Suggested target density: 0.61"}
```

- a 4B local model can act on this
- it cannot act on 10 000 log lines

Note: This is util 0.55 with default density, run deliberately in the lab.

---

## Common pitfalls

- missing `global_connect` for late cells → LVS
- wrong `make_tracks` offsets → unroutable pins
- util too high → GPL-0302 / GRT overflow
- trusting router DRC count as signoff
- forgetting `set_propagated_clock`
- comparing estimate-RC with RCX numbers

---

## Lab 6 and review

- Lab: `bash labs/week06/run_all.sh` (≈ 6–9 min)
- Q: core size for 12 000 µm² at 55 %?
- Q: why place twice around `place_pins`?
- Q: router 0 violations, magic 8 — why?
- Q: what does `_noconnect_` in LVS mean?

Note: Exercises in the tutorial: aspect ratio, PDN pitch, abc area vs delay, KLayout DRC cross-check.
