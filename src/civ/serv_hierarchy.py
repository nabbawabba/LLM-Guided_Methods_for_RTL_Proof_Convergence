"""Hierarchy-only SERV pilot: one whole existing instance is the provider.

Pure data and checks, no native call. `serv_hierarchy_native` renders and runs
the Jasper phases from these definitions.

Boundary semantics. The consumer is the original connected `testbench` with
the original 2P/5E, clock and `serv.init`, with one `stopat` per output port of
the selected instance (a port-cut implementation of a whole-instance output
boundary; no instance-level stopat or blackbox is used). All other RTL, every
parent wire, the checker and the shared inputs stay connected; the selected
instance itself stays elaborated, but nothing it drives is observable. A stopat
at the driver keeps fan-out shared: each cut net carries one free value per
cycle that all of its readers see. Every original trace is matched by a consumer
trace whose free cut values equal the original outputs, so a consumer proof of
an original target is a proof of it, and a consumer counterexample is unresolved
until one connected replay decides it. This counts as a whole-module boundary
only when the native cut inventory covers every output (`check_cut`).

Provider. The selected module elaborated as its own top from the same analyzed
design.sv and defines, effective parameters equal to the module defaults (or, for
a module whose defaults differ from the connected instance, the table's explicit
`top_parameters`; both readbacks must equal the table either way), its own clock, the empty `reset -init_state` file (every register X) and free inputs.
A single-cycle contract C over the instance's ports proved there with no
assumption holds at every cycle of every connected trace, provided the connected
instance is the same module with the same parameters and its clock is the
consumer clock: (a) every connected input sequence is a local input sequence and
(b) every connected initial state is among "all X". (b) needs no connected
measurement; the consumer still records the connected X-map as evidence
(`equal_all_free` / `local_superset`). Neither result says the decoder's
in-context behaviour is preserved, and whether the local reachable set is
strictly larger is not measured. Module identity, parameters and clock mapping
are checked natively before a contract import may count (native module).
"""

from dataclasses import dataclass
import re

from .generation import (CAPTURE_SHAPE, HIST_SHAPE, HOLD_SHAPE, PREV_SHAPE, capture_v1_shape, hist_v1_shape,
                         hold_v1_shape, prev_v1_shape)
from .serv_helper import ASSUMPTIONS, TARGETS

TOP = "testbench"
CONSUMER_CLOCK = "clock"

# Which original target may DRIVE learning (a global or consumer-local SST/CTI helper batch, a replayed
# abstract CEX for a contract round). Default: RD before PC. A hierarchy job may pin exactly one with the
# optional job.json field DRIVING_PROPERTY (serv_hierarchy_native start --driving-property rd|pc); absent, every
# job, script and request is unchanged. Selection only: every consumer, replay, retry and final still checks
# both original targets, and a Q=H goal keeps its own separate goal.
DRIVING_ORDER = ("rd", "pc")
DRIVING_PROPERTY = "driving_property"
# Optional job.json field (start --local-helper-objective NAME): the existing serv_helper_request helper
# objective carried by every consumer-local (M1) H bundle of this job; absent, every bundle is unchanged.
LOCAL_HELPER_OBJECTIVE = "local_helper_objective"

# The 19 elaborated instances of the instruction configuration: 15 DUT RTL
# instances plus testbench, checker, spec model and wrapper. Source-derived; the
# native inventory is compared against it by path suffix as a recorded diagnostic
# (not an enforced completeness gate; see check_hierarchy).
HIERARCHY = (
    "checker_inst", "checker_inst.insn_spec", "wrapper", "wrapper.uut",
    "wrapper.uut.rf_ram_if", "wrapper.uut.rf_ram", "wrapper.uut.cpu",
    "wrapper.uut.cpu.state", "wrapper.uut.cpu.decode", "wrapper.uut.cpu.immdec",
    "wrapper.uut.cpu.bufreg", "wrapper.uut.cpu.bufreg2", "wrapper.uut.cpu.ctrl",
    "wrapper.uut.cpu.alu", "wrapper.uut.cpu.rf_if", "wrapper.uut.cpu.mem_if",
    "wrapper.uut.cpu.gen_csr.csr", "wrapper.uut.cpu.gen_debug.debug",
)

# The original assertion guards with `rvformal_addr_valid` / `rvformal_addr_eq`
# reduced by the pinned header's default RISCV_FORMAL_VALIDADDR(addr)=1. The
# native module checks that pin before using either predicate.
_GUARD = ("!reset && check && checker_inst.spec_valid "
          "&& !checker_inst.mem_access_fault && !checker_inst.spec_trap")
VIOLATIONS = {
    "rd": f"{_GUARD} && (checker_inst.spec_rd_wdata != rvfi_rd_wdata)",
    "pc": f"{_GUARD} && (checker_inst.spec_pc_wdata != rvfi_pc_wdata)",
}


class Refused(ValueError):
    """A check refused to continue."""


def driving_order(record):
    """The original targets that may drive learning, in order, for a job record (or a record carrying its pin).

    Absent pin: DRIVING_ORDER. Pinned: exactly that one target. When it has no eligible witness the learning
    branch is unavailable; the other target is never borrowed.
    """
    pin = (record or {}).get(DRIVING_PROPERTY)
    if pin is None:
        return DRIVING_ORDER
    if pin not in DRIVING_ORDER:
        raise Refused(f"{DRIVING_PROPERTY} must be one of {DRIVING_ORDER}, not {pin!r}")
    return (pin,)


# Q=H goal: one plain optional record {kind, name, property, expression, violation,
# helper_key, binding}; absent means the original RD/PC goals, unchanged. The expression
# is a global helper's exact bytes in this same testbench namespace (no rebinding).
GOAL_TASK = "<embedded>"
HELPER_ID = re.compile(r"h_[A-Za-z0-9_]{1,40}")


def goal_property(goal):
    """The native name of a goal's Q assertion."""
    return f"{GOAL_TASK}::{goal['property']}"


def goal_names(goal):
    """The two accepted readback forms of a Q assertion name (as for the replay cover)."""
    return (goal["property"], goal_property(goal))


def goal_scope(names, boundary):
    """A Q=H goal may read anything except the cut instance's private body (its non-clock ports pass).

    The private body is not observable in the abstract consumer, so such an H stays on the
    global route; no shadow state is added for it.
    """
    ports = {f"{boundary.instance}.{p.name}" for p in boundary.ports if p.name != boundary.clock}
    private = sorted(n for n in names if (n == boundary.instance or n.startswith(boundary.instance + "."))
                     and n not in ports)
    if private:
        raise Refused(f"unresolved_h_scope: {private} are private to the cut instance {boundary.instance}")
    return sorted(names)


@dataclass(frozen=True)
class Port:
    name: str
    width: int
    direction: str
    parent_net: str          # the serv_top-scope connection, from the pinned instantiation
    readers: tuple = ()      # source-derived readers of an output, documentation only
    lsb: int = 0             # declared low index (decode.i_wb_rdt is [31:2])


