source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. ibex_prefetch design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design ibex_pf_top {} clk_i {!rst_ni}
set target [calib::find IbexFetchFifoPushFull]
set_proven_directive true
set selected {}
assert -name H0 {(u_pf.fifo_i.valid_q == 3'b000 || u_pf.fifo_i.valid_q == 3'b001 || u_pf.fifo_i.valid_q == 3'b011 || u_pf.fifo_i.valid_q == 3'b111) && (u_pf.rdata_outstanding_q == 2'b00 || u_pf.rdata_outstanding_q == 2'b01 || u_pf.rdata_outstanding_q == 2'b11) && ((u_pf.branch_discard_q & ~u_pf.rdata_outstanding_q) == 2'b00) && (pending == $countones(u_pf.rdata_outstanding_q)) && ($countones(u_pf.fifo_i.valid_q) + $countones(u_pf.rdata_outstanding_q & ~u_pf.branch_discard_q) <= 3) && (!(u_pf.valid_req_q && !u_pf.discard_req_q) || ($countones(u_pf.fifo_i.valid_q) + $countones(u_pf.rdata_outstanding_q & ~u_pf.branch_discard_q) <= 2)) && (!u_pf.valid_req_q || !u_pf.rdata_outstanding_q[1])}
set h [calib::find H0]
set ev [calib::prove h_default_H0 $h $limit]
if {[dict get $ev raw_reason] eq "proven"} {assert -set_helper $h; lappend selected $h}
calib::emit [dict create event selected_helpers helpers $selected]
set reason [::prove -property [list $target {*}$selected] -time_limit $limit]
set info [get_property_info $target]
set ev [dict create event result label h_default_target property $target raw_reason $reason helpers_used [llength $selected]]
foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}
calib::emit $ev
exit
