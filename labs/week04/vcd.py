"""Minimal VCD reader + waveform plotter (no external dependencies besides matplotlib).

    sigs = read_vcd("tb_mac8.vcd", ["clk", "en", "acc"])   # {name: [(t, value_str), ...]}
    plot_waves(sigs, "wave.png", t_end=300_000, signed={"acc": 20})

Only what a testbench VCD from Icarus needs: $timescale, $scope/$var, scalar
and vector value changes. Signals are matched by their leaf name (first match
wins, so the top-level testbench copy of `acc` is used).
"""
from __future__ import annotations

from pathlib import Path


def read_vcd(path: str | Path, names: list[str] | None = None) -> dict[str, list[tuple[int, str]]]:
    ids: dict[str, str] = {}          # vcd id code -> leaf name
    want = set(names) if names else None
    changes: dict[str, list[tuple[int, str]]] = {}
    t = 0
    with open(path, "r", errors="replace") as f:
        in_defs = True
        for line in f:
            tok = line.split()
            if not tok:
                continue
            if in_defs:
                if tok[0] == "$var" and len(tok) >= 5:
                    code, name = tok[3], tok[4]
                    if (want is None or name in want) and name not in ids.values():
                        ids[code] = name
                        changes[name] = []
                elif tok[0] == "$enddefinitions":
                    in_defs = False
                continue
            c = tok[0][0]
            if c == "#":
                t = int(tok[0][1:])
            elif c in "01xXzZ" and len(tok) == 1:
                code = tok[0][1:]
                if code in ids:
                    changes[ids[code]].append((t, tok[0][0]))
            elif c in "bB" and len(tok) == 2:
                code = tok[1]
                if code in ids:
                    changes[ids[code]].append((t, tok[0][1:]))
    return changes


def to_int(v: str, width: int | None = None, signed: bool = False) -> int | None:
    """Binary VCD string -> int (None if it contains x/z)."""
    if any(ch in "xXzZ" for ch in v):
        return None
    x = int(v, 2)
    w = width or len(v)
    if signed and w and x >= 1 << (w - 1):
        x -= 1 << w
    return x


def value_at(changes: list[tuple[int, str]], t: int) -> str | None:
    """Value of a signal at time t (last change at or before t)."""
    val = None
    for tc, v in changes:
        if tc > t:
            break
        val = v
    return val


def plot_waves(sigs: dict, out_png: str | Path, t_end: int, t_unit_ps: int = 1000,
               signed: dict[str, int] | None = None, title: str = "") -> Path:
    """Digital-waveform style plot: 1-bit signals as traces, buses as labelled boxes."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    signed = signed or {}
    names = list(sigs)
    fig, ax = plt.subplots(figsize=(11, 0.55 * len(names) + 0.9))
    ink, ink2, line = "#191919", "#666666", "#257de0"
    for row, name in enumerate(names):
        y0 = len(names) - 1 - row
        ch = [(t, v) for t, v in sigs[name] if t <= t_end]
        if not ch:
            continue
        ch.append((t_end, ch[-1][1]))
        is_bus = any(len(v) > 1 for _, v in ch)
        if not is_bus:
            xs, ys = [], []
            for (t, v), (t2, _) in zip(ch[:-1], ch[1:]):
                lvl = 0.75 if v == "1" else 0.05
                xs += [t / t_unit_ps, t2 / t_unit_ps]
                ys += [y0 + lvl, y0 + lvl]
            ax.plot(xs, ys, color=line, lw=1.5, drawstyle="default")
        else:
            w = signed.get(name)
            for (t, v), (t2, _) in zip(ch[:-1], ch[1:]):
                if t2 <= t:
                    continue
                x0, x1 = t / t_unit_ps, t2 / t_unit_ps
                ax.fill([x0, x0 + 0.4, x1 - 0.4, x1, x1 - 0.4, x0 + 0.4],
                        [y0 + 0.4, y0 + 0.75, y0 + 0.75, y0 + 0.4, y0 + 0.05, y0 + 0.05],
                        facecolor="#eaf2fc", edgecolor=line, lw=1)
                iv = to_int(v, w, signed=w is not None)
                if (x1 - x0) > 6:
                    ax.text((x0 + x1) / 2, y0 + 0.4, "x" if iv is None else str(iv),
                            ha="center", va="center", fontsize=7, color=ink)
        ax.text(-0.01, y0 + 0.4, name, ha="right", va="center", fontsize=9, color=ink,
                transform=ax.get_yaxis_transform())
    ax.set_yticks([])
    ax.set_xlim(0, t_end / t_unit_ps)
    ax.set_ylim(-0.2, len(names))
    ax.set_xlabel("time (ns)", color=ink2)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.grid(axis="x", color="#e6e6e6", lw=0.8)
    if title:
        ax.set_title(title, fontsize=10, color=ink)
    fig.tight_layout()
    fig.subplots_adjust(left=0.08)
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=150)
    plt.close(fig)
    return out_png
