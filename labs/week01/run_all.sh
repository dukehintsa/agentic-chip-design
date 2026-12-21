#!/usr/bin/env bash
# Week 01 lab, end to end, non-interactive. Exits non-zero on any failure.
# Usage: bash labs/week01/run_all.sh [--fast] [--xc pbe]
# Full run: ~5-8 min with OMP_NUM_THREADS=4 (PySCF periodic DFT of bulk Si).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$(cd "$HERE/../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
python "$HERE/si_dft.py" "$@"
