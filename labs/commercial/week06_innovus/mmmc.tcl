# mmmc.tcl -- single-corner (tt) MMMC view for the Week 6 Innovus variant. ACD_LIB / ACD_SDC from the environment.
create_library_set -name tt_lib -timing [list $env(ACD_LIB)]
create_rc_corner   -name rc_typ
create_delay_corner -name tt_dc -library_set tt_lib -rc_corner rc_typ
create_constraint_mode -name func -sdc_files [list $env(ACD_SDC)]
create_analysis_view -name tt_view -constraint_mode func -delay_corner tt_dc
set_analysis_view -setup tt_view -hold tt_view
