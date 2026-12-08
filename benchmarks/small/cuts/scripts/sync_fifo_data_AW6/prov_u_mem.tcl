source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases sync_fifo_data_AW6 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_mem {AW 6 W 8} clk {none}
assert -name c_mem_fwd {($past(wen) && (raddr == $past(waddr))) |-> (rdata == $past(wdata))}
calib::prove provider_c_mem_fwd c_mem_fwd ${::env(CUT_LIMIT)}s
assert -name c_mem_hold {((raddr == $past(raddr)) && !($past(wen) && ($past(waddr) == raddr))) |-> (rdata == $past(rdata))}
calib::prove provider_c_mem_hold c_mem_hold ${::env(CUT_LIMIT)}s
