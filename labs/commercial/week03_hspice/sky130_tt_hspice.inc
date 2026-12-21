* sky130_tt_hspice.inc -- minimal tt-corner include of the open SKY130 nfet_01v8/pfet_01v8 models for HSPICE.
* The model files themselves are NOT in this repository: run.sh copies them from $PDK_ROOT (open_pdks sky130A,
* Apache-2.0) into ./sky130_models/. Monte-Carlo switches are off (nominal tt).
* Replaces the ngspice "all.spice" chain (which pulls in ~60 files, several with ngspice-only syntax)
* with just the lines the two 1.8 V FETs need.
.option scale=1.0u
.param mc_mm_switch=0 mc_pr_switch=0
.param sky130_fd_pr__nfet_01v8__dlc_rotweak=0 sky130_fd_pr__pfet_01v8__dlc_rotweak=0
.include 'sky130_models/lod.spice'
.include 'sky130_models/sky130_fd_pr__nfet_01v8__tt.pm3.spice'
.include 'sky130_models/sky130_fd_pr__nfet_01v8__mismatch.corner.spice'
.include 'sky130_models/sky130_fd_pr__pfet_01v8__tt.corner.spice'
.include 'sky130_models/sky130_fd_pr__pfet_01v8__mismatch.corner.spice'
