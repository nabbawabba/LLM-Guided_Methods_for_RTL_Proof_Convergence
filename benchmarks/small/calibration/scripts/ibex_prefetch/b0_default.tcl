source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. ibex_prefetch design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design ibex_pf_top {} clk_i {!rst_ni}
set target [calib::find IbexFetchFifoPushFull]
calib::prove b0_default $target $limit
exit
