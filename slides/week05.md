# Week 5 — Logic synthesis & STA

Agentic Chip Design: Atoms to Systems

Part 1 · design thread: `mac8` becomes sky130 gates

Note: Yosys + ABC for synthesis, OpenSTA for timing and power, three PVT corners. The lab builds synth.py, which Week 6 and the Week 12 agent call.

---

## Learning objectives

- Stages of synthesis: elaborate → word-level → bit-level → tech map
- Read Liberty NLDM tables; interpolate a delay by hand
- Write SDC: clock, uncertainty, I/O delay, drive, load, exceptions
- Compute setup/hold slack and match an OpenSTA report
- Sizing, buffering, retiming, restructuring trade-offs
- OCV, crosstalk, MCMM

---

## The synthesis pipeline

```
RTL → elaborate → word-level opt → bit-level → ABC map → dfflibmap → netlist
      (proc)      (alumacc, booth)  (techmap)   (AIG, cuts)  (dfrtp)
```

- mac8 after elaboration: one `$mul`, one `$add`, two `$mux`, three registers
- ABC: AIG restructuring (`strash`, `dch`, `&syn2`) + cut-based mapping (`&nf`, `map`)
- Then buffering / up- / down-sizing against a delay target `-D`

---

## Our Yosys script (from synth.py)

```tcl
read_verilog -sv mac8.v
synth -top mac8 -flatten
dfflibmap -liberty tt.lib -dont_use *lpflow* -dont_use *probe*
abc -liberty tt.lib -dont_use *lpflow* ... -D 5000 -constr abc.constr
setundef -zero
hilomap -hicell sky130_fd_sc_hd__conb_1 HI -locell sky130_fd_sc_hd__conb_1 LO
stat -liberty tt.lib ; write_verilog -noattr mac8.netlist.v
```

Note: Without the dont_use list, ABC picked 13 lpflow isolation cells in a first run.

---

## Technology mapping

- Tree covering (Keutzer DAGON 1987): DP over subject trees
- Cut-based mapping (ABC, priority cuts): enumerate k-feasible cuts per AIG node
- Delay-optimal cover first, then area recovery off the critical path
- Structural choices (`dch`) let the mapper pick among equivalent structures

---

## Liberty: one PVT corner per file

- `tt_025C_1v80`, `ss_100C_1v60`, `ff_n40C_1v95` (sky130_fd_sc_hd)
- Per cell: function, area, pin cap, leakage, timing arcs, internal energy
- Units: 1 ns, 1 pF, 1 nW
- `inv_1`: area 3.75 µm², A cap 2.3 fF; `dfrtp_1`: 25.0 µm²

---

## NLDM: 2-D lookup + bilinear interpolation

$$d \approx (1-u)(1-v)d_{11}+u(1-v)d_{21}+(1-u)v\,d_{12}+uv\,d_{22}$$

| S (ns) \ C (pF) | 0.003565 | 0.009521 |
|---|---|---|
| 0.05313 | 0.05663 | 0.09032 |
| 0.12247 | 0.08470 | 0.12112 |

- inv_1 cell_rise at S = 0.08 ns, C = 0.005 pF → **75.9 ps**
- Output slew also looked up → next stage's input slew

---

## Wire-load models

- No wires before placement → estimate C from fanout
- sky130 tt default `"Small"`: fanout 1 → 23.3 µm × 1.42e-5 pF/µm ≈ 0.33 fF
- Statistical, often wrong for long/high-fanout nets
- Today: ideal clocks + WLM. Week 6: real parasitics

---

## SDC (what synth.py writes at 5 ns)

```tcl
create_clock -name clk -period 5 [get_ports clk]
set_clock_uncertainty 0.1 [get_clocks clk]
set_clock_transition 0.15 [get_clocks clk]
set_input_delay 1 -clock clk $all_in       ;# 20 % of T
set_output_delay 1 -clock clk [all_outputs]
set_driving_cell -lib_cell sky130_fd_sc_hd__inv_2 -pin Y $all_in
set_load 0.005 [all_outputs]
```

---

## Exceptions

- `set_false_path`: never sensitised, or not synchronous (static config, async clocks)
- `set_clock_groups -asynchronous` for CDC
- `set_multicycle_path 2 -setup` **plus** `set_multicycle_path 1 -hold`
- Constraints are design data: a wrong false path hides a real failure

---

## STA: the timing graph

$$AT(v)=\max_{u\to v}(AT(u)+d_{uv}),\quad RT(u)=\min_{u\to v}(RT(v)-d_{uv})$$

$$\text{slack} = RT - AT$$

- Linear in netlist size, all paths at once, vector-independent
- Pessimistic: assumes every path is sensitisable

---

## Setup and hold

$$t_{launch}+t_{cq}+d_{max}\le T+t_{capture}-t_{setup}-t_{unc}$$

$$t_{launch}+t_{cq}+d_{min}\ge t_{capture}+t_{hold}+t_{unc}$$

- Skew $t_{capture}-t_{launch}$: helps setup, hurts hold
- Hold does not depend on $T$ → cannot be fixed by slowing the clock

---

## mac8 setup path, tt, 5 ns

