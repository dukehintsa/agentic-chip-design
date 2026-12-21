#!/usr/bin/env bash
# run.sh -- Week 6 commercial variant: Innovus place & route of the Genus mac8 netlist (sky130_fd_sc_hd, tt).
# Course: Agentic Chip Design, labs/commercial/week06_innovus.
# Usage:  source ../env.sh && ./run.sh <sky130 dir with .tlef/.lef/.lib> <mac8_genus.v from week05> [workdir]
#   needs sky130_fd_sc_hd__nom.tlef, sky130_fd_sc_hd.lef, sky130_fd_sc_hd__tt_025C_1v80.lib (open PDK, Apache-2.0)
# Verified 2026-12-21 (Innovus 21.18): placement, CTS, routing and post-route timing complete (WNS +0.031 ns),
# GDS written, ~2 min. NOT signoff-clean: the VPWR/VGND power grid has opens (verify_connectivity) -- see
# docs/commercial-tools.md. Signal nets are fully connected.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
pdk=$(cd "${1:?usage: run.sh <sky130_hd dir> <netlist> [workdir]}" && pwd)
export ACD_TLEF=$pdk/sky130_fd_sc_hd__nom.tlef ACD_LEF=$pdk/sky130_fd_sc_hd.lef
export ACD_LIB=$pdk/sky130_fd_sc_hd__tt_025C_1v80.lib ACD_SDC=$here/../week05_synth/mac8.sdc
export ACD_NETLIST=$(cd "$(dirname "${2:?netlist}")" && pwd)/$(basename "$2") ACD_HERE=$here
work=${3:-${TMPDIR:-/tmp}/acd_commercial_${USER}/week06}
mkdir -p "$work" && cd "$work"
innovus -no_gui -batch -files "$here"/innovus_mac8.tcl > innovus.out 2>&1 || true
grep -q ACD_INNOVUS_DONE innovus.out || { echo "Innovus did not finish:"; grep "^\*\*ERROR" innovus.out | head; exit 1; }
grep -E "WNS|TNS" innovus.out | tail -2
grep -E "^mac8 " rpt/area.rpt
grep -A4 "Begin Summary" rpt/conn.rpt
