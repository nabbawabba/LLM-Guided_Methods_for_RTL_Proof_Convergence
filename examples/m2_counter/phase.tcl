analyze -sv [file join [file dirname [file normalize [info script]]] design.sv]
elaborate -top $top
clock clk
if {$top eq "m2_abstract_bridge"} {
    reset -none
} else {
    reset -expression rst
}
set_engine_mode auto
set_proven_directive true
civ::limits

set existing [get_property_list -include {type assert}]
if {($top eq "m2_connected" && $existing ne {<embedded>::m2_connected.P})
    || ($top ne "m2_connected" && [llength $existing])} {
    error "Unexpected native assertion inventory"
}
set index 0
foreach assumption $assumptions {
    assume -name DEPENDENCY_$index $assumption
    incr index
}
set actual {}
foreach item [get_property_list -include {type assume}] {
    lappend actual [namespace tail $item]
}
set expected {}
for {set i 0} {$i < $index} {incr i} {
    lappend expected DEPENDENCY_$i
}
if {[lsort $actual] ne [lsort $expected]} {
    error "Unexpected native assumption inventory"
}
if {$assertion ne ""} {
    set created [assert -name $target $assertion]
    if {$created ne $target} {error "Unexpected native target: $created"}
}
civ::emit [dict create event m2_phase phase $phase context $context_key target $target]
if {$phase eq "sst_p"} {
    set reason [civ::prove $target sst -sst 2 -time_limit $budget]
    foreach id [get_property_info -list trace_id $target] {
        if {![string is integer -strict $id]} {continue}
        set info [get_trace_info $id]
        if {[dict get $info tag] ne "SST"} {continue}
        visualize -violation -property $target -trace_id $id
        visualize -save -vcd m2-sst.vcd -force
        civ::emit [dict create event m2_trace target $target trace_id $id tag SST \
            length [dict get $info length] waveform m2-sst.vcd]
        break
    }
} else {
    civ::prove $target initialized -time_limit $budget
}
report -json -file m2-counter-report.json
