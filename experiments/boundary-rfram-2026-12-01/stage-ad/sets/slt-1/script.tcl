source "<site-root>/artifacts/boundary-rfram-20261201/stage-u/con/cells/ru-c-slt-1/job/prepared/load.tcl"
set expected_targets {<embedded>::testbench.checker_inst.o_rd_wdata_match <embedded>::testbench.checker_inst.o_pc_wdata_match}
set expected_assumptions {<embedded>::testbench._assume_0 <embedded>::testbench.wrapper._assume_0 <embedded>::testbench.wrapper._assume_0_1 <embedded>::testbench.wrapper._assume_0_2 <embedded>::testbench.wrapper._assume_0_3}
if {[lsort $original_targets] ne [lsort $expected_targets]} {
    error "SERV original assertion roster changed"
}
if {[lsort $original_assumptions] ne [lsort $expected_assumptions]} {
    error "SERV original environment assumption roster changed"
}
civ::emit [dict create event serv_context original_targets $original_targets original_assumptions $original_assumptions init_state serv.init]
set civ_inst {wrapper.uut.rf_ram_if}
set civ_ports {i_clk i_rst i_wreq i_rreq o_ready i_wreg0 i_wreg1 i_wen0 i_wen1 i_wdata0 i_wdata1 i_rreg0 i_rreg1 o_rdata0 o_rdata1 o_waddr o_wdata o_wen o_raddr o_ren i_rdata}
set civ_outputs {o_ready o_rdata0 o_rdata1 o_waddr o_wdata o_wen o_raddr o_ren}
proc civ_h_facts {phase} {
    global civ_inst civ_ports
    foreach civ_port $civ_ports {
        set civ_path ${civ_inst}.$civ_port
        set w {}; set t {}; set q {}
        catch {set w [get_signal_info -width $civ_path]}
        catch {set t [get_signal_info -port_type $civ_path]}
        catch {set q [get_signal_info -equiv $civ_path]}
        civ::emit [dict create event h_port phase $phase port $civ_port path $civ_path width $w port_type $t equiv $q]
    }
    civ::emit [dict create event h_cut phase $phase stopats [stopat -list -silent] env_stopats [stopat -env -list -silent] free_inputs [stopat -list_all -silent]]
    civ::emit [dict create event h_rosters phase $phase asserts [get_property_list -include {type assert}] assumes [get_property_list -include {type assume}]]
    set civ_i {}; catch {set civ_i [get_design_info -list instance -silent]}
    civ::emit [dict create event h_hierarchy phase $phase instances $civ_i]
}
proc civ_h_query {id command} {
    if {[catch {set raw [uplevel #0 $command]} message]} {
        civ::emit [dict create event h_query id $id status error raw {} message $message]
    } else {
        civ::emit [dict create event h_query id $id status ok raw $raw message {}]
    }
}
civ_h_query module {get_design_info -instance $civ_inst -list module_name -silent}
civ_h_query own_inputs {get_design_info -instance $civ_inst -list input -silent}
civ_h_query own_outputs {get_design_info -instance $civ_inst -list output -silent}
civ_h_query clk_equiv {get_signal_info -equiv ${civ_inst}.i_clk}
foreach {civ_n civ_v} [get_design_info -instance $civ_inst -list parameter -silent] {
    civ::emit [dict create event h_connected_parameter name $civ_n value $civ_v]
}
foreach {civ_cmd civ_ev} {{-x_value -bit_blast} h_connected_x {-all -bit_blast} h_connected_init} {
    foreach civ_entry [get_reset_info {*}$civ_cmd] {
        lassign $civ_entry civ_s civ_v
        if {[string first ${civ_inst}. $civ_s] >= 0} {
            civ::emit [dict create event $civ_ev signal $civ_s value $civ_v]
        }
    }
}
civ_h_facts before
if {[llength [stopat -list -silent]] || [llength [stopat -env -list -silent]]} {
    error "Unexpected pre-existing stopat in the prepared SERV context"
}
foreach civ_port $civ_outputs { stopat ${civ_inst}.$civ_port }
civ_h_facts after
assume -name civ_hc_seed_c1_aca03d3a9ea3 {(wrapper.uut.rf_ram_if.i_rst == 1'b1) |=> (wrapper.uut.rf_ram_if.o_ready == wrapper.uut.rf_ram_if.i_wreq)}
civ::emit [dict create event h_contract name civ_hc_seed_c1_aca03d3a9ea3]
assume -name civ_hc_seed_c1_9e2c394fb6a4 {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || (wrapper.uut.rf_ram_if.o_ready == (wrapper.uut.rf_ram_if.i_wreq | ($past(wrapper.uut.rf_ram_if.i_rreq, 2) & ~$past(wrapper.uut.rf_ram_if.i_rst, 2))))}
civ::emit [dict create event h_contract name civ_hc_seed_c1_9e2c394fb6a4]
assume -name civ_hc_seed_c2_a185660a316c {wrapper.uut.rf_ram_if.i_rst || ($past(wrapper.uut.rf_ram_if.i_rst, 2) == 1'b0) || (wrapper.uut.rf_ram_if.o_ready == wrapper.uut.rf_ram_if.i_wreq)}
civ::emit [dict create event h_contract name civ_hc_seed_c2_a185660a316c]
assume -name civ_hc_seed_c1_bc70886f308c {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || $past(wrapper.uut.rf_ram_if.i_rst, 2) || !($past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 3) && $past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 2)) || (wrapper.uut.rf_ram_if.o_rdata0 == 1'b0)}
civ::emit [dict create event h_contract name civ_hc_seed_c1_bc70886f308c]
assume -name civ_hc_seed_c1_3ebfbcb56bed {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || $past(wrapper.uut.rf_ram_if.i_rst, 2) || !($past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 3) && !$past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 2)) || (wrapper.uut.rf_ram_if.o_rdata1 == (wrapper.uut.rf_ram_if.i_rdata & 2'b01))}
civ::emit [dict create event h_contract name civ_hc_seed_c1_3ebfbcb56bed]
assume -name civ_hc_seed_c1_0d00e9a73f03 {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || $past(wrapper.uut.rf_ram_if.i_rst, 2) || !($past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 3) && !$past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 2) && $past(wrapper.uut.rf_ram_if.i_rreg0 == 6'h0, 2)) || (wrapper.uut.rf_ram_if.o_rdata0 == 1'b0)}
civ::emit [dict create event h_contract name civ_hc_seed_c1_0d00e9a73f03]
assume -name civ_hc_seed_c1_a64975be9c5a {(wrapper.uut.rf_ram_if.i_wreq == 1'b0) || (wrapper.uut.rf_ram_if.o_ready == 1'b1)}
civ::emit [dict create event h_contract name civ_hc_seed_c1_a64975be9c5a]
assume -name civ_hc_seed_c1_90810d986bf2 {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || $past(wrapper.uut.rf_ram_if.i_rst, 2) || $past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 2) || !$past(wrapper.uut.rf_ram_if.i_rreg0 == 6'h0, 2) || !$past(wrapper.uut.rf_ram_if.i_rreg0 == 6'h0, 3) || (wrapper.uut.rf_ram_if.o_rdata0 == 1'b0)}
civ::emit [dict create event h_contract name civ_hc_seed_c1_90810d986bf2]
assume -name civ_hc_seed_c1_5fad2da6c332 {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || $past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 2) || !$past(wrapper.uut.rf_ram_if.i_rreg1 == 6'h0, 1) || !$past(wrapper.uut.rf_ram_if.i_rreg1 == 6'h0, 2) || (wrapper.uut.rf_ram_if.o_rdata1 == 1'b0)}
civ::emit [dict create event h_contract name civ_hc_seed_c1_5fad2da6c332]
assume -name civ_hc_seed_c2_326f455791a9 {wrapper.uut.rf_ram_if.i_rst || $past(wrapper.uut.rf_ram_if.i_rst, 1) || $past(wrapper.uut.rf_ram_if.i_rst, 2) || !($past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 3) && !$past(wrapper.uut.rf_ram_if.i_rst | wrapper.uut.rf_ram_if.i_rreq | wrapper.uut.rf_ram_if.i_wreq, 2) && $past(wrapper.uut.rf_ram_if.i_rreg1 == 6'h0, 1)) || (wrapper.uut.rf_ram_if.o_rdata1 == 1'b0)}
civ::emit [dict create event h_contract name civ_hc_seed_c2_326f455791a9]
assume -name civ_ih_1 {!wrapper.uut.cpu.gen_debug.debug.rvfi_valid || (wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb == 4'd0 && wrapper.uut.cpu.state.o_cnt == 3'd0 && !wrapper.uut.cpu.state.init_done && !wrapper.uut.cpu.state.o_ctrl_jump && wrapper.uut.cpu.state.ibus_cyc)}
civ::emit [dict create event h_imported_helper name civ_ih_1]
assume -name civ_ih_2 {wrapper.uut.i_rst || ((wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb & (wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb - 4'd1)) == 4'd0)}
civ::emit [dict create event h_imported_helper name civ_ih_2]
assume -name civ_ih_3 {wrapper.uut.i_rst || !wrapper.uut.cpu.state.ibus_cyc || (wrapper.uut.cpu.state.gen_cnt_w_eq_1.cnt_lsb == 4'd0 && wrapper.uut.cpu.state.o_cnt == 3'd0 && !wrapper.uut.cpu.state.init_done && !wrapper.uut.cpu.state.o_ctrl_jump)}
civ::emit [dict create event h_imported_helper name civ_ih_3]
assume -name civ_ih_4 {wrapper.uut.i_rst || wrapper.uut.cpu.gen_debug.debug.rvfi_insn == 32'd0 || (wrapper.uut.cpu.decode.opcode == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[6:2] && wrapper.uut.cpu.decode.funct3 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[14:12] && wrapper.uut.cpu.decode.imm30 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[30] && wrapper.uut.cpu.decode.op20 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[20] && wrapper.uut.cpu.decode.op21 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[21] && wrapper.uut.cpu.decode.op22 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[22] && wrapper.uut.cpu.decode.op26 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[26] && wrapper.uut.cpu.immdec.gen_immdec_w_eq_1.imm31 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[31] && (wrapper.uut.cpu.decode.o_immdec_en[0] || wrapper.uut.cpu.immdec.gen_immdec_w_eq_1.imm11_7 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[11:7]) && (wrapper.uut.cpu.decode.o_immdec_en[2] || wrapper.uut.cpu.immdec.gen_immdec_w_eq_1.imm24_20 == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[24:20]) && (wrapper.uut.cpu.decode.o_immdec_en[1] || (wrapper.uut.cpu.immdec.gen_immdec_w_eq_1.imm19_12_20[8:1] == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[19:12] && wrapper.uut.cpu.immdec.gen_immdec_w_eq_1.imm19_12_20[0] == wrapper.uut.cpu.gen_debug.debug.rvfi_insn[20])))}
civ::emit [dict create event h_imported_helper name civ_ih_4]
civ::emit [dict create event h_assumes assumes [get_property_list -include {type assume}]]
set_prove_time_limit 1363s
civ::emit [dict create event proof_policy purpose consumer prove_time_limit [get_prove_time_limit] engine_mode [get_engine_mode]]
proc civ_cf_now {} {return [exec date +%s%3N]}
proc civ_cf_mark {mark args} {
    civ::emit [dict create event cf_mark mark $mark epoch_ms [civ_cf_now] {*}$args]
}
proc civ_cf_determined {args} {
    catch {
        set property [lindex $args 1]
        set record [dict create event cf_determined arguments $args property $property epoch_ms [civ_cf_now]]
        if {[catch {get_property_info $property} info]} {
            dict set record info_error $info
        } else {
            foreach key {status validity_status time engine trace_length} {
                if {[dict exists $info $key]} {dict set record $key [dict get $info $key]}
            }
        }
        civ::emit $record
    }
}
civ_cf_mark prove_start
set civ_reason [prove -property $original_targets -on_determined civ_cf_determined]
civ_cf_mark prove_end result $civ_reason
set civ_interface {wrapper.uut.rf_ram_if.i_rst wrapper.uut.rf_ram_if.i_wreq wrapper.uut.rf_ram_if.i_rreq wrapper.uut.rf_ram_if.o_ready wrapper.uut.rf_ram_if.i_wreg0 wrapper.uut.rf_ram_if.i_wreg1 wrapper.uut.rf_ram_if.i_wen0 wrapper.uut.rf_ram_if.i_wen1 wrapper.uut.rf_ram_if.i_wdata0 wrapper.uut.rf_ram_if.i_wdata1 wrapper.uut.rf_ram_if.i_rreg0 wrapper.uut.rf_ram_if.i_rreg1 wrapper.uut.rf_ram_if.o_rdata0 wrapper.uut.rf_ram_if.o_rdata1 wrapper.uut.rf_ram_if.o_waddr wrapper.uut.rf_ram_if.o_wdata wrapper.uut.rf_ram_if.o_wen wrapper.uut.rf_ram_if.o_raddr wrapper.uut.rf_ram_if.o_ren wrapper.uut.rf_ram_if.i_rdata}
set civ_k 0
foreach civ_t $original_targets {
    civ::record $civ_t abstract_consumer $civ_reason
    set civ_ids {}
    if {[get_property_info -list status $civ_t] eq {cex}} {
        catch {set civ_ids [get_property_info -list trace_id $civ_t]}
    }
    if {[llength $civ_ids] == 1} {
        set civ_vcd civ-trace-$civ_k.vcd
        if {[catch {
            visualize -violation -property $civ_t -trace_id [lindex $civ_ids 0]
            foreach civ_s $civ_interface { visualize -add_sig $civ_s }
            visualize -save -vcd $civ_vcd -force
            civ::emit [dict create event h_trace property $civ_t trace_id [lindex $civ_ids 0] waveform $civ_vcd interface $civ_interface]
        } civ_msg]} {
            civ::emit [dict create event h_trace_error property $civ_t message $civ_msg]
        }
    }
    incr civ_k
}
report -json -file helper-native.json
