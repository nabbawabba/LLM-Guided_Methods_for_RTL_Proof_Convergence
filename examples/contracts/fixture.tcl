# Source this file from a scenario script; the runner owns launch and budgets.
set contract_fixture [file normalize [file dirname [info script]]]

proc contract_setup {top} {
    analyze -sv [file join $::contract_fixture shared_input.sv]
    elaborate -top $top
    clock clk
    reset -expression rst
}

proc contract_export_witness {property stem} {
    set info [get_property_info $property]
    if {[dict get $info status] ne "cex"} {
        error "Expected an initialized counterexample for $property"
    }
    set traces [dict get $info trace_id]
    if {[llength $traces] != 1} {
        error "Expected one trace for $property, got $traces"
    }
    visualize -violation -property $property -trace_id [lindex $traces 0]
    # Export the observation as well as the cut/external input and reset.
    foreach signal {clk rst tag left right history} {
        visualize -add_sig $signal
    }
    visualize -save -vcd ${stem}.vcd -force
    set out [open ${stem}.length w]
    puts $out [dict get $info trace_length]
    close $out
}
