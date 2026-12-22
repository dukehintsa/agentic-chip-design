#!/usr/bin/env bash
# Week 11 lab, end to end, non-interactive. Exits non-zero on any failure.
# Usage: bash labs/week11/run_all.sh [--quick | --smoke | --full | --oracle-only] [--workers N]
#   default --quick (~10 min, needs the local LLM); --smoke is tiny; --full is the pass@k experiment (hours on a shared server; resumable).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$(cd "$HERE/../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}"
if [ $# -eq 0 ]; then set -- --quick; fi
python "$HERE/run_lab.py" "$@"
