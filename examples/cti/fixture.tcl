# Isolated capability fixture. The runner assigns a fresh work directory.
set source_dir [file dirname [file normalize [info script]]]
set top cti_fixture
set target $top.P
set helper $top.H
set false_helper $top.BAD

# Preserve query outputs before a subsequent query can change property status.
proc snapshot {label property kind termination} {
    civ::record $property $kind $termination
    report -json -file "$label.json"
    civ::emit [dict create event cti_snapshot label $label property $property \
        query_kind $kind report "$label.json"]
}

proc export_traces {label property expected_tag} {
    set ids {}
    foreach id [get_property_info -list trace_id $property] {
        if {![string is integer -strict $id]} {continue}
        set info [get_trace_info $id]
        if {[dict get $info tag] ne $expected_tag} {
            continue
        }
        visualize -violation -property $property -trace_id $id
        visualize -save -vcd "$label-$id.vcd" -force
        civ::emit [dict create event cti_trace label $label property $property \
            trace_id $id length [dict get $info length] metadata $info tag $expected_tag \
            waveform "$label-$id.vcd"]
        lappend ids $id
    }
    return $ids
}

proc load_fixture {rtl top} {
    clear -all
    analyze -sv $rtl
    elaborate -top $top
    clock clk
    reset -expression rst
    set_proven_directive true
    civ::limits
    civ::emit [dict create event cti_context rtl $rtl top $top task <embedded> \
        clock clk reset rst assumptions {}]
}

set rtl [file join $source_dir cti_fixture.sv]
load_fixture $rtl $top

foreach n {2 4} {
    set label "sst-$n"
    civ::emit [dict create event cti_request property $target requested_min_length $n \
        prefix_helpers {} time_limit 5s]
    set result [prove -property $target -force -sst $n -time_limit 5s -max_jobs 1]
    snapshot $label $target sst $result
    set prior_ids [export_traces $label $target SST]
    if {[llength $prior_ids] == 0} {
        error "Fixture did not produce an SST-tagged trace for requested length $n"
    }
}

proc check_prior_traces {phase property ids} {
    foreach id $ids {
        set diagnostics [sst -check -property $property -trace_id $id]
        civ::emit [dict create event cti_block_check phase $phase property $property \
            trace_id $id diagnostics $diagnostics]
    }
}

check_prior_traces before_registration $target $prior_ids

set result [prove -property $helper -time_limit 5s -max_jobs 1]
snapshot helper-valid $helper initialized_proof $result
set result [prove -property $false_helper -time_limit 5s -max_jobs 1]
snapshot helper-false $false_helper initialized_proof $result
export_traces helper-false $false_helper {}

if {[get_property_info -list status $helper] ne "proven"} {
    error "Independent proof did not establish $helper"
}
if {[get_property_info -list status $false_helper] ne "cex"} {
    error "Fixture did not refute $false_helper with an initialized CEX"
}

# Track whether marking the already-proven assertion as a helper preserves its proof.
assert -set_helper $helper
if {[get_property_info -list status $helper] ne "proven"} {
    error "Registering $helper invalidated its independent proof"
}

check_prior_traces after_registration $target $prior_ids

# Select the exact already-proven support explicitly.
civ::emit [dict create event cti_support property $target helper $helper \
    validation_report helper-valid.json]
set result [prove -property [list $target $helper] -time_limit 5s -max_jobs 1]
snapshot reprove $target initialized_with_validated_helper $result
if {[get_property_info -list status $target] ne "proven"} {
    error "Fixture proof of $target with validated helper did not close"
}

# Rebuild to clear all SST flags, traces, and proven properties.
load_fixture $rtl $top
set result [prove -property $target -time_limit 5s -max_jobs 1]
snapshot original-proof $target initialized_proof $result
if {[get_property_info -list status $target] ne "proven"} {
    error "Fixture proof of $target without helpers did not close"
}
