#!/usr/bin/env bash
# Week 11 lab, end to end, non-interactive. Exits non-zero on any failure.
# Usage: bash labs/week11/run_all.sh [--quick | --full | --oracle-only] [--workers N]
#   default --quick (~10-20 min, needs the local LLM); --full is the pass@k experiment (1-2 h).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$(cd "$HERE/../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}"
if [ $# -eq 0 ]; then set -- --quick; fi
python "$HERE/run_lab.py" "$@"