@dataclass(frozen=True)
class Boundary:
    key: str
    instance: str            # top-relative path in the connected model
    module: str
    source_file: str
    parameters: tuple        # (name, value) as the accepted local readback reports them
    clock: str
    ports: tuple
    state: tuple             # (register, width, declared_as_vector)
    note: str
    constant_outputs: tuple = ()  # source-level constants under the effective parameters
    parent_file: str = "serv_top.v"   # pinned file holding the instantiation
    memories: tuple = ()     # (array, word width, first index, last index) of `reg [..] m [a:b];`
    # (name, value) given to the provider's `elaborate -top`; only for a module whose defaults
    # differ from the connected instance. Both readbacks must still equal `parameters`.
    top_parameters: tuple = ()
    # Parameter names the connected `module_name` readback suffix lists; None means every
    # table parameter (the decode/ALU rule). The full parameter readback is checked separately.
    readback_parameters: tuple = None
    # Opt-in (rf_ram_if only; empty/default for every earlier boundary, so their records are unchanged):
    # (name, value) of module-local `localparam`s used only to evaluate declared widths in the source check,
    # never read back or given to a tool.
    width_terms: tuple = ()
    # (register, generate block) declared only inside a generate branch that the table's parameters do not
    # elaborate; left out of the source state comparison. The connected init readback (init_relation, which
    # must list exactly the table's state bits) checks the claim natively.
    unelaborated_state: tuple = ()
    # Where a contract's provider obligation is proved: "module" (default: the module as its own top, all
    # state X, free inputs) or "behind_cut": the consumer's own testbench and environment with every output
    # of `behind_cut_cut` stopped (nothing assumed about them) and the boundary instance left connected to
    # what lies behind it. See serv_hierarchy_native.provider_script.
    provider_scope: str = "module"
    behind_cut_cut: str = ""

    @property
    def outputs(self):
        return tuple(p for p in self.ports if p.direction == "output")

    @property
    def inputs(self):
        return tuple(p for p in self.ports if p.direction == "input")

    @property
    def output_bits(self):
        return sum(p.width for p in self.outputs)

    @property
    def memory_bits(self):
        return sum(width * (abs(last - first) + 1) for _, width, first, last in self.memories)

    @property
    def state_bits(self):
        return sum(width for _, width, _ in self.state) + self.memory_bits

    def port(self, name):
        for port in self.ports:
            if port.name == name:
                return port
        raise KeyError(name)


def _o(name, width, net, *readers):
    return Port(name, width, "output", net, readers)


def _i(name, width, net, lsb=0):
    return Port(name, width, "input", net, (), lsb)


DECODE = Boundary(
    key="decode", instance="wrapper.uut.cpu.decode", module="serv_decode",
    source_file="serv_decode.v",
    parameters=(("MDU", "1'b0"), ("PRE_REGISTER", "1'b1")),
    clock="clk",
    ports=(
        _i("clk", 1, "clk"), _i("i_wb_rdt", 30, "i_wb_rdt[31:2]", lsb=2), _i("i_wb_en", 1, "wb_ibus_ack"),
        _o("o_sh_right", 1, "sh_right", "state", "bufreg", "bufreg2"),
        _o("o_bne_or_bge", 1, "bne_or_bge", "state"),
        _o("o_cond_branch", 1, "cond_branch", "state"),
        _o("o_e_op", 1, "e_op", "state", "csr"),
        _o("o_ebreak", 1, "ebreak", "csr"),
        _o("o_branch_op", 1, "branch_op", "state"),
        _o("o_shift_op", 1, "shift_op", "state", "bufreg", "bufreg2"),
        _o("o_rd_op", 1, "rd_op", "state"),
        _o("o_two_stage_op", 1, "two_stage_op", "state", "debug"),
        _o("o_dbus_en", 1, "dbus_en", "state"),
        _o("o_mdu_op", 1, "mdu_op", "state", "bufreg", "mem_if"),
        _o("o_ext_funct3", 3, "o_ext_funct3", "serv_top output, unconnected at wrapper"),
        _o("o_bufreg_rs1_en", 1, "bufreg_rs1_en", "bufreg"),
        _o("o_bufreg_imm_en", 1, "bufreg_imm_en", "bufreg"),
        _o("o_bufreg_clr_lsb", 1, "bufreg_clr_lsb", "bufreg"),
        _o("o_bufreg_sh_signed", 1, "bufreg_sh_signed", "bufreg"),
        _o("o_ctrl_jal_or_jalr", 1, "jal_or_jalr", "ctrl"),
        _o("o_ctrl_utype", 1, "utype", "ctrl"),
        _o("o_ctrl_pc_rel", 1, "pc_rel", "ctrl"),
        _o("o_ctrl_mret", 1, "mret", "ctrl", "rf_if", "csr"),
        _o("o_alu_sub", 1, "alu_sub", "alu"),
        _o("o_alu_bool_op", 2, "alu_bool_op", "alu"),
        _o("o_alu_cmp_eq", 1, "alu_cmp_eq", "alu"),
        _o("o_alu_cmp_sig", 1, "alu_cmp_sig", "alu"),
        _o("o_alu_rd_sel", 3, "alu_rd_sel", "alu", "state"),
        _o("o_mem_signed", 1, "mem_signed", "mem_if"),
        _o("o_mem_word", 1, "mem_word", "mem_if"),
        _o("o_mem_half", 1, "mem_half", "mem_if"),
        _o("o_mem_cmd", 1, "o_dbus_we", "serv_top output dbus_we", "csr", "debug"),
        _o("o_csr_en", 1, "csr_en", "rf_if", "debug"),
        _o("o_csr_addr", 2, "csr_addr", "rf_if", "debug"),
        _o("o_csr_mstatus_en", 1, "csr_mstatus_en", "csr", "debug"),
        _o("o_csr_mie_en", 1, "csr_mie_en", "csr", "debug"),
        _o("o_csr_mcause_en", 1, "csr_mcause_en", "csr", "debug"),
        _o("o_csr_source", 2, "csr_source", "csr"),
        _o("o_csr_d_sel", 1, "csr_d_sel", "csr"),
        _o("o_csr_imm_en", 1, "csr_imm_en", "immdec"),
        _o("o_mtval_pc", 1, "mtval_pc", "rf_if", "csr"),
        _o("o_immdec_ctrl", 4, "immdec_ctrl", "immdec"),
        _o("o_immdec_en", 4, "immdec_en", "immdec", "debug"),
        _o("o_op_b_source", 1, "op_b_sel", "bufreg2"),
        _o("o_rd_mem_en", 1, "rd_mem_en", "rf_if"),
        _o("o_rd_csr_en", 1, "rd_csr_en", "rf_if"),
        _o("o_rd_alu_en", 1, "rd_alu_en", "state", "rf_if"),
    ),
    state=(("opcode", 5, True), ("funct3", 3, True), ("op20", 1, False), ("op21", 1, False),
           ("op22", 1, False), ("op26", 1, False), ("imm25", 1, False), ("imm30", 1, False)),
    note="selected boundary: no sibling output feeds a decode input (all three inputs "
         "alias testbench primary inputs); 14 state bits; 44 outputs / 57 bits freed",
    # serv_decode.v:83 co_mdu_op = MDU & ...; MDU = 0. Cut like every other output.
    constant_outputs=("o_mdu_op",),
)

