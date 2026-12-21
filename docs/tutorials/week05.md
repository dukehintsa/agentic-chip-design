# Lab 5 — Synthesis with Yosys + ABC and STA with OpenSTA (sky130_fd_sc_hd)

!!! info "Goal"
    Turn the verified `mac8` into a sky130 gate-level netlist, constrain it, time it at three PVT
    corners, explore the area–delay trade-off of synthesis knobs, and package all of it as
    `labs/week05/synth.py` — a CLI and Python API that Week 6 (place & route) and the Week 12
    PPA agent reuse.

    **Time:** 2.5–3 h · **Lecture:** [Week 5 notes](../lectures/week05.md) ·
    **Runtime of the full script:** about 70–90 s (≈ 30 synthesis + STA runs).

## Prerequisites

- Lab 4 done (you trust `mac8`).
- Course environment ([Setup](../setup.md)): `yosys` ≥ 0.38, OpenSTA (`sta`, tested with 2.5.0),
  SKY130 PDK with `sky130_fd_sc_hd` Liberty files under `$PDK_ROOT/sky130A`.
- No network and no LLM needed.

```bash
cd agentic-chip-design
yosys -V && sta -version
python -c "from acd.eda import pdk; print(pdk()['lib_tt'])"   # must print an existing .lib path
```

## Step 1 — one design point from the command line

```bash
python labs/week05/synth.py --rtl labs/common/rtl/mac8.v --top mac8 --clock-ns 5 \
       --out runs/week05/mac8 --corners tt,ss,ff
```

Observed (≈ 5 s):

```text
top=mac8 clock=5.0 ns abc=default
  area      4075.2 um^2   cells 448  flops 36
  [tt] setup slack -2.422 ns  WNS -2.422  TNS -12.410  hold slack +0.473 ns  power 1.413 mW
  [ss] setup slack -9.474 ns  WNS -9.474  TNS -79.245  hold slack +0.570 ns  power 1.120 mW
  [ff] setup slack +0.353 ns  WNS 0.000  TNS 0.000  hold slack +0.269 ns  power 1.606 mW
  critical: a[2] -> _842_  arrival 7.235 ns, 21 cells;  fmax(est) 124.6 MHz
  results:  runs/week05/mac8/result.json
```

!!! success "Checkpoint 1"
    36 flip-flops = 20 (`acc`) + 8 (`a_out`) + 8 (`b_out`), all `dfrtp_1` (D flop with active-low
    async reset). Area ≈ 4,075 µm², of which 901 µm² (22%) is sequential. The design **fails 5 ns
    at tt and ss** and passes only at ff. Hold is met everywhere.

Look at what was produced in `runs/week05/mac8/`:

| file | what |
|---|---|
| `synth.ys`, `yosys.log` | the generated Yosys script and its log |
| `mac8.netlist.v` | gate-level netlist (sky130 cells) |
| `mac8.sdc` | constraints (clock, uncertainty, I/O delays, drive, load) |
| `mac8.stat.txt` | cell histogram and area from `stat -liberty` |
| `sta_tt.tcl`, `sta_tt.report.txt`, `sta_tt.log` | OpenSTA script, full path reports, summary (also `_ss`, `_ff`) |
| `result.json` | everything above as one JSON document |

```bash
cat runs/week05/mac8/synth.ys
cat runs/week05/mac8/mac8.sdc
head -30 runs/week05/mac8/mac8.stat.txt
```

The most frequent cells are `xnor2_1` (59), `nand2_1` (57), `xor2_1` (50), `dfrtp_1` (36) and
`maj3_1` (32) — XOR/XNOR and majority gates are the sum and carry of full adders: the netlist is
mostly a multiplier's adder array and the accumulator adder.

## Step 2 — read a timing report like a human

```bash
sed -n '/Path Group: clk/,/slack/p' runs/week05/mac8/sta_tt.report.txt | head -70
```

Locate the following in your report and check the arithmetic (lecture §4.2):

- `input external delay 1.000` — 20% of 5 ns from `set_input_delay`;
- 21 cells from `a[2]` to the D pin of flop `_842_`; 12 of them are `maj3_2` carry cells at
  ≈ 0.31 ns each — a ripple through the adder array;
