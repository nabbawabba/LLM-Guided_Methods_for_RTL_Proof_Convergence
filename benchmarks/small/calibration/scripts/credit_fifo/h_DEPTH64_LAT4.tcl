source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 64 LAT 4} clk {rst}
set target [calib::find P]
set_proven_directive true
set selected {}
assert -name H0 {u_src.credits + u_fifo.count + $countones(u_ret.pipe) == 64}
set h [calib::find H0]
set ev [calib::prove h_DEPTH64_LAT4_H0 $h $limit]
if {[dict get $ev raw_reason] eq "proven"} {assert -set_helper $h; lappend selected $h}
calib::emit [dict create event selected_helpers helpers $selected]
set reason [::prove -property [list $target {*}$selected] -time_limit $limit]
set info [get_property_info $target]
set ev [dict create event result label h_DEPTH64_LAT4_target property $target raw_reason $reason helpers_used [llength $selected]]
foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}
calib::emit $ev
exit
