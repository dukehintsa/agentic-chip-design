# Week 6 — Physical Design & Signoff (RTL → GDSII)

!!! abstract "At a glance"
    **Part 1, week 6 of 7.** Last week `mac8` became a gate-level netlist with a timing report
    that used *wire-load guesses*. This week the netlist turns into real geometry: rows of
    cells, a power grid, a clock tree, about 9.4 mm of (aluminium — SKY130 has no copper)
    wire, and finally a GDSII file that a foundry could manufacture, plus the DRC/LVS evidence
    that it is manufacturable and is the circuit we meant to build.
    The lab drives OpenROAD, magic, netgen and KLayout from a single Python function,
    `run_flow()`, which the Week 12 agent will later tune.

## Learning objectives

After this week you should be able to:

1. Explain each step of a standard-cell physical-design flow (floorplan, power grid, placement,
   CTS, routing, finishing, signoff) and say what it reads, what it writes and what can go wrong.
2. Size a floorplan from cell area, target utilisation and aspect ratio, and reason about
   routing tracks, rows and sites.
3. Estimate IR drop and electromigration margins of a simple power grid with hand calculations.
4. Describe how analytic (electrostatic) global placement works and why it is followed by
   legalisation and detailed placement.
5. State the goals of clock-tree synthesis (skew, latency, slew, power) and read a CTS report.
6. Explain global vs. detailed routing, congestion and GCells, and why "0 router violations" is
   not the same as "DRC clean".
7. Run and interpret parasitic extraction, post-route STA, DRC, antenna checks and LVS.
8. Expose a flow as a parameterised, machine-readable function — the hand-off to Part 2.

## 1. Motivation: why physical design dominates closure

A synthesized netlist is a graph. A chip is a 3-D stack of polygons. Everything that the graph
ignores — wire resistance and capacitance, the time the clock takes to reach each flop, the
voltage the cells actually see, whether two polygons are 0.13 µm or 0.14 µm apart — is decided
during physical design. In advanced nodes interconnect delay is comparable to or larger than
gate delay, so post-route timing can differ from post-synthesis timing by tens of percent.
The physical-design (PD) flow is therefore an *optimisation loop with a slow, noisy objective*:
exactly the kind of loop that the agents of Part 2 are meant to drive.

The open-source stack we use is the same one behind OpenLane/LibreLane and
OpenROAD-flow-scripts (ORFS):

| Step | Tool (this course) | Commercial analogue |
|---|---|---|
| Synthesis | Yosys + ABC | Genus, Design Compiler |
| Floorplan, PDN, placement, CTS, routing, RC, STA | OpenROAD (ifp, pdn, RePlAce/gpl, OpenDP/dpl, TritonCTS, FastRoute/grt, TritonRoute/drt, OpenRCX, OpenSTA) | Innovus, IC Compiler II, Fusion Compiler; Tempus/PrimeTime; Quantus/StarRC |
| GDS merge, DRC, extraction | magic (sky130A.tech), KLayout | Calibre, Pegasus, IC Validator |
| LVS | netgen | Calibre LVS, Pegasus LVS |

## 2. The physical abstraction: sites, rows, tracks, LEF and DEF

**LEF** (Library Exchange Format) describes *technology* (layers, pitches, widths, spacing
rules, via definitions, antenna ratios) and *abstract cells* (size, pins, obstructions).
**DEF** (Design Exchange Format) describes a *design*: die area, rows, tracks, placed
components, pins and routed nets. OpenROAD stores both in its database (`.odb`).

For `sky130_fd_sc_hd` the technology LEF says:

- Placement **site** `unithd` is $0.46 \times 2.72\ \mu\text{m}$. Every cell is an integer number
  of sites wide and exactly one row tall (2.72 µm = 8 met1 tracks; hence "hd" = high density).
- Routing layers and preferred directions/pitches (from `sky130_fd_sc_hd__nom.tlef`,
  which the lab parses):

