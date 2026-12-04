source [file join [file dirname [file normalize [info script]]] load.tcl]

# Bound the capability run without changing the instance, target or engine mode.
set prove_limit_seconds 60
set_engine_mode auto
set_prove_time_limit ${prove_limit_seconds}s
civ::emit [dict create event proof_policy prove_time_limit [get_prove_time_limit] \
    engine_mode [get_engine_mode]]
set run_result [prove -property $original_targets]
puts "SERV_B0_PROVE_RESULT $run_result"
foreach target $original_targets {
    puts "SERV_B0_TARGET $target [get_property_info -list {status trace_length} $target]"
    civ::record $target initialized $run_result
}
report -json -file serv-b0.json
