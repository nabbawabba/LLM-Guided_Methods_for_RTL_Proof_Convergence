source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases credit_fifo_order_DEPTH64_LAT4 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_fifo {DEPTH 64 W 8} clk {rst}
assert -name c_fifo_pop {pop == (out_valid && out_ready)}
calib::prove provider_c_fifo_pop c_fifo_pop ${::env(CUT_LIMIT)}s
assert -name c_fifo_empty_rst {$past(rst) |-> !out_valid}
calib::prove provider_c_fifo_empty_rst c_fifo_empty_rst ${::env(CUT_LIMIT)}s
