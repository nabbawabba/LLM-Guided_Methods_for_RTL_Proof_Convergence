source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. sync_fifo_data design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_top {AW 4} clk {rst}
calib::inventory {u_mem}
calib::inventory {u_rd}
calib::inventory {u_wr}
exit
