source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. credit_fifo_order design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {DEPTH 256 LAT 8} clk {rst}
set target [calib::find P_order]
calib::prove b0_DEPTH256_LAT8 $target $limit
exit