# Recorded alternative. Selectable, not the pilot boundary.
ALU = Boundary(
    key="alu", instance="wrapper.uut.cpu.alu", module="serv_alu", source_file="serv_alu.v",
    parameters=(("B", "0"), ("W", "1")), clock="clk",
    ports=(
        _i("clk", 1, "clk"), _i("i_en", 1, "cnt_en"), _i("i_cnt0", 1, "cnt0"),
        _i("i_sub", 1, "alu_sub"), _i("i_bool_op", 2, "alu_bool_op"),
        _i("i_cmp_eq", 1, "alu_cmp_eq"), _i("i_cmp_sig", 1, "alu_cmp_sig"),
        _i("i_rd_sel", 3, "alu_rd_sel"), _i("i_rs1", 1, "rs1"), _i("i_op_b", 1, "op_b"),
        _i("i_buf", 1, "bufreg_q"),
        _o("o_cmp", 1, "alu_cmp", "state"), _o("o_rd", 1, "alu_rd", "rf_if"),
    ),
    state=(("add_cy_r", 1, True), ("cmp_r", 1, False)),
    note="alternative only: 2 output bits, but all 13 non-clock input bits are produced "
         "by siblings (state, decode, rf_if, bufreg, bufreg2) and o_cmp feeds state, which "
         "drives i_en; combinational conditional relations exist, while guarantees about "
         "serial results may depend on carry/compare history (not analysed further)",
)

# Recorded alternative: the register-file RAM, a sibling of the CPU in serv_rf_top. Selectable,
# not the pilot boundary. Cutting o_rdata separates the 1,152 RAM bits from the CPU datapath; the
# RAM's own inputs stay connected. A single-cycle C over these ports cannot state read-after-write
# (one-cycle read latency through `rdata`, history in `memory`), so a Q=H consumer here is an
# abstraction with no or trivial contract, not a contract decomposition.
RF_RAM = Boundary(
    key="rf_ram", instance="wrapper.uut.rf_ram", module="serv_rf_ram", source_file="serv_rf_ram.v",
    parent_file="serv_rf_top.v",
    # Native readback of the connected instance (inventory run 20261118T182901Z rd-rf-boundary):
    # parameter list `csr_regs 4 depth 576 width 2`, module_name `serv_rf_ram:(width=2)`.
    parameters=(("width", "2"), ("csr_regs", "4"), ("depth", "576")), clock="i_clk",
    ports=(
        _i("i_clk", 1, "clk"), _i("i_waddr", 10, "waddr"), _i("i_wdata", 2, "wdata"),
        _i("i_wen", 1, "wen"), _i("i_raddr", 10, "raddr"), _i("i_ren", 1, "ren"),
        _o("o_rdata", 2, "rdata", "rf_ram_if"),
    ),
    state=(("rdata", 2, True), ("regzero", 1, False)),
    memories=(("memory", 2, 0, 575),),
    note="alternative only: 1 output port / 2 bits (o_rdata, registered read, gated to 0 for x0); "
         "all 24 non-clock input bits are produced by the sibling rf_ram_if; state is the "
         "576x2 memory plus rdata and regzero (1,155 bits)",
    # serv_rf_ram defaults width=0 (depth divides by it), so the provider sets the instance's own
    # overrides `#(.width (RF_WIDTH), .csr_regs (CSR_REGS))` with their connected values.
    top_parameters=(("width", "2"), ("csr_regs", "4")),
    readback_parameters=("width",),
)

# Opt-in (Stage V): the register-file interface, the CPU's direct neighbour on the register-file side.
# Cutting all 8 outputs (27 bits) removes rf_ram_if and, through it, rf_ram from every cone of the CPU.
# Its contracts need port history (ready two cycles after a read request; serial data 2-3 cycles after the
# address), so this boundary is meant for hist_v1, and its data laws hold only together with the RAM behind
# it, so its provider scope is "behind_cut": the connected testbench with all outputs of wrapper.uut.cpu cut.
RF_RAM_IF = Boundary(
    key="rf_ram_if", instance="wrapper.uut.rf_ram_if", module="serv_rf_ram_if",
    source_file="serv_rf_ram_if.v", parent_file="serv_rf_top.v",
    # Native readback of the connected instance (stage-r r0 consumer runs): parameter list
    # `B 0 W 1 aw 10 csr_regs 4 l2w 1 raw 6 reset_strategy "MINI" width 2`, module_name `serv_rf_ram_if:(width=2)`.
    parameters=(("B", "0"), ("W", "1"), ("aw", "10"), ("csr_regs", "4"), ("l2w", "1"), ("raw", "6"),
                ("reset_strategy", '"MINI"'), ("width", "2")),
    clock="i_clk",
    ports=(
        _i("i_clk", 1, "clk"), _i("i_rst", 1, "i_rst"), _i("i_wreq", 1, "rf_wreq"), _i("i_rreq", 1, "rf_rreq"),
        _o("o_ready", 1, "rf_ready", "cpu"),
        _i("i_wreg0", 6, "wreg0"), _i("i_wreg1", 6, "wreg1"), _i("i_wen0", 1, "wen0"), _i("i_wen1", 1, "wen1"),
        _i("i_wdata0", 1, "wdata0"), _i("i_wdata1", 1, "wdata1"),
        _i("i_rreg0", 6, "rreg0"), _i("i_rreg1", 6, "rreg1"),
        _o("o_rdata0", 1, "rdata0", "cpu"), _o("o_rdata1", 1, "rdata1", "cpu"),
        _o("o_waddr", 10, "waddr", "rf_ram"), _o("o_wdata", 2, "wdata", "rf_ram"), _o("o_wen", 1, "wen", "rf_ram"),
        _o("o_raddr", 10, "raddr", "rf_ram"), _o("o_ren", 1, "ren", "rf_ram"),
        _i("i_rdata", 2, "rdata"),
    ),
    state=(("rgnt", 1, False), ("rcnt", 5, True), ("rtrig1", 1, False), ("wdata0_r", 2, True),
           ("wdata1_r", 3, True), ("wen0_r", 1, False), ("wen1_r", 1, False), ("rdata0", 2, True),
           ("rdata1", 1, True), ("rgate", 1, False), ("rreq_r", 1, False)),
    note="Stage V opt-in boundary: 8 outputs / 27 bits; 3 cpu-facing (o_ready, o_rdata0, o_rdata1) and 5 "
         "RAM-facing outputs; 19 state bits; inputs from the cpu (all but i_clk, i_rst, i_rdata), the "
         "testbench reset (i_rst) and the RAM (i_rdata)",
    readback_parameters=("width",),
    width_terms=(("CMSB", "4"),),
    unelaborated_state=(("wtrig0_r", "gen_wtrig_ratio_neq_2"),),
    provider_scope="behind_cut",
    behind_cut_cut="wrapper.uut.cpu",
)

