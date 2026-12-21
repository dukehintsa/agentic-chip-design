#!/usr/bin/env bash
# Week 6 lab, end to end (about 7-9 min on 4 threads; --full adds util 0.70). Exits non-zero on failure.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
python "$HERE/run_lab.py" "$@"
