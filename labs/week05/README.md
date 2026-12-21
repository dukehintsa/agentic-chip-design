# Lab 5 - Logic synthesis (Yosys + ABC) and STA (OpenSTA) on sky130_fd_sc_hd

Full instructions: `docs/tutorials/week05.md` (course site: Tutorials -> Lab 5).

```bash
# one design point
python labs/week05/synth.py --rtl labs/common/rtl/mac8.v --top mac8 --clock-ns 5 \
       --out runs/week05/mac8 --corners tt,ss,ff
# whole lab: multi-corner table, clock/ABC sweep, figures (~1.5 min; --quick ~1 min)
bash labs/week05/run_all.sh
```

`synth.py` is also a library (used by the Week 6 flow and the Week 12 PPA agent):

```python
import sys; sys.path.insert(0, "labs/week05")
from synth import synthesize, sta, sta_corners, flow, write_sdc, corner_libs
s = synthesize(["labs/common/rtl/mac8.v"], "mac8", 5.0, "runs/x", abc_script="area")
t = sta(s["netlist"], s["sdc"], corner_libs()["tt"], "runs/x")
print(s["area_um2"], t["wns_ns"], t["hold_slack_ns"], t["power_mw"])
```

Requires `yosys`, `sta` (OpenSTA) and the SKY130 PDK (`$PDK_ROOT`, see Setup).
