# Loader for the reviewed shared Gray vector cut. Each generated phase script
# sources this file from the job directory, which owns pinned copies of
# design.sv, wrappers.sv and this loader. The original design bytes are never
# modified, every phase declares the original clock and reset expression, and no
# phase uses reset -none or constrains the design under verification.
proc gray_sources {} {
    return [file dirname [file normalize [info script]]]
}

proc gray_setup {top} {
    set here [gray_sources]
    analyze -sv [file join $here design.sv]
    analyze -sv [file join $here wrappers.sv]
    elaborate -top $top
    clock clk
    reset -expression rst
    set_engine_mode auto
    set_proven_directive true
    civ::limits
}

proc gray_require_original_roster {expected} {
    set actual [get_property_list -include {type assert}]
    if {[lsort $actual] ne [lsort $expected]} {
        error "Unexpected native assertion inventory: $actual"
    }
}

proc gray_property_tails {type} {
    set actual {}
    foreach item [get_property_list -include [list type $type]] {
        lappend actual [namespace tail $item]
    }
    return [lsort $actual]
}

proc gray_require_tails {type expected} {
    set actual [gray_property_tails $type]
    if {$actual ne [lsort $expected]} {
        error "Unexpected native $type inventory: $actual"
    }
}

# Documented stopat inventories: -list reports stopats on driven nets,
# -list_user the user-defined stopats and -list_all everything including
# undriven signals. The all-stopat list is therefore not the original free
# input roster and is recorded raw for the reviewed Python classification.
proc gray_stopat_raw {option} {
    switch -- $option {
        list {return [stopat -list -silent]}
        user {return [stopat -list_user -silent]}
        env {return [stopat -env -list -silent]}
        all {return [stopat -list_all -silent]}
        default {error "Unsupported stopat inventory option: $option"}
    }
}

proc gray_inventory {} {
    return [dict create stopats [gray_stopat_raw list] \
        stopats_user [gray_stopat_raw user] env_stopats [gray_stopat_raw env] \
        all_stopats [gray_stopat_raw all]]
}

proc gray_require_uncut {} {
    if {[llength [gray_stopat_raw list]] || [llength [gray_stopat_raw user]]
        || [llength [gray_stopat_raw env]]} {
        error "Unexpected initial native stopat"
    }
}

proc gray_require_cuts {expected} {
    if {[lsort [gray_stopat_raw list]] ne [lsort $expected]
        || [llength [gray_stopat_raw env]]} {
        error "Unexpected effective task or environment cut"
    }
}

# Probe-only diagnostic. It reads inventories, reviewed undriven signal
# metadata and the clock configuration, records whatever the tool reports even
# when a query is unsupported, and changes nothing about the environment. A
# probe record never licenses a proof.
proc gray_diagnostic {top {undriven {}}} {
    set record [dict create event gray_diagnostic top $top]
    foreach option {list user env all} {
        if {[catch {gray_stopat_raw $option} value]} {
            dict set record stopat_$option "QUERY_ERROR $value"
        } else {
            dict set record stopat_$option $value
        }
    }
    foreach query {-width -port_type -equiv} {
        foreach signal $undriven {
            if {[catch {get_signal_info $query $signal} value]} {
                dict set record "signal $query $signal" "QUERY_ERROR $value"
            } else {
                dict set record "signal $query $signal" $value
            }
        }
    }
    foreach instance {dut.b dut.c b c} {
        foreach port {clk rst step} {
            if {[catch {get_signal_info -equiv $instance.$port} value]} {
                continue
            }
            dict set record "equiv $instance.$port" $value
        }
    }
    if {[catch {clock -list configuration -typed_list -silent} value]} {
        dict set record clock_config "QUERY_ERROR $value"
    } else {
        dict set record clock_config $value
    }
    if {[catch {clock -list configuration -task <embedded> -silent} value]} {
        dict set record task_clock "QUERY_ERROR $value"
    } else {
        dict set record task_clock $value
    }
    if {[catch {get_clock_info -fastest_clocks} value]} {
        dict set record fastest_clocks "QUERY_ERROR $value"
    } else {
        dict set record fastest_clocks $value
    }
    civ::emit $record
}

