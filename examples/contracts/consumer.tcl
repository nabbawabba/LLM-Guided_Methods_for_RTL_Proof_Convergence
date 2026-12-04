source [file join [file dirname [info script]] fixture.tcl]
contract_setup local_contracted
civ::prove local_contracted.retained_design.check_targets.P_EQ initialized_conditional_consumer
