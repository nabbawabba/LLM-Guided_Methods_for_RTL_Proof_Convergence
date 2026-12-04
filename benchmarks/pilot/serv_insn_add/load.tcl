set benchmark_dir [file dirname [file normalize [info script]]]
analyze -sv +incdir+${benchmark_dir} +define+FORMAL +define+YOSYS_SLANG [file join $benchmark_dir design.sv]
elaborate -top testbench
clock clock
reset -init_state [file join $benchmark_dir serv.init]
set original_targets {
    <embedded>::testbench.checker_inst.o_rd_wdata_match
    <embedded>::testbench.checker_inst.o_pc_wdata_match
}
set loaded_targets [lsort [get_property_list -include {type assert}]]
if {$loaded_targets ne [lsort $original_targets]} {
    error "Unexpected SERV assertion inventory: $loaded_targets"
}
set original_assumptions [get_property_list -include {type assume}]
if {[llength $original_assumptions] != 5} {
    error "Unexpected SERV assumption inventory: $original_assumptions"
}
puts "SERV_ORIGINAL_TARGETS $original_targets"
puts "SERV_ORIGINAL_ASSUMPTIONS $original_assumptions"
report -info