# The passive monitor and the unchanged connected instantiation. The connected
# design declares only clk, rst and step as inputs and no output, so the
# monitor net cannot reach it.
proc gray_host_metadata {top} {
    set dut dut
    set observer anchor
    set dut_ports [get_design_info -instance $dut -list input output parameter -typed_list -silent]
    set dut_inputs [dict get $dut_ports input]
    set dut_outputs [dict get $dut_ports output]
    set dut_module [get_design_info -instance $dut -list module_name -silent]
    set obs_ports [get_design_info -instance $observer -list input output parameter -typed_list -silent]
    set obs_inputs [dict get $obs_ports input]
    set obs_outputs [dict get $obs_ports output]
    set obs_module [get_design_info -instance $observer -list module_name -silent]
    if {$top ne "m2_cut_host" || $dut_module ne "m2_connected" || $obs_module ne "m2_first_sample"
        || [lsort $dut_inputs] ne {clk rst step} || [llength $dut_outputs]
        || [lsort $obs_inputs] ne {clk rst} || $obs_outputs ne {first_sample}} {
        error "Unexpected native host or monitor instantiation"
    }
    set obs_width [get_signal_info -width first_sample]
    set obs_equiv [get_signal_info -equiv first_sample]
    if {$obs_width != 1 || "first_sample" ni $obs_equiv
        || "$observer.first_sample" ni $obs_equiv
        || "clk" in $obs_equiv || "rst" in $obs_equiv || "step" in $obs_equiv} {
        error "Unexpected native monitor output width or alias"
    }
    set record [dict create event gray_host top $top dut_instance $dut dut_module $dut_module \
        dut_inputs $dut_inputs dut_outputs $dut_outputs observer_instance $observer \
        observer_module $obs_module observer_inputs $obs_inputs observer_outputs $obs_outputs \
        observer_net first_sample observer_width $obs_width observer_equivalent $obs_equiv]
    foreach name {clk rst step} {
        set inner $dut.$name
        set aliases [get_signal_info -equiv $inner]
        if {$name ni $aliases || $inner ni $aliases || "first_sample" in $aliases} {
            error "Connected input $name is not the original free parent net"
        }
        dict set record dut_${name}_equivalent $aliases
    }
    civ::emit $record
}

proc gray_port_metadata {instance module net} {
    set ports [get_design_info -instance $instance -list input output parameter -typed_list -silent]
    set inputs [dict get $ports input]
    set outputs [dict get $ports output]
    set parameters [dict get $ports parameter]
    set actual [get_design_info -instance $instance -list module_name -silent]
    if {$actual ne $module || [lsort $inputs] ne {clk rst step} || $outputs ne {count}} {
        error "Unexpected provider instance metadata for $instance"
    }
    set full $instance.count
    set direction [get_signal_info -port_type $full]
    set width [get_signal_info -width $full]
    set parent_width [get_signal_info -width $net]
    set aliases [get_signal_info -equiv $net]
    if {$direction ne "output" || $width != 24 || $parent_width != 24
        || $net ni $aliases || $full ni $aliases
        || "clk" in $aliases || "rst" in $aliases || "step" in $aliases
        || "first_sample" in $aliases} {
        error "Unexpected provider output width or alias for $instance"
    }
    civ::emit [dict create event gray_port instance $instance module $actual name count \
        direction $direction width $width parent_net $net parent_width $parent_width \
        equivalent $aliases inputs $inputs outputs $outputs parameters $parameters]
}

proc gray_context {top target} {
    set clocks [clock -list configuration -typed_list -silent]
    set task_clock [clock -list configuration -task <embedded> -silent]
    set fastest [get_clock_info -fastest_clocks]
    if {[llength $task_clock] || $fastest ne "clk"} {
        error "Unexpected native clock configuration"
    }
    return [dict create top $top target $target clock_config $clocks task_clock $task_clock \
        fastest_clocks $fastest assert_roster [get_property_list -include {type assert}]]
}

proc gray_cut {top target} {
    gray_require_uncut
    gray_host_metadata $top
    gray_port_metadata dut.b m2_binary_provider dut.binary_count
    gray_port_metadata dut.c m2_gray_provider dut.gray_count
    set before [gray_context $top $target]
    civ::emit [dict merge $before [dict create event gray_precut] [gray_inventory]]
    stopat dut.b
    stopat dut.c
    gray_require_cuts {dut.b dut.c}
    set after [gray_context $top $target]
    if {[dict get $after clock_config] ne [dict get $before clock_config]
        || [dict get $after task_clock] ne [dict get $before task_clock]
        || [dict get $after assert_roster] ne [dict get $before assert_roster]} {
        error "Native cut changed the clocking or the original assertion roster"
    }
    civ::emit [dict merge $after [dict create event gray_boundary] [gray_inventory]]
}

