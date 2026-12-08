source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. rr_arbiter design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design rr_top {N 4 IW 2} clk {rst}
calib::inventory {u_ptr}
calib::inventory {g_cl[0].u_cl}
calib::inventory {u_arb}
exit
