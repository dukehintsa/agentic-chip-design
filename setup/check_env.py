#!/usr/bin/env python3
"""Report which course tools, PDK files and the local LLM are available.

    python setup/check_env.py          # full table
    python setup/check_env.py --quiet  # only print problems
"""
import importlib
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

BINARIES = {
    "yosys": "W5,W6,W11,W12", "sta": "W5,W12", "openroad": "W6,W12", "iverilog": "W4,W11",
    "vvp": "W4,W11", "ngspice": "W3,W10", "magic": "W6", "netgen": "W6", "klayout": "W6 (optional)",
    "llama-server": "W8-W14 (or Ollama)",
}
MODULES = {"numpy": "all", "scipy": "all", "matplotlib": "all", "sklearn": "W9-W13",
           "pyscf": "W1,W9", "devsim": "W2", "gdstk": "W6 (optional)"}


def main():
    quiet = "--quiet" in sys.argv
    problems, rows = [], []
    for b, used in BINARIES.items():
        p = shutil.which(b)
        rows.append((b, "ok" if p else "MISSING", used))
        if not p:
            problems.append(f"binary {b} missing (needed {used})")
    for m, used in MODULES.items():
        try:
            importlib.import_module(m)
            rows.append((m, "ok", used))
        except Exception:
            rows.append((m, "MISSING", used))
            problems.append(f"python module {m} missing (needed {used})")
    try:
        from acd.eda import pdk
        missing = [k for k, v in pdk().items() if not Path(v).exists()]
        rows.append(("SKY130 PDK", "ok" if not missing else f"partial: {missing}", "W3,W5,W6"))
        if missing:
            problems.append(f"PDK files missing: {missing}")
    except Exception as e:
        rows.append(("SKY130 PDK", "MISSING", "W3,W5,W6"))
        problems.append(str(e))
    try:
        from acd.llm import LocalLLM
        up = LocalLLM().health()
        rows.append(("local LLM server", "up" if up else "not running", "W8-W14"))
        if not up:
            problems.append("local LLM not running (bash setup/start_llm.sh) - only needed for W8-W14")
    except Exception as e:
        problems.append(f"LLM config: {e}")
    if not quiet:
        w = max(len(r[0]) for r in rows)
        for r in rows:
            print(f"{r[0]:<{w}}  {r[1]:<12} {r[2]}")
    elif problems:
        print("[acd] environment notes:\n  - " + "\n  - ".join(problems))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
