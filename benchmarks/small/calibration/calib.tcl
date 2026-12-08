# Shared procs; results go to events.jsonl.
namespace eval calib {variable engine_jobs 8}

proc calib::quote {value} {
    return "\"[string map [list \\ \\\\ \" \\\" \n \\n \r \\r \t \\t] $value]\""
}
proc calib::emit {record} {
    set fields {}
    dict for {key value} $record {lappend fields "[calib::quote $key]:[calib::quote $value]"}
    set stream [open "events.jsonl" a]
    puts $stream "\{[join $fields ,]\}"
    close $stream
}

proc calib::setup {design top params clock reset} {
    variable engine_jobs
    clear -all
    analyze -sv12 $design
    set cmd [list elaborate -top $top]
    foreach {name value} $params {lappend cmd -parameter $name $value}
    {*}$cmd
    ::clock $clock
    if {$reset eq "none"} {::reset -none} else {::reset -expression $reset}
    set_engine_mode auto
    set_proofgrid_max_jobs $engine_jobs
    set_proofgrid_max_local_jobs $engine_jobs
    calib::emit [dict create event setup top $top params $params clock $clock reset $reset \
        engine_jobs $engine_jobs asserts [get_property_list -include {type assert}] \
        assumes [get_property_list -include {type assume}]]
}

proc calib::find {tail} {
    foreach p [get_property_list -include {type assert}] {
        if {[namespace tail [string map {. ::} $p]] eq $tail} {return $p}
    }
    error "No assertion named $tail; have [get_property_list -include {type assert}]"
}

# In Jasper `clock` is the design-clock command, so time comes from get_property_info.
proc calib::prove {label property limit} {
    set reason [::prove -property $property -time_limit $limit]
    set info [get_property_info $property]
    set event [dict create event result label $label property $property raw_reason $reason]
    foreach key {status time engine trace_length min_length max_length} {
        if {[dict exists $info $key]} {dict set event $key [dict get $info $key]}
    }
    calib::emit $event
    return $event
}

proc calib::inventory {instance} {
    set record [dict create event inventory instance $instance]
    foreach item {module_name input output parameter flop} {
        if {[catch {get_design_info -instance $instance -list $item -silent} value]} {
            dict set record $item "QUERY_ERROR $value"
        } else {
            dict set record $item $value
        }
    }
    set widths {}
    foreach dir {input output} {
        if {![catch {get_design_info -instance $instance -list $dir -silent} ports]} {
            foreach port $ports {
                if {[catch {get_signal_info -width $instance.$port} w]} {set w "QUERY_ERROR $w"}
                lappend widths "$dir $port $w"
            }
        }
    }
    dict set record port_widths $widths
    calib::emit $record
}
