source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases sync_fifo_data_AW6 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_wr {AW 6} clk {rst}
assert -name c_wr_full {full == ((wptr[6] != rptr[6]) && (wptr[5:0] == rptr[5:0]))}
calib::prove provider_c_wr_full c_wr_full ${::env(CUT_LIMIT)}s
assert -name c_wr_wen {wen == (push && !full)}
calib::prove provider_c_wr_wen c_wr_wen ${::env(CUT_LIMIT)}s
assert -name c_wr_rst {$past(rst) |-> (wptr == 7'd0)}
calib::prove provider_c_wr_rst c_wr_rst ${::env(CUT_LIMIT)}s
assert -name c_wr_next {!$past(rst) |-> (wptr == 7'($past(wptr) + 7'($past(wen))))}
calib::prove provider_c_wr_next c_wr_next ${::env(CUT_LIMIT)}s
