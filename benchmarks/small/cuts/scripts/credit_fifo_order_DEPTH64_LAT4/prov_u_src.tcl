source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases credit_fifo_order_DEPTH64_LAT4 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_src {DEPTH 64 W 8} clk {rst}
assert -name c_src_want {valid |-> want}
calib::prove provider_c_src_want c_src_want ${::env(CUT_LIMIT)}s
assert -name c_src_rst {$past(rst) |-> (data == 8'd0)}
calib::prove provider_c_src_rst c_src_rst ${::env(CUT_LIMIT)}s
assert -name c_src_next {!$past(rst) |-> (data == 8'($past(data) + 8'($past(valid))))}
calib::prove provider_c_src_next c_src_next ${::env(CUT_LIMIT)}s
