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
assert -name h_occ_ptr_diff {(occ <= 64) && (occ == ((wptr - rptr) & 127))}
set r [calib::prove helper_h_occ_ptr_diff h_occ_ptr_diff 60s]
if {[dict exists $r status] && [dict get $r status] eq "proven"} {assert -set_helper h_occ_ptr_diff}
assert -name h_track_ahead_lt_occ {!tracking || (ahead < occ)}
set r [calib::prove helper_h_track_ahead_lt_occ h_track_ahead_lt_occ 60s]
if {[dict exists $r status] && [dict get $r status] eq "proven"} {assert -set_helper h_track_ahead_lt_occ}
assert -name h_tracked_slot_holds_tdata {!tracking || ((((rptr + ahead) & 63) != 0 || u_mem.mem[0] == tdata) && (((rptr + ahead) & 63) != 1 || u_mem.mem[1] == tdata) && (((rptr + ahead) & 63) != 2 || u_mem.mem[2] == tdata) && (((rptr + ahead) & 63) != 3 || u_mem.mem[3] == tdata) && (((rptr + ahead) & 63) != 4 || u_mem.mem[4] == tdata) && (((rptr + ahead) & 63) != 5 || u_mem.mem[5] == tdata) && (((rptr + ahead) & 63) != 6 || u_mem.mem[6] == tdata) && (((rptr + ahead) & 63) != 7 || u_mem.mem[7] == tdata) && (((rptr + ahead) & 63) != 8 || u_mem.mem[8] == tdata) && (((rptr + ahead) & 63) != 9 || u_mem.mem[9] == tdata) && (((rptr + ahead) & 63) != 10 || u_mem.mem[10] == tdata) && (((rptr + ahead) & 63) != 11 || u_mem.mem[11] == tdata) && (((rptr + ahead) & 63) != 12 || u_mem.mem[12] == tdata) && (((rptr + ahead) & 63) != 13 || u_mem.mem[13] == tdata) && (((rptr + ahead) & 63) != 14 || u_mem.mem[14] == tdata) && (((rptr + ahead) & 63) != 15 || u_mem.mem[15] == tdata) && (((rptr + ahead) & 63) != 16 || u_mem.mem[16] == tdata) && (((rptr + ahead) & 63) != 17 || u_mem.mem[17] == tdata) && (((rptr + ahead) & 63) != 18 || u_mem.mem[18] == tdata) && (((rptr + ahead) & 63) != 19 || u_mem.mem[19] == tdata) && (((rptr + ahead) & 63) != 20 || u_mem.mem[20] == tdata) && (((rptr + ahead) & 63) != 21 || u_mem.mem[21] == tdata) && (((rptr + ahead) & 63) != 22 || u_mem.mem[22] == tdata) && (((rptr + ahead) & 63) != 23 || u_mem.mem[23] == tdata) && (((rptr + ahead) & 63) != 24 || u_mem.mem[24] == tdata) && (((rptr + ahead) & 63) != 25 || u_mem.mem[25] == tdata) && (((rptr + ahead) & 63) != 26 || u_mem.mem[26] == tdata) && (((rptr + ahead) & 63) != 27 || u_mem.mem[27] == tdata) && (((rptr + ahead) & 63) != 28 || u_mem.mem[28] == tdata) && (((rptr + ahead) & 63) != 29 || u_mem.mem[29] == tdata) && (((rptr + ahead) & 63) != 30 || u_mem.mem[30] == tdata) && (((rptr + ahead) & 63) != 31 || u_mem.mem[31] == tdata) && (((rptr + ahead) & 63) != 32 || u_mem.mem[32] == tdata) && (((rptr + ahead) & 63) != 33 || u_mem.mem[33] == tdata) && (((rptr + ahead) & 63) != 34 || u_mem.mem[34] == tdata) && (((rptr + ahead) & 63) != 35 || u_mem.mem[35] == tdata) && (((rptr + ahead) & 63) != 36 || u_mem.mem[36] == tdata) && (((rptr + ahead) & 63) != 37 || u_mem.mem[37] == tdata) && (((rptr + ahead) & 63) != 38 || u_mem.mem[38] == tdata) && (((rptr + ahead) & 63) != 39 || u_mem.mem[39] == tdata) && (((rptr + ahead) & 63) != 40 || u_mem.mem[40] == tdata) && (((rptr + ahead) & 63) != 41 || u_mem.mem[41] == tdata) && (((rptr + ahead) & 63) != 42 || u_mem.mem[42] == tdata) && (((rptr + ahead) & 63) != 43 || u_mem.mem[43] == tdata) && (((rptr + ahead) & 63) != 44 || u_mem.mem[44] == tdata) && (((rptr + ahead) & 63) != 45 || u_mem.mem[45] == tdata) && (((rptr + ahead) & 63) != 46 || u_mem.mem[46] == tdata) && (((rptr + ahead) & 63) != 47 || u_mem.mem[47] == tdata) && (((rptr + ahead) & 63) != 48 || u_mem.mem[48] == tdata) && (((rptr + ahead) & 63) != 49 || u_mem.mem[49] == tdata) && (((rptr + ahead) & 63) != 50 || u_mem.mem[50] == tdata) && (((rptr + ahead) & 63) != 51 || u_mem.mem[51] == tdata) && (((rptr + ahead) & 63) != 52 || u_mem.mem[52] == tdata) && (((rptr + ahead) & 63) != 53 || u_mem.mem[53] == tdata) && (((rptr + ahead) & 63) != 54 || u_mem.mem[54] == tdata) && (((rptr + ahead) & 63) != 55 || u_mem.mem[55] == tdata) && (((rptr + ahead) & 63) != 56 || u_mem.mem[56] == tdata) && (((rptr + ahead) & 63) != 57 || u_mem.mem[57] == tdata) && (((rptr + ahead) & 63) != 58 || u_mem.mem[58] == tdata) && (((rptr + ahead) & 63) != 59 || u_mem.mem[59] == tdata) && (((rptr + ahead) & 63) != 60 || u_mem.mem[60] == tdata) && (((rptr + ahead) & 63) != 61 || u_mem.mem[61] == tdata) && (((rptr + ahead) & 63) != 62 || u_mem.mem[62] == tdata) && (((rptr + ahead) & 63) != 63 || u_mem.mem[63] == tdata))}
set r [calib::prove helper_h_tracked_slot_holds_tdata h_tracked_slot_holds_tdata 60s]
if {[dict exists $r status] && [dict get $r status] eq "proven"} {assert -set_helper h_tracked_slot_holds_tdata}
assert -name h_head_hit_data {!(tracking && (ahead == 0)) || (u_mem.rdata == tdata)}
set r [calib::prove helper_h_head_hit_data h_head_hit_data 60s]
if {[dict exists $r status] && [dict get $r status] eq "proven"} {assert -set_helper h_head_hit_data}
calib::prove target $target ${::env(CUT_LIMIT)}s
