#!/usr/bin/env bash
# run.sh -- Week 4 commercial variant: simulate mac8 with tb_mac8.v on VCS, Xcelium and/or Questa (batch).
# Course: Agentic Chip Design, labs/commercial/week04_sim.
# Usage:  source ../env.sh && ./run.sh [vcs|xrun|questa|all] [workdir]      (default: all)
# Prints one "SIM <tool> PASS|FAIL|TOOL_ERROR" line per simulator; exit status = number of non-PASS tools.
here=$(cd "$(dirname "$0")" && pwd)
rtl=$here/../../common/rtl/mac8.v
tb=$here/tb_mac8.v
which=${1:-all}
work=${2:-${TMPDIR:-/tmp}/acd_commercial_${USER}/week04}
mkdir -p "$work"; fails=0

verdict() {  # verdict <tool> <logfile>
    if grep -q "RESULT: PASS" "$2"; then echo "SIM $1 PASS  $(grep 'RESULT:' "$2")"
    elif grep -q "RESULT: FAIL" "$2"; then echo "SIM $1 FAIL  $(grep 'RESULT:' "$2")"; fails=$((fails+1))
    else echo "SIM $1 TOOL_ERROR (no RESULT line; license or compile problem, see $2):"
         grep -i -E "error|licen" "$2" | grep -v -i "agreement\|Licensed Products" | head -3; fails=$((fails+1)); fi
}

if [ "$which" = vcs ] || [ "$which" = all ]; then
    d=$work/vcs; mkdir -p "$d"; cd "$d"
    vcs -full64 -q +v2k -timescale=1ns/1ps "$rtl" "$tb" -o simv > compile.log 2>&1 && ./simv > sim.log 2>&1
    cat compile.log sim.log > all.log 2>/dev/null; verdict vcs "$d/all.log"
fi
if [ "$which" = xrun ] || [ "$which" = all ]; then
    d=$work/xrun; mkdir -p "$d"; cd "$d"
    xrun -q -64bit -timescale 1ns/1ps "$rtl" "$tb" -top tb_mac8 > all.log 2>&1; verdict xrun "$d/all.log"
fi
if [ "$which" = questa ] || [ "$which" = all ]; then
    d=$work/questa; mkdir -p "$d"; cd "$d"
    { vlib work && vlog -quiet "$rtl" "$tb" && vsim -64 -batch tb_mac8 -do "run -all; quit -f"; } > all.log 2>&1
    verdict questa "$d/all.log"
fi
exit $fails
