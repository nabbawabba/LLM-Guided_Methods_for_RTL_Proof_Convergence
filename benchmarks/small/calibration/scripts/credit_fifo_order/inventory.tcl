source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo_order design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 16 LAT 2} clk {rst}
calib::inventory {u_ret}
calib::inventory {u_src}
exit
