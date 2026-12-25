# G1 (Arch_input 17 §2): setup uncertainty 0.25, hold 0.10; max fanout 16; max transition 1.0.
create_clock -name clk -period 16.67 [get_ports clk]
set_clock_uncertainty -setup 0.25 [all_clocks]
set_clock_uncertainty -hold 0.10 [all_clocks]
set_clock_transition 0.15 [all_clocks]
set_timing_derate -early 0.95
set_timing_derate -late 1.05
set ins [delete_from_list [all_inputs] [get_ports clk]]
set_input_delay 0 -clock clk $ins
set_output_delay 0 -clock clk [all_outputs]
set_driving_cell -lib_cell sg13cmos5l_buf_4 -pin X $ins
set_load 0.006 [all_outputs]
set_max_fanout 16 [current_design]
set_max_transition 1.0 [current_design]
# Config latches are false paths (written only under halt / quiesce, D-QUIESCE):
#  - outside the TIA (u_t): every level-sensitive register is config storage (crossbar selects,
#    operator / local-mux / GPIO / codec config, fabric event select, pin set/clear mode);
#  - inside the TIA: only the config latches (pre-select, tag-match, CU, priority, event mode); the
#    rule-window latches are functional (loaded from the rules SRAM at run time) and stay timed.
set fp {}
set n_tia 0
foreach c [all_registers -level_sensitive] {
  if {![string match "u_t.*" [get_full_name $c]]} { lappend fp $c; continue }
  incr n_tia
  foreach pin [get_pins -of_objects $c] {
    if {[get_property $pin direction] ne "output"} { continue }
    set n [get_full_name [get_nets -of_objects $pin]]
    if {[regexp {u_(ps|cfg|pr|tm|lm)\.m|g_mode\.lm} $n]} { lappend fp $c; break }
  }
}
puts "config latch false paths: [llength $fp] of [llength [all_registers -level_sensitive]] latches ($n_tia in the TIA)"
if {[llength $fp] > 0} { set_false_path -from $fp }
