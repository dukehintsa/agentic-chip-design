#!/usr/bin/env bash
# run.sh -- Week 5 commercial variant: Genus synthesis of mac8 on sky130_fd_sc_hd (tt, 25 C, 1.80 V).
# Course: Agentic Chip Design, labs/commercial/week05_synth.
# Usage:  source ../env.sh && ./run.sh <sky130_fd_sc_hd__tt_025C_1v80.lib> [workdir]
#   (copy the open Liberty file from $PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/lib/ on your laptop)
# Verified 2026-12-21 (Genus 21.19-s055_1): 421 cells, 3493.35 um^2, worst setup slack 0 ps (met), ~33 s.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
export ACD_LIB=$(cd "$(dirname "${1:?usage: run.sh <liberty> [workdir]}")" && pwd)/$(basename "$1")
export ACD_RTL=$here/../../common/rtl/mac8.v
export ACD_SDC=$here/mac8.sdc
work=${2:-${TMPDIR:-/tmp}/acd_commercial_${USER}/week05}
mkdir -p "$work" && cd "$work"
genus -no_gui -batch -files "$here"/genus_mac8.tcl > genus.out 2>&1 || true
grep -q ACD_GENUS_DONE genus.out || { echo "Genus did not finish:"; grep -E "^Error|ERROR|icense" genus.out | head; exit 1; }
echo "== area";   tail -n 6 reports/area.rpt
echo "== timing"; grep -i -E "slack|Timing" reports/timing.rpt | head -5
