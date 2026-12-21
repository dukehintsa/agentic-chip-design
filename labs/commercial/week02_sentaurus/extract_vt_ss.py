#!/usr/bin/env python3
"""extract_vt_ss.py -- parse a Sentaurus Device .plt (DF-ISE text) Id-Vg sweep and extract Vt and SS.

Course: Agentic Chip Design, labs/commercial/week02_sentaurus. Pure standard library (the department
server's system python3 has no numpy). Prints one JSON object so an agent tool can consume it.

Usage:  python3 extract_vt_ss.py idvg_lin_des.plt [--lg 0.15] [--vd 0.05]
  Vt_cc : constant-current Vt at Id = 1e-7 A * (W/L) (2-D currents are per um of width)
  Vt_gm : linear extrapolation at the max-gm point, minus Vd/2
  SS    : minimum subthreshold swing [mV/dec] for Id in [1e-12, 1e-8] A/um
"""
import argparse, json, math, re, sys


def read_plt(path):
    txt = open(path).read()
    names = re.findall(r'"([^"]+)"', txt.split("functions")[0].split("datasets")[1])
    nums = [float(v) for v in txt.split("Data {")[1].split("}")[0].split()]
    n = len(names)
    rows = [nums[i:i + n] for i in range(0, len(nums) - n + 1, n)]
    return {k: [r[i] for r in rows] for i, k in enumerate(names)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plt")
    ap.add_argument("--lg", type=float, default=0.15, help="gate length [um]")
    ap.add_argument("--vd", type=float, default=0.05, help="drain bias of the sweep [V]")
    a = ap.parse_args()
    d = read_plt(a.plt)
    vg_all, id_all, vd_all = d["gate OuterVoltage"], d["drain TotalCurrent"], d["drain OuterVoltage"]
    # keep only the gate sweep (drain already at its final bias)
    pts = [(vg, abs(i)) for vg, i, vd in zip(vg_all, id_all, vd_all) if abs(vd - a.vd) < 1e-9]
    pts.sort()
    vg = [p[0] for p in pts]; idd = [max(p[1], 1e-30) for p in pts]
    if len(vg) < 5:
        sys.exit("not enough sweep points in %s" % a.plt)
    # constant-current Vt (log-interpolated)
    icc = 1e-7 / a.lg
    vt_cc = None
    for k in range(1, len(vg)):
        if idd[k - 1] < icc <= idd[k]:
            f = (math.log10(icc) - math.log10(idd[k - 1])) / (math.log10(idd[k]) - math.log10(idd[k - 1]))
            vt_cc = vg[k - 1] + f * (vg[k] - vg[k - 1])
            break
    # max-gm linear extrapolation
    gm = [(idd[k + 1] - idd[k - 1]) / (vg[k + 1] - vg[k - 1]) for k in range(1, len(vg) - 1)]
    k = max(range(len(gm)), key=lambda j: gm[j]) + 1
    vt_gm = vg[k] - idd[k] / gm[k - 1] - a.vd / 2
    # subthreshold swing
    ss = []
    for k in range(1, len(vg)):
        if 1e-12 <= idd[k - 1] and idd[k] <= 1e-8 and idd[k] > idd[k - 1]:
            ss.append(1000 * (vg[k] - vg[k - 1]) / (math.log10(idd[k]) - math.log10(idd[k - 1])))
    out = {"points": len(vg), "vd_V": a.vd, "Vt_cc_V": vt_cc, "Vt_gm_V": vt_gm,
           "SS_mV_per_dec": min(ss) if ss else None,
           "Ion_A_per_um_at_vgmax": idd[-1]}
    j0 = min(range(len(vg)), key=lambda j: abs(vg[j]))
    out["Ioff_A_per_um_at_vg0"] = idd[j0]   # Vg closest to 0 V
    print(json.dumps({k: (round(v, 4) if isinstance(v, float) and abs(v) > 1e-3 else v) for k, v in out.items()}))


if __name__ == "__main__":
    main()
