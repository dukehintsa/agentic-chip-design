#!/usr/bin/env python3
"""Week 3 part (b): SKY130 devices and cells in ngspice.

  deck 1  idvg   : nfet_01v8 / pfet_01v8 Id-Vg (W = 1 um, L = 0.15 um) at |Vd| = 0.05 and 1.8 V
  deck 2  dc     : inv_1 VTC + noise margins, nand2_1 VTCs, 6T SRAM half-cell VTCs (hold/read/write)
  deck 3  tran   : FO4 delay of inv_1 and nand2_1

The three decks are independent and run in parallel (each ngspice process loads the full SKY130
model library, ~20-45 s and ~0.4 GB). Then the VS model of part (a) is fitted to the SKY130 nfet.
Outputs: runs/week03/cells/*, runs/week03/cells.json, figures in docs/assets/week03/.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spice  # noqa: E402
import style  # noqa: E402
import vsmodel as vs  # noqa: E402
from acd.eda import run_dir  # noqa: E402

VDD = 1.8
# 6T SRAM sizing (um). Cell ratio CR = W_pd/W_pg = 2, pull-up ratio PR = W_pu/W_pg = 1.
SRAM = dict(w_pd=0.84, w_pg=0.42, w_pu=0.42, l=0.15)

HEADER = """* Week 3 -- {title}
.lib "{lib}" tt
.temp 25
{subckts}
"""


def deck_idvg():
    return HEADER.format(title="Id-Vg of sky130 nfet_01v8 / pfet_01v8", lib=spice.model_lib(), subckts="") + """
* nfet: W = 1 um, L = 0.15 um   (sky130 models take W/L in microns)
XMN dn gn 0 0 sky130_fd_pr__nfet_01v8 W=1 L=0.15
VDN dn 0 0.05
VGN gn 0 0
* pfet: source/body at 1.8 V
XMP dp gp sp sp sky130_fd_pr__pfet_01v8 W=1 L=0.15
VSP sp 0 1.8
VDP sp dp 0.05
VGP sp gp 0
.control
set wr_singlescale
set wr_vecnames
dc VGN 0 1.8 0.02 VDN 0.05 1.8 1.75
wrdata nfet_idvg.txt v(gn) v(dn) i(VDN)
dc VGP 0 1.8 0.02 VDP 0.05 1.8 1.75
wrdata pfet_idvg.txt v(sp,gp) v(sp,dp) i(VDP)
.endc
.end
"""


def sram_half(tag, wl, bl):
    """One half of a 6T cell: inverter (in -> q) plus access transistor q <-> bitline."""
    p = SRAM
    return f"""* SRAM half-cell '{tag}': WL={wl} V, BL={bl} V
VIN_{tag} in_{tag} 0 0
XPU_{tag} q_{tag} in_{tag} vdd vdd sky130_fd_pr__pfet_01v8 W={p['w_pu']} L={p['l']}
XPD_{tag} q_{tag} in_{tag} 0 0 sky130_fd_pr__nfet_01v8 W={p['w_pd']} L={p['l']}
XPG_{tag} q_{tag} wl_{tag} bl_{tag} 0 sky130_fd_pr__nfet_01v8 W={p['w_pg']} L={p['l']}
VWL_{tag} wl_{tag} 0 {wl}
VBL_{tag} bl_{tag} 0 {bl}
"""


def deck_dc():
    subs = spice.cell_subckt("sky130_fd_sc_hd__inv_1") + "\n" + spice.cell_subckt("sky130_fd_sc_hd__nand2_1")
    d = HEADER.format(title="DC: inverter / NAND2 VTC, SRAM butterflies", lib=spice.model_lib(), subckts=subs)
    d += f"""
