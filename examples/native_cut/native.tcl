# Loaded only after the common fixture declared the original clk/reset.
proc native_require_uncut {} {
    if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {
        error "Unexpected initial native stopat"
    }
}

proc native_cut_boundary {} {
    native_require_uncut
    set instance original_providers
    set free_inputs [stopat -list_all -silent]
    set stopats_before [stopat -list -silent]
    set clocks [clock -list configuration -typed_list -silent]
    set task_clock [clock -list configuration -task <embedded> -silent]
    set fastest [get_clock_info -fastest_clocks]
    set ports [get_design_info -instance $instance -list input output parameter -typed_list -silent]
    set inputs [dict get $ports input]
    set outputs [dict get $ports output]
    set parameters [dict get $ports parameter]
    set module [get_design_info -instance $instance -list module_name -silent]
    if {[lsort $inputs] ne {clk rst shared} || [lsort $outputs] ne {left right}
        || [llength $parameters] || $module ne "provider_pair"
        || [lsort $free_inputs] ne {clk rst shared tag} || [llength $task_clock]
        || $fastest ne "clk"
        || $clocks ne {clocks clk configuration {{clk clk 1 1}} none false clock_declared true}} {
        error "Unexpected native provider or clock metadata"
    }
    foreach port [concat $inputs $outputs] {
        set full $instance.$port
        set direction [get_signal_info -port_type $full]
        set width [get_signal_info -width $full]
        set parent_width [get_signal_info -width $port]
        if {$direction eq "input"} {
            set aliases [get_signal_info -equiv $full]
        } elseif {$direction eq "output" && $port ni {clk rst}} {
            set aliases [get_signal_info -equiv $port]
            if {"clk" in $aliases || "rst" in $aliases} {error "Unsafe native output alias"}
        } else {
            error "Unsupported provider port direction"
        }
        if {$width != 1 || $parent_width != 1 || $port ni $aliases || $full ni $aliases} {
            error "Unsupported provider port width or alias"
        }
        civ::emit [dict create event native_port instance $instance name $port direction $direction             width $width parent_width $parent_width equivalent $aliases]
    }
    stopat $instance
    if {[stopat -list -silent] ne $instance || [llength [stopat -env -list -silent]]} {
        error "Unexpected effective task or environment cut"
    }
    if {[clock -list configuration -task <embedded> -silent] ne $task_clock} {
        error "Native cut changed the task clock rate"
    }
    civ::emit [dict create event native_boundary instance $instance module $module task <embedded>         inputs $inputs outputs $outputs parameters $parameters clock_config $clocks task_clock $task_clock         fastest_clocks $fastest env_stopats [stopat -env -list -silent] stopats_before $stopats_before         stopats_after [stopat -list -silent] free_inputs $free_inputs all_after [stopat -list_all -silent]]
}
