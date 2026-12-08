source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo_order design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 16 LAT 2} clk {rst}
set target [calib::find P_order]
set_proven_directive true
set selected {}
assert -name H0 {(u_src.credits + u_fifo.count + $countones(u_ret.pipe) == 16) && (4'(u_fifo.wptr - u_fifo.rptr) == 4'(u_fifo.count)) && (8'(u_src.seq - expect_q) == 8'(u_fifo.count)) && ((5'(4'(0 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[0] == 8'(expect_q + 8'(4'(0 - u_fifo.rptr))))) && ((5'(4'(1 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[1] == 8'(expect_q + 8'(4'(1 - u_fifo.rptr))))) && ((5'(4'(2 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[2] == 8'(expect_q + 8'(4'(2 - u_fifo.rptr))))) && ((5'(4'(3 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[3] == 8'(expect_q + 8'(4'(3 - u_fifo.rptr))))) && ((5'(4'(4 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[4] == 8'(expect_q + 8'(4'(4 - u_fifo.rptr))))) && ((5'(4'(5 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[5] == 8'(expect_q + 8'(4'(5 - u_fifo.rptr))))) && ((5'(4'(6 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[6] == 8'(expect_q + 8'(4'(6 - u_fifo.rptr))))) && ((5'(4'(7 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[7] == 8'(expect_q + 8'(4'(7 - u_fifo.rptr))))) && ((5'(4'(8 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[8] == 8'(expect_q + 8'(4'(8 - u_fifo.rptr))))) && ((5'(4'(9 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[9] == 8'(expect_q + 8'(4'(9 - u_fifo.rptr))))) && ((5'(4'(10 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[10] == 8'(expect_q + 8'(4'(10 - u_fifo.rptr))))) && ((5'(4'(11 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[11] == 8'(expect_q + 8'(4'(11 - u_fifo.rptr))))) && ((5'(4'(12 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[12] == 8'(expect_q + 8'(4'(12 - u_fifo.rptr))))) && ((5'(4'(13 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[13] == 8'(expect_q + 8'(4'(13 - u_fifo.rptr))))) && ((5'(4'(14 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[14] == 8'(expect_q + 8'(4'(14 - u_fifo.rptr))))) && ((5'(4'(15 - u_fifo.rptr)) >= u_fifo.count) || (u_fifo.mem[15] == 8'(expect_q + 8'(4'(15 - u_fifo.rptr)))))}
set h [calib::find H0]
set ev [calib::prove h_DEPTH16_LAT2_H0 $h $limit]
if {[dict get $ev raw_reason] eq "proven"} {assert -set_helper $h; lappend selected $h}
calib::emit [dict create event selected_helpers helpers $selected]
set reason [::prove -property [list $target {*}$selected] -time_limit $limit]
set info [get_property_info $target]
set ev [dict create event result label h_DEPTH16_LAT2_target property $target raw_reason $reason helpers_used [llength $selected]]
foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}
calib::emit $ev
exit