| Layer | Direction | Pitch (µm) | Offset (µm) | Min width (µm) | Typical use |
|---|---|---|---|---|---|
| li1 | V | 0.46 (x) / 0.34 (y) | 0.23 / 0.17 | 0.17 | inside cells only |
| met1 | H | 0.34 | 0.17 | 0.14 | cell pins, rails, short signal |
| met2 | V | 0.46 | 0.23 | 0.14 | signal |
| met3 | H | 0.68 | 0.34 | 0.30 | signal, IO pins |
| met4 | V | 0.92 | 0.46 | 0.30 | signal, PDN straps |
| met5 | H | 3.40 | 1.70 | 1.60 | PDN straps |

`make_tracks` creates the routing grid from these numbers. Getting offsets wrong silently
puts tracks off the cell-pin grid and produces unroutable pins — one of the classic
"my flow worked in ORFS but not in my script" bugs.

## 3. Floorplanning

### 3.1 Die, core, utilisation, aspect ratio

Let $A_\text{cell}$ be the total standard-cell area from synthesis. With a target core
utilisation $u$ and aspect ratio $r = H/W$:

$$
A_\text{core} = \frac{A_\text{cell}}{u}, \qquad
W_\text{core} = \sqrt{A_\text{core}/r}, \qquad H_\text{core} = r\,W_\text{core},
$$

then $W, H$ are snapped to whole sites/rows, and the die adds a margin $m$ on each side for
IO pins and the power ring: $W_\text{die} = W_\text{core} + 2m$.

**Worked example (our mac8).** Synthesis gives 439 cells with
$A_\text{cell} = 3{,}981\ \mu\text{m}^2$ (OpenROAD's `initialize_floorplan` sizes the core from this
netlist area; taps and endcaps added afterwards bring it to 4,148 µm²). For $u = 0.40$, $r = 1$:
$A_\text{core} \approx 10^4\ \mu\text{m}^2$, i.e. a ≈ 100 µm square core = 36 rows of 2.72 µm.
With $m = 12\ \mu\text{m}$, the die is 123.8 µm × 123.8 µm = 15,318 µm² ≈ 0.0153 mm², exactly
what the lab reports. After placement, timing repair and CTS the *achieved* utilisation
(cell area / core area) is 0.466, not 0.40 — taps, endcaps, buffers and resized cells all add area.

Why not $u = 0.9$? Utilisation competes with:

- **routability** — each cell pin needs access to tracks, and a net needs free tracks along
  its path. Small designs with few layers usually route at 50–70 %;
- **timing repair headroom** — buffering and upsizing after placement add area (5–15 %);
- **fillers/decaps** — the remaining area is not wasted: it becomes decoupling capacitance.

Low utilisation is not free either: wires get longer, which costs delay and power, and die
area is money. The lab's utilisation sweep shows this trade-off directly:

![utilisation sweep](../assets/week06/util_sweep.png)

*mac8 at 10 ns. Die area falls as $1/u$; routed wirelength is U-shaped (sparse floorplans
stretch nets, dense ones force detours); slack barely moves because mac8's critical path is a
16-stage carry chain, not a long wire.*

### 3.2 IO pins and macros

For a block, "IOs" are just pins on the die boundary (`place_pins`). A good pin assignment
puts each pin near the cells it connects to; OpenROAD's `place_pins` solves an assignment
problem using the placed cell locations, which is why the flow places once with IOs ignored
(`global_placement -skip_io`), then places pins, then places again.

For SoCs with **hard macros** (SRAMs, PLLs, analog), macro placement comes first and dominates
the floorplan: macros go to the periphery with their pins facing the core, *halos* keep
standard cells out of their corners, and *channels* between macros must be wide enough for
the wires that must cross. OpenROAD provides `macro_placement` (and the newer hierarchical
RTL macro placer); `mac8` has no macros, but the Week 7 systolic array discussion revisits
this when SRAM banks enter.

### 3.3 Well taps and end caps

Bulk CMOS cells in sky130 do not contain their own well/substrate ties. **Tap cells**
(`sky130_fd_sc_hd__tapvpwrvgnd_1`) tie n-well to VPWR and p-substrate to VGND; latch-up rules
require a tap within a maximum distance of every transistor (in sky130 the LibreLane default
is a tap every 13 µm in a checkerboard; `tapcell -distance 13`). **End caps** (here
`decap_3`) terminate each row so that wells are properly closed at row ends.

