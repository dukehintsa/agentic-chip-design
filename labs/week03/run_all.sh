#!/usr/bin/env bash
# Week 3 lab, end to end: (a) compact-model fit, (b) SKY130 cells in ngspice, (c) NLDM characterization.
# Usage: bash labs/week03/run_all.sh        (from anywhere; outputs in runs/week03/)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
PY="${PYTHON:-python3}"
command -v ngspice >/dev/null || { echo "ngspice not on PATH (activate the course env)"; exit 2; }

t0=$(date +%s)
echo "=== (a) virtual-source compact model fit ==="
"$PY" "$HERE/fit_compact.py"
echo; echo "=== (b) sky130 devices, inverter, NAND2, 6T SRAM in ngspice ==="
"$PY" "$HERE/cells.py"
echo; echo "=== (c) NLDM characterization of sky130_fd_sc_hd__inv_1 (tt, ss) ==="
"$PY" "$HERE/characterize.py" --corners tt,ss
echo; echo "Week 3 lab finished in $(( $(date +%s) - t0 )) s. Outputs: $REPO/runs/week03/"
