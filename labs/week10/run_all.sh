#!/usr/bin/env bash
# Week 10 lab, end to end: (1) MC vs importance sampling, (2) multi-agent SRAM sizing vs random search
# and GP-BO at equal budget, (3) SKY130 ngspice verification of every final design (one batched deck).
#
# Usage: bash labs/week10/run_all.sh             # needs the local LLM at $ACD_LLM_URL (127.0.0.1:8080)
#        bash labs/week10/run_all.sh --no-llm    # baselines only
#        bash labs/week10/run_all.sh --tables    # also regenerate the SKY130 I-V tables (+ 1-4 min)
# Outputs: runs/week10/, figures in docs/assets/week10/
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
PY="${PYTHON:-python3}"
NOLLM=""; TABLES=0
for a in "$@"; do
  case "$a" in
    --no-llm) NOLLM="--no-llm" ;;
    --tables) TABLES=1 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

t0=$(date +%s)
if [ "$TABLES" = 1 ]; then
  echo "=== (0) SKY130 Id(Vgs,Vds) tables from ngspice ==="
  "$PY" -u "$HERE/w10_tables.py"
fi
echo "=== (1) Monte Carlo vs importance sampling ==="
"$PY" -u "$HERE/w10_yield.py"
echo; echo "=== (2) SRAM sizing: random vs GP-BO vs multi-agent ==="
"$PY" -u "$HERE/w10_multiagent.py" $NOLLM
echo; echo "=== (3) SKY130 ngspice verification of the final designs ==="
if command -v ngspice >/dev/null; then
  "$PY" -u "$HERE/w10_verify.py"
else
  echo "ngspice not on PATH: skipping SPICE verification"
fi
echo; echo "Week 10 lab finished in $(( $(date +%s) - t0 )) s. Outputs: $REPO/runs/week10/"
