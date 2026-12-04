set source_dir [file dirname [file normalize [info script]]]
set top pending_fixture
set target $top.H_PENDING

clear -all
set rtl [file join $source_dir pending_fixture.sv]
analyze -sv $rtl
elaborate -top $top
clock clk
reset -expression rst
civ::limits
civ::emit [dict create event cti_context rtl $rtl top $top task <embedded> clock clk reset rst assumptions {}]
# A fixture-specific cheap bounded run. No verdict is expected within the limit.
set result [prove -property $target -engine_mode B -time_limit 1s -max_jobs 1]
civ::record $target initialized_proof $result
report -json -file helper-pending.json
civ::emit [dict create event cti_snapshot label helper-pending property $target \
    query_kind initialized_proof report helper-pending.json]
