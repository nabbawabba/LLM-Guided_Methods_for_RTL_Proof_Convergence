"""Generate cuts/scripts/<case>/*.tcl for the cut experiment. Usage: bash cuts/run_cuts.sh"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMALL = HERE.parent
LIMIT = "${::env(CUT_LIMIT)}s"
HELPER_LIMIT = "60s"


def opus_helpers(case, draw):
    for line in open(HERE / "opus_bh_results.jsonl"):
        r = json.loads(line)
        if r["case"] == case and r["draw"] == draw:
            return [(h["id"], h["expression"]) for h in r["helpers"] if h["verdict"] in ("proven", "inconclusive")]
    raise KeyError((case, draw))


def oracle(case):
    return json.loads((SMALL / "flows/fixtures" / f"{case}.json").read_text())["candidates"][0]["expression"]


AW = 6
SYNC = {
    "case": "sync_fifo_data_AW6", "top": "sf_top", "target": "P_data", "opus_draw": 1,
    "ctrl_cut": ["u_wr.wptr", "u_wr.full", "u_wr.wen", "u_rd.rptr", "u_rd.empty", "u_rd.ren"],
    "ctrl_contracts": {
        "u_wr": [
            ("c_wr_full", "u_wr.full == ((u_wr.wptr[6] != u_wr.rptr[6]) && (u_wr.wptr[5:0] == u_wr.rptr[5:0]))"),
            ("c_wr_wen", "u_wr.wen == (u_wr.push && !u_wr.full)"),
            ("c_wr_rst", "$past(u_wr.rst) |-> (u_wr.wptr == 7'd0)"),
            ("c_wr_next", "!$past(u_wr.rst) |-> (u_wr.wptr == 7'($past(u_wr.wptr) + 7'($past(u_wr.wen))))"),
        ],
        "u_rd": [
            ("c_rd_empty", "u_rd.empty == (u_rd.wptr == u_rd.rptr)"),
            ("c_rd_ren", "u_rd.ren == (u_rd.pop && !u_rd.empty)"),
            ("c_rd_rst", "$past(u_rd.rst) |-> (u_rd.rptr == 7'd0)"),
            ("c_rd_next", "!$past(u_rd.rst) |-> (u_rd.rptr == 7'($past(u_rd.rptr) + 7'($past(u_rd.ren))))"),
        ],
    },
    "mem_cut": ["u_mem.rdata"],
    "mem_contracts": {
        "u_mem": [
            ("c_mem_fwd", "($past(u_mem.wen) && (u_mem.raddr == $past(u_mem.waddr))) |-> (u_mem.rdata == $past(u_mem.wdata))"),
            ("c_mem_hold", "((u_mem.raddr == $past(u_mem.raddr)) && !($past(u_mem.wen) && ($past(u_mem.waddr) == u_mem.raddr))) |-> (u_mem.rdata == $past(u_mem.rdata))"),
        ],
    },
    "modules": {"u_wr": ("sf_wr", {"AW": AW}), "u_rd": ("sf_rd", {"AW": AW}), "u_mem": ("sf_mem", {"AW": AW, "W": 8})},
}
CREDIT = {
    "case": "credit_fifo_order_DEPTH64_LAT4", "top": "credit_top", "target": "P_order", "opus_draw": 3,
    "ctrl_cut": ["u_src.valid", "u_src.data", "u_ret.credit_ret"],
    "ctrl_contracts": {
        "u_src": [
            ("c_src_want", "u_src.valid |-> u_src.want"),
            ("c_src_rst", "$past(u_src.rst) |-> (u_src.data == 8'd0)"),
            ("c_src_next", "!$past(u_src.rst) |-> (u_src.data == 8'($past(u_src.data) + 8'($past(u_src.valid))))"),
        ],
        "u_ret": [
            ("c_ret_rst", "($past(u_ret.rst,1) || $past(u_ret.rst,2) || $past(u_ret.rst,3) || $past(u_ret.rst,4)) |-> !u_ret.credit_ret"),
            ("c_ret_lat", "($past(u_ret.rst,1) || $past(u_ret.rst,2) || $past(u_ret.rst,3) || $past(u_ret.rst,4)) || (u_ret.credit_ret == $past(u_ret.pop,4))"),
        ],
    },
    "mem_cut": ["u_fifo.out_valid", "u_fifo.out_data", "u_fifo.pop"],
    "mem_contracts": {
        "u_fifo": [
            ("c_fifo_pop", "u_fifo.pop == (u_fifo.out_valid && u_fifo.out_ready)"),
            ("c_fifo_empty_rst", "$past(u_fifo.rst) |-> !u_fifo.out_valid"),
        ],
    },
    "modules": {"u_src": ("credit_src", {"DEPTH": 64, "W": 8}), "u_ret": ("credit_ret_pipe", {"LAT": 4}),
                "u_fifo": ("credit_fifo", {"DEPTH": 64, "W": 8})},
}


def header(case, top, params="", reset="rst"):
    return [
        "source [file join $::env(CALIB_DIR) calib.tcl]",
        f"set design [file normalize [file join $::env(CUTS_DIR) .. flows cases {case} design.sv]]",
        "set calib::engine_jobs $::env(CALIB_JOBS)",
        f"calib::setup $design {top} {{{params}}} clk {{{reset}}}",
    ]


def local(expression, instance):
    """A contract written over u_x.port, as seen from the module itself."""
    return expression.replace(instance + ".", "")


def consumer(spec, cut, contracts, helpers=(), helper_limit=LIMIT):
    lines = header(spec["case"], spec["top"]) + [f"set target [calib::find {spec['target']}]"]
    lines += [f"stopat {net}" for net in cut]
    for group in contracts.values():
        for name, expression in group:
            lines.append(f"assume -name {name} {{{expression}}}")
    lines.append('catch {calib::emit [dict create event cut assumes [get_property_list -include {type assume}]]}')
    for name, expression in helpers:
        lines += [
            f"assert -name {name} {{{expression}}}",
            f"set r [calib::prove helper_{name} {name} {helper_limit}]",
            f"if {{[dict exists $r status] && [dict get $r status] eq \"proven\"}} {{assert -set_helper {name}}}",
        ]
    lines.append(f"calib::prove target $target {LIMIT}")
    return "\n".join(lines) + "\n"


def full(spec, helpers):
    lines = header(spec["case"], spec["top"]) + [f"set target [calib::find {spec['target']}]"]
    for name, expression in helpers:
        lines += [
            f"assert -name {name} {{{expression}}}",
            f"set r [calib::prove helper_{name} {name} {HELPER_LIMIT}]",
            f"if {{[dict exists $r status] && [dict get $r status] eq \"proven\"}} {{assert -set_helper {name}}}",
        ]
    lines.append(f"calib::prove target $target {LIMIT}")
    return "\n".join(lines) + "\n"


def provider(spec, instance, contracts):
    module, params = spec["modules"][instance]
    plist = " ".join(f"{k} {v}" for k, v in params.items())
    # sf_mem has no reset port: every memory word starts free, as in the connected design.
    lines = header(spec["case"], module, plist, "none" if module == "sf_mem" else "rst")
    for name, expression in contracts:
        lines += [f"assert -name {name} {{{local(expression, instance)}}}",
                  f"calib::prove provider_{name} {name} {LIMIT}"]
    return "\n".join(lines) + "\n"


def main():
    out = HERE / "scripts"
    for spec in (SYNC, CREDIT):
        d = out / spec["case"]
        d.mkdir(parents=True, exist_ok=True)
        for group in (spec["ctrl_contracts"], spec["mem_contracts"]):
            for instance, contracts in group.items():
                (d / f"prov_{instance}.tcl").write_text(provider(spec, instance, contracts))
        (d / "bc_ctrl.tcl").write_text(consumer(spec, spec["ctrl_cut"], spec["ctrl_contracts"]))
        (d / "bc_mem.tcl").write_text(consumer(spec, spec["mem_cut"], spec["mem_contracts"]))
        (d / "m_oracle.tcl").write_text(consumer(spec, spec["ctrl_cut"], spec["ctrl_contracts"],
                                                 [("h_oracle", oracle(spec["case"]))]))
        helpers = opus_helpers(spec["case"], spec["opus_draw"])
        (d / "m_opus.tcl").write_text(consumer(spec, spec["ctrl_cut"], spec["ctrl_contracts"], helpers, HELPER_LIMIT))
        (d / "full_opus.tcl").write_text(full(spec, helpers))
    print("wrote", sorted(str(p.relative_to(HERE)) for p in out.rglob("*.tcl")))


if __name__ == "__main__":
    main()
