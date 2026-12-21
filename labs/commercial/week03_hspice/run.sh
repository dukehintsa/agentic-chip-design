#!/usr/bin/env bash
# run.sh -- Week 3 commercial variant: sky130 inverter VTC + delay in HSPICE (batch), parsed to JSON.
# Course: Agentic Chip Design, labs/commercial/week03_hspice.
# Usage:  source ../env.sh && ./run.sh <dir-with-prepared-sky130_models> [workdir]
#         (create the models dir first with ./prepare_models.sh on a machine that has the open PDK)
# Runtime ~2 s; holds one hspice license for that time.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
models=$(cd "${1:?usage: run.sh <sky130_models dir> [workdir]}" && pwd)
work=${2:-${TMPDIR:-/tmp}/acd_commercial_${USER}/week03}
mkdir -p "$work" && cd "$work"
cp "$here"/inv_sky130.sp "$here"/sky130_tt_hspice.inc . && ln -sfn "$models" sky130_models
hspice inv_sky130.sp -o inv > hspice.out 2>&1 || { echo "hspice failed:"; grep -i -E "error|lic" inv.lis | head; exit 1; }
python3 "$here"/parse_hspice.py inv | tee result.json
