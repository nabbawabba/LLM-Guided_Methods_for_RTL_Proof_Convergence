source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 64 LAT 4} clk {rst}
set target [calib::find P]
calib::prove b0_DEPTH64_LAT4 $target $limit
exit
