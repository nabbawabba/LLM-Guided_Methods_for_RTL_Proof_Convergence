source [file join [file dirname [info script]] fixture.tcl]
contract_setup provider_pair
foreach target {LEFT_MODEL RIGHT_MODEL PAIR FALSE_PAIR} {
    civ::prove provider_pair.$target initialized_provider
}
