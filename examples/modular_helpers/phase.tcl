analyze -sv [file join [file dirname [file normalize [info script]]] design.sv]
elaborate -top $top
clock clk
reset -none

switch -- $phase {
    provider_b {
        set target [assert -name provider_b {x == u}]
    }
    provider_c {
        set target [assert -name provider_c $provider_c_expression]
    }
    bridge {
        assume -name mapped_b {x == u}
        assume -name mapped_c $provider_c_expression
        if {$shared_input} {
            assume -name shared_input_alignment {u == v}
        }
    }
    original_conditional {
        assume -name certified_h {x == y}
    }
}

civ::emit [dict create event modular_helper_phase phase $phase context $context_key target $target]
civ::prove $target initialized -time_limit $budget
if {[get_property_info -list status $target] eq "cex"} {
    set trace_kind [dict get {
        direct initialized_h_cex fallback initialized_h_cex
        provider_b provider_cex provider_c provider_cex
        alignment alignment_cex bridge bridge_countermodel
        original_conditional conditional_original_cex
    } $phase]
    foreach id [get_property_info -list trace_id $target] {
        if {![string is integer -strict $id]} {continue}
        set waveform "counterexample-$id.vcd"
        visualize -violation -property $target -trace_id $id
        visualize -save -vcd $waveform -force
        civ::emit [dict create event modular_helper_trace phase $phase kind $trace_kind \
            target $target trace_id $id waveform $waveform]
    }
}
report -json -file modular-helper-report.json
