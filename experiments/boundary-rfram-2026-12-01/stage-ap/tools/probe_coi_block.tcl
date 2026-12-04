# Stage AP probe 2 (no model): is debug.pc in the analysis region / cone of influence of this SST trace?
foreach civ_id [get_property_info -list trace_id $target] {
    if {![string is integer -strict $civ_id]} {continue}
    set civ_info [get_trace_info $civ_id]
    if {[dict get $civ_info tag] ne "SST"} {continue}
    if {[catch {
        set_trace_optimization coi
        visualize -violation -property $target -trace_id $civ_id
        foreach civ_sig $civ_stock {visualize -add_sig $civ_sig}
        foreach civ_sig $civ_probe {visualize -add_sig $civ_sig}
        visualize -save -vcd ap-coi.vcd -force
        civ::emit [dict create event ap_coi_vcd ok 1]
    } civ_msg]} {civ::emit [dict create event ap_coi_vcd_error message $civ_msg]}
    if {[catch {
        set_trace_optimization ar
        set_trace_optimization -irrelevant_value_computation true
        visualize -violation -property $target -trace_id $civ_id
        foreach civ_sig $civ_stock {visualize -add_sig $civ_sig}
        foreach civ_sig $civ_probe {visualize -add_sig $civ_sig}
        visualize -save -vcd ap-irrelevant.vcd -force
        civ::emit [dict create event ap_irrelevant_vcd ok 1]
    } civ_msg]} {civ::emit [dict create event ap_irrelevant_vcd_error message $civ_msg]}
    break
}