BOUNDARIES = {b.key: b for b in (DECODE, ALU, RF_RAM, RF_RAM_IF)}


# --- source verification against the pinned prepared bytes -------------------

def _strip_comments(text):
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def _eval_bounds(expr, params):
    """(left, right) of a `[a:b]` range; each bound is an integer, a parameter or `$clog2(p)`,
    optionally `+`/`-` one integer or parameter."""
    def value(term):
        match = re.fullmatch(r"\s*(\$clog2\(\s*\w+\s*\)|\w+)\s*(?:([+-])\s*(\w+)\s*)?", term)
        if match is None:
            # Opt-in chain `a +/- b +/- c ...` of plain words (rf_ram_if: `width+W-1`, `width-1-W`); every
            # form accepted above is still parsed above, so earlier boundaries are evaluated unchanged.
            chain = re.fullmatch(r"\s*\w+\s*(?:[+-]\s*\w+\s*){2,}", term)
            if chain is None:
                raise Refused(f"Unsupported width expression: {expr!r}")
            parts = re.findall(r"([+-]?)\s*(\w+)", term)
            total = 0
            for sign, word in parts:
                if word in params:
                    number = int(params[word])
                elif word.isdigit():
                    number = int(word)
                else:
                    raise Refused(f"Unknown width term {word!r} in {expr!r}")
                total += -number if sign == "-" else number
            return total
        def atom(text):
            clog2 = re.fullmatch(r"\$clog2\(\s*(\w+)\s*\)", text)
            if clog2 is not None:
                argument = atom(clog2.group(1))
                if argument < 1:
                    raise Refused(f"$clog2 of {argument} in {expr!r}")
                return (argument - 1).bit_length()
            if text in params:
                return int(params[text])
            if text.isdigit():
                return int(text)
            raise Refused(f"Unknown width term {text!r} in {expr!r}")
        left = atom(match.group(1))
        if match.group(2) is None:
            return left
        return left + atom(match.group(3)) if match.group(2) == "+" else left - atom(match.group(3))
    parts = expr.split(":")
    if len(parts) != 2:
        raise Refused(f"Unsupported range: {expr!r}")
    return value(parts[0]), value(parts[1])


def _eval_range(expr, params):
    """(width, low index) of a `[hi:lo]` range (bounds as `_eval_bounds`)."""
    hi, lo = _eval_bounds(expr, params)
    return abs(hi - lo) + 1, min(hi, lo)


def _eval_width(expr, params):
    return _eval_range(expr, params)[0]


def source_ports(text, module, params):
    """(name, width, direction, low index) of one module's ANSI port list in pinned source."""
    text = _strip_comments(text)
    match = re.search(rf"\bmodule\s+{module}\b(.*?)\);", text, flags=re.S)
    if match is None:
        raise Refused(f"No module {module} in the pinned source")
    ports = []
    for direction, rng, name in re.findall(
        r"\b(input|output|inout)\s+(?:wire\s+|reg\s+)?(?:\[([^\]]+)\]\s*)?([A-Za-z_]\w*)",
        match.group(1),
    ):
        width, low = _eval_range(rng, params) if rng else (1, 0)
        ports.append((name, width, direction, low))
    return tuple(ports)


def _module_body(text, module):
    text = _strip_comments(text)
    match = re.search(rf"\bmodule\s+{module}\b.*?\);(.*?)\bendmodule\b", text, flags=re.S)
    if match is None:
        raise Refused(f"No module body for {module}")
    return match.group(1)


_REG = r"^\s*reg\s+(?:\[([^\]]+)\]\s*)?([A-Za-z_]\w*)\s*"


def source_state(text, module, params):
    """(name, width, vector) of standalone `reg` declarations in the module body.

    A `reg` line that is neither this form nor a `source_memories` array is refused, so no
    declared register can be left out of the state table unnoticed.
    """
    body = _module_body(text, module)
    found = []
    for rng, name in re.findall(_REG + ";", body, flags=re.M):
        found.append((name, _eval_width(rng, params) if rng else 1, bool(rng)))
    other = [line.strip() for line in body.splitlines() if re.match(r"\s*reg\b", line)
             and not re.match(_REG + r"(?:\[[^\]]+\]\s*)?;", line)]
    if other:
        raise Refused(f"Unsupported reg declarations in {module}: {other}")
    return tuple(found)


def source_memories(text, module, params):
    """(name, word width, first, last) of `reg [w] name [a:b];` arrays in the module body."""
    found = []
    for rng, name, words in re.findall(_REG + r"\[([^\]]+)\]\s*;", _module_body(text, module), flags=re.M):
        first, last = _eval_bounds(words, params)
        found.append((name, _eval_width(rng, params) if rng else 1, first, last))
    return tuple(found)


def instance_connections(text, module, instance):
    """port -> connected expression of one named instantiation in pinned source."""
    text = _strip_comments(text)
    match = re.search(rf"\b{module}\b(.*?)\b{instance}\s*\((.*?)\);", text, flags=re.S)
    if match is None:
        raise Refused(f"No {module} {instance} instantiation in the pinned source")
    return {port: " ".join(net.split()) for port, net in
            re.findall(r"\.(\w+)\s*\(\s*([^()]*?)\s*\)", match.group(2))}


def source_params(boundary):
    """Integer parameter values used only to evaluate declared widths."""
    params = {name: literal_value(value) for name, value in boundary.parameters}
    params.update({name: literal_value(value) for name, value in boundary.width_terms})
    return params


