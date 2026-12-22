#!/usr/bin/env bash
# Week 7 lab, end to end: (a) systolic-array DTCO model, (b) midterm mini-flow in fast mode
# (nominal + a two-knob variant with a diff table). Exits non-zero on failure.
# Usage: bash labs/week07/run_all.sh [--no-spice]     (outputs in runs/week07/)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
PY="${PYTHON:-python3}"
t0=$(date +%s)
echo "=== (a) DTCO model of an N x N mac8 systolic array ==="
"$PY" "$HERE/dtco.py" "$@"
echo; echo "=== (b) midterm mini-flow, fast mode, nominal knobs ==="
"$PY" "$HERE/midterm_flow.py" --out "$REPO/runs/week07/results.json"
echo; echo "=== (b') same flow with two knobs changed: VDD 1.5 V (system) and t_si 4 nm (device) ==="
"$PY" "$HERE/midterm_flow.py" --vdd 1.5 --tsi-nm 4 --out "$REPO/runs/week07/results_knobs.json" \
      --diff "$REPO/runs/week07/results.json"
echo; echo "Week 7 lab finished in $(( $(date +%s) - t0 )) s. Outputs: $REPO/runs/week07/"