- `data arrival time 7.235`;
- required `= 5.000 − 0.100 (uncertainty) − 0.087 (library setup time) = 4.813`;
- `slack (VIOLATED) −2.422`.

Then the hold section (`Path Type: min`, group `clk`): flop `_825_` Q → `a21o_1` → its own D,
arrival 0.556 ns vs required 0.083 ns, slack +0.473 ns. And the **asynchronous** group: recovery and
removal checks of `rst_n` against the `RESET_B` pins of the `dfrtp` flops (fanout 36, slew 0.59 ns).

!!! success "Checkpoint 2"
    You can explain every number in the setup path with the equation
    $t_{in} + d_{max} \le T - t_{unc} - t_{setup}$ and every number in the hold path with
    $t_{cq} + d_{min} \ge t_{unc} + t_{hold}$.

## Step 3 — the Python API

`synth.py` is written to be imported. The complete API:

```python
synthesize(rtl_files, top, clock_ns, out_dir, abc_script=None, flatten=True,
           extra=None, lib=None) -> dict
    # keys: ok, error, top, clock_ns, abc_script, flatten, lib, booth, netlist, sdc, stat, log,
    #       yosys_script, area_um2, seq_area_um2, cell_count, flop_count, cells{}, seconds
write_sdc(path, clock_ns, clock_port="clk", input_delay_frac=0.2, output_delay_frac=0.2,
          clock_uncertainty_ns=0.1, clock_transition_ns=0.15,
          driving_cell="sky130_fd_sc_hd__inv_2", load_pf=0.005, false_path_from=()) -> Path
sta(netlist, sdc, libs, out_dir, top=None, tag="sta") -> dict
    # keys: ok, error, libs, top, setup_slack_ns, hold_slack_ns, wns_ns (<=0), tns_ns,
    #       hold_wns_ns (<=0), power_mw, power{internal_mw, switching_mw, leakage_mw},
    #       critical_path{startpoint, endpoint, start_desc, end_desc, path_group, path_type,
    #                     arrival_ns, required_ns, slack_ns, n_cells, cells[]},
    #       hold_path{...}, report, log, seconds
sta_corners(netlist, sdc, corners=None, out_dir, top=None) -> {corner: sta-dict}
flow(rtl_files, top, clock_ns, out_dir, abc_script=None, flatten=True, extra=None,
     corners=("tt",)) -> {"synth": {...}, "sta": {corner: {...}}, "summary": {...}}
corner_libs() -> {"tt": path, "ss": path, "ff": path}
```

`abc_script` is `None` (Yosys' default delay-targeted ABC script with `-D <period>` and buffering/
sizing via `-constr`), `"area"`, `"delay"`, or a raw ABC script (`"+cmd;cmd"` or a file).
`extra` accepts only the keys of `DEFAULT_EXTRA` (unknown keys raise `ValueError`, so a typo by an
agent fails loudly): `booth`, `dont_use`, `clock_port`, `driving_cell`, `load_pf`,
`input_delay_frac`, `output_delay_frac`, `clock_uncertainty_ns`, `clock_transition_ns`,
`false_path_from`, `abc_delay_ps`. No function raises on tool failure — check `ok` and `error`.

Try it:

```python
import sys; sys.path.insert(0, "labs/week05")
from synth import synthesize, sta, corner_libs
s = synthesize(["labs/common/rtl/mac8.v"], "mac8", 7.0, "runs/week05/api_demo", abc_script="area")
t = sta(s["netlist"], s["sdc"], corner_libs()["tt"], "runs/week05/api_demo")
print(s["area_um2"], s["cell_count"], t["setup_slack_ns"], t["wns_ns"], t["hold_slack_ns"], round(t["power_mw"], 3))
print({k: t["critical_path"][k] for k in ("startpoint", "endpoint", "arrival_ns", "required_ns", "slack_ns", "n_cells")})
```

Observed:

```text
3910.0 629 0.1741 0.0 0.4556 0.812
{'startpoint': 'b[7]', 'endpoint': '_1205_', 'arrival_ns': 6.677, 'required_ns': 6.851, 'slack_ns': 0.174, 'n_cells': 37}
```

The `area` script meets 7 ns (+0.174 ns) with *less* area than the default script at 10 ns. Note
`wns_ns` is clipped to 0 when timing is met; `setup_slack_ns` keeps the sign and the margin.

