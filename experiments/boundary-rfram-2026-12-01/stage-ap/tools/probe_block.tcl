# Stage AP R1 probe (no model). Appended after the stock SST export, before the report line.
foreach civ_inst {wrapper.uut testbench.wrapper.uut} {
    if {[catch {set civ_fl [get_design_info -instance $civ_inst -list flop -silent]} civ_m]} {
        civ::emit [dict create event ap_flop_list instance $civ_inst error $civ_m]
    } else {
        civ::emit [dict create event ap_flop_list instance $civ_inst count [llength $civ_fl]]
        set civ_fh [open "ap-flops-[string map {. _} $civ_inst].txt" w]; puts $civ_fh [join $civ_fl "\n"]; close $civ_fh
    }
}
if {[catch {set civ_rl [get_design_info -instance wrapper.uut -list register -silent]} civ_m]} {
    civ::emit [dict create event ap_reg_list error $civ_m]
} else {
    civ::emit [dict create event ap_reg_list count [llength $civ_rl]]
    set civ_fh [open "ap-registers.txt" w]; puts $civ_fh [join $civ_rl "\n"]; close $civ_fh
}
set civ_flops {}
catch {set civ_flops [get_design_info -instance wrapper.uut -list flop -silent]}
foreach civ_id [get_property_info -list trace_id $target] {
    if {![string is integer -strict $civ_id]} {continue}
    set civ_info [get_trace_info $civ_id]
    if {[dict get $civ_info tag] ne "SST"} {continue}
    # variant F: same trace, stock signals plus every listed flop, default trace optimization
    if {[catch {
        visualize -violation -property $target -trace_id $civ_id
        foreach civ_sig $civ_stock {visualize -add_sig $civ_sig}
        set civ_bad {}
        foreach civ_sig $civ_flops {if {[catch {visualize -add_sig $civ_sig} civ_e]} {lappend civ_bad $civ_sig}}
        visualize -save -vcd ap-flops.vcd -force
        civ::emit [dict create event ap_flops_vcd added [llength $civ_flops] failed [llength $civ_bad] first_failed [lrange $civ_bad 0 9]]
    } civ_msg]} {civ::emit [dict create event ap_flops_vcd_error message $civ_msg]}
    # variant S: set_trace_optimization standard, same trace, stock signals only
    if {[catch {
        set_trace_optimization standard
        visualize -violation -property $target -trace_id $civ_id
        foreach civ_sig $civ_stock {visualize -add_sig $civ_sig}
        visualize -save -vcd ap-standard.vcd -force
        civ::emit [dict create event ap_standard_vcd ok 1]
    } civ_msg]} {civ::emit [dict create event ap_standard_vcd_error message $civ_msg]}
    break
}
