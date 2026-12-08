source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases credit_fifo_order_DEPTH64_LAT4 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design credit_top {} clk {rst}
set target [calib::find P_order]
stopat u_src.valid
stopat u_src.data
stopat u_ret.credit_ret
assume -name c_src_want {u_src.valid |-> u_src.want}
assume -name c_src_rst {$past(u_src.rst) |-> (u_src.data == 8'd0)}
assume -name c_src_next {!$past(u_src.rst) |-> (u_src.data == 8'($past(u_src.data) + 8'($past(u_src.valid))))}
assume -name c_ret_rst {($past(u_ret.rst,1) || $past(u_ret.rst,2) || $past(u_ret.rst,3) || $past(u_ret.rst,4)) |-> !u_ret.credit_ret}
assume -name c_ret_lat {($past(u_ret.rst,1) || $past(u_ret.rst,2) || $past(u_ret.rst,3) || $past(u_ret.rst,4)) || (u_ret.credit_ret == $past(u_ret.pop,4))}
catch {calib::emit [dict create event cut assumes [get_property_list -include {type assume}]]}
calib::prove target $target ${::env(CUT_LIMIT)}s
