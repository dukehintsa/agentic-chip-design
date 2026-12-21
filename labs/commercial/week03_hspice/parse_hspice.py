#!/usr/bin/env python3
"""parse_hspice.py -- turn HSPICE inverter results into one JSON line (agent-tool friendly).

Course: Agentic Chip Design, labs/commercial/week03_hspice. Standard library only.
Usage:  python3 parse_hspice.py inv        (reads inv.lis, inv.ms0.csv, inv.mt0.csv)
Reads: .measure results (MEASFORM=3 csv files) and the `.print dc v(out)` table in the .lis,
from which VIL/VIH (the two dVout/dVin = -1 points) and the peak |gain| are computed.
Also reports license-checkout / error lines, so a wrapper can tell "tool failed" from "bad design".
"""
import json, re, sys


def read_meas(path):
    try:
        lines = [l.strip() for l in open(path) if l.strip() and not l.startswith(("$", "."))]
    except OSError:
        return {}
    keys = lines[0].split(","); vals = [float(v) for v in lines[1].split(",")]
    return {k: v for k, v in zip(keys, vals) if k not in ("temper", "alter#")}


def main(base):
    lis = open(base + ".lis").read()
    out = {"errors": re.findall(r"\*\*error\*\*.*", lis)[:5],
           "license_checkout": bool(re.search(r"lic: Checkout 1 hspice", lis))}
    out.update(read_meas(base + ".ms0.csv")); out.update(read_meas(base + ".mt0.csv"))
    m = re.search(r"dc transfer curves.*?\nx\n(.*?)\ny\n", lis, re.S)
    if m:
        pts = []
        for line in m.group(1).splitlines():
            f = line.split()
            try:
                pts.append((float(f[0]), float(f[1])))
            except (ValueError, IndexError):
                pass
        g = [((pts[k][0] + pts[k + 1][0]) / 2, (pts[k + 1][1] - pts[k][1]) / (pts[k + 1][0] - pts[k][0]))
             for k in range(len(pts) - 1)]
        cross = [g[k][0] for k in range(1, len(g)) if (g[k - 1][1] + 1) * (g[k][1] + 1) < 0]
        out["gain_max"] = round(-min(s for _, s in g), 2)
        if len(cross) >= 2:
            out["vil"], out["vih"] = round(cross[0], 4), round(cross[-1], 4)
    print(json.dumps(out))
    return 1 if out["errors"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "inv"))
