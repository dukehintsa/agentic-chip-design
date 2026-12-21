#!/usr/bin/env bash
# Week 05 lab, end to end, non-interactive. Exits non-zero on any failure.
# Usage: bash labs/week05/run_all.sh [--quick]
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$(cd "$HERE/../.." && pwd)${PYTHONPATH:+:$PYTHONPATH}"
python "$HERE/run_lab.py" "$@"
