source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. sync_fifo_data design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_top {AW 8} clk {rst}
set target [calib::find P_data]
set_proven_directive true
set selected {}
assert -name H0 {(occ == {1'b0, 9'(wptr - rptr)}) && (9'(wptr - rptr) <= 9'd256) && (!tracking || (({1'b0, ahead} < occ) && (u_mem.mem[8'(rptr + ahead)] == tdata)))}
set h [calib::find H0]
set ev [calib::prove h_AW8_H0 $h $limit]
if {[dict get $ev raw_reason] eq "proven"} {assert -set_helper $h; lappend selected $h}
calib::emit [dict create event selected_helpers helpers $selected]
set reason [::prove -property [list $target {*}$selected] -time_limit $limit]
set info [get_property_info $target]
set ev [dict create event result label h_AW8_target property $target raw_reason $reason helpers_used [llength $selected]]
foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}
calib::emit $ev
exit