## 4. Power delivery network (PDN)

### 4.1 Structure

A typical digital PDN is a mesh:

- **Rails** on met1 (`-followpins`) along every row boundary feed cells directly
  (0.48 µm wide in sky130hd).
- **Straps/stripes** on upper, thicker metals (met4 vertical, met5 horizontal, 1.6 µm wide)
  carry current over long distances with low resistance.
- **Rings** around the core (met4/met5) collect current from pads/bumps and feed the straps.
- **Via stacks** connect rails to straps (met1→met4) and straps to each other (met4↔met5).
- **Decap cells** add local charge storage to supply the fast current transients that the
  inductive package cannot deliver.

In OpenROAD this is declared with `add_global_connection` (which cell pins belong to which
supply net), `define_pdn_grid`, `add_pdn_ring`, `add_pdn_stripe`, `add_pdn_connect` and
generated by `pdngen`.

### 4.2 IR drop

Static IR drop is a resistive-network problem: with conductance matrix $G$, node voltages $v$
and cell currents $i$,

$$ G\,v = i, \qquad \Delta V_\text{IR} = V_\text{DD} - \min v .$$

A hand estimate for a rail of length $L$ fed from both ends with uniformly distributed current
$I$ (sheet resistance $R_\square$, width $w$) is

$$ \Delta V_\text{max} = \frac{I\,R_\square\,L}{8\,w}. $$

**Example.** sky130 met1 has $R_\square \approx 0.125\ \Omega/\square$. A row segment of
$L = 27.2\ \mu\text{m}$ between two met4 straps, $w = 0.48\ \mu\text{m}$, drawing
$I = 50\ \mu\text{A}$ (a busy row of mac8 at 100 MHz): $\Delta V \approx 50\,\mu\text{A} \times 0.125 \times 27.2/(8 \times 0.48) \approx 44\ \mu\text{V}$.
Negligible here — PDNSim (`analyze_power_grid`) reports a worst static drop of **0.61 mV** on
VPWR for the routed mac8, dominated by the path from the single (default) supply bump at the
die centre rather than by the rails. But scale to a 5 mm rail at 1 A/mm² and the same formula gives tens of mV,
which is why strap pitch is a real knob (and is one in our flow, `pdn_pitch_um`).
Designs usually budget ≈ 5 % of VDD (90 mV at 1.8 V) for static + dynamic drop.
OpenROAD's `analyze_power_grid` (PDNSim) solves $Gv=i$ with the cell currents from
`report_power`.

### 4.3 Electromigration (EM)

Metal atoms drift under high current density $J$. Black's equation gives the median time to
failure

$$ \text{MTTF} = A\,J^{-n}\,\exp\!\left(\frac{E_a}{k_B T}\right), \qquad n \approx 1\text{–}2, $$

so foundries publish maximum DC/RMS current per µm of width. The sky130 tech LEF lists, for
met3, `DCCURRENTDENSITY AVERAGE 6.8` mA/µm at 90 °C. A 1.6 µm met4 strap can therefore carry
on the order of 10 mA DC — far above what mac8 draws (≈ 1 mW / 1.8 V ≈ 0.6 mA in total).
EM matters for power straps near pads and for high-activity clock nets.

## 5. Global placement

### 5.1 The problem

Minimise total wirelength subject to no overlap. Wirelength is measured with the
half-perimeter wirelength (HPWL) of each net's bounding box:

$$ \text{HPWL}(e) = \big(\max_{i\in e} x_i - \min_{i\in e} x_i\big) + \big(\max_{i\in e} y_i - \min_{i\in e} y_i\big). $$

HPWL is not differentiable, so analytic placers use smooth approximations, e.g. the
**weighted-average (WA)** model with smoothing parameter $\gamma$:

$$ W_x(e) = \frac{\sum_i x_i e^{x_i/\gamma}}{\sum_i e^{x_i/\gamma}} - \frac{\sum_i x_i e^{-x_i/\gamma}}{\sum_i e^{-x_i/\gamma}}. $$