proc gray_uncut {top target} {
    gray_require_uncut
    gray_host_metadata $top
    set context [gray_context $top $target]
    civ::emit [dict merge $context [dict create event gray_uncut \
        cover_tails [gray_property_tails cover] \
        assume_tails [gray_property_tails assume]] [gray_inventory]]
}

proc gray_group {top target} {
    gray_require_uncut
    gray_port_metadata b m2_binary_provider binary_count
    gray_port_metadata c m2_gray_provider gray_count
    set context [gray_context $top $target]
    civ::emit [dict merge $context [dict create event gray_group \
        assert_tails [gray_property_tails assert] \
        assume_tails [gray_property_tails assume]] [gray_inventory]]
}

# Export one provider-group counterexample with the same installed pattern the
# accepted connected candidate lane uses: exactly one integer trace id of that
# property, an untagged trace so no bounded or SST trace is exported, and no
# added signal list, because the host signal names of gray_export_witness do
# not exist in the provider group. A skipped or failed export records why and
# licenses nothing; the refutation itself is decided by the property gate.
proc gray_save_group_cex {property stem} {
    set ids [get_property_info -list trace_id $property]
    if {[llength $ids] != 1 || ![string is integer -strict [lindex $ids 0]]} {
        civ::emit [dict create event gray_group_cex_skipped property $property \
            reason no_single_integer_trace ids $ids]
        return
    }
    set id [lindex $ids 0]
    if {[catch {
        set info [get_trace_info $id]
        set tag unavailable
        if {[dict exists $info tag]} {set tag [dict get $info tag]}
        if {$tag ne ""} {
            civ::emit [dict create event gray_group_cex_skipped property $property \
                reason unexpected_trace_tag trace_id $id tag $tag]
        } else {
            visualize -violation -property $property -trace_id $id
            visualize -save -vcd ${stem}.vcd -force
            set out [open ${stem}.length w]
            puts $out [dict get $info length]
            close $out
            civ::emit [dict create event gray_group_cex property $property trace_id $id \
                tag $tag waveform ${stem}.vcd length [dict get $info length]]
        }
    } problem]} {
        civ::emit [dict create event gray_group_cex_error property $property message $problem]
    }
}

# One separate provider step query for a counterexample to induction, using the
# same installed pattern the accepted connected helper lane uses: -force -sst 2
# with a time limit, then exactly one SST-tagged trace of that same property.
# The step reason is recorded like any other query, but this lane never reads it
# as a verdict about the property and asserts nothing general about what an SST
# depth of 2 means. A skipped or failed export records why and licenses nothing.
# No signal list is added: the host signal names of gray_export_witness do not
# exist in the provider group.
proc gray_group_sst {property kind stem seconds} {
    set reason [::prove -property $property -force -sst 2 -time_limit ${seconds}s]
    civ::record $property $kind $reason
    if {[catch {
        set ids [get_property_info -list trace_id $property]
        set chosen {}
        foreach id $ids {
            if {![string is integer -strict $id]} {continue}
            set info [get_trace_info $id]
            set tag unavailable
            if {[dict exists $info tag]} {set tag [dict get $info tag]}
            if {$tag eq "SST"} {lappend chosen [list $id $info]}
        }
        if {[llength $chosen] != 1} {
            civ::emit [dict create event gray_group_sst_skipped property $property \
                reason no_single_sst_trace ids $ids]
        } else {
            lassign [lindex $chosen 0] id info
            set length unavailable
            if {[dict exists $info length]} {set length [dict get $info length]}
            visualize -violation -property $property -trace_id $id
            visualize -save -vcd ${stem}.vcd -force
            set out [open ${stem}.length w]
            puts $out $length
            close $out
            civ::emit [dict create event gray_group_sst_cti property $property trace_id $id \
                tag SST waveform ${stem}.vcd length $length reported_ids $ids]
        }
    } problem]} {
        civ::emit [dict create event gray_group_sst_error property $property message $problem]
    }
}

proc gray_export_witness {property stem} {
    set info [get_property_info $property]
    if {[dict get $info status] ne "cex"} {
        error "Expected an initialized counterexample for $property"
    }
    set traces [dict get $info trace_id]
    if {[llength $traces] != 1} {
        error "Expected one trace for $property, got $traces"
    }
    visualize -violation -property $property -trace_id [lindex $traces 0]
    foreach signal {clk rst step first_sample dut.binary_count dut.gray_count dut.shadow_count dut.bad} {
        visualize -add_sig $signal
    }
    visualize -save -vcd ${stem}.vcd -force
    set out [open ${stem}.length w]
    puts $out [dict get $info trace_length]
    close $out
}