VDD vdd 0 {VDD}
* inverter (sky130_fd_sc_hd__inv_1: nfet W=0.65, pfet_hvt W=1.0, L=0.15)
VINV ai 0 0
XINV ai 0 0 vdd vdd yi sky130_fd_sc_hd__inv_1
* NAND2: three experiments with different switching inputs
VNA na 0 0
XNA na vdd 0 0 vdd vdd ya sky130_fd_sc_hd__nand2_1
XNB vdd na 0 0 vdd vdd yb sky130_fd_sc_hd__nand2_1
XNAB na na 0 0 vdd vdd yab sky130_fd_sc_hd__nand2_1
"""
    d += sram_half("hold", 0, VDD) + sram_half("read", VDD, VDD) + sram_half("wr0", VDD, 0)
    d += f"""
.control
set wr_singlescale
set wr_vecnames
dc VINV 0 {VDD} 0.005
wrdata inv_vtc.txt v(ai) v(yi)
dc VNA 0 {VDD} 0.005
wrdata nand2_vtc.txt v(na) v(ya) v(yb) v(yab)
dc VIN_hold 0 {VDD} 0.005
wrdata sram_hold.txt v(in_hold) v(q_hold)
dc VIN_read 0 {VDD} 0.005
wrdata sram_read.txt v(in_read) v(q_read)
dc VIN_wr0 0 {VDD} 0.005
wrdata sram_wr0.txt v(in_wr0) v(q_wr0)
.endc
.end
"""
    return d


def deck_tran():
    subs = spice.cell_subckt("sky130_fd_sc_hd__inv_1") + "\n" + spice.cell_subckt("sky130_fd_sc_hd__nand2_1")
    d = HEADER.format(title="Transient FO4 delays", lib=spice.model_lib(), subckts=subs)
    d += f"""