def verify_source(boundary, module_text, top_text):
    """Fail closed unless the boundary table matches the pinned bytes exactly."""
    params = source_params(boundary)
    declared = source_ports(module_text, boundary.module, params)
    expected = tuple((p.name, p.width, p.direction, p.lsb) for p in boundary.ports)
    if sorted(declared) != sorted(expected):
        raise Refused(f"{boundary.module} ports differ from the boundary table: "
                      f"{sorted(set(declared) ^ set(expected))}")
    state = source_state(module_text, boundary.module, params)
    if boundary.unelaborated_state:
        skipped = {name for name, _ in boundary.unelaborated_state}
        body = _module_body(module_text, boundary.module)
        for name, block in boundary.unelaborated_state:
            if not re.search(rf"begin\s*:\s*{block}\b[^;]*?\breg\s+{name}\s*;", body, flags=re.S):
                raise Refused(f"{name} is not declared inside generate block {block}")
        state = tuple(entry for entry in state if entry[0] not in skipped)
    if sorted(state) != sorted(boundary.state):
        raise Refused(f"{boundary.module} registers differ: {sorted(state)}")
    memories = source_memories(module_text, boundary.module, params)
    if sorted(memories) != sorted(boundary.memories):
        raise Refused(f"{boundary.module} memory arrays differ: {sorted(memories)}")
    connections = instance_connections(top_text, boundary.module, boundary.instance.rsplit(".", 1)[1])
    if set(connections) != {p.name for p in boundary.ports}:
        raise Refused(f"{boundary.instance} connects {sorted(connections)}")
    wrong = {p.name: connections[p.name] for p in boundary.ports if connections[p.name] != p.parent_net}
    if wrong:
        raise Refused(f"{boundary.instance} parent nets differ: {wrong}")
    check = {"ports": len(declared), "outputs": len(boundary.outputs),
             "output_bits": boundary.output_bits, "state_bits": boundary.state_bits,
             "instantiation_matches": True}
    if boundary.memories:   # absent for a boundary without arrays, so its record is unchanged
        check["memory_bits"] = boundary.memory_bits
    return check


def expected_state_bits(boundary):
    """Bit-blasted names Jasper reports, accepting `r` for a declared [0:0] vector.

    A memory word is `m[i][b]` (the form `get_reset_info -bit_blast` returned for
    `rf_ram.memory`), or `m[i]` for one-bit words, which is unobserved.
    """
    bits = []
    for name, width, _ in boundary.state:
        if width > 1:
            bits.extend(f"{name}[{index}]" for index in range(width))
        else:
            bits.append(name)
    for name, width, first, last in boundary.memories:
        for word in range(min(first, last), max(first, last) + 1):
            if width > 1:
                bits.extend(f"{name}[{word}][{index}]" for index in range(width))
            else:
                bits.append(f"{name}[{word}]")
    return tuple(bits)


def normalize_bit(name, boundary):
    """`add_cy_r[0]` and `add_cy_r` name the same register when it is declared [0:0]."""
    single = {f"{reg}[0]" for reg, width, vector in boundary.state if vector and width == 1}
    return name[:-3] if name in single else name


# --- interface-only expressions and binding ----------------------------------
#
# Execution limitation of this first live pilot, not a method restriction: only
# single-cycle Boolean/bit-vector relations over the boundary's ports are
# supported. Such a relation is checked at every cycle from cycle 0 in both the
# provider and the consumer under the same default clock, with no auxiliary
# history register, so the projection argument transfers it directly. Temporal
# syntax ($-functions, ##, implication operators, repetition, sequence/property
# keywords) is recognised and reported as TemporalUnsupported: its cycle-0 and
# cut-output semantics have not been reviewed natively, so it is never rendered,
# certified or imported. The one exception is a contract explicitly marked with
# shape hold_v1 (`check_contract`): the fixed template `(E == 1'bV) |=> (P ==
# $past(P) && ...)`, whose antecedent reads cycle t and whose $past is read at
# t+1 >= 1. Every connected port trace is a local port trace, so a hold_v1 proved
# in the provider holds on the connected ports at every cycle, as a single-cycle C
# does; the consumer assumes it on the stopped outputs under the same clock.
# The second, also opt-in and explicitly marked, is capture_v1: `(E == 1'bV) |=>
# (P == $past(G) && ...)` with each G one single-cycle expression over the
# module's own inputs at cycle t. It relates the same ports at t and t+1 under the
# same clock, so the same projection argument transfers it.

SINGLE_CYCLE_OPS = {"==", "!=", "<=", ">=", "&&", "||", "<<", ">>", "!", "~", "&", "|", "^",
                    "+", "-", "*", "/", "%", "<", ">", "?", ":", "(", ")", ",", "[", "]",
                    "{", "}"}
TEMPORAL_OPS = {"##", "|->", "|=>", "->", "<->", "$"}
TEMPORAL_FUNCTIONS = {"$past", "$stable", "$rose", "$fell", "$changed", "$sampled",
                      "$past_gclk", "$future_gclk"}
SEQUENCE_KEYWORDS = {"throughout", "within", "intersect", "and", "or", "not", "implies", "iff",
                     "first_match", "until", "until_with", "s_until", "s_until_with", "always",
                     "s_always", "eventually", "s_eventually", "nexttime", "s_nexttime",
                     "strong", "weak", "accept_on", "reject_on", "sync_accept_on",
                     "sync_reject_on", "if", "else", "case"}


class TemporalUnsupported(Refused):
    """Well-formed temporal or property syntax this execution does not support."""


_TOKEN = re.compile(
    r"(?P<literal>[0-9]*'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+|'[01xXzZ]|[0-9]+)"
    r"|(?P<system>\$[A-Za-z_]\w*)"
    r"|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<space>\s+)"
    r"|(?P<op>##|\|->|\|=>|<->|->|==|!=|<=|>=|&&|\|\||<<|>>|[!~&|^+\-*/%<>?:(),\[\]{}=$])"
)


def tokens(expression):
    if not isinstance(expression, str) or not expression.strip() or len(expression) > 4000:
        raise Refused("A contract expression must be nonempty text under 4000 characters")
    depth = 0
    for character in expression:
        depth += {"{": 1, "}": -1}.get(character, 0)
        if depth < 0:
            break
    if depth != 0:
        raise Refused("Unbalanced braces in a contract expression")
    position, found = 0, []
    while position < len(expression):
        match = _TOKEN.match(expression, position)
        if match is None:
            raise Refused(f"Unsupported character in contract expression: "
                          f"{expression[position]!r}")
        if match.lastgroup != "space":
            found.append((match.lastgroup, match.group(), match.start(), match.end()))
        position = match.end()
    return found


def check_expression(expression, boundary):
    """Single-cycle and interface-only, else Refused / TemporalUnsupported.

    Every identifier must be a non-clock port of the boundary. A non-port name
    refuses the candidate outright, even if it is also temporal.
    """
    names = {p.name for p in boundary.ports if p.name != boundary.clock}
    found = tokens(expression)
    used, private, temporal, skip = set(), [], [], False
    for index, (kind, text, _, _) in enumerate(found):
        following = found[index + 1][1] if index + 1 < len(found) else None
        if skip:
            skip = False
            continue
        if kind == "system":
            if text not in TEMPORAL_FUNCTIONS:
                raise Refused(f"System function {text} is not allowed in a contract")
            temporal.append(text)
        elif kind == "ident":
            if text in names:
                used.add(text)
            elif text in SEQUENCE_KEYWORDS:
                temporal.append(text)
            else:
                private.append(text)
        elif kind == "op":
            if text in TEMPORAL_OPS:
                temporal.append(text)
            elif text == "[" and following in {"*", "=", "->"}:
                temporal.append("[" + following)
                skip = True  # the repetition operator's second token
            elif text not in SINGLE_CYCLE_OPS:
                raise Refused(f"Operator {text!r} is not allowed in a contract")
    if private:
        raise Refused(f"{sorted(set(private))} are not {boundary.module} interface ports; "
                      "a contract may name only module inputs and outputs")
    if temporal:
        raise TemporalUnsupported(
            f"temporal/property syntax {sorted(set(temporal))} is unsupported in this "
            "execution: only single-cycle interface relations are certified")
    if not used:
        raise Refused("A contract must mention at least one interface port")
    return tuple(sorted(used))


