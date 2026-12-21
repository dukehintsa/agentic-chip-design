# Lab 4 - RTL verification of mac8: testbench, coverage, bugs, formal, equivalence

Full instructions: `docs/tutorials/week04.md` (course site: Tutorials -> Lab 4).

```bash
bash labs/week04/run_all.sh          # 1-2 min; add --quick to skip the 40-70 s SAT-miter proof
gtkwave runs/week04/tb_mac8.vcd      # optional: inspect the waveform
```

| path | what |
|---|---|
| `tb/tb_mac8.v` | self-checking constrained-random testbench (reference model, scoreboard, coverage) |
| `rtl/mac8_buggy.v` | three injected bugs, selected with `-DBUG_SEXT`, `-DBUG_PRIO`, `-DBUG_FWD` |
| `formal/mac8_props.sv` | property wrapper for Yosys `sat -tempinduct` |
| `rtl/mul8_behav.v`, `rtl/mul8_booth.v` | equivalence-check pair (`-DBOOTH_BUG` breaks the Booth version) |
| `vcd.py` | tiny VCD reader + waveform plotter |
| `run_lab.py` | runs everything, checks expectations, writes `runs/week04/` and `docs/assets/week04/` |

Tools: Icarus Verilog (>= 10, `-g2012`), Yosys (>= 0.38), Python 3 + matplotlib.
