#!/usr/bin/env bash
# Week 02 lab, end to end, non-interactive. Exits non-zero on any failure (incl. physics sanity checks).
# Usage: bash labs/week02/run_all.sh [--skip-devsim]
# Runtime ~1 min. Reads runs/week01/si_params.json if it exists (else textbook Si parameters).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$(cd "$HERE/../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
python "$HERE/run_lab.py" "$@"
