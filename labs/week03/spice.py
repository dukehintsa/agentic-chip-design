"""ngspice + SKY130 helpers and waveform measurements for Week 3 (parts b and c).

The measurement functions (noise margins, SNM, delays, slews) are pure numpy so they can be
unit-tested on synthetic waveforms without ngspice.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from acd.eda import pdk, run, which  # noqa: E402

# ngspice must be told it is reading the SKY130 (HSPICE-flavoured) model files.
SPICEINIT = """* written by labs/week03/spice.py
set ngbehavior=hsa
set skywaterpdk
set ng_nomodcheck
set num_threads=2
option noinit
"""

CORNERS = {  # name: (ngspice .lib section, VDD [V], temperature [C], Liberty file key in acd.eda.pdk())
    "tt": ("tt", 1.80, 25.0, "lib_tt"),
    "ss": ("ss", 1.60, 100.0, "lib_ss"),
    "ff": ("ff", 1.95, -40.0, "lib_ff"),
}


def have_ngspice() -> bool:
    return which("ngspice") is not None


def model_lib() -> Path:
    return pdk()["ngspice_lib"]


def cell_subckt(name: str) -> str:
    """Return the text of one .subckt from the sky130_fd_sc_hd SPICE netlist."""
    txt = pdk()["cell_spice"].read_text()
    m = re.search(rf"^\.subckt {re.escape(name)} .*?^\.ends", txt, flags=re.M | re.S)
    if not m:
        raise KeyError(name)
    return m.group(0)


def run_deck(deck: str, workdir: Path, name: str, timeout: float = 600):
    """Write <name>.sp + .spiceinit into workdir and run ngspice in batch mode."""
    workdir.mkdir(parents=True, exist_ok=True)
    (workdir / ".spiceinit").write_text(SPICEINIT)
    sp = workdir / f"{name}.sp"
    sp.write_text(deck)
    r = run(["ngspice", "-b", sp.name], cwd=workdir, timeout=timeout, log=workdir / f"{name}.log")
    bad = re.search(r"(?i)(fatal|error:|no such|cannot|could not)", r.stdout)
    if not r.ok or bad:
        raise RuntimeError(f"ngspice failed on {sp} (rc={r.returncode}):\n{r.tail(25)}")
    return r


def read_wrdata(path: Path):
    """Read an ngspice `wrdata` file written with `set wr_singlescale` and `set wr_vecnames`.

    Keys are lower-cased vector names, e.g. 'v(out)', 'i(vdd)', 'time', 'v-sweep'."""
    lines = Path(path).read_text().split("\n")
    names = [n.lower() for n in lines[0].split()]
    data = np.loadtxt(lines[1:], ndmin=2)
    return {n: data[:, i] for i, n in enumerate(names)}


# ------------------------------------------------------------------ measurements
def noise_margins(vin, vout, vdd):
    """Inverter noise margins from a VTC using the unity-gain points.

    Returns VIL, VIH (where dVout/dVin = -1), VOH = Vout(VIL), VOL = Vout(VIH), NMH, NML, VM.
    """
    vin, vout = np.asarray(vin, float), np.asarray(vout, float)
    g = np.gradient(vout, vin)
    k = np.where(g < -1)[0]
    if k.size == 0:
        raise ValueError("no unity-gain points: is this an inverting VTC?")
    i1, i2 = k[0], k[-1]
    # refine by linear interpolation of the gain crossing -1
    vil = np.interp(-1, [g[i1], g[i1 - 1]], [vin[i1], vin[i1 - 1]]) if i1 > 0 else vin[i1]
    vih = np.interp(-1, [g[i2], g[i2 + 1]], [vin[i2], vin[i2 + 1]]) if i2 + 1 < vin.size else vin[i2]
    voh, vol = np.interp(vil, vin, vout), np.interp(vih, vin, vout)
    vm = float(np.interp(0.0, (vout - vin)[::-1], vin[::-1]))  # switching threshold Vout = Vin
    return dict(VIL=float(vil), VIH=float(vih), VOH=float(voh), VOL=float(vol),
                NMH=float(voh - vih), NML=float(vil - vol), VM=vm, gain_max=float(-g.min()))


# --8<-- [start:snm]
def snm_butterfly(v1, f1, v2=None, f2=None):
    """Static noise margin (Seevinck et al., JSSC 1987) from the two inverter characteristics.

    Curve A: v_out1 = f1(v1) (inverter 1);  curve B: inverter 2 plotted mirrored, i.e. points
    (f2(v2), v2). If v2/f2 are omitted the cell is assumed symmetric (f2 = f1).
    SNM = side of the largest square that fits inside the smaller butterfly lobe (negative when
    only one lobe exists, i.e. the cell is monostable). Computed by
    rotating the plane by 45 degrees: in (u, w) = ((x - y)/sqrt2, (x + y)/sqrt2) both curves become
    functions of u; the max vertical separation in each lobe / sqrt2 is the square's side.
    """
    v1, f1 = np.asarray(v1, float), np.asarray(f1, float)
    if v2 is None:
        v2, f2 = v1, f1
    v2, f2 = np.asarray(v2, float), np.asarray(f2, float)
    s = np.sqrt(2.0)
    ua, wa = (v1 - f1) / s, (v1 + f1) / s           # curve A: (x=v1, y=f1)
    ub, wb = (f2 - v2) / s, (f2 + v2) / s           # curve B: (x=f2, y=v2)
    oa, ob = np.argsort(ua), np.argsort(ub)
    u = np.linspace(max(ua.min(), ub.min()), min(ua.max(), ub.max()), 4001)
    d = np.interp(u, ua[oa], wa[oa]) - np.interp(u, ub[ob], wb[ob])
    # lobe 1 (upper-left, Q=0 state) has curve A "outside" curve B along the (1,1) diagonal: d > 0;
    # lobe 2 (lower-right) has d < 0.  A lobe that has vanished gives a non-positive maximum, so the
    # result is negative for a monostable (e.g. successfully written) cell.
    return float(min(np.max(d), np.max(-d)) / s)


# --8<-- [end:snm]


def crossing(t, v, level, rising: bool, t_after: float = 0.0):
    """First time after t_after where v crosses `level` in the given direction (linear interp)."""
    t, v = np.asarray(t, float), np.asarray(v, float)
    m = t >= t_after
    t, v = t[m], v[m]
    s = v - level
    idx = np.where((s[:-1] < 0) & (s[1:] >= 0))[0] if rising else np.where((s[:-1] > 0) & (s[1:] <= 0))[0]
    if idx.size == 0:
        return float("nan")
    i = idx[0]
    return float(t[i] + (level - v[i]) * (t[i + 1] - t[i]) / (v[i + 1] - v[i]))


def edge_metrics(t, vin, vout, vdd, t0=0.0, t1=None, lo=0.2, hi=0.8):
    """Delay (50 %->50 %) and output transition (lo->hi fraction, Liberty 20-80 by default) for the
    single input edge inside the window [t0, t1]. Returns dict(dir='rise'|'fall' of the OUTPUT,
    delay [s], transition [s])."""
    t, vin, vout = map(lambda a: np.asarray(a, float), (t, vin, vout))
    m = (t >= t0) & (t <= (t1 if t1 is not None else t[-1]))
    t, vin, vout = t[m], vin[m], vout[m]
    in_rising = vin[-1] > vin[0]
    out_rising = vout[-1] > vout[0]
    t_in = crossing(t, vin, 0.5 * vdd, in_rising)
    t_out = crossing(t, vout, 0.5 * vdd, out_rising)
    a = crossing(t, vout, (lo if out_rising else hi) * vdd, out_rising)
    b = crossing(t, vout, (hi if out_rising else lo) * vdd, out_rising)
    return dict(dir="rise" if out_rising else "fall", delay=t_out - t_in, transition=b - a)
