"""Generate calibration/scripts/<bench>/*.tcl. See calibration/README.md."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

SIZES = {
    "credit_fifo": [{"DEPTH": 4, "LAT": 2}, {"DEPTH": 16, "LAT": 2}, {"DEPTH": 64, "LAT": 4}, {"DEPTH": 256, "LAT": 8}],
    "sync_fifo": [{"AW": 2}, {"AW": 4}, {"AW": 6}, {"AW": 8}],
    "rr_arbiter": [{"N": 3, "IW": 2}, {"N": 4, "IW": 2}, {"N": 8, "IW": 3}, {"N": 16, "IW": 4}],
    "ibex_prefetch": [{}],
    "credit_fifo_order": [{"DEPTH": 4, "LAT": 2}, {"DEPTH": 16, "LAT": 2}, {"DEPTH": 64, "LAT": 4}, {"DEPTH": 256, "LAT": 8}],
    "sync_fifo_data": [{"AW": 2}, {"AW": 4}, {"AW": 6}, {"AW": 8}],
}
DEFAULT = {"credit_fifo": 1, "sync_fifo": 1, "rr_arbiter": 1, "ibex_prefetch": 0,
           "credit_fifo_order": 1, "sync_fifo_data": 1}


def helper(bench, p):
    if bench == "credit_fifo":
        return [f"u_src.credits + u_fifo.count + $countones(u_ret.pipe) == {p['DEPTH']}"]
    if bench == "sync_fifo":
        w = p["AW"] + 1   # keep the pointer difference at pointer width: a bare literal widens it to 32 bits
        return [f"(occ == {{1'b0, {w}'(wptr - rptr)}}) && ({w}'(wptr - rptr) <= {w}'d{2 ** p['AW']})"]
    if bench == "credit_fifo_order":
        d = p["DEPTH"]
        aw, cw = max(1, (d - 1).bit_length()), d.bit_length()
        parts = [
            f"(u_src.credits + u_fifo.count + $countones(u_ret.pipe) == {d})",
            f"({aw}'(u_fifo.wptr - u_fifo.rptr) == {aw}'(u_fifo.count))",
            "(8'(u_src.seq - expect_q) == 8'(u_fifo.count))",
        ] + [f"(({cw}'({aw}'({i} - u_fifo.rptr)) >= u_fifo.count) || "
             f"(u_fifo.mem[{i}] == 8'(expect_q + 8'({aw}'({i} - u_fifo.rptr)))))" for i in range(d)]
        return [" && ".join(parts)]
    if bench == "sync_fifo_data":
        aw = p["AW"]
        w = aw + 1
        return [f"(occ == {{1'b0, {w}'(wptr - rptr)}}) && ({w}'(wptr - rptr) <= {w}'d{2 ** aw}) && "
                f"(!tracking || (({{1'b0, ahead}} < occ) && (u_mem.mem[{aw}'(rptr + ahead)] == tdata)))"]
    if bench == "rr_arbiter":
        return [" && ".join(f"(!busy[{i}] || (u_arb.locked && u_arb.owner == {i}))" for i in range(p["N"]))]
    if bench == "ibex_prefetch":
        vq, out, disc = "u_pf.fifo_i.valid_q", "u_pf.rdata_outstanding_q", "u_pf.branch_discard_q"
        vrq, drq = "u_pf.valid_req_q", "u_pf.discard_req_q"
        live = f"$countones({out} & ~{disc})"
        parts = [
            f"({vq} == 3'b000 || {vq} == 3'b001 || {vq} == 3'b011 || {vq} == 3'b111)",
            f"({out} == 2'b00 || {out} == 2'b01 || {out} == 2'b11)",
            f"(({disc} & ~{out}) == 2'b00)",
            f"(pending == $countones({out}))",
            f"($countones({vq}) + {live} <= 3)",
            f"(!({vrq} && !{drq}) || ($countones({vq}) + {live} <= 2))",
            f"(!{vrq} || !{out}[1])",
        ]
        return [" && ".join(parts)]
    raise KeyError(bench)


def tag(p):
    return "_".join(f"{k}{v}" for k, v in p.items()) or "default"


def header(bench, case, params):
    plist = " ".join(f"{k} {v}" for k, v in params.items())
    return [
        # [info script] is empty in jg -batch.
        "source [file join $::env(CALIB_DIR) calib.tcl]",
        f"set design [file normalize [file join $::env(CALIB_DIR) .. {bench} design.sv]]",
        "set limit $::env(CALIB_LIMIT)s" ,
        "set calib::engine_jobs $::env(CALIB_JOBS)",
        f"calib::setup $design {case['top']} {{{plist}}} {case['clock']} {{{case['reset']}}}",
        f"set target [calib::find {case['target']}]",
    ]


def main():
    out = HERE / "scripts"
    for bench, sizes in SIZES.items():
        case = json.loads((ROOT / bench / "case.json").read_text())
        cuts = json.loads((ROOT / bench / "cuts.json").read_text())["cut_candidates"]
        d = out / bench
        d.mkdir(parents=True, exist_ok=True)
        for p in sizes:
            t = tag(p)
            (d / f"b0_{t}.tcl").write_text("\n".join(header(bench, case, p) + [
                f"calib::prove b0_{t} $target $limit", "exit", ""]))
            # Same order as helper_flow: prove helpers, register, prove target.
            lines = header(bench, case, p) + ["set_proven_directive true", "set selected {}"]
            for i, expr in enumerate(helper(bench, p)):
                lines += [
                    f"assert -name H{i} {{{expr}}}",
                    f"set h [calib::find H{i}]",
                    f"set ev [calib::prove h_{t}_H{i} $h $limit]",
                    "if {[dict get $ev raw_reason] eq \"proven\"} {assert -set_helper $h; lappend selected $h}",
                ]
            lines += [
                "calib::emit [dict create event selected_helpers helpers $selected]",
                "set reason [::prove -property [list $target {*}$selected] -time_limit $limit]",
                "set info [get_property_info $target]",
                f"set ev [dict create event result label h_{t}_target property $target raw_reason $reason "
                "helpers_used [llength $selected]]",
                "foreach key {status time engine} {if {[dict exists $info $key]} {dict set ev $key [dict get $info $key]}}",
                "calib::emit $ev",
                "exit", "",
            ]
            (d / f"h_{t}.tcl").write_text("\n".join(lines))
        p = sizes[DEFAULT[bench]]
        for inst in cuts:
            name = inst.replace("[", "").replace("]", "").replace(".", "_")
            (d / f"cut_{name}.tcl").write_text("\n".join(header(bench, case, p) + [
                f"stopat {{{inst}}}",
                f"calib::emit [dict create event cut instance {{{inst}}} stopats [stopat -list -silent]]",
                f"calib::prove cut_{name} $target $limit", "exit", ""]))
        if cuts:
            (d / "inventory.tcl").write_text("\n".join(header(bench, case, p)[:-1] + [
                f"calib::inventory {{{inst}}}" for inst in cuts] + ["exit", ""]))
    print(f"wrote scripts under {out}")


if __name__ == "__main__":
    main()
