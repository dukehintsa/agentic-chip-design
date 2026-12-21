#!/usr/bin/env python3
"""Week 10, step 1: build Id(Vgs, Vds) lookup tables of the SKY130 1.8 V devices with ngspice.

The fast SRAM evaluator (w10_sram.py) uses these tables instead of an analytical model: it is the
"gm/Id lookup-table" idea from analog design (Jespers & Murmann), applied to a bitcell. One ngspice run
(one SKY130 library load, ~30-80 s) sweeps Vgs x Vds for

    nfet_01v8  W = 0.42, 0.84, 1.26 um      pfet_01v8  W = 0.42, 0.84 um      (L = 0.15 um, tt, 25 C)

and stores log10(|Id|/W) on a grid Vgs in [-0.4, 1.8] V, Vds in [0, 1.8] V (20 mV steps).
The tables ship with the repository (labs/week10/data/sky130_iv_tables.npz) so the lab and the tests
run without ngspice; this script regenerates them.

    python labs/week10/w10_tables.py           # writes runs/week10/sky130_iv_tables.npz
    python labs/week10/w10_tables.py --update  # ... and overwrites the shipped copy
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "labs" / "week03"))
import spice  # noqa: E402
from acd.eda import run_dir  # noqa: E402

WN, WP = (0.42, 0.84, 1.26), (0.42, 0.84)
VGS = (-0.4, 1.8, 0.02)
VDS = (0.0, 1.8, 0.02)
SHIPPED = HERE / "data" / "sky130_iv_tables.npz"


def deck() -> str:
    L = ["* Week 10: SKY130 Id(Vgs,Vds) tables", f'.lib "{spice.model_lib()}" tt', ".temp 25",
         "VGN gn 0 0", "VDN dn 0 0", "VGP 0 gpm 0", "VDP 0 dpm 0"]
    # n-type: source/body at 0. p-type: source/body at 0, gate/drain at -Vgs/-Vds (same physics, mirrored)
    for w in WN:
        k = int(round(w * 100))
        L += [f"VAN{k} dn dn{k} 0", f"XN{k} dn{k} gn 0 0 sky130_fd_pr__nfet_01v8 W={w} L=0.15"]
    for w in WP:
        k = int(round(w * 100))
        L += [f"VAP{k} dp{k} dpm 0", f"XP{k} dp{k} gpm 0 0 sky130_fd_pr__pfet_01v8 W={w} L=0.15"]
    g0, g1, gs = VGS
    d0, d1, ds = VDS
    L += [".control", "set wr_singlescale", "set wr_vecnames",
          f"dc VGN {g0} {g1} {gs} VDN {d0} {d1} {ds}",
          "wrdata tab_n.txt v(gn) v(dn) " + " ".join(f"i(VAN{int(round(w*100))})" for w in WN),
          f"dc VGP {g0} {g1} {gs} VDP {d0} {d1} {ds}",
          "wrdata tab_p.txt v(gpm) v(dpm) " + " ".join(f"i(VAP{int(round(w*100))})" for w in WP),
          ".endc", ".end"]
    return "\n".join(L) + "\n"


def build(workdir: Path) -> dict:
    r = spice.run_deck(deck(), workdir, "tables")
    vg = np.round(np.arange(VGS[0], VGS[1] + 1e-9, VGS[2]), 4)
    vd = np.round(np.arange(VDS[0], VDS[1] + 1e-9, VDS[2]), 4)
    out = {"vgs": vg, "vds": vd, "seconds": np.array(r.seconds)}
    for typ, ws in (("n", WN), ("p", WP)):
        d = spice.read_wrdata(workdir / f"tab_{typ}.txt")
        tabs = []
        for w in ws:
            i = np.abs(d[f"i(va{typ}{int(round(w * 100))})"]).reshape(vd.size, vg.size).T / w  # [vgs, vds]
            tabs.append(np.log10(np.maximum(i, 1e-18)))
        out[f"log_i_{typ}"] = np.array(tabs, dtype=np.float32)
        out[f"w_{typ}"] = np.array(ws)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args(argv)
    if not spice.have_ngspice():
        print(f"[tables] ngspice not found; the shipped tables {SHIPPED} will be used")
        return 0
    wd = run_dir("week10", "tables")
    t = build(wd)
    out = run_dir("week10") / "sky130_iv_tables.npz"
    np.savez_compressed(out, **t)
    print(f"[tables] ngspice {float(t['seconds']):.1f} s; wrote {out}: nfet {t['log_i_n'].shape}, pfet {t['log_i_p'].shape}")
    k = (np.abs(t["vgs"] - 1.8).argmin(), np.abs(t["vds"] - 1.8).argmin())
    print(f"[tables] Id/W at |Vgs|=|Vds|=1.8 V: nfet {10**t['log_i_n'][0][k]*1e6:.0f} uA/um, "
          f"pfet {10**t['log_i_p'][0][k]*1e6:.0f} uA/um (W = 0.42 um)")
    if a.update:
        SHIPPED.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(out, SHIPPED)
        print(f"[tables] updated {SHIPPED}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
