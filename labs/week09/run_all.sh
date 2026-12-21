#!/usr/bin/env bash
# Week 9 lab, end to end: (0) calibrate the fast nanosheet model against Week 2, (b) error-bounded
# compact-model extraction (Week 3 fit vs rule ladder vs LLM agent), (a) nanosheet design loop
# (random search vs GP-BO vs LLM agent with a BO tool) + Week 2 verification of the final designs.
#
# Usage: bash labs/week09/run_all.sh            # needs the local LLM at $ACD_LLM_URL (127.0.0.1:8080)
#        bash labs/week09/run_all.sh --no-llm   # baselines only (no LLM needed)
#        bash labs/week09/run_all.sh --llm-only # also run the agent WITHOUT the BO tool (slower)
# Outputs: runs/week09/ (results JSON, JSONL traces), figures in docs/assets/week09/
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
PY="${PYTHON:-python3}"
NOLLM=""; EXTRA=""
for a in "$@"; do
  case "$a" in
    --no-llm) NOLLM="--no-llm" ;;
    --llm-only) EXTRA="--llm-only" ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done

t0=$(date +%s)
echo "=== (0) calibrate the fast nanosheet model against the Week 2 model ==="
"$PY" -u "$HERE/w9_calibrate.py"
echo; echo "=== (b) error-bounded compact-model extraction ==="
"$PY" -u "$HERE/w9_extract.py" $NOLLM
echo; echo "=== (a) nanosheet design: random vs GP-BO vs LLM agent (+ Week 2 verification) ==="
"$PY" -u "$HERE/w9_design_agent.py" $NOLLM $EXTRA
echo; echo "Week 9 lab finished in $(( $(date +%s) - t0 )) s. Outputs: $REPO/runs/week09/"