??? example "labs/week05/synth.py (full source)"
    ```python
    --8<-- "labs/week05/synth.py"
    ```

### How the minimum-period estimate works

Because the SDC scales input/output delays with the period ($t_{in}=f_{in}T$), "$T - \text{slack}$"
is *not* the minimum period. For the critical path with logic delay $D$ (arrival minus input
delay) and fixed margin $m$ (uncertainty + setup time), the path meets timing when
$f_{in}T + D \le T - m$ (plus $f_{out}T$ if it ends at an output), so

$$
T_{min} \approx \frac{D + m}{1 - f_{in}[\text{from input}] - f_{out}[\text{to output}]}.
$$

At 5 ns: $D = 7.235 - 1.0 = 6.235$, $m = 5 - 4.813 = 0.187$, so $T_{min} = 6.422/0.8 = 8.03$ ns —
the `min_period_ns_est` in `result.json`. Other paths may become critical at $T_{min}$, so treat
it as an estimate; step 4 checks it.

## Step 4 — the full lab: corners, sweep, confirmation, figures

```bash
bash labs/week05/run_all.sh            # --quick: 2 periods x 2 scripts only
```

It runs (1) the multi-corner table above, (2) a sweep of clock targets {10, 7, 5, 4, 3, 2} ns ×
ABC scripts {default, area, delay} plus default with `synth -booth`, (3) a confirmation, and (4)
writes three figures and `runs/week05/{corners.md, sweep.md, summary.json}`. Observed sweep
(abridged; full table in `runs/week05/sweep.md`):

```text
default       P=10.00 ns  area   4015.1 um^2  cells  448  slack  +0.568  Pmin~9.290 ns  power 0.679 mW
default       P= 5.00 ns  area   4075.2 um^2  cells  448  slack  -2.422  Pmin~8.027 ns  power 1.413 mW
default       P= 2.00 ns  area   4075.2 um^2  cells  448  slack  -4.822  Pmin~8.027 ns  power 3.533 mW
area          P=10.00 ns  area   3910.0 um^2  cells  629  slack  +2.574  Pmin~6.782 ns  power 0.569 mW
area          P= 7.00 ns  area   3910.0 um^2  cells  629  slack  +0.174  Pmin~6.782 ns  power 0.812 mW
area          P= 2.00 ns  area   3910.0 um^2  cells  629  slack  -3.826  Pmin~6.782 ns  power 2.844 mW
delay         P=10.00 ns  area   4534.3 um^2  cells  561  slack  +2.050  Pmin~7.438 ns  power 0.589 mW
delay         P= 5.00 ns  area   4586.9 um^2  cells  561  slack  -1.190  Pmin~6.487 ns  power 1.202 mW
delay         P= 4.00 ns  area   4611.9 um^2  cells  561  slack  -1.927  Pmin~6.410 ns  power 1.511 mW
default+booth P=10.00 ns  area   3383.2 um^2  cells  374  slack  +0.536  Pmin~9.330 ns  power 0.683 mW
default+booth P= 5.00 ns  area   3445.8 um^2  cells  374  slack  -2.632  Pmin~8.290 ns  power 1.420 mW
[3] confirm: best config delay @ target 4 ns (Pmin~6.410 ns)
    (a) same netlist re-timed at 6.5 ns: setup slack +0.073 ns -> MET  (fmax ~ 154 MHz at tt)
    (b) re-synthesized with target 6.5 ns: area 4534.3 um^2, setup slack -0.750 ns -> VIOLATED
    check: ss slower than tt slower than ff: PASS
    check: hold met at all corners: PASS
    check: 36 flip-flops (20 acc + 8 a_out + 8 b_out): PASS
    check: power grows with frequency: PASS
    check: same netlist meets timing at its estimated min period: PASS
[done] 86 s
```

![area-delay trade-off](../assets/week05/area_delay_tradeoff.png)

