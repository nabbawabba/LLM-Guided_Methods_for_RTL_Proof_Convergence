# Connected B0 for the shared Gray-counter case: the unmodified original P only.
# The staged design.sv beside this script is a byte copy of the one pinned source.
set source_dir [file dirname [file normalize [info script]]]
analyze -sv [file join $source_dir design.sv]
elaborate -top m2_connected
clock clk
reset -expression rst
set_proven_directive true
set_engine_mode auto
civ::limits

set target <embedded>::m2_connected.P
if {[get_property_list -include {type assert}] ne $target} {
    error "Unexpected connected assertion inventory"
}
if {[get_property_list -include {type assume}] ne {}} {
    error "Unexpected connected assumption inventory"
}
set prove_limit_seconds 5
set_prove_time_limit ${prove_limit_seconds}s
civ::emit [dict create event proof_policy prove_time_limit [get_prove_time_limit] \
    engine_mode [get_engine_mode]]
civ::prove $target initialized
report -json -file shared-gray-b0.json
