source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases credit_fifo_order_DEPTH64_LAT4 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {} clk {rst}
set target [calib::find P_order]
stopat u_fifo.out_valid
stopat u_fifo.out_data
stopat u_fifo.pop
assume -name c_fifo_pop {u_fifo.pop == (u_fifo.out_valid && u_fifo.out_ready)}
assume -name c_fifo_empty_rst {$past(u_fifo.rst) |-> !u_fifo.out_valid}
catch {calib::emit [dict create event cut assumes [get_property_list -include {type assume}]]}
calib::prove target $target ${::env(CUT_LIMIT)}s