def check_contract(expression, boundary, shape=None):
    """Admit one contract under its declared shape; no shape is single-cycle.

    The other shapes are hold_v1 and capture_v1, each matched by its one shared
    template matcher (`generation`) against this boundary's non-clock ports; each
    capture_v1 $past argument is then admitted by the unchanged single-cycle
    `check_expression`. Text marked with a shape that it does not match, or an
    unknown shape, is TemporalUnsupported: reported, never rendered. Unmarked
    temporal text stays unsupported exactly as before.
    """
    if shape is None:
        return check_expression(expression, boundary)
    if shape not in (HOLD_SHAPE, CAPTURE_SHAPE, PREV_SHAPE, HIST_SHAPE):
        raise TemporalUnsupported(f"contract shape {shape!r} is unsupported in this execution")
    ports = {p.name: (p.width, p.direction) for p in boundary.ports if p.name != boundary.clock}
    if shape == HIST_SHAPE:
        # hist_v1: the skeleton (each `$past(A, N)` replaced by `(A)`) and every A are admitted by the
        # unchanged single-cycle check over the boundary's non-clock ports; N is 1..3 (generation).
        try:
            found = hist_v1_shape(expression, ports)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if found is None:
            raise TemporalUnsupported(f"text marked {HIST_SHAPE} is not the {HIST_SHAPE} template")
        skeleton, pasts, _, _ = found
        used = set(check_expression(skeleton, boundary))
        for argument, _ in pasts:
            used |= set(check_expression(argument, boundary))
        return tuple(sorted(used))
    if shape == PREV_SHAPE:
        # `(P) |=> (Q)`: each side is admitted by the unchanged single-cycle check over the
        # boundary's own non-clock ports; P is read at t and Q at t+1 >= 1 under the same clock,
        # so, like hold_v1/capture_v1, a proof in the free provider transfers to connected ports.
        try:
            found = prev_v1_shape(expression, ports)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if found is None:
            raise TemporalUnsupported(f"text marked {PREV_SHAPE} is not the {PREV_SHAPE} template `(P) |=> (Q)`")
        used = set()
        for side in found:
            used |= set(check_expression(side, boundary))
        return tuple(sorted(used))
    if shape == CAPTURE_SHAPE:
        try:
            found = capture_v1_shape(expression, ports)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if found is None:
            raise TemporalUnsupported(f"text marked {CAPTURE_SHAPE} is not the {CAPTURE_SHAPE} template "
                                      "`(E == 1'bV) |=> (P == $past(G) && ...)`")
        enable, _, pairs = found
        used = {enable}
        for output, argument in pairs:
            used |= {output, *check_expression(argument, boundary)}
        return tuple(sorted(used))
    try:
        found = hold_v1_shape(expression, ports)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    if found is None:
        raise TemporalUnsupported(f"text marked {HOLD_SHAPE} is not the {HOLD_SHAPE} template "
                                  "`(E == 1'bV) |=> (P == $past(P) && ...)`")
    enable, _, outputs = found
    return tuple(sorted({enable, *outputs}))


def bind(expression, boundary, side, shape=None):
    """Provider side keeps port names; consumer side prefixes the instance path.

    Ports are bound to the instance's own port paths, never to parent nets, so a
    bit-select keeps the port's declared range (decode.i_wb_rdt is [31:2]). The
    text is admitted under its declared shape first; with no shape this is the
    unchanged single-cycle check.
    """
    check_contract(expression, boundary, shape)
    if side == "provider":
        return expression
    if side != "consumer":
        raise ValueError(side)
    # Substitute identifier spans only; every other character is kept verbatim.
    out, position = [], 0
    for kind, text, start, end in tokens(expression):
        if kind == "ident":
            out.append(expression[position:start] + f"{boundary.instance}.{text}")
            position = end
    return "".join(out) + expression[position:]


# --- native evidence checks ---------------------------------------------------

def _one(events, name, phase=None):
    found = [e for e in events if e.get("event") == name and (phase is None or e.get("phase") == phase)]
    if len(found) != 1:
        raise Refused(f"Expected one {name} record for phase {phase}, saw {len(found)}")
    return found[0]


def _base(name):
    return re.sub(r"\[[^\]]*\]$", "", name)


def _selected(name):
    """(base, selected bit set) of a native name; None bits means unindexed (whole net)."""
    match = re.fullmatch(r"(.*)\[([0-9]+)(?::([0-9]+))?\]", name)
    if match is None:
        return name, None
    hi = int(match.group(2))
    lo = int(match.group(3)) if match.group(3) is not None else hi
    return match.group(1), set(range(min(hi, lo), max(hi, lo) + 1))


def full_cut(reported, closure, port):
    """'unindexed' or 'all_bits' when the stopats cover the whole port, else None.

    Alias names are taken to share the port's declared range [lsb+width-1:lsb];
    in the pinned source every decode output and its serv_top net are [w-1:0].
    """
    declared = set(range(port.lsb, port.lsb + port.width))
    bits = {}
    for name in reported:
        base, selected = _selected(name)
        if base not in closure:
            continue
        if selected is None:
            return "unindexed"
        bits.setdefault(base, set()).update(selected)
    if any(declared <= chosen for chosen in bits.values()):
        return "all_bits"
    return None


def check_rosters(events, phase):
    record = _one(events, "h_rosters", phase)
    if (sorted(record.get("asserts", "").split()) != sorted(TARGETS.values())
            or sorted(record.get("assumes", "").split()) != sorted(ASSUMPTIONS)):
        raise Refused(f"Original 2P/5E rosters changed at {phase}")
    return {"asserts": 2, "assumes": 5}


