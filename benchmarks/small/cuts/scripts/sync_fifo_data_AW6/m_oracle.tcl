source [file join $::env(CALIB_DIR) calib.tcl]
set design [file normalize [file join $::env(CUTS_DIR) .. flows cases sync_fifo_data_AW6 design.sv]]
set calib::engine_jobs $::env(CALIB_JOBS)
calib::setup $design sf_top {} clk {rst}
set target [calib::find P_data]
stopat u_wr.wptr
stopat u_wr.full
stopat u_wr.wen
stopat u_rd.rptr
stopat u_rd.empty
stopat u_rd.ren
assume -name c_wr_full {u_wr.full == ((u_wr.wptr[6] != u_wr.rptr[6]) && (u_wr.wptr[5:0] == u_wr.rptr[5:0]))}
assume -name c_wr_wen {u_wr.wen == (u_wr.push && !u_wr.full)}
assume -name c_wr_rst {$past(u_wr.rst) |-> (u_wr.wptr == 7'd0)}
assume -name c_wr_next {!$past(u_wr.rst) |-> (u_wr.wptr == 7'($past(u_wr.wptr) + 7'($past(u_wr.wen))))}
assume -name c_rd_empty {u_rd.empty == (u_rd.wptr == u_rd.rptr)}
assume -name c_rd_ren {u_rd.ren == (u_rd.pop && !u_rd.empty)}
assume -name c_rd_rst {$past(u_rd.rst) |-> (u_rd.rptr == 7'd0)}
assume -name c_rd_next {!$past(u_rd.rst) |-> (u_rd.rptr == 7'($past(u_rd.rptr) + 7'($past(u_rd.ren))))}
catch {calib::emit [dict create event cut assumes [get_property_list -include {type assume}]]}
assert -name h_oracle {(occ == ((wptr - rptr) & 127)) && (((wptr - rptr) & 127) <= 64) && (!tracking || ((ahead < occ) && (u_mem.mem[(rptr + ahead) & 63] == tdata)))}
set r [calib::prove helper_h_oracle h_oracle ${::env(CUT_LIMIT)}s]
if {[dict exists $r status] && [dict get $r status] eq "proven"} {assert -set_helper h_oracle}
calib::prove target $target ${::env(CUT_LIMIT)}s
