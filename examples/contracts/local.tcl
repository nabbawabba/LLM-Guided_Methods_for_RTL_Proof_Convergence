source [file join [file dirname [info script]] fixture.tcl]
contract_setup local_cut
foreach target {P_EQ P_NO_BOTH} {
    set property local_cut.check_targets.$target
    civ::prove $property initialized_local -prefer_shortest
    contract_export_witness $property $target
}
