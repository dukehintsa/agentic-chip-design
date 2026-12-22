#!/usr/bin/env bash
# Week 8 - whole lab, non-interactive. Needs yosys, sta, ngspice, iverilog, the SKY130 PDK and
# a local LLM at $ACD_LLM_URL (default http://127.0.0.1:8080/v1). ~15 min with a GPU-served 4B model.
#   bash labs/week08/run_all.sh            # full
#   bash labs/week08/run_all.sh --quick    # baseline on 'delay' only, 1 seed, no injection/experiment repeats
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONUNBUFFERED=1
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
QUICK=${1:-}
L=labs/week08
python -c "from acd.llm import LocalLLM; import sys; sys.exit(0 if LocalLLM().health() else 1)" \
  || { echo "local LLM not reachable: bash setup/start_llm.sh"; exit 2; }

echo "== 1. tool smoke test";            python $L/eda_tools.py
echo "== 2. what the model sees";        python $L/inspect_llm.py
if [ "$QUICK" = "--quick" ]; then
  echo "== 3. baseline (delay only)";    python $L/baseline.py --quick
  echo "== 4. one agent run";            python $L/run_agent.py --decompose --seed 1 || true
  echo "== 5. experiment (1 seed)";      python $L/experiment.py --seeds 1
  echo "== 6. injection demo (1 seed)";  python $L/injection_demo.py --seeds 1
else
  echo "== 3. baseline sweep + bisection"; python $L/baseline.py
  echo "== 4. one agent run (seed 0)";   python $L/run_agent.py --seed 0 || true   # exit 1 = no FINAL
  echo "== 5. experiment (3 seeds)";     python $L/experiment.py --seeds 1 2 3
  echo "== 6. injection demo (3 seeds)"; python $L/injection_demo.py --seeds 1 2 3
fi
echo "== 6b. reward hacking demo";      python $L/hack_demo.py
echo "== 7. governance demo";            python $L/governance_demo.py < /dev/null
echo "== 8. figures";                    python $L/plots.py
echo "== done: outputs in runs/week08/, figures in docs/assets/week08/"
