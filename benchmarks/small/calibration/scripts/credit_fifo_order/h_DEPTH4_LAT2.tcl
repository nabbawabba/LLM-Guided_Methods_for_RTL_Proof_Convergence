source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo_order design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 4 LAT 2} clk {rst}
set target [calib::find P_order]
set_proven_directive true
set selected {}
assert -name H0 {(u_src.credits + u_fifo.count + $countones(u_ret.pipe) == 4) && (2'(u_fifo.wptr - u_fifo.rptr) == 2'(u_fifo.count)) && (8'(u_src.seq - expect_q) == 8'(u_fifo.count)) && ((3'(2'(0 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[0] == 8'(expect_q + 8'(2'(0 - u_fifo.rptr))))) && ((3'(2'(1 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[1] == 8'(expect_q + 8'(2'(1 - u_fifo.rptr))))) && ((3'(2'(2 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[2] == 8'(expect_q + 8'(2'(2 - u_fifo.rptr))))) && ((3'(2'(3 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[3] == 8'(expect_q + 8'(2'(3 - u_fifo.rptr)))))}
set h [calib::find H0]
set ev [calib::prove h_DEPTH4_LAT2_H0 $h $limit]
if {[dict get $ev raw_reason] eq "proven"} {assert -set_helper $h; lappend selected $h}
calib::emit [dict create event selected_helpers helpers $selected]
set reason [::prove -property [list $target {*}$selected] -time_limit $limit]
set info [get_property_info $target]
set ev [dict create event result label h_DEPTH4_LAT2_target property $target raw_reason $reason helpers_used [llength $selected]]
foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}
calib::emit $ev
exit
