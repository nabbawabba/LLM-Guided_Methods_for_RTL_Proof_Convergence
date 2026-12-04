source [file join [file dirname [file normalize [info script]]] load.tcl]

# These covers run separately from B0. The two original asserts are unchanged.
set reset_cover [cover -name serv_reset_seen {reset ##1 !reset}]
set add_cover [cover -name serv_add_checker_guard {
    !reset && check && checker_inst.spec_valid &&
    !checker_inst.mem_access_fault && !checker_inst.spec_trap
}]
set_prove_time_limit 30s
set reason [prove -property [list $reset_cover $add_cover]]
foreach target [list $reset_cover $add_cover] {
    puts "SERV_DIAGNOSTIC $target [get_property_info -list {status trace_length} $target]"
    civ::record $target cover $reason
}
report -json -file serv-diagnostic.json
