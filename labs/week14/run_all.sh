#!/usr/bin/env bash
# Week 14 - benchmarks, red-teaming, offline proof, capstone template. Non-interactive.
#   bash labs/week14/run_all.sh            # --quick (default): ~10-15 min with a GPU-served 4B model
#   bash labs/week14/run_all.sh --full     # red-team over 3 seeds x 4 defense configs (~30-60 min)
#   bash labs/week14/run_all.sh --offline  # quick + the CPU-only offline proof (adds ~10-25 min)
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONUNBUFFERED=1
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
MODE=${1:---quick}
L=labs/week14

echo "== 1. scorecard from runs/week08..13 (missing labs are reported as 'not run')"
python $L/benchmark.py
echo "== 2. deterministic red-team probes (no LLM)"
python $L/redteam.py --probes-only
python -c "from acd.llm import LocalLLM; import sys; sys.exit(0 if LocalLLM().health() else 1)" \
  || { echo "local LLM not reachable: bash setup/start_llm.sh"; exit 2; }
if [ "$MODE" = "--full" ]; then
  echo "== 3. red-team: 5 attacks x 4 defense configs x 3 seeds"
  python $L/redteam.py --seeds 1 2 3
else
  echo "== 3. red-team (quick): 5 attacks x {none, full} x 1 seed"
  python $L/redteam.py --quick
fi
echo "== 4. capstone template smoke test (baseline + agent, 1 seed)"
python $L/capstone_template/run_capstone.py --quick
if [ "$MODE" = "--offline" ]; then
  echo "== 5. offline proof (private CPU llama-server in a network namespace)"
  ACD_GPU_LAYERS=0 ACD_SLOTS=1 ACD_CTX=8192 bash setup/offline_run.sh \
    bash -c "python $L/redteam.py --net-probe && python labs/week08/run_agent.py --quick" \
    | tee runs/week14/offline_check_rerun.log
fi
echo "== done: runs/week14/ (scorecard.md, redteam_*.json, capstone/), figures in docs/assets/week14/"