- `a[2]` → nand2 → xor3 → … **12 × maj3_2** (~0.31 ns each) … → a32o → `_842_/D`
- Arrival = 1.000 (input delay) + 6.235 = **7.235 ns**
- Required = 5.000 − 0.100 − 0.087 = **4.813 ns**
- Slack = **−2.422 ns**

![critical path](../assets/week05/critical_path_tt_5ns.png)

Note: The ripple of majority (carry) cells through the multiplier adder array and the 20-bit accumulator adder is the whole story.

---

## Hold and recovery

- Hold: `_825_/Q` → a21o_1 → `_825_/D`: 0.556 vs 0.083 ns → +0.473 ns
- Async reset `rst_n`: fanout 36, slew 0.59 ns
- Recovery (setup-like) and removal (hold-like) checks on `dfrtp/RESET_B`
- Why reset release is synchronised (Week 4)

---

## Skew, jitter, uncertainty

- Pre-CTS: ideal clock, margin via `set_clock_uncertainty`
- Post-CTS: propagated latencies, uncertainty → jitter + margin
- CRPR: remove pessimism on the shared launch/capture clock path

---

## OCV and crosstalk

- Flat derate: late × 1.05, early × 0.95
- AOCV: depth/distance dependent; POCV: $\sigma_{path}=\sqrt{\sum\sigma_i^2}$
- Crosstalk: opposite switching → $C_{eff}\to 2C_c$ (slower), same → 0 (faster)
- SI needs coupling parasitics → sign-off after routing

---

## MCMM: one netlist, three corners (5 ns)

| corner | setup (ns) | TNS (ns) | hold (ns) | P (mW) |
|---|---|---|---|---|
| tt 25 °C 1.80 V | −2.422 | −12.41 | +0.473 | 1.413 |
| ss 100 °C 1.60 V | −9.474 | −79.24 | +0.570 | 1.120 |
| ff −40 °C 1.95 V | +0.353 | 0.000 | +0.269 | 1.606 |

- ss logic delay 2.1× tt; hold tightest at ff
- $P_{ss}/P_{tt}=0.79 \approx (1.6/1.8)^2$

---

## Optimisations

- Sizing — logical effort $d = gh + p$; best stage effort ≈ 4
- Buffering — van Ginneken DP on RC trees
- Restructuring — parallel-prefix adders, Booth, Wallace trees
- Retiming — Leiserson–Saxe; for mac8: pipeline the product
- Power — $P=\alpha C V^2 f + V I_{leak}$: clock gating, multi-Vt, DVFS

---

## The sweep: 6 targets × 4 configs

![tradeoff](../assets/week05/area_delay_tradeoff.png)

Note: Each point is one synthesis + STA run; x is the estimated minimum period of that netlist.

---

## What the sweep says

| config | best min period | area there |
|---|---|---|
| default | 8.03 ns | 4075 µm² |
| area (`map -a`) | 6.78 ns | 3910 µm² |
| delay (`&syn2;&if -g;&synch2;&nf`) | 6.41 ns | 4612 µm² |
| default + Booth | 8.29 ns | 3446 µm² |

- No config closes 5 ns at tt → architecture, not mapping
- Infeasible targets give the **same** netlist

---

## Synthesis is non-monotonic

- `delay` netlist from a 4 ns target, re-timed at 6.5 ns: **+0.073 ns** (meets)
- Re-synthesize at 6.5 ns: different netlist, **−0.750 ns**
- Area script beats the default delay-targeted script on delay
- Noisy, discontinuous objective → search problem (Week 12)

---

## synth.py API (used in Weeks 6 and 12)

```python
s = synthesize(rtl_files, top, clock_ns, out_dir,
               abc_script=None | "area" | "delay" | "+raw;abc",
               flatten=True, extra={"booth": True, ...})
t = sta(s["netlist"], s["sdc"], corner_libs()["tt"], out_dir)
t["setup_slack_ns"], t["wns_ns"], t["tns_ns"], t["hold_slack_ns"],
t["power_mw"], t["critical_path"]["n_cells"]
```

- Never raises on tool failure: `ok` / `error`
- Unknown `extra` keys → `ValueError` (agents fail loudly)

---

## Common pitfalls

- Unconstrained inputs → "no paths" ≠ fast
- `report_wns` clips at 0: use worst slack
- Synthesis timing ≠ sign-off (ideal clock, WLM, no SI)
- Wrong corner for the question; multicycle without hold fix
- Comparing runs with different SDCs

---

## Connection to the agentic half

- Week 8: `synthesize`/`sta` become JSON-schema tools
- Week 12: agent picks `clock_ns`, `abc_script`, `extra` to hit a PPA target; this sweep is its baseline
- Compact structured outputs, not 2000-line reports
- SDC is an attack surface → read-only under governance

---

## Lab 5 and review

- `python labs/week05/synth.py --rtl labs/common/rtl/mac8.v --top mac8 --clock-ns 5 --out runs/week05/mac8`
- `bash labs/week05/run_all.sh` → ~1.5 min, all checks PASS
- Review: interpolate inv_1 at S = 0.1 ns, C = 0.008 pF; why is ss power lower?
- Exercises: pipeline mac8, constraint sensitivity, your own ABC script, more corners

Note: Next week: floorplan, place, CTS, route mac8 to GDS with OpenROAD and see how these pre-layout numbers change.
