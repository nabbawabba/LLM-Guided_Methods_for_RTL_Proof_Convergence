source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo_order design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 16 LAT 2} clk {rst}
set target [calib::find P_order]
stopat {u_ret}
calib::emit [dict create event cut instance {u_ret} stopats [stopat -list -silent]]
calib::prove cut_u_ret $target $limit
exit
