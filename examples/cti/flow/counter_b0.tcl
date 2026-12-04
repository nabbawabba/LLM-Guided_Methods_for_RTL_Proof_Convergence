set source_dir [file dirname [file normalize [info script]]]
analyze -sv [file join $source_dir gray_counter.sv]
elaborate -top gray_counter_fixture
clock clk
reset -expression rst
set_proven_directive true
set_engine_mode auto
civ::limits

set target <embedded>::gray_counter_fixture.P
if {[get_property_list -include {type assert}] ne $target} {
    error "Unexpected connected assertion inventory"
}
set prove_limit_seconds 60
set_prove_time_limit ${prove_limit_seconds}s
civ::emit [dict create event proof_policy prove_time_limit [get_prove_time_limit] \
    engine_mode [get_engine_mode]]
civ::prove $target initialized
report -json -file counter-b0.json
