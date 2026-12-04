# Benchmarks and fixtures

## Current SERV evaluation

The nine instruction checkers are ADD, XORI, SRAI, BGE, JALR and SW, plus ANDI and SB, which extend the immediate Boolean and store families, and SLT, which exercises signed register-register comparison. Each has the original RD and PC checks, 18 properties in total. The same SERV instance tree, initialization and five environment assumptions apply throughout. In the decomposed methods the CPU side remains the consumer. Cut 1 frees the output of the register-file RAM `rf_ram`; Cut 2 frees the outputs of the register-file interface `rf_ram_if` (see the boundary paragraphs below and report section 2.1). See [current results](results.md).

## Roles

| Input | Purpose | Limit |
|---|---|---|
| Small one-bit provider pairs | True/spurious replay, interface contracts, transfer and negative controls | Capability fixtures, not performance benchmarks |
| Shared 24-bit binary/Gray design | Common connected P and fixed provider cut for helper/contract/M1/M2 integration | Enough state is exposed for a sufficient interface C; this can make private H unnecessary |
| SERV, nine instructions | Module-boundary flow at `rf_ram` (Cut 1) and `rf_ram_if` (Cut 2) | One CPU; limited architecture diversity |

The shared Gray providers advance on a common free `step`; the original consumer checks `!bad`. A passive shadow is already part of the pinned fixture and drives no original state. Preserve this same source/environment when comparing arms. Hand-authored controls, generated candidates and forced routes have separate provenance.

CIll/rIC3 and CHASE are pinned reference repositories; current execution uses our Python/Tcl Jasper adapters, not those frameworks. Internal bounded harnesses must not be relabeled unbounded merely by changing the engine.

## SERV structure

Native metadata confirms 19 module instances including top, across five module levels:

```text
testbench [0 original assertions, 1 assumption]
├── wrapper: rvfi_wrapper [0 assertions, 4 assumptions]
│   └── uut: serv_rf_top
│       ├── cpu: serv_top
│       │   └── state, ctrl, alu, decode, rf_if, mem_if, immdec,
│       │       bufreg, bufreg2, gen_csr.csr, gen_debug.debug
│       ├── rf_ram
│       └── rf_ram_if
└── checker_inst: rvfi_insn_check [2 assertions, 0 assumptions]
    └── insn_spec: rvfi_insn_add
```

CPU/RF interface exchange requests and write data forward, ready/read data backward; RF interface/RAM also communicate bidirectionally. Wrapper emits RVFI observations to checker. This connection description is taken from the source; native inventory did not extract every net edge. Generate scopes are not additional module instances.

Both original targets, RD writeback data and next-PC data, reside in checker. Selecting ADD chooses what instruction is checked; it does not constrain the CPU to execute only ADD. Original E has one top order/check assumption plus four wrapper bus assumptions. Bus responses are free inputs constrained by E, not outputs of an instantiated memory responder.

The prepared model uses the original 2P/5E and 11 initialization assignments totaling 138 bits: one top reset bit and 137 debug-state bits. Native CPU settings include W=1, WITH_CSR=1, DEBUG=1, MDU=0, COMPRESSED=0, ALIGN=0; RF is 576 words of 2 bits. The 21 listed top RVFI fields total 383 bits, with matching native widths; only five representative checker-side fields were queried natively.

## Decomposition limits

RVFI is a clear interface, but a contract restating the entire original arithmetic goal can merely relocate the hard proof. A global C proof followed by an easy cut is not evidence of useful provider decomposition. Cutting RVFI also does not automatically remove provider logic retained through the bus assumptions.

The register-file side is where the reported cuts sit. Multi-cycle behavior creates a vocabulary challenge: at `rf_ram` a one-clock template states the x0 read gating, while at `rf_ram_if` the contract must also state when `o_ready` rises and in which cycle each data bit arrives (report section 2.1). The three values from the interface group to the CPU are one-bit `rf_ready`, `rdata0` and `rdata1`; the four register selects are six bits each. RF/RAM addresses are ten bits and data is two bits. A full memory-behavior RF contract requires address, history, initialization and read/write semantics.

The `decode` boundary cuts the entire decoder output interface. With PRE_REGISTER=1, outputs depend on latched instruction fields; a contract against current bus inputs needs a justified temporal mapping. Metadata alone does not justify exporting private state. Cone query list lengths are not state-bit counts or proof that one module dominates cost.

The pinned preparation in [benchmarks/pilot/serv_insn_add](../benchmarks/pilot/serv_insn_add) is reused byte-for-byte by [benchmarks/pilot/serv_hierarchy](../benchmarks/pilot/serv_hierarchy), which changes only the instruction spec per case. Preserve whole target rosters even when running one selected property.

## Hierarchy-only suite

The suite has nine SERV configurations, each retaining its two original RD/PC assertions and five original assumptions:

