#!/usr/bin/env bash
# prepare_models.sh -- copy the open SKY130 1.8 V FET models (tt) and make them HSPICE-readable.
# Course: Agentic Chip Design, labs/commercial/week03_hspice.
# Usage:  ./prepare_models.sh <path/to/sky130A> [outdir=./sky130_models]
#   Run it wherever the open PDK is installed (e.g. your laptop: $PDK_ROOT/sky130A), then copy the
#   output directory to the department EDA server (scp -r sky130_models server:<workdir>/).
# Tweaks applied to the ngspice-flavoured files (nominal tt only; mismatch disabled):
#   1. ngspice brace expressions {expr}       -> HSPICE quoted expressions 'expr'
#   2. MC_MM_SWITCH*AGAUSS(...) mismatch terms -> 0   (HSPICE rejects AGAUSS inline in model cards)
set -euo pipefail
pdk=${1:?usage: prepare_models.sh <sky130A dir> [outdir]}
out=${2:-sky130_models}
s=$pdk/libs.ref/sky130_fd_pr/spice
mkdir -p "$out"
for f in "$s"/sky130_fd_pr__nfet_01v8__tt.pm3.spice "$s"/sky130_fd_pr__nfet_01v8__mismatch.corner.spice \
         "$s"/sky130_fd_pr__pfet_01v8__tt.corner.spice "$s"/sky130_fd_pr__pfet_01v8__tt.pm3.spice \
         "$s"/sky130_fd_pr__pfet_01v8__mismatch.corner.spice "$pdk"/libs.tech/ngspice/parameters/lod.spice; do
    sed -e "s/{\([^}]*\)}/'\1'/g" -e 's/MC_MM_SWITCH\*AGAUSS([^)]*)/0/Ig' "$f" > "$out/$(basename "$f")"
done
echo "wrote $(ls "$out" | wc -l) model files to $out"