!!! success "Checkpoint 3 — interpret, don't just run"
    - The fastest `mac8` we get is ≈ 6.4 ns at tt (≈ 155 MHz), from the `delay` script with an
      *infeasible* 4 ns target. The netlist is identical for targets 4, 3 and 2 ns.
    - Confirmation (a): re-timing **that same netlist** with a 6.5 ns SDC meets timing (+0.073 ns),
      so the estimate is right. Confirmation (b): re-*synthesizing* at 6.5 ns gives the 7 ns netlist,
      which fails 6.5 ns by 0.75 ns. Synthesis is a heuristic, not a monotonic function of its target.
    - The `area` script (ABC `map -a`) is both smaller and faster than the default script here.
    - `synth -booth` saves ≈ 16% area at roughly equal delay.
    - Power at fixed netlist grows linearly with clock frequency; leakage is negligible (≈ 2 nW
      in the tt library) and there is no clock-tree power yet (ideal clock).

![critical path](../assets/week05/critical_path_tt_5ns.png)

![multi-corner](../assets/week05/multicorner_slack.png)

## Step 5 — multi-corner by hand in OpenSTA (optional)

OpenSTA can also hold several corners in one session:

```tcl
# runs/week05/mcmm.tcl  — run with:  sta -no_splash runs/week05/mcmm.tcl
define_corners tt ss ff
read_liberty -corner tt $env(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
read_liberty -corner ss $env(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__ss_100C_1v60.lib
read_liberty -corner ff $env(PDK_ROOT)/sky130A/libs.ref/sky130_fd_sc_hd/lib/sky130_fd_sc_hd__ff_n40C_1v95.lib
read_verilog runs/week05/mac8/mac8.netlist.v
link_design mac8
read_sdc runs/week05/mac8/mac8.sdc
report_checks -path_delay max -corner ss
report_checks -path_delay min -corner ff
report_worst_slack -max
report_worst_slack -min
exit
```

`report_worst_slack` without `-corner` reports the worst over all corners: −9.474 (setup, ss) and
+0.269 (hold, ff) — matching the per-corner runs `sta_corners()` does.

## Troubleshooting

| symptom | cause / fix |
|---|---|
| `SKY130 PDK not found` | set `PDK_ROOT` so that `$PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/lib` exists (Setup page). |
| hundreds of `Warning: Found unsupported expression ... sdfbbn` from Yosys | harmless: scan/enable flops with functions Yosys' Liberty parser cannot express; they are skipped. `synth.py` runs Yosys with `-q`, so they only appear in `yosys.log`. |
| `lpflow_*` cells in the netlist | you removed the default `dont_use` list; restore `DEFAULT_DONT_USE`. |
| `result["ok"] == False`, `error` mentions `link_design` | netlist top name differs from `top`; pass `top=` to `sta()`. |
| setup slack identical for every target | expected once the target is infeasible (step 4); change the script or the architecture. |
| STA says `No paths found` | SDC did not apply (clock port name wrong). Check `extra={"clock_port": ...}` and `sta_*.log`. |

!!! tip "Commercial-tool variant"
    The same SDC drives Synopsys Design Compiler / Cadence Genus for synthesis and PrimeTime / Tempus
    for STA; `report_timing` output has the same structure as OpenSTA's. See
    [Commercial tools](../commercial-tools.md).

## Exercises (graded)

1. **(25%) Pipeline it.** Write `mac8_pipe.v` in `labs/week05/` (your copy) that registers the
   product before accumulation (one extra cycle of latency; same interface). Synthesize it with
   `synth.py` for targets 10…3 ns. What is the new minimum period at tt and at ss, and what did it
   cost in area and flops? Which of the Week 4 properties must change?
2. **(25%) Constraint sensitivity.** Using `extra`, change `input_delay_frac` from 0.2 to 0.4 and
   `false_path_from=["rst_n"]`. Report how the minimum period and the critical path change. Argue
   whether the false path on `rst_n` is legitimate for this design.
3. **(25%) Your own ABC script.** Write an ABC script (string starting with `+`) that beats the
   `delay` preset's best min period or matches it with less area. Report the Pareto points
   (area, min period) and explain each command you used.
4. **(25%) Corners and power.** Using `sta_corners()` on the best netlist, tabulate setup/hold slack
   and power at tt/ss/ff and two more corners of your choice from
   `$PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/lib/` (e.g. `ss_n40C_1v60`, `ff_100C_1v95`). Is the
   slowest corner always the one with the highest temperature? Explain using what you learned in
   Weeks 2–3.