### 5.2 Electrostatic density (ePlace / RePlAce)

ePlace (Lu et al., 2015) and RePlAce (Cheng et al., 2019; the `gpl` module of OpenROAD) model
each cell as a positive charge whose quantity equals its area. The overlap penalty is the
electrostatic potential energy $N$ of the charge distribution, obtained by solving Poisson's
equation on a bin grid with FFTs:

$$ \nabla^2 \psi(x,y) = -\rho(x,y), \qquad N = \tfrac12 \sum_i q_i\, \psi(x_i, y_i). $$

The placer minimises $f = W(x,y) + \lambda N(x,y)$ with Nesterov's accelerated gradient,
increasing $\lambda$ until the **overflow** (fraction of cell area above the target density in
any bin) drops below ≈ 10 %. The *target density* (`global_placement -density`, our knob
`place_density`) sets how tightly cells may cluster: lower values spread cells (good for
routability, worse for wirelength).

Two important extensions, both on by default in our flow:

- **Timing-driven** (`-timing_driven`): periodically run STA with estimated parasitics and
  up-weight nets on critical paths.
- **Routability-driven** (`-routability_driven`): run a quick global route, find congested
  bins and inflate the cells there so the density force pushes them apart.

### 5.3 Legalisation and detailed placement

Global placement leaves cells overlapping and off-site. **Legalisation** snaps each cell to a
row and site with minimum displacement (Tetris/Abacus-style); **detailed placement**
(OpenDP, `detailed_placement`) then does local swaps, shifts and `optimize_mirroring` (flipping
cells to shorten nets). `check_placement` verifies legality. Between global and detailed
placement the flow runs `repair_design`, which fixes max-slew, max-capacitance and max-fanout
violations by buffering and resizing.

## 6. Clock tree synthesis

Until now the clock was *ideal*: every flop saw the edge at $t=0$. A real clock net drives
36 flops (in mac8; millions in an SoC) across the die. CTS builds a buffered tree that
minimises **skew** (difference in arrival time between sinks) subject to **slew** and
**latency** limits, at acceptable **power** (the clock toggles every cycle, so it is often
20–40 % of dynamic power — 13 % in our small mac8).

Setup and hold with a real clock (launch flop L, capture flop C, skew
$s = t_C - t_L$):

$$ t_{cq} + t_\text{logic,max} + t_\text{setup} \le T + s - t_\text{unc}, \qquad
   t_{cq} + t_\text{logic,min} \ge t_\text{hold} + s + t_\text{unc}. $$

Positive skew helps setup and hurts hold — one reason why hold fixing is done after CTS.

