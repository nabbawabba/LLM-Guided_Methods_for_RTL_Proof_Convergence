source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CALIB_DIR) .. sync_fifo_data design.sv]]
set limit $::env(CALIB_LIMIT)s
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_top {AW 4} clk {rst}
set target [calib::find P_data]
stopat {u_mem}
calib::emit [dict create event cut instance {u_mem} stopats [stopat -list -silent]]
calib::prove cut_u_mem $target $limit
exit