| Case | Why retain it |
|---|---|
| `serv_insn_add` | Arithmetic |
| `serv_insn_xori` | Immediate Boolean datapath |
| `serv_insn_srai` | Shift/sign behavior |
| `serv_insn_bge` | Branch condition and PC |
| `serv_insn_jalr` | Indirect control transfer and link value |
| `serv_insn_sw` | Store instruction configuration |
| `serv_insn_andi` | Immediate Boolean family, second member |
| `serv_insn_sb` | Store family, second member |
| `serv_insn_slt` | Signed register-register comparison; writeback depends on the ALU's stored serial comparison |

Do not select only cases where a method wins. The retained SW targets check RD/PC, not a complete store-address/data specification. All nine share one CPU; the report acknowledges this limited architecture diversity. Original instruction streams are unrestricted.

```text
testbench
├── checker_inst                  original RD and PC assertions
└── wrapper
    └── uut : serv_rf_top
        ├── cpu : serv_top
        │   ├── decode            selectable boundary (`decode`)
        │   ├── alu               selectable boundary (`alu`)
        │   ├── state, immdec, ctrl, buffers, interfaces, CSR, debug
        │   └── enclosing wiring  retained, including shared capture/control
        ├── rf_ram_if             Cut 2 (`rf_ram_if`)
        └── rf_ram                Cut 1 (`rf_ram`)
```

This SERV configuration has 19 total instances, 15 DUT instances, depth 5 including the harness (DUT depth 3 from serv_rf_top). The decoder has 44 output ports totaling 57 bits and two non-clock inputs; PRE_REGISTER=1 stores 14 bits. A whole-output cut retains all 19 instances and the original 2P/5E.

The decoder's shared instruction capture with `immdec` and phase control makes history important. Freeing all 44 outputs loses many relations; a small input count does not imply a useful contract will be simple. The whole-ALU boundary (`--boundary alu`) frees the two outputs `o_cmp`/`o_rd` (13 non-clock input bits retained, two state bits `add_cy_r`/`cmp_r` X in both provider and consumer contexts).

Cut 1 is the whole `wrapper.uut.rf_ram` instance (`--boundary rf_ram`, instantiated in `serv_rf_top.v`). It frees the one 2-bit output `o_rdata` and retains the 24 non-clock input bits from `rf_ram_if`. Its state is the 576x2 `memory` array plus `rdata`/`regzero`, 1,155 bits, all X in both contexts. The provider elaborates `serv_rf_ram` with the instance overrides `width=2`, `csr_regs=4`, because the module default `width=0` does not elaborate. A single-cycle C over these ports cannot state read-after-write, so a Q=H consumer here is an abstraction with no or trivial contract, not a contract decomposition. Contract requests resolve its `[width-1:0]` and `[$clog2(depth)-1:0]` port ranges from the table parameters, so the request declares indices `[1:0]`/`[9:0]` and carries the retained vector inputs in the witness. The opt-in `prev_v1` template can state the x0 read gating, for example `((i_raddr >> 4) == 10'h000) |=> (o_rdata == 2'b00)`; no fixed template can state stored data or read-after-write.

Cut 2 is the whole `wrapper.uut.rf_ram_if` instance (`--boundary rf_ram_if`). It frees all 8 outputs, 27 bits: `o_ready`, `o_rdata0` and `o_rdata1` toward the CPU, and `o_raddr`, `o_ren`, `o_waddr`, `o_wen`, `o_wdata` toward the RAM, which removes `rf_ram_if` and, through it, `rf_ram` from every cone of the CPU. Its state is 19 bits. Its contracts need port history (ready two cycles after a read request, serial data after the address), so the boundary is meant for the opt-in `hist_v1` template (`serv_bc_loop init --enable-hist`), and its data laws hold only together with the RAM behind it: the provider is proved on the connected testbench with all outputs of `wrapper.uut.cpu` freed.

`benchmarks/pilot/serv_hierarchy/manifest.json` pins the nine spec files, original CI source, preparation helper and policies; vendored specs retain their upstream license. NERV/internal and AXI retain bounded check-cycle 14/16 semantics and are deferred as separate diagnostics; do not pool them with this unbounded suite.

## Explanatory toy

`examples/hierarchy_toy/hier_toy.sv` contains `hier_top`, two `hier_phase` instances b/c, and `hier_watch` w. b/c share the same enable and reset. Each instance overrides MOD to 3 (the module default is 4); phase cycles 0, 1, 2. The watcher latches error on phase 3. `hier_wrappers.sv` supplies a parameter-only provider wrapper and a passive replay monitor; `hier.tcl` loads the same RTL. The cut frees the complete b instance, retaining c/w and the enclosing wiring.

The three assertions are separate controls: P_TRUE=`!err` is true, P_CORR=`pb==pc` is true but depends on shared history, and P_FALSE is intentionally false. Never aggregate them into one safe case. The model-generated range contract closes P_TRUE; the same single-cycle range contract does not recover P_CORR. This keeps a successful path, a real bug path and an honest expressiveness limitation in one understandable design.

The helper flows use this same RTL and whole-b cut. Actual global range helpers, a retained-c local helper, and a generated contract for a global-H modular proof all certify. Because P_TRUE was already easy, the study validates mechanisms rather than method advantage.