def check_cut(events, boundary):
    """The effective cut is exactly the selected instance's outputs, all of them."""
    before, after = _one(events, "h_cut", "before"), _one(events, "h_cut", "after")
    if before.get("stopats", "").split() or before.get("env_stopats", "").split():
        raise Refused("The prepared context already carried a cut")
    if after.get("env_stopats", "").split():
        raise Refused("The cut introduced an environment stopat")
    ports = {}
    for event in events:
        if event.get("event") == "h_port" and event.get("phase") in ("before", "after"):
            ports[(event["phase"], event.get("port"))] = event
    closures, widths = {}, {}
    for port in boundary.ports:
        for phase in ("before", "after"):
            record = ports.get((phase, port.name))
            if record is None:
                raise Refused(f"No {phase} record for {port.name}")
            if record.get("width") != str(port.width) or record.get("port_type") != port.direction:
                raise Refused(f"{port.name} reads width {record.get('width')!r} "
                              f"direction {record.get('port_type')!r} at {phase}")
        aliases = set(ports[("before", port.name)].get("equiv", "").split())
        path = f"{boundary.instance}.{port.name}"
        if not aliases:
            raise Refused(f"Empty alias answer for {path}")
        closures[port.name] = {_base(a) for a in aliases | {path}}
        widths[port.name] = port.width
    reported = after.get("stopats", "").split()
    stopped = {_base(n) for n in reported}
    freed = ({_base(n) for n in after.get("free_inputs", "").split()}
             - {_base(n) for n in before.get("free_inputs", "").split()})
    outputs = {p.name for p in boundary.outputs}
    cut_names = set().union(*(closures[name] for name in outputs))
    for port in boundary.inputs:
        if closures[port.name] & stopped:
            raise Refused(f"Input {port.name} was cut")
    extra = sorted(stopped - cut_names)
    missing = sorted(name for name in outputs if not closures[name] & stopped)
    if extra or missing:
        raise Refused(f"Effective cut differs: extra {extra}, missing {missing}")
    # Every output must be cut in full: an unindexed alias name, or bit/range
    # selects on one alias name covering the port's whole declared range.
    coverage = {p.name: full_cut(reported, closures[p.name], p) for p in boundary.outputs}
    partial = sorted(name for name, how in coverage.items() if how is None)
    if partial:
        raise Refused(f"Outputs cut only partially: {partial}")
    if freed - cut_names:
        raise Refused(f"The cut freed signals outside the instance outputs: {sorted(freed - cut_names)}")
    return {
        "instance": boundary.instance,
        "implementation": f"one `stopat` per output port path of {boundary.instance} "
                          f"({len(outputs)} commands); no instance-level stopat or blackbox "
                          "is used, and the instance stays elaborated",
        "outputs_cut": len(outputs),
        # Counted only over outputs whose native stopats cover the whole range.
        "output_bits_cut": sum(widths[name] for name, how in coverage.items() if how),
        "coverage_by_output": coverage,
        "source_constant_outputs": list(boundary.constant_outputs),
        "inputs_retained": [p.name for p in boundary.inputs],
        "reported_stopats": sorted(after.get("stopats", "").split()),
        "newly_free": sorted(freed),
        "outputs_without_new_free_name": sorted(n for n in outputs if not closures[n] & freed),
        "alias_closures": {name: sorted(closures[name]) for name in sorted(closures)},
        "rosters": {phase: check_rosters(events, phase) for phase in ("before", "after")},
    }


def check_hierarchy(events):
    """The native instance list is non-empty and unchanged across the cut.

    `unmatched_source_paths` is a diagnostic comparison with the source-derived
    HIERARCHY by path suffix, recorded but not enforced; it is not a completeness
    gate. Soundness of the consumer rests on `check_cut`, not on this list.
    """
    before = _one(events, "h_hierarchy", "before").get("instances", "").split()
    after = _one(events, "h_hierarchy", "after").get("instances", "").split()
    if not before:
        raise Refused("The native instance inventory returned nothing")
    if sorted(before) != sorted(after):
        raise Refused("The instance inventory changed across the cut")
    matched = {path: [n for n in before if n == path or n.endswith("." + path)] for path in HIERARCHY}
    return {"native_instances": sorted(before), "native_count": len(before),
            "expected_source_paths": len(HIERARCHY),
            "unmatched_source_paths": sorted(p for p, hit in matched.items() if not hit),
            "retained_after_cut": True}


def _pairs(events, name):
    pairs = {}
    for event in events:
        if event.get("event") == name:
            if event.get("name") in pairs:
                raise Refused(f"Parameter {event.get('name')} recorded twice")
            pairs[event.get("name")] = event.get("value")
    return pairs


def literal_value(text):
    """1'b1, 32'd0, 1 -> int; anything else stays a string."""
    match = re.fullmatch(r"(?:[0-9]+)?'[sS]?([bdh])([0-9a-fA-F_]+)|([0-9]+)", str(text).strip())
    if match is None:
        return str(text)
    if match.group(3):
        return int(match.group(3))
    return int(match.group(2).replace("_", ""), {"b": 2, "d": 10, "h": 16}[match.group(1)])


def check_parameters(events, boundary, name):
    found = _pairs(events, name)
    expected = {k: literal_value(v) for k, v in boundary.parameters}
    if {k: literal_value(v) for k, v in found.items()} != expected:
        raise Refused(f"{name} parameters are {found}, expected {dict(boundary.parameters)}")
    return found


def _bit_map(events, name, boundary, prefix=""):
    mapping = {}
    for event in events:
        if event.get("event") != name:
            continue
        signal = event.get("signal", "")
        if signal.startswith(TOP + "."):
            signal = signal[len(TOP) + 1:]
        if prefix:
            if not signal.startswith(prefix):
                continue
            signal = signal[len(prefix):]
        signal = normalize_bit(signal, boundary)
        if signal in mapping:
            raise Refused(f"{name} records {signal} twice")
        mapping[signal] = event.get("value")
    return mapping


def init_relation(events, boundary):
    """Connected initial values of the instance state versus the local all-X start."""
    expected = set(expected_state_bits(boundary))
    xbits = _bit_map(events, "h_connected_x", boundary, boundary.instance + ".")
    allbits = _bit_map(events, "h_connected_init", boundary, boundary.instance + ".")
    if set(allbits) != expected:
        # A naming or reporting gap is not evidence of initialisation either way.
        raise Refused(f"Connected init map for {boundary.instance} lists "
                      f"{sorted(allbits)}, expected the {len(expected)} state bits")
    free = sorted(b for b in expected if b in xbits)
    initialised = {b: allbits.get(b) for b in sorted(expected - set(xbits))}
    relation = "equal_all_free" if len(free) == len(expected) else "local_superset"
    return {
        "relation": relation, "state_bits": len(expected), "free_in_connected": free,
        "initialised_in_connected": initialised,
        "meaning": "equal_all_free: both contexts start the instance state at X. "
                   "local_superset: the connected start is narrower; a local C is "
                   "still sound, but a local counterexample may start from a "
                   "connected-unreachable state. Neither preserves in-context behaviour.",
    }


