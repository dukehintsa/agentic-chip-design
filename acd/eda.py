"""Shared helpers for driving open-source EDA tools from Python.

Every lab and every agent tool calls external programs through `run()`, which
enforces a timeout, captures logs to disk, and returns a compact result. Paths
to the SkyWater SKY130 PDK are resolved by `pdk()` from $PDK_ROOT.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = Path(os.environ.get("ACD_RUNS", REPO / "runs"))


@dataclass
class RunResult:
    cmd: str
    returncode: int
    seconds: float
    stdout: str
    log: Path | None

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    def tail(self, n: int = 30) -> str:
        return "\n".join(self.stdout.strip().splitlines()[-n:])


def which(tool: str) -> str | None:
    return shutil.which(tool)


def require(*tools: str) -> None:
    missing = [t for t in tools if not which(t)]
    if missing:
        raise RuntimeError(f"Missing tools on PATH: {missing}. Activate the course env: "
                           "`conda activate acd` (see Setup page).")


def run(cmd: str | list, cwd: str | Path | None = None, timeout: float = 600,
        log: str | Path | None = None, env: dict | None = None, stdin: str | None = None) -> RunResult:
    """Run a command, capture stdout+stderr, never raise on non-zero exit."""
    shell = isinstance(cmd, str)
    t0 = time.time()
    e = os.environ.copy()
    if env:
        e.update({k: str(v) for k, v in env.items()})
    try:
        p = subprocess.run(cmd, shell=shell, cwd=cwd, env=e, input=stdin,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=timeout)
        out, rc = p.stdout, p.returncode
    except subprocess.TimeoutExpired as ex:
        out = (ex.stdout or b"").decode(errors="replace") if isinstance(ex.stdout, bytes) else (ex.stdout or "")
        out += f"\n[acd] TIMEOUT after {timeout}s"
        rc = 124
    logp = None
    if log:
        logp = Path(log)
        logp.parent.mkdir(parents=True, exist_ok=True)
        logp.write_text(out)
    return RunResult(cmd if shell else " ".join(map(str, cmd)), rc, time.time() - t0, out, logp)


# --------------------------------------------------------------------- PDK
_PDK_SEARCH = [os.environ.get("PDK_ROOT", ""), "~/.ciel", "~/.volare", "/usr/local/share/pdk",
               "/foss/pdks", "~/pdks"]


def pdk_root() -> Path:
    name = os.environ.get("PDK", "sky130A")
    for c in _PDK_SEARCH:
        if not c:
            continue
        p = Path(c).expanduser()
        if (p / name).is_dir():
            return p
        # ciel/volare layout: <root>/<family>/versions/<hash>/<name>
        hits = sorted(p.glob(f"*/versions/*/{name}"))
        if hits:
            return hits[-1].parent
    raise RuntimeError("SKY130 PDK not found. Set PDK_ROOT (see Setup page: `ciel enable`).")


def pdk() -> dict[str, Path]:
    """Common SKY130 file locations (sky130_fd_sc_hd standard cells)."""
    root = pdk_root() / os.environ.get("PDK", "sky130A")
    sc = root / "libs.ref" / "sky130_fd_sc_hd"
    return {
        "root": root,
        "lib_tt": sc / "lib" / "sky130_fd_sc_hd__tt_025C_1v80.lib",
        "lib_ss": sc / "lib" / "sky130_fd_sc_hd__ss_100C_1v60.lib",
        "lib_ff": sc / "lib" / "sky130_fd_sc_hd__ff_n40C_1v95.lib",
        "tlef": sc / "techlef" / "sky130_fd_sc_hd__nom.tlef",
        "lef": sc / "lef" / "sky130_fd_sc_hd.lef",
        "gds": sc / "gds" / "sky130_fd_sc_hd.gds",
        "cell_verilog": sc / "verilog" / "sky130_fd_sc_hd.v",
        "cell_spice": sc / "spice" / "sky130_fd_sc_hd.spice",
        "ngspice_lib": root / "libs.tech" / "ngspice" / "sky130.lib.spice",
        "magicrc": root / "libs.tech" / "magic" / "sky130A.magicrc",
        "magic_tech": root / "libs.tech" / "magic" / "sky130A.tech",
        "netgen_setup": root / "libs.tech" / "netgen" / "sky130A_setup.tcl",
        "klayout_tech": root / "libs.tech" / "klayout",
    }


# ------------------------------------------------------------------ parsers
_NUM = r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"


def grep_float(pattern: str, text: str, group: int = 1, default=None):
    """Return the last float matched by `pattern` (regex with one capture group)."""
    m = re.findall(pattern, text, flags=re.M)
    if not m:
        return default
    v = m[-1]
    if isinstance(v, tuple):
        v = v[group - 1]
    return float(v)


def run_dir(*parts: str) -> Path:
    p = RUNS.joinpath(*parts)
    p.mkdir(parents=True, exist_ok=True)
    return p
