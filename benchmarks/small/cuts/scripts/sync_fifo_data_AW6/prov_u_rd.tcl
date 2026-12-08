source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases sync_fifo_data_AW6 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_rd {AW 6} clk {rst}
assert -name c_rd_empty {empty == (wptr == rptr)}
calib::prove provider_c_rd_empty c_rd_empty ${::env(CUT_LIMIT)}s
assert -name c_rd_ren {ren == (pop && !empty)}
calib::prove provider_c_rd_ren c_rd_ren ${::env(CUT_LIMIT)}s
assert -name c_rd_rst {$past(rst) |-> (rptr == 7'd0)}
calib::prove provider_c_rd_rst c_rd_rst ${::env(CUT_LIMIT)}s
assert -name c_rd_next {!$past(rst) |-> (rptr == 7'($past(rptr) + 7'($past(ren))))}
calib::prove provider_c_rd_next c_rd_next ${::env(CUT_LIMIT)}s
