"""Week 10: batched SKY130 ngspice decks for 6T SRAM half-cells (calibration and final verification).

One ngspice run loads the SKY130 library once (20-80 s) and then sweeps MANY half-cells at the same
time: every half-cell's inverter input is tied to one swept source `VIN`, so a single `dc` sweep gives
all VTCs. Threshold-voltage mismatch is injected with a DC source in series with each gate
(n-type: V_gate = V_in - dVt; p-type: V_gate = V_in + dVt, i.e. |Vt| grows by dVt), which is exactly
a Vt shift for a MOSFET whose body is tied to its rail.

Reuses labs/week03/spice.py (`.spiceinit`, `run_deck`, `read_wrdata`, `snm_butterfly`).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "labs" / "week03"))
import spice  # noqa: E402  (Week 3 runner)

L_UM = 0.15
NFET, PFET = "sky130_fd_pr__nfet_01v8", "sky130_fd_pr__pfet_01v8"


@dataclass
class Half:
    """One half of a 6T cell: inverter (input `in` -> q) plus pass gate q <-> BL."""
    tag: str
    w_pd: float
    w_pg: float
    w_pu: float
    wl: float                 # word-line voltage [V]
    bl: float                 # bit-line voltage [V] (VDD for read, 0 or negative for write)
    dvt: dict = field(default_factory=dict)   # {'pd': V, 'pg': V, 'pu': V}

    def netlist(self) -> str:
        t, d = self.tag, self.dvt
        return f"""* half-cell {t}: Wpd={self.w_pd} Wpg={self.w_pg} Wpu={self.w_pu} WL={self.wl} BL={self.bl} dVt={d}
VSPD_{t} in gpd_{t} {d.get('pd', 0.0):.6f}
VSPU_{t} gpu_{t} in {d.get('pu', 0.0):.6f}
VSPG_{t} wl_{t} gpg_{t} {d.get('pg', 0.0):.6f}
XPU_{t} q_{t} gpu_{t} vdd vdd {PFET} W={self.w_pu} L={L_UM}
XPD_{t} q_{t} gpd_{t} 0 0 {NFET} W={self.w_pd} L={L_UM}
XPG_{t} q_{t} gpg_{t} bl_{t} 0 {NFET} W={self.w_pg} L={L_UM}
VWL_{t} wl_{t} 0 {self.wl}
VBL_{t} bl_{t} 0 {self.bl}
"""


def deck(vdd: float, halves: list[Half], idvg_widths: dict | None = None, step: float = 0.01) -> str:
    """Build one deck. idvg_widths = {'n': [0.42, 0.84], 'p': [0.42]} adds Id-Vg sweeps (|Vd| = 0.05, VDD)."""
    lines = [f"* Week 10 SRAM batch deck, VDD = {vdd} V", f'.lib "{spice.model_lib()}" tt', ".temp 25",
             f"VDD vdd 0 {vdd}", "VIN in 0 0"]
    lines += [h.netlist() for h in halves]
    ctl = [".control", "set wr_singlescale", "set wr_vecnames"]
    if halves:
        ctl += [f"dc VIN 0 {vdd} {step}", "wrdata vtc.txt v(in) " + " ".join(f"v(q_{h.tag})" for h in halves)]
    if idvg_widths:
        lines += ["VGN gn 0 0", "VDN dn 0 0.05", "VGP sp gp 0", "VDP sp dp 0.05", f"VSP sp 0 {vdd}"]
        for w in idvg_widths.get("n", []):
            k = f"{int(round(w * 100))}"
            lines += [f"VAN{k} dn dn{k} 0", f"XN{k} dn{k} gn 0 0 {NFET} W={w} L={L_UM}"]
        for w in idvg_widths.get("p", []):
            k = f"{int(round(w * 100))}"
            lines += [f"VAP{k} dp{k} dp 0", f"XP{k} dp{k} gp sp sp {PFET} W={w} L={L_UM}"]
        ni = " ".join(f"i(VAN{int(round(w * 100))})" for w in idvg_widths.get("n", []))
        pi = " ".join(f"i(VAP{int(round(w * 100))})" for w in idvg_widths.get("p", []))
        if ni:
            ctl += [f"dc VGN 0 {vdd} 0.02 VDN 0.05 {vdd} {vdd - 0.05}", f"wrdata idvg_n.txt v(gn) v(dn) {ni}"]
        if pi:
            ctl += [f"dc VGP 0 {vdd} 0.02 VDP 0.05 {vdd} {vdd - 0.05}", f"wrdata idvg_p.txt v(sp,gp) v(sp,dp) {pi}"]
    ctl += [".endc", ".end"]
    return "\n".join(lines + ctl) + "\n"


def run(vdd: float, halves: list[Half], workdir: Path, name: str, idvg_widths=None) -> dict:
    """Run the deck; return {'vin': array, tag: vout array, ..., 'idvg_n': {...}, 'idvg_p': {...}}."""
    r = spice.run_deck(deck(vdd, halves, idvg_widths), workdir, name)
    out = {"seconds": r.seconds}
    if halves:
        d = spice.read_wrdata(workdir / "vtc.txt")
        out["vin"] = d["v(in)"]
        for h in halves:
            out[h.tag] = d[f"v(q_{h.tag.lower()})"]
    if idvg_widths and idvg_widths.get("n"):
        out["idvg_n"] = spice.read_wrdata(workdir / "idvg_n.txt")
    if idvg_widths and idvg_widths.get("p"):
        out["idvg_p"] = spice.read_wrdata(workdir / "idvg_p.txt")
    return out


def butterfly_snm(vin, q_left, q_right) -> float:
    """SNM of a cell whose left inverter VTC is q_left(vin) and right inverter VTC is q_right(vin)."""
    return spice.snm_butterfly(vin, q_left, vin, q_right)
