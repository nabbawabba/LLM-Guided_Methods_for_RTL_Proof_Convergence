source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases credit_fifo_order_DEPTH64_LAT4 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_ret_pipe {LAT 4} clk {rst}
assert -name c_ret_rst {($past(rst,1) || $past(rst,2) || $past(rst,3) || $past(rst,4)) |-> !credit_ret}
calib::prove provider_c_ret_rst c_ret_rst ${::env(CUT_LIMIT)}s
assert -name c_ret_lat {($past(rst,1) || $past(rst,2) || $past(rst,3) || $past(rst,4)) || (credit_ret == $past(pop,4))}
calib::prove provider_c_ret_lat c_ret_lat ${::env(CUT_LIMIT)}s
