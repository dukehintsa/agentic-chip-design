# genus_mac8.tcl -- Week 5 commercial variant: synthesize mac8 with Cadence Genus onto sky130_fd_sc_hd (tt).
# Course: Agentic Chip Design, labs/commercial/week05_synth.
# Run:  genus -no_gui -batch -files genus_mac8.tcl   with env ACD_LIB (Liberty), ACD_RTL (mac8.v), ACD_SDC
# Writes: mac8_genus.v, reports/{area,timing,gates,qor,power}.rpt
set_db information_level 1
set_db init_lib_search_path [file dirname $env(ACD_LIB)]
read_libs $env(ACD_LIB)
# same don't-use list as the open flow (power-management / probe cells)
set_db [get_db lib_cells *lpflow*] .dont_use true
set_db [get_db lib_cells *probe*]  .dont_use true
read_hdl $env(ACD_RTL)
elaborate mac8
read_sdc $env(ACD_SDC)
set_db syn_generic_effort medium
set_db syn_map_effort     medium
set_db syn_opt_effort     medium
syn_generic
syn_map
syn_opt
file mkdir reports
report_area   > reports/area.rpt
report_timing > reports/timing.rpt
report_gates  > reports/gates.rpt
report_qor    > reports/qor.rpt
report_power  > reports/power.rpt
write_hdl > mac8_genus.v
write_sdc > mac8_genus.sdc
puts "ACD_GENUS_DONE"
exit
