# Loader for the hierarchy-only proof pilot. Each generated phase script sources
# the pinned copy in its job directory, next to pinned copies of hier_toy.sv and
# hier_wrappers.sv. Every context analyzes both unchanged files, declares the
# original clock and reset expression and never uses reset -none. Only commands
# already exercised natively by the shared Gray and SERV adapters are used.
set ::hier_dir [file dirname [file normalize [info script]]]

proc hier_setup {top} {
    analyze -sv [file join $::hier_dir hier_toy.sv]
    analyze -sv [file join $::hier_dir hier_wrappers.sv]
    elaborate -top $top
    clock clk
    reset -expression rst
    civ::limits
}

proc hier_tails {type} {
    set tails {}
    foreach item [get_property_list -include [list type $type]] {
        lappend tails [namespace tail $item]
    }
    return [lsort $tails]
}

proc hier_require_tails {type expected} {
    set actual [hier_tails $type]
    if {$actual ne [lsort $expected]} {
        error "Unexpected native $type inventory: $actual"
    }
}

proc hier_require_uncut {} {
    if {[llength [stopat -list -silent]] || [llength [stopat -list_user -silent]]
        || [llength [stopat -env -list -silent]]} {
        error "Unexpected initial native stopat"
    }
}

# Read-only context record; the Python adapter compares it across phases and runs.
proc hier_context {phase} {
    civ::emit [dict create event hier_context phase $phase \
        clock_config [clock -list configuration -typed_list -silent] \
        task_clock [clock -list configuration -task <embedded> -silent] \
        fastest_clocks [get_clock_info -fastest_clocks] \
        asserts [hier_tails assert] assumes [hier_tails assume] covers [hier_tails cover] \
        stopats [stopat -list -silent] stopats_user [stopat -list_user -silent] \
        env_stopats [stopat -env -list -silent] free_signals [stopat -list_all -silent]]
}

proc hier_instance {instance} {
    set ports [get_design_info -instance $instance -list input output parameter -typed_list -silent]
    civ::emit [dict create event hier_instance instance $instance \
        module [get_design_info -instance $instance -list module_name -silent] \
        inputs [dict get $ports input] outputs [dict get $ports output] \
        parameters [dict get $ports parameter]]
}

proc hier_signal {name} {
    set record [dict create event hier_signal name $name \
        width [get_signal_info -width $name] equiv [get_signal_info -equiv $name]]
    if {[catch {get_signal_info -port_type $name} direction]} {set direction {}}
    dict set record port_type $direction
    civ::emit $record
}

# Cut one whole instance. Anything but exactly that task-local stopat fails.
proc hier_cut {instance} {
    hier_require_uncut
    hier_context precut
    stopat $instance
    if {[stopat -list -silent] ne $instance || [llength [stopat -env -list -silent]]} {
        error "Unexpected effective task or environment cut"
    }
    hier_context postcut
}

# Export the single untagged trace of one failed assertion. A skipped or failed
# export records why and licenses nothing; the verdict is decided separately.
proc hier_export {property stem signals} {
    set ids [get_property_info -list trace_id $property]
    if {[llength $ids] != 1 || ![string is integer -strict [lindex $ids 0]]} {
        civ::emit [dict create event hier_trace_skipped property $property \
            reason no_single_integer_trace ids $ids]
        return
    }
    set id [lindex $ids 0]
    if {[catch {
        set info [get_trace_info $id]
        set tag unavailable
        if {[dict exists $info tag]} {set tag [dict get $info tag]}
        if {$tag ne ""} {
            civ::emit [dict create event hier_trace_skipped property $property \
                reason unexpected_trace_tag trace_id $id tag $tag]
        } else {
            visualize -violation -property $property -trace_id $id
            foreach signal $signals {visualize -add_sig $signal}
            visualize -save -vcd ${stem}.vcd -force
            civ::emit [dict create event hier_trace property $property trace_id $id \
                tag $tag waveform ${stem}.vcd]
        }
    } problem]} {
        civ::emit [dict create event hier_trace_error property $property message $problem]
    }
}