VDD vdd 0 {VDD}
* ideal ramp -> shaping inverter (FO4) -> DUT (FO4): the DUT sees a realistic input slew
VIN in 0 PULSE(0 {VDD} 0.2n 50p 50p 1.5n 3.2n)
XS1 in 0 0 vdd vdd a sky130_fd_sc_hd__inv_1
XS2 a 0 0 vdd vdd dum1 sky130_fd_sc_hd__inv_1
XS3 a 0 0 vdd vdd dum2 sky130_fd_sc_hd__inv_1
XS4 a 0 0 vdd vdd dum3 sky130_fd_sc_hd__inv_1
* DUT 1: inverter driving 4 copies of itself
XDUT a 0 0 vdd vdd y sky130_fd_sc_hd__inv_1
XL1 y 0 0 vdd vdd l1 sky130_fd_sc_hd__inv_1
XL2 y 0 0 vdd vdd l2 sky130_fd_sc_hd__inv_1
XL3 y 0 0 vdd vdd l3 sky130_fd_sc_hd__inv_1
XL4 y 0 0 vdd vdd l4 sky130_fd_sc_hd__inv_1
* DUT 2: NAND2 (input A switching, B = 1) driving 4 NAND2 inputs (A pins)
XS5 in 0 0 vdd vdd b sky130_fd_sc_hd__inv_1
XS6 b 0 0 vdd vdd dum5 sky130_fd_sc_hd__inv_1
XS7 b 0 0 vdd vdd dum6 sky130_fd_sc_hd__inv_1
XS8 b 0 0 vdd vdd dum7 sky130_fd_sc_hd__inv_1
XND b vdd 0 0 vdd vdd z sky130_fd_sc_hd__nand2_1
XM1 z vdd 0 0 vdd vdd m1 sky130_fd_sc_hd__nand2_1
XM2 z vdd 0 0 vdd vdd m2 sky130_fd_sc_hd__nand2_1
XM3 z vdd 0 0 vdd vdd m3 sky130_fd_sc_hd__nand2_1
XM4 z vdd 0 0 vdd vdd m4 sky130_fd_sc_hd__nand2_1
.control
set wr_singlescale
set wr_vecnames
tran 1p 3.4n 0 1p
wrdata fo4.txt v(in) v(a) v(y) v(b) v(z)
.endc
.end
"""
    return d


def analyse(wd: Path, out: Path):
    import matplotlib.pyplot as plt
    style.setup()
    res = {}

    # ---------------- Id-Vg
    n = spice.read_wrdata(wd / "nfet_idvg.txt")
    p = spice.read_wrdata(wd / "pfet_idvg.txt")
    vg, vd, idn = n["v(gn)"], np.round(n["v(dn)"], 3), np.abs(n["i(vdn)"])
    vgp, vdp, idp = p["v(sp,gp)"], np.round(p["v(sp,dp)"], 3), np.abs(p["i(vdp)"])
    # W2-compatible CSV (per um of width; W = 1 um)
    csv = out / "sky130_nfet_idvg.csv"
    with open(csv, "w") as f:
        f.write("# sky130_fd_pr__nfet_01v8 W=1um L=0.15um tt 25C (ngspice)\nvg,vd,id_A_per_um\n")
        for a, b, c in zip(vg, vd, idn):
            f.write(f"{a:.4f},{b:.4f},{c:.6e}\n")
    mn = vs.extract_metrics(vg, vd, idn, icc=1e-7)
    mp = vs.extract_metrics(vgp, vdp, idp, icc=1e-7)
    res["nfet"], res["pfet"] = mn, mp

    # VS fit to the SKY130 BSIM4 'golden' (Lg = 150 nm, Cinv ~ 0.75 uF/cm^2 for tox ~ 4.1 nm)
    base = vs.VSParams(lg=150.0, cinv=0.75e-6)
    fit = vs.fit_vs(vg, vd, idn, base=base)
    res["vs_fit_sky130_nfet"] = fit.as_dict()
    fig, ax = plt.subplots(1, 2, figsize=(9.5, 3.8))
    gg = np.linspace(0, 1.8, 200)
    for k, v in enumerate(np.unique(vd)):
        m = vd == v
        ax[0].semilogy(vg[m], idn[m] * 1e6, "o", ms=3, mfc="none", color=style.C[k], label=f"nfet BSIM4, Vd={v:g} V")
        ax[0].semilogy(gg, vs.vs_current(gg, v, fit.params) * 1e6, "-", color=style.C[k], lw=1.5,
                       label=f"VS fit, Vd={v:g} V")
        mp_ = vdp == v
        ax[1].semilogy(vgp[mp_], idp[mp_] * 1e6, "-", color=style.C[k], label=f"pfet, |Vd|={v:g} V")
    ax[0].set_xlabel("Vgs [V]"); ax[0].set_ylabel("Id [uA/um]")
    ax[0].set_title(f"sky130 nfet_01v8 W/L=1/0.15: VS fit RMS={fit.rms_log_sub_dec:.3f} dec, "
                    f"Ion err {fit.ion_pct:+.1f}%", fontsize=8.5)
    ax[1].set_xlabel("|Vgs| [V]"); ax[1].set_ylabel("|Id| [uA/um]")
    ax[1].set_title("sky130 pfet_01v8 W/L=1/0.15", fontsize=9)
    ax[0].legend(fontsize=7); ax[1].legend(fontsize=7)
    style.save(fig, "fig_sky130_idvg.png", out)

    # ---------------- inverter VTC
    d = spice.read_wrdata(wd / "inv_vtc.txt")
    nm = spice.noise_margins(d["v(ai)"], d["v(yi)"], VDD)
    res["inv_vtc"] = nm
    fig, ax = plt.subplots(1, 2, figsize=(9.5, 3.8))
    ax[0].plot(d["v(ai)"], d["v(yi)"], color=style.C[0], label="inv_1")
    for key, ls, ha, yt in (("VIL", ":", "right", 0.35), ("VIH", ":", "left", 0.35), ("VM", "--", "left", 1.2)):
        ax[0].axvline(nm[key], color=style.TEXT2, lw=0.8, ls=ls)
        ax[0].text(nm[key] + (0.02 if ha == "left" else -0.02), yt, key, fontsize=8, color=style.TEXT2, ha=ha)
    ax[0].set_title(f"inv_1 VTC: VM={nm['VM']:.3f} V, NML={nm['NML']:.3f} V, NMH={nm['NMH']:.3f} V", fontsize=9)
    ax[0].set_xlabel("Vin [V]"); ax[0].set_ylabel("Vout [V]")
    # NAND2
    d2 = spice.read_wrdata(wd / "nand2_vtc.txt")
    res["nand2_vm"] = {}
    for k, (col, lab) in enumerate((("v(ya)", "A switches (B=1)"), ("v(yb)", "B switches (A=1)"),
                                    ("v(yab)", "A=B switch together"))):
        ax[1].plot(d2["v(na)"], d2[col], color=style.C[k], label=lab)
        res["nand2_vm"][lab] = spice.noise_margins(d2["v(na)"], d2[col], VDD)["VM"]
    ax[1].set_xlabel("Vin [V]"); ax[1].set_ylabel("Vout [V]"); ax[1].legend(fontsize=8)
    ax[1].set_title("nand2_1 VTC depends on which input switches", fontsize=9)
    style.save(fig, "fig_vtc.png", out)

    # ---------------- SRAM butterflies
    fig, axs = plt.subplots(1, 3, figsize=(11, 3.8))
    res["sram"] = {"sizing_um": SRAM}
    h = spice.read_wrdata(wd / "sram_hold.txt")
    r = spice.read_wrdata(wd / "sram_read.txt")
    w = spice.read_wrdata(wd / "sram_wr0.txt")
    cases = (("hold", h, "v(in_hold)", "v(q_hold)", None),
             ("read", r, "v(in_read)", "v(q_read)", None),
             ("write", r, "v(in_read)", "v(q_read)", (w, "v(in_wr0)", "v(q_wr0)")))
    for ax, (name, dd, ci, co, other) in zip(axs, cases):
        x, f = dd[ci], dd[co]
        if other is None:
            snm = spice.snm_butterfly(x, f)
            x2, f2 = x, f
        else:  # write: side B has BL pulled to 0 -> its VTC collapses
            x2, f2 = other[0][other[1]], other[0][other[2]]
            snm = spice.snm_butterfly(x, f, x2, f2)
        res["sram"][f"snm_{name}_V"] = snm
        ax.plot(x, f, color=style.C[0], label="inverter 1")
        ax.plot(f2, x2, color=style.C[1], label="inverter 2 (mirrored)")
        ax.set_aspect("equal"); ax.set_xlim(0, VDD); ax.set_ylim(0, VDD)
        ax.set_xlabel("V(Q) [V]"); ax.set_ylabel("V(QB) [V]")
        lab = f"SNM = {snm*1e3:.0f} mV" if snm > 0.005 else "one lobe only (monostable): write succeeds"
        ax.set_title(f"{name}: {lab}", fontsize=9)
    axs[0].legend(fontsize=7, loc="upper right")
    style.save(fig, "fig_sram_butterfly.png", out)

    # ---------------- FO4 transient
    t = spice.read_wrdata(wd / "fo4.txt")
    tt = t["time"]
    out_t = {}
    for name, a, y in (("inv_1", "v(a)", "v(y)"), ("nand2_1", "v(b)", "v(z)")):
        e1 = spice.edge_metrics(tt, t[a], t[y], VDD, 0.15e-9, 1.7e-9)   # a falls -> y rises
        e2 = spice.edge_metrics(tt, t[a], t[y], VDD, 1.7e-9, 3.35e-9)   # a rises -> y falls
        out_t[name] = {f"tp_{e['dir']}_ps": e["delay"] * 1e12 for e in (e1, e2)}
        out_t[name].update({f"tr_{e['dir']}_ps": e["transition"] * 1e12 for e in (e1, e2)})
        out_t[name]["tp_avg_ps"] = 0.5 * (e1["delay"] + e2["delay"]) * 1e12
    res["fo4"] = out_t
    fig, ax = plt.subplots(figsize=(8, 3.4))
    for k, (col, lab) in enumerate((("v(a)", "inv input"), ("v(y)", "inv_1 out (FO4)"),
                                    ("v(z)", "nand2_1 out (FO4)"))):
        ax.plot(tt * 1e9, t[col], color=style.C[k], label=lab, lw=1.6)
    ax.axhline(VDD / 2, color=style.TEXT2, lw=0.8, ls=":")
    ax.set_xlabel("time [ns]"); ax.set_ylabel("V"); ax.legend(fontsize=8, ncol=3, loc="upper center")
    ax.set_title(f"FO4: inv_1 tp,avg = {out_t['inv_1']['tp_avg_ps']:.1f} ps, "
                 f"nand2_1 tp,avg = {out_t['nand2_1']['tp_avg_ps']:.1f} ps (tt, 1.8 V, 25 C)", fontsize=9)
    style.save(fig, "fig_fo4.png", out)
    return res


def main():
    reuse = "--reuse" in sys.argv          # re-analyse existing ngspice outputs without simulating
    if not reuse and not spice.have_ngspice():
        print("ngspice not found on PATH"); return 2
    out = run_dir("week03")
    wd = run_dir("week03", "cells")
    decks = {"idvg": deck_idvg(), "dc": deck_dc(), "tran": deck_tran()}
    if not reuse:
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {k: ex.submit(spice.run_deck, v, wd, k) for k, v in decks.items()}
            for k, f in futs.items():
                r = f.result()
                print(f"[cells] ngspice {k:5s} ok in {r.seconds:5.1f} s  (log {r.log})")
    res = analyse(wd, out)
    (out / "cells.json").write_text(json.dumps(res, indent=2, default=float))

    n, nm, s, f = res["nfet"], res["inv_vtc"], res["sram"], res["fo4"]
    print(f"[cells] nfet W/L=1/0.15: Vt_cc(100nA/um, lin)={n['vt_cc_lin']:.3f} V  SS={n['ss_mV_dec']:.1f} mV/dec  "
          f"DIBL={n['dibl_mV_V']:.0f} mV/V  Ion={n['ion_A_per_um']*1e6:.0f} uA/um  Ioff={n['ioff_A_per_um']:.2e} A/um")
    pf = res["pfet"]
    print(f"[cells] pfet W/L=1/0.15: Vt_cc={pf['vt_cc_lin']:.3f} V  SS={pf['ss_mV_dec']:.1f} mV/dec  "
          f"Ion={pf['ion_A_per_um']*1e6:.0f} uA/um")
    v = res["vs_fit_sky130_nfet"]
    print(f"[cells] VS fit to sky130 nfet: " + ", ".join(f"{k}={x:.4g}" for k, x in v["params"].items()) +
          f" | RMS log={v['rms_log_sub_dec']:.3f} dec, on-state={v['mean_pct_on']:.1f} %, Ion err={v['ion_pct']:+.1f} %")
    print(f"[cells] inv_1 VTC: VM={nm['VM']:.3f} VIL={nm['VIL']:.3f} VIH={nm['VIH']:.3f} VOL={nm['VOL']:.3f} "
          f"VOH={nm['VOH']:.3f}  NML={nm['NML']:.3f} NMH={nm['NMH']:.3f} V, max gain={nm['gain_max']:.1f}")
    print("[cells] nand2_1 VM: " + ", ".join(f"{k}: {x:.3f} V" for k, x in res["nand2_vm"].items()))
    print(f"[cells] SRAM (PD/PG/PU = {SRAM['w_pd']}/{SRAM['w_pg']}/{SRAM['w_pu']} um): hold SNM="
          f"{s['snm_hold_V']*1e3:.0f} mV, read SNM={s['snm_read_V']*1e3:.0f} mV, write butterfly "
          f"{'monostable -> write succeeds' if s['snm_write_V'] <= 0.005 else 'BISTABLE -> write fails'}")
    for k, x in f.items():
        print(f"[cells] FO4 {k}: " + ", ".join(f"{a}={b:.1f}" for a, b in x.items()))
    ok = (0.6 < nm["VM"] < 1.2 and nm["NML"] > 0.3 and nm["NMH"] > 0.3 and
          s["snm_hold_V"] > s["snm_read_V"] > 0.05 and s["snm_write_V"] <= 0.005 and
          5 < f["inv_1"]["tp_avg_ps"] < 200)
    print(f"[cells] {'PASS' if ok else 'FAIL'} sanity checks")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
