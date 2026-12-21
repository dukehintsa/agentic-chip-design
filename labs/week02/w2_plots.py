"""Figures for the Week 2 lab (static PNGs). Saved to runs/week02/ and docs/assets/week02/."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

C = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
TEXT, TEXT2, GRID = "#191919", "#666666", "#e4e4e4"
ASSETS = Path(__file__).resolve().parents[2] / "docs" / "assets" / "week02"


def setup():
    plt.rcParams.update({
        "figure.dpi": 110, "savefig.dpi": 130, "font.size": 10,
        "axes.edgecolor": TEXT2, "axes.labelcolor": TEXT, "xtick.color": TEXT2, "ytick.color": TEXT2,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6,
        "axes.spines.top": False, "axes.spines.right": False,
        "lines.linewidth": 2.0, "legend.frameon": False,
    })


def _publish(out: Path) -> bool:
    """Copy figures to docs/assets only for a default lab run (not for --out experiments or --fast)."""
    from acd.eda import RUNS
    return Path(out).resolve() == (RUNS / "week02").resolve()


def save(fig, name, out: Path):
    fig.tight_layout()
    for d in (out, ASSETS) if _publish(out) else (out,):
        d.mkdir(parents=True, exist_ok=True)
        fig.savefig(d / name, facecolor="white")
    plt.close(fig)


def ps1d_figs(out, st, vgs, qm, cl, ns_q, ns_c, c_q, c_c, vt_rows):
    setup()
    # band diagram + density + wavefunctions at Vg = 0.8 V
    i = int(np.argmin(abs(vgs - 0.8)))
    r = qm[i]
    from ps1d import PoissonSchroedinger, schroedinger, valleys
    ps = PoissonSchroedinger(st)
    x = ps.x
    ec = ps.ec0 - r["psi"]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.2, 3.8))
    tox = st.t_il + st.t_hk
    a1.axvspan(0, tox, color="#eeeeee", lw=0)
    a1.axvspan(x[-1] - tox, x[-1], color="#eeeeee", lw=0)
    si = ps.si
    a1.plot(x[si], ec[si], color=TEXT, lw=1.8, label="Ec(x) - EF")
    a1.axhline(0, color=TEXT2, lw=0.8, ls=":")
    g, mz, md = valleys(st.si)[0]
    E, w2 = schroedinger(ec[si], st.dx, mz, 3)
    for k in range(2):
        a1.plot(x[si], E[k] + w2[k] * 0.08, color=C[k], lw=1.4, label=f"unprimed E{k} = {1e3*E[k]:.0f} meV")
        a1.axhline(E[k], color=C[k], lw=0.6, ls="--")
    a1.set_xlabel("x [nm] (gate | oxide | Si | oxide | gate)")
    a1.set_ylabel("energy [eV]")
    a1.set_ylim(-0.1, 0.35)
    a1.set_title(f"Vg = 0.8 V, t_si = {st.t_si} nm", fontsize=9)
    a1.legend(fontsize=7, loc="upper center")
    a2.plot(x, qm[i]["n_cm3"], color=C[0], label="Poisson-Schroedinger")
    a2.plot(x, cl[i]["n_cm3"], color=C[1], ls="--", label="classical (Boltzmann)")
    a2.set_xlabel("x [nm]")
    a2.set_ylabel("electron density [cm$^{-3}$]")
    a2.legend(fontsize=8)
    a2.set_title("quantum: charge pushed away from the interfaces", fontsize=9)
    save(fig, "ps1d_band_density.png", out)

    # Ns and C vs Vg
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.2, 3.6))
    a1.semilogy(vgs, ns_q, color=C[0], label="Poisson-Schroedinger")
    a1.semilogy(vgs, ns_c, color=C[1], ls="--", label="classical")
    a1.set_xlabel("Vg [V]")
    a1.set_ylabel("Ns [cm$^{-2}$] (both faces)")
    a1.set_ylim(1e6, 3e13)
    a1.legend(fontsize=8)
    a2.plot(vgs, c_q / st.cox_per_gate, color=C[0], label="QM")
    a2.plot(vgs, c_c / st.cox_per_gate, color=C[1], ls="--", label="classical")
    a2.axhline(1.0, color=TEXT2, lw=0.8, ls=":")
    a2.text(0.02, 1.02, "Cox (EOT %.2f nm)" % st.eot, color=TEXT2, fontsize=8)
    a2.set_xlabel("Vg [V]")
    a2.set_ylabel("C per gate / Cox")
    a2.set_ylim(0, 1.1)
    a2.legend(fontsize=8, loc="center right")
    save(fig, "ps1d_ns_cv.png", out)

    # Vt vs Tsi
    fig, a1 = plt.subplots(figsize=(5.0, 3.5))
    t = [r["t_si_nm"] for r in vt_rows]
    a1.plot(t, [r["dvt_qm_mV"] for r in vt_rows], "o-", color=C[0], label="dVt (QM - classical), solver")
    a1.plot(t, [1e3 * r["E1_hardwall_eV"] for r in vt_rows], "s--", color=C[1],
            label="E1 = hbar^2 pi^2/(2 m_l t^2)")
    a1.set_xlabel("sheet thickness t_si [nm]")
    a1.set_ylabel("[mV] / [meV]")
    a1.legend(fontsize=8)
    save(fig, "vt_vs_tsi.png", out)


def devsim_figs(d, m, out):
    setup()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.2, 3.6))
    a1.semilogy(d["V"][1:], d["J"][1:], "o", color=C[0], ms=5, label="DEVSIM drift-diffusion")
    a1.semilogy(d["V"][1:], d["J_ideal"][1:], color=C[1], lw=1.4, label="Shockley ideal diode")
    a1.set_xlabel("V [V]")
    a1.set_ylabel("J [A/cm$^2$]")
    a1.set_title(f"pn diode, Na=Nd=1e17: ideality n = {d['n_ideality']:.2f}", fontsize=9)
    a1.legend(fontsize=8)
    a2.plot(m["Vg"], m["C"] / m["Cox"], color=C[0], label="DEVSIM quasi-static C-V")
    a2.axhline(m["Cdep_min_analytic"] / m["Cox"], color=C[1], ls="--", lw=1.2,
               label="depletion limit (analytic)")
    a2.set_xlabel("Vg [V]  (gate ref. to intrinsic level)")
    a2.set_ylabel("C / Cox")
    a2.set_ylim(0, 1.05)
    a2.set_title("MOS-C: p-Si 3e17, tox = 2 nm", fontsize=9)
    a2.legend(fontsize=8, loc="lower left")
    save(fig, "devsim_diode_moscap.png", out)


def device_figs(out, vg, curves, vd_f, idvd, vgc, cgg, dit_rows, mc, mc_doped, pel, a_vt, fom):
    setup()
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.4, 3.7))
    for k, (vd, i) in enumerate(curves.items()):
        a1.semilogy(vg, i, color=C[k], label=f"Vd = {vd} V")
        a2.plot(vg, i * 1e6, color=C[k], label=f"Vd = {vd} V")
    a1.axhline(1e-7, color=TEXT2, lw=0.8, ls=":")
    a1.text(0.62, 1.3e-7, "100 nA/um (Vt criterion)", color=TEXT2, fontsize=7)
    a1.set_title(f"SS = {fom['ss_mV_dec']:.0f} mV/dec, DIBL = {fom['dibl_mV_V']:.0f} mV/V, "
                 f"Ion/Ioff = {fom['ion_ioff']:.1e}", fontsize=9)
    a2.set_title(f"Ion = {fom['ion_A_per_um']*1e6:.0f} uA/um (per W_eff)", fontsize=9)
    for a in (a1, a2):
        a.set_xlabel("Vg [V]")
        a.legend(fontsize=8)
    a1.set_ylabel("Id [A/um]")
    a2.set_ylabel("Id [uA/um]")
    save(fig, "nanosheet_idvg.png", out)

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.4, 3.5))
    for k, (g, i) in enumerate(idvd.items()):
        a1.plot(vd_f, i * 1e6, color=C[k], label=f"Vg = {g} V")
    a1.set_xlabel("Vd [V]")
    a1.set_ylabel("Id [uA/um]")
    a1.legend(fontsize=8)
    a2.plot(vgc, cgg, color=C[0])
    a2.set_xlabel("Vg [V] (Vd = 0)")
    a2.set_ylabel("Cgg [fF/um W_eff]")
    a2.set_title("intrinsic (Poisson-Schroedinger) + 0.2 fF/um fringe", fontsize=9)
    save(fig, "nanosheet_idvd_cgg.png", out)

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.4, 3.5))
    for k, r in enumerate(dit_rows):
        a1.semilogy(vg, r["id_sat"], color=C[k % len(C)], lw=1.6,
                    label=f"Dit = {r['dit']:.0e}: SS = {r['ss']:.0f}")
    a1.set_xlabel("Vg [V]")
    a1.set_ylabel("Id [A/um] at Vd = 0.7 V")
    a1.set_ylim(1e-12, 3e-3)
    a1.legend(fontsize=7)
    a2.semilogx([max(r["dit"], 1e10) for r in dit_rows], [r["ss"] for r in dit_rows], "o-", color=C[0],
                label="extracted from Id-Vg")
    a2.semilogx([max(r["dit"], 1e10) for r in dit_rows], [r["ss_theory"] for r in dit_rows], "s--",
                color=C[1], label="n_sc (1 + q Dit / Cox) x 60")
    a2.set_xlabel("Dit [cm$^{-2}$ eV$^{-1}$] (0 plotted at 1e10)")
    a2.set_ylabel("SS [mV/dec]")
    a2.legend(fontsize=8)
    save(fig, "nanosheet_dit.png", out)

    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.4, 3.5))
    names = ["rdf", "ler", "tsi", "wfv", "total"]
    labels = ["RDF", "LER", "t_Si", "WFV (metal grains)", "total"]
    y = np.arange(len(names))
    a1.barh(y + 0.2, [mc["sigma_mV"][k] for k in names], height=0.38, color=C[0], label="undoped (Na = 1e15)")
    a1.barh(y - 0.2, [mc_doped["sigma_mV"][k] for k in names], height=0.38, color=C[1], label="doped (Na = 1e18)")
    for yy, k in zip(y, names):
        a1.text(max(mc["sigma_mV"][k], mc_doped["sigma_mV"][k]) + 0.3, yy, f"{mc['sigma_mV'][k]:.1f} / "
                f"{mc_doped['sigma_mV'][k]:.1f}", va="center", fontsize=8, color=TEXT)
    a1.set_yticks(y)
    a1.set_yticklabels(labels)
    a1.invert_yaxis()
    a1.set_xlabel("sigma Vt [mV] (400 Monte-Carlo samples)")
    a1.set_xlim(0, max(mc_doped["sigma_mV"]["total"], mc["sigma_mV"]["total"]) * 1.35)
    a1.legend(fontsize=8, loc="upper right", title="labels: undoped / doped", title_fontsize=8)
    xs = [r["inv_sqrt_area_um"] for r in pel]
    ys = [r["sigma_vt_mV"] for r in pel]
    a2.plot(xs, ys, "o", color=C[0], ms=7, label="RDF Monte-Carlo (Na = 1e18)")
    g = np.linspace(0, max(xs) * 1.05, 50)
    a2.plot(g, a_vt * g, color=C[1], lw=1.4, label=f"Pelgrom: A_Vt = {a_vt:.2f} mV um")
    a2.set_xlabel("1/sqrt(W_eff L) [1/um]")
    a2.set_ylabel("sigma Vt [mV]")
    a2.legend(fontsize=8)
    save(fig, "nanosheet_variability.png", out)
