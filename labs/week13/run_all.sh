#!/usr/bin/env bash
# Week 13 - hierarchical multi-agent DTCO, whole lab, non-interactive.
# Needs a local LLM at $ACD_LLM_URL (default http://127.0.0.1:8080/v1); yosys/sta/PDK are only needed
# for the live re-check of the frozen landscape (step 1) and for --rebuild.
#   bash labs/week13/run_all.sh            # quick: 1 seed, 2 rounds, budget 28   (~5-15 min, LLM-bound)
#   bash labs/week13/run_all.sh --full     # 3 seeds, 3 rounds, budget 40         (~20-60 min, LLM-bound)
#   bash labs/week13/run_all.sh --rebuild  # also recompute the landscape snapshot (+~6 min of EDA)
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONUNBUFFERED=1
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-4}
MODE=--quick
for a in "$@"; do
  case "$a" in
    --full) MODE=--full ;;
    --quick) MODE=--quick ;;
    --rebuild) REBUILD=1 ;;
    *) echo "unknown option $a"; exit 2 ;;
  esac
done
L=labs/week13
python -c "from acd.llm import LocalLLM; import sys; sys.exit(0 if LocalLLM().health() else 1)" \
  || { echo "local LLM not reachable: bash setup/start_llm.sh"; exit 2; }

if [ "${REBUILD:-0}" = 1 ]; then
  echo "== 0. rebuild landscape snapshot (W2 device x 25, W8 synth x 51)"; python $L/w13_stack.py --landscape
fi
if command -v yosys >/dev/null && command -v sta >/dev/null; then
  echo "== 1. stack: grid, true front, live re-check vs snapshot"; python $L/w13_stack.py --check
else
  echo "== 1. stack: grid and true front (no yosys/sta: snapshot only)"; python $L/w13_stack.py
fi
echo "== 2. governance levels";              python $L/w13_agents.py --policy-table
echo "== 3. design memory at scale";         python $L/w13_memory_demo.py
echo "== 4. multi-agent campaign vs baselines ($MODE)"; python $L/w13_experiment.py $MODE
echo "== 5. figures";                        python $L/w13_plots.py
echo "== done: outputs in runs/week13/, figures in docs/assets/week13/"
