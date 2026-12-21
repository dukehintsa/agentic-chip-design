# mac8.sdc -- constraints for the Week 5 commercial variant (same numbers as the open-source Week 5 lab:
# 5 ns clock, 20 % I/O delays, inv_2 input drive, 5 fF output load, 0.1 ns uncertainty, 0.15 ns ideal clock slew).
create_clock -name clk -period 5.0 [get_ports clk]
set_clock_uncertainty 0.1 [get_clocks clk]
set_clock_transition 0.15 [get_clocks clk]
set_input_delay  1.0 -clock clk [remove_from_collection [all_inputs] [get_ports clk]]
set_output_delay 1.0 -clock clk [all_outputs]
set_driving_cell -lib_cell sky130_fd_sc_hd__inv_2 [remove_from_collection [all_inputs] [get_ports clk]]
set_load 0.005 [all_outputs]
