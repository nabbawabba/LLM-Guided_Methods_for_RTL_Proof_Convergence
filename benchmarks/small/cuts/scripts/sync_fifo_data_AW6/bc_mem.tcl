source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases sync_fifo_data_AW6 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_top {} clk {rst}
set target [calib::find P_data]
stopat u_mem.rdata
assume -name c_mem_fwd {($past(u_mem.wen) && (u_mem.raddr == $past(u_mem.waddr))) |-> (u_mem.rdata == $past(u_mem.wdata))}
assume -name c_mem_hold {((u_mem.raddr == $past(u_mem.raddr)) && !($past(u_mem.wen) && ($past(u_mem.waddr) == u_mem.raddr))) |-> (u_mem.rdata == $past(u_mem.rdata))}
catch {calib::emit [dict create event cut assumes [get_property_list -include {type assume}]]}
calib::prove target $target ${::env(CUT_LIMIT)}s
