source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. rr_arbiter design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design rr_top {N 16 IW 4} clk {rst}
set target [calib::find P]
set_proven_directive true
set selected {}
assert -name H0 {(!busy[0] || (u_arb.locked && u_arb.owner == 0)) && (!busy[1] || (u_arb.locked && u_arb.owner == 1)) && (!busy[2] || (u_arb.locked && u_arb.owner == 2)) && (!busy[3] || (u_arb.locked && u_arb.owner == 3)) && (!busy[4] || (u_arb.locked && u_arb.owner == 4)) && (!busy[5] || (u_arb.locked && u_arb.owner == 5)) && (!busy[6] || (u_arb.locked && u_arb.owner == 6)) && (!busy[7] || (u_arb.locked && u_arb.owner == 7)) && (!busy[8] || (u_arb.locked && u_arb.owner == 8)) && (!busy[9] || (u_arb.locked && u_arb.owner == 9)) && (!busy[10] || (u_arb.locked && u_arb.owner == 10)) && (!busy[11] || (u_arb.locked && u_arb.owner == 11)) && (!busy[12] || (u_arb.locked && u_arb.owner == 12)) && (!busy[13] || (u_arb.locked && u_arb.owner == 13)) && (!busy[14] || (u_arb.locked && u_arb.owner == 14)) && (!busy[15] || (u_arb.locked && u_arb.owner == 15))}
set h [calib::find H0]
set ev [calib::prove h_N16_IW4_H0 $h $limit]
if {[dict get $ev raw_reason] eq "proven"} {assert -set_helper $h; lappend selected $h}
calib::emit [dict create event selected_helpers helpers $selected]
set reason [::prove -property [list $target {*}$selected] -time_limit $limit]
set info [get_property_info $target]
set ev [dict create event result label h_N16_IW4_target property $target raw_reason $reason helpers_used [llength $selected]]
foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}
calib::emit $ev
exit
