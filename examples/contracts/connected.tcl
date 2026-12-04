source [file join [file dirname [info script]] fixture.tcl]
contract_setup connected
civ::prove connected.check_targets.P_EQ initialized_original
