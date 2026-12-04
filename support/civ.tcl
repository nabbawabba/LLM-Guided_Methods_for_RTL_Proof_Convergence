# Shared capture only: does not enable helpers or add assumptions.
namespace eval civ {variable engine_jobs 2}
proc civ::limits {} {
    variable engine_jobs
    set_proofgrid_max_jobs $engine_jobs
    set_proofgrid_max_local_jobs $engine_jobs
}
proc civ::quote {value} {
    return "\"[string map [list \\ \\\\ \" \\\" \n \\n \r \\r \t \\t] $value]\""
}
proc civ::emit {record} {
    set fields {}
    dict for {key value} $record {lappend fields "[civ::quote $key]:[civ::quote $value]"}
    set stream [open "events.jsonl" a]
    puts $stream "\{[join $fields ,]\}"
    close $stream
}
proc civ::error_event {message} {
    civ::emit [dict create event tool_error message $message]
}
proc civ::record {target query_kind reason} {
    set info [get_property_info $target]
    set event [dict create event property property $target query_kind $query_kind raw_reason $reason]
    foreach key {status validity_status target_bound min_length max_length sst_max_length trace_length trace_id num_traces helper sst engine time} {
        if {[dict exists $info $key]} {dict set event $key [dict get $info $key]}
    }
    civ::emit $event
    return $event
}
proc civ::prove {target query_kind args} {
    civ::limits
    set reason [::prove -property $target {*}$args]
    civ::record $target $query_kind $reason
    return $reason
}