def check_provider_context(events, boundary):
    """The isolated provider context, re-established from this run's own records."""
    context = _one(events, "h_local_context")
    params = check_parameters(events, boundary, "h_local_parameter")
    if sorted(_base(n) for n in context.get("inputs", "").split()) != sorted(p.name for p in boundary.inputs):
        raise Refused(f"Local inputs are {context.get('inputs')!r}")
    if sorted(_base(n) for n in context.get("outputs", "").split()) != sorted(p.name for p in boundary.outputs):
        raise Refused("Local outputs differ from the boundary")
    if sorted(_base(n) for n in context.get("free_inputs", "").split()) != sorted(p.name for p in boundary.inputs):
        raise Refused("Local free inputs are not exactly the module inputs")
    for key in ("asserts", "assumes", "stopats", "env_stopats", "constants"):
        if context.get(key, "").strip():
            raise Refused(f"The local context started with {key}: {context.get(key)!r}")
    for port in boundary.ports:
        record = [e for e in events if e.get("event") == "h_local_port" and e.get("port") == port.name]
        if len(record) != 1 or record[0].get("width") != str(port.width) \
                or record[0].get("port_type") != port.direction:
            raise Refused(f"Local port {port.name} did not verify")
    expected = set(expected_state_bits(boundary))
    for phase in ("before", "after"):
        scoped = [e for e in events if e.get("phase") == phase]
        xbits = _bit_map(scoped, "h_local_x", boundary)
        allbits = _bit_map(scoped, "h_local_init", boundary)
        if (set(xbits) != expected or set(allbits) != expected
                or set(xbits.values()) != {"X"} or set(allbits.values()) != {"X"}):
            raise Refused(f"Local {phase} initial map is not exactly the {len(expected)} state bits at X")
    return {"top": boundary.module, "clock": boundary.clock, "parameters": params,
            "state_bits_all_x": len(expected), "inputs_free": [p.name for p in boundary.inputs],
            "outputs": len(boundary.outputs), "output_bits": boundary.output_bits}


# --- connected replay ----------------------------------------------------------

def vcd_samples(text, wanted, trace_length, clock="testbench.clock"):
    """Rising-edge samples of the wanted paths; a path absent from the VCD stays None."""
    scope, identifiers, widths, clock_id = [], {}, {}, None
    lines = iter(text.splitlines())
    for line in lines:
        words = line.strip().split()
        if not words:
            continue
        if words[0] == "$scope":
            scope.append(words[2])
        elif words[0] == "$upscope":
            scope.pop()
        elif words[0] == "$var":
            path = _base(".".join(scope + [words[4]]))
            if path == clock:
                clock_id = words[3]
            if path in wanted:
                if path in identifiers:
                    raise Refused(f"{path} is declared twice in the trace")
                identifiers[path], widths[path] = words[3], int(words[2])
        elif words[0] == "$enddefinitions":
            break
    if clock_id is None:
        raise Refused("The trace does not declare the clock")
    values, samples, state = {}, [], {"previous": "0", "open": False}

    def close():
        if not state["open"]:
            return
        level = values.get(clock_id, "0")
        if level not in {"0", "1"}:
            raise Refused("Unresolved clock in the trace")
        if level == "1" and state["previous"] == "0":
            frame = {}
            for path in wanted:
                raw = values.get(identifiers[path]) if path in identifiers else None
                if raw is not None and len(raw) < widths[path]:
                    raw = (raw[0] if raw[0] in "xz" else "0") * (widths[path] - len(raw)) + raw
                frame[path] = raw
            samples.append(frame)
        state["previous"] = level

    for line in lines:
        token = line.strip()
        if token.startswith("#"):
            close()
            state["open"] = True
        elif token and token[0] in "01xXzZ":
            values[token[1:]] = token[0].lower()
        elif token[:1] in ("b", "B"):
            bits, identifier = token[1:].split()
            values[identifier] = bits.lower()
    close()
    if len(samples) != trace_length:
        raise Refused(f"Expected {trace_length} sampled frames, read {len(samples)}")
    return tuple(samples)


def replay_paths(boundary):
    """VCD paths for reset and each cut output: instance port first, parent net second."""
    cpu = boundary.instance.rsplit(".", 1)[0]
    paths = {"reset": (f"{TOP}.reset",)}
    for port in boundary.outputs:
        paths[port.name] = (f"{TOP}.{boundary.instance}.{port.name}", f"{TOP}.{cpu}.{_base(port.parent_net)}")
    return paths


def replay_cover(samples, boundary, target, max_frames=None, violation=None):
    """One sequence over the original model: frame 0 pinned by reset, every resolved
    cut-output value per frame, and the original violation at the last frame.

    Every exported frame is used: the witness is never truncated or windowed, and the
    violation stays on its own last frame. Work is bounded by the ordinary replay
    prove limit and runner watchdog, not by a frame count. `max_frames`, when given,
    is an explicit positive-integer guard that refuses a longer witness outright.

    Dropping an unresolved term only weakens the cover, so UNSAT stays a sound
    "spurious for this projection" and SAT is always an original violation.

    `violation` is given only for a Q=H goal (`!(H)` of its exact expression); without
    it the original target's violation is used, byte for byte as before.
    """
    if violation is None and target not in VIOLATIONS:
        raise Refused(f"Unknown target {target}")
    if violation is not None and (not isinstance(violation, str) or not violation.strip()):
        raise Refused("A goal violation must be nonempty text")
    if max_frames is not None and (type(max_frames) is not int or max_frames < 1):
        raise Refused(f"An explicit replay frame guard must be a positive integer, not {max_frames!r}")
    if not samples:
        raise Refused("Replay needs at least one frame")
    if max_frames is not None and len(samples) > max_frames:
        raise Refused(f"Replay has {len(samples)} frames, above the explicit guard of {max_frames}")
    paths = replay_paths(boundary)
    frames, pinned, unresolved = [], [], []
    for index, sample in enumerate(samples):
        reset = next((sample.get(p) for p in paths["reset"] if sample.get(p) is not None), None)
        if reset not in {"0", "1"}:
            raise Refused(f"Frame {index} has no resolved reset")
        terms, values = ["reset" if reset == "1" else "!reset"], {"frame": index, "reset": reset}
        for port in boundary.outputs:
            raw = next((sample.get(p) for p in paths[port.name] if sample.get(p) is not None), None)
            if raw is not None and len(raw) == port.width and set(raw) <= {"0", "1"}:
                terms.append(f"{boundary.instance}.{port.name} == {port.width}'b{raw}")
                values[port.name] = raw
            else:
                values[port.name] = None
                unresolved.append({"frame": index, "port": port.name, "value": raw})
        if index == len(samples) - 1:
            terms.append("(" + (VIOLATIONS[target] if violation is None else violation) + ")")
        frames.append("(" + " && ".join(terms) + ")")
        pinned.append(values)
    if samples and pinned[0]["reset"] != "1":
        raise Refused("Frame 0 must be the reset frame so the cover is anchored at cycle 0")
    return " ##1 ".join(frames), pinned, unresolved