Classical topologies are the **H-tree** (geometrically symmetric, zero nominal skew for a
uniform sink distribution) and **DME** (deferred-merge embedding), which builds a zero-skew
tree for arbitrary sink locations. TritonCTS (OpenROAD's `clock_tree_synthesis`) clusters
sinks, then builds an H-tree-like topology over the clusters and buffers it with the cells in
`-buf_list`; `-root_buf` drives the root. After CTS the flow sets
`set_propagated_clock [all_clocks]`, so STA uses the actual tree delays, and runs
`repair_timing -setup` and `repair_timing -hold` (hold fixing inserts delay buffers).

## 7. Routing

### 7.1 Global routing

The die is divided into **GCells** (global-routing tiles, a few rows high). Each GCell edge has
a capacity = number of free tracks per layer, reduced by blockages (e.g. PDN straps) and by a
user **layer adjustment** (our knob `grt_adjust`, 0.3 = keep 30 % in reserve for the detailed
router). FastRoute (`global_route`) builds Steiner trees for every net and rips up/reroutes
until demand ≤ capacity. The congestion report lists, per layer, resource, demand, usage and
**overflow**; overflow > 0 means the detailed router will almost certainly fail.
Global routing also produces *route guides* — the corridors that the detailed router must use —
and enables much better parasitic estimates (`estimate_parasitics -global_routing`).

**Antenna effect.** During fabrication, a long metal segment connected only to a gate (the
driver's diffusion is attached later, at a higher layer) collects charge from the plasma
etch and can rupture the thin gate oxide. The rule is a maximum ratio of metal area to gate
area per layer (the `ANTENNA*` statements in the LEF). Fixes: layer hopping (jump to a higher
layer near the gate) or an **antenna diode** (`sky130_fd_sc_hd__diode_2`) next to the gate
(`repair_antennas`).

### 7.2 Detailed routing

TritonRoute (`detailed_route`) assigns exact tracks and vias inside the guides: pin access
analysis, track assignment, then iterative *search-and-repair* (rip up wires that violate
design rules and reroute with increasing cost on violations). The log reports violations
per iteration; a clean run ends with `Number of violations = 0`. Our flow caps the
iterations with `drt_end_iter`, and by default restricts signal and clock routing to met1–met3
(`max_route_layer`), leaving met4/met5 to the power grid — and avoiding the DRC problem below.

!!! warning "Router-clean is not signoff-clean"
    The router checks the rules it knows from the LEF (width, spacing, min area, enclosure,
    cut spacing). The foundry DRC deck (magic `drc(full)` or KLayout's `sky130A_mr.drc`) checks
    the *real* layout including the cell interiors and some rules the LEF cannot express.
    Discrepancies happen — see the tutorial for a concrete one we hit in this lab.

## 8. Finishing: fillers, extraction, post-route STA

**Filler and decap cells** fill every empty site so that wells, implants and rails are
continuous (otherwise you get n-well spacing and implant DRC errors). We fill with
`decap_*` first (adds capacitance) and `fill_*` for the gaps.

**Parasitic extraction (PEX).** Each routed net becomes an RC network. The total
capacitance of a wire segment is roughly

$$ C \approx \varepsilon\left(\frac{w}{t_\text{ild}}\right)\ell \;+\; C_\text{fringe}\ell \;+\; C_\text{couple}, \qquad
   R = R_\square\,\frac{\ell}{w}, $$

and the Elmore delay of an RC tree driving sink $k$ is $\tau_k = \sum_i R_i\, C_{\text{down}(i)}$.
OpenRCX (`extract_parasitics`) uses pattern-based rule files calibrated per process corner;
the sky130A PDK ships them (`rules.openrcx.sky130A.{min,nom,max}.*` under
`libs.tech/librelane`), and our flow uses the nominal one. The result is written as **SPEF**
and read back into OpenSTA. Without a rule file a flow must fall back to per-layer RC
estimates (`set_wire_rc` + `estimate_parasitics -global_routing`); the flow does that
automatically and records `parasitics = "estimate"` in its metrics.

**Post-route STA** with the SPEF and the propagated clock is the timing number that counts.
We report worst setup slack (WNS), total negative slack (TNS), worst hold slack and
`report_power` (switching + internal + leakage, using default input activities — a vectorless
estimate; Week 7 discusses activity-annotated power).

## 9. Physical verification (signoff)

- **DRC** — geometric rules (width, spacing, enclosure, area, density, antenna). The lab
  uses magic's `drc(full)` style from `sky130A.tech` on the final GDS.
- **Density** — each metal layer must stay within min/max density in every window (CMP
  uniformity). Small blocks are later merged into a chip that gets metal fill; we report it
  but do not fill.
- **LVS** — extract a device-level netlist from layout (magic `extract`/`ext2spice`) and
  compare it with the source netlist (OpenROAD `write_verilog -include_pwr_gnd`) using netgen
  with `sky130A_setup.tcl`. Graph isomorphism up to permutable pins and parallel devices;
  "Circuits match uniquely" is the pass message.
![mac8 layout](../assets/week06/mac8_layout.png){ width="520" }

*The routed mac8 from the lab: 123.8 µm square, met4/met5 power ring and straps, met1 rails on
every row, signal routing on met1–met3, IO pins on the die edge.*

- **GDS stream-out** — magic reads the DEF, substitutes the full transistor-level layout of
  each standard cell from the PDK GDS (not the LEF abstract), and writes GDSII.

## 10. Common pitfalls

1. **Missing global connections for late cells.** Buffers from CTS/hold repair, antenna
   diodes and fillers are added *after* `pdngen`. If `global_connect` is not re-run, their
   VPWR/VGND/VPB/VNB pins are floating in the netlist and LVS fails with a list of
   `_noconnect_` nets. (We hit exactly this — see the tutorial.)
2. **Wrong track offsets / missing `make_tracks`** — unroutable pins, mysterious DRT errors.
3. **Utilisation too high** — global-route overflow, or `repair_design` cannot find room.
4. **Treating the router's violation count as signoff** (see the warning above).
5. **Ideal clock after CTS** — forgetting `set_propagated_clock` makes post-route timing
   look better than it is and hides hold violations.
6. **Forgetting tap cells** — fine in STA, fatal in DRC (latch-up rules) and LVS (well nets).
7. **Comparing runs with different parasitic modes** (estimate vs. RCX) — always record which
   one produced the number; our `metrics["parasitics"]` exists for that reason.

## 11. Connection to the agentic half

Week 12 wraps `run_flow()` as a tool. The design choices this week make that possible:

- **Every knob is a keyword argument** with a documented default and range (`flow.KNOBS`),
  so an agent's tool schema can be generated from code, not prose.
- **Every outcome is a number or a boolean**: WNS/TNS, power, wirelength, DRC count,
  `lvs_match`. These are the *deterministic reward signals* introduced in Week 8.
- **Failures are structured**: `failed_stage` + `error_tail` let a small local model decide
  "lower utilisation" vs. "relax the clock" instead of reading a 10 000-line log.
- **Stages are checkpointed** (`.odb` per stage, `start_from=`), so an agent that only
  changes routing knobs does not re-run placement.

A 4-billion-parameter model cannot read a congestion map, but it can read
`{"failed_stage": "grt", "grt_overflow": 312}` and lower `core_util`.

## Key references

- A. B. Kahng, J. Lienig, I. L. Markov, J. Hu, *VLSI Physical Design: From Graph Partitioning
  to Timing Closure*, 2nd ed., Springer, 2022.
- J. Lu et al., "ePlace: Electrostatics-Based Placement Using Fast Fourier Transform and
  Nesterov's Method," *ACM TODAES*, 20(2), 2015.
- C.-K. Cheng, A. B. Kahng, I. Kang, L. Wang, "RePlAce: Advancing Solution Quality and
  Routability Validation in Global Placement," *IEEE TCAD*, 38(9), 2019.
- T. Ajayi et al., "Toward an Open-Source Digital Flow: First Learnings from the OpenROAD
  Project," *DAC* 2019.
- T.-H. Chao, Y.-C. Hsu, J.-M. Ho, A. B. Kahng, "Zero skew clock routing with minimum
  wirelength," *IEEE TCAS-II*, 39(11), 1992 (DME).
- J. R. Black, "Electromigration — A brief survey and some recent results," *IEEE Trans.
  Electron Devices*, 16(4), 1969.
- OpenROAD documentation (module READMEs for ifp, pdn, gpl, dpl, cts, grt, drt, rcx):
  <https://openroad.readthedocs.io>; SkyWater SKY130 PDK documentation:
  <https://skywater-pdk.readthedocs.io>.

## Review questions

1. A design has 12 000 µm² of standard cells. What core side length do you need for 55 %
   utilisation at aspect ratio 1? How many `unithd` rows is that?
2. Why does the flow place twice (with `-skip_io`, then again after `place_pins`)? What would
   happen to IO wirelength if pins were placed randomly and never re-optimised?
3. Using $\Delta V = I R_\square L / (8w)$, how far apart may met4 straps be if a met1 rail
   carries 0.2 mA, $R_\square = 0.125\ \Omega/\square$, $w = 0.48$ µm and the rail budget
   is 10 mV?
4. Write the setup and hold inequalities with clock skew. Why can a hold violation not be fixed
   by slowing down the clock?
5. TritonRoute reports 0 violations but magic DRC reports metal-3 minimum-area errors. Give two
   possible reasons and how you would localise the offending nets.
6. An LVS report lists 40 unmatched nets named `_noconnect_*` attached to `VPB`/`VGND` pins
   of `clkbuf_16` and `decap_*` cells. What happened in the flow, and how do you fix it?
