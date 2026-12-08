source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. rr_arbiter design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design rr_top {N 4 IW 2} clk {rst}
set target [calib::find P]
stopat {u_arb}
calib::emit [dict create event cut instance {u_arb} stopats [stopat -list -silent]]
calib::prove cut_u_arb $target $limit
exit
