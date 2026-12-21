# innovus_mac8.tcl -- Week 6 commercial variant: place & route the Genus mac8 netlist in Cadence Innovus.
# Course: Agentic Chip Design, labs/commercial/week06_innovus. Open SKY130 tech LEF + cell LEF + tt Liberty.
# Run:  innovus -no_gui -batch -files innovus_mac8.tcl   with env ACD_TLEF ACD_LEF ACD_LIB ACD_SDC ACD_NETLIST ACD_HERE
# No RC tech file (QRC) for sky130 is used: extraction falls back to LEF-based estimates.
# Known gap: the met1 follow-pin / power-grid hookup is incomplete (PG opens in verify_connectivity).
setMultiCpuUsage -localCpu 4
set init_lef_file    [list $env(ACD_TLEF) $env(ACD_LEF)]
set init_verilog     $env(ACD_NETLIST)
set init_top_cell    mac8
set init_mmmc_file   $env(ACD_HERE)/mmmc.tcl
set init_pwr_net     VPWR
set init_gnd_net     VGND
init_design
globalNetConnect VPWR -type pgpin -pin VPWR -inst * ; globalNetConnect VPWR -type pgpin -pin VPB -inst *
globalNetConnect VGND -type pgpin -pin VGND -inst * ; globalNetConnect VGND -type pgpin -pin VNB -inst *
floorPlan -site unithd -r 1.0 0.55 8 8 8 8
setAnalysisMode -analysisType onChipVariation -cppr both   ;# postRoute SI optimization requires OCV mode
addRing -nets {VPWR VGND} -layer {top met5 bottom met5 left met4 right met4} -width 1.6 -spacing 1.6 -offset 0.5
addStripe -nets {VPWR VGND} -layer met4 -direction vertical -width 1.6 -spacing 1.6 -set_to_set_distance 30 -start_offset 10
sroute -nets {VPWR VGND} -connect {corePin} -corePinTarget {ring stripe} -allowJogging 0
setPlaceMode -place_global_place_io_pins true
place_opt_design
ccopt_design
setNanoRouteMode -routeTopRoutingLayer 5
routeDesign
setExtractRCMode -engine postRoute -effortLevel low
optDesign -postRoute
file mkdir rpt
timeDesign -postRoute -outDir rpt/timing
report_area > rpt/area.rpt
verify_connectivity -report rpt/conn.rpt
verifyGeometry -report rpt/geom.rpt
report_power -outfile rpt/power.rpt
summaryReport -outfile rpt/summary.rpt
saveNetlist mac8_pnr.v
streamOut mac8.gds -units 1000
puts "ACD_INNOVUS_DONE"
exit
