#!/usr/bin/env bash
# run.sh -- Week 2 commercial variant: Sentaurus sde -> sdevice -> Vt/SS extraction, all in batch mode.
# Course: Agentic Chip Design, labs/commercial/week02_sentaurus.
# Usage (department EDA server):  source ../env.sh && ./run.sh [workdir]
# Runtime ~35 s (sde ~4 s, sdevice ~30 s on one core). Each tool holds one license only while it runs.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=${1:-${TMPDIR:-/tmp}/acd_commercial_${USER}/week02}
mkdir -p "$work" && cd "$work"
cp "$here"/nmos2d_sde.scm "$here"/nmos2d_idvg_des.cmd .
sde -e -l nmos2d_sde.scm > sde.out 2>&1      || { echo "sde failed (see $work/sde.out)"; exit 1; }
[ -s nmos2d_msh.tdr ]                         || { echo "no mesh produced"; grep -i -E "error" sde.out; exit 1; }
sdevice nmos2d_idvg_des.cmd > sdevice.out 2>&1 || { echo "sdevice failed (see $work/sdevice.out)"; exit 1; }
grep -q "Good Bye" sdevice.out                || { echo "sdevice did not finish"; exit 1; }
python3 "$here"/extract_vt_ss.py idvg_lin_des.plt --lg 0.15 --vd 0.05 | tee result.json
