#!/usr/bin/env bash
# Week 12 - PPA closure agent lab, whole lab non-interactively. Needs yosys, sta, openroad,
# iverilog, magic/netgen (--full), the SKY130 PDK and a local LLM at $ACD_LLM_URL.
#   bash labs/week12/run_all.sh            # = --quick: 1 seed per method and demo
#   bash labs/week12/run_all.sh --full     # 3 seeds, landscape sweep, full DRC/LVS signoff
set -euo pipefail
cd "$(dirname "$0")/../.."
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS=${OMP_NUM_THREADS:-4}
MODE=${1:---quick}
python labs/week12/run_lab.py "$MODE"
