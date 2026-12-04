# ibex_prefetch — oracle (never shown to the LLM)

**Source.** lowRISC Ibex, commit `743aa1ac58a274d569e91814fc1b53e54ff804dd` (2026-12-02),
`rtl/ibex_prefetch_buffer.sv` and `rtl/ibex_fetch_fifo.sv`, Apache-2.0 (`../LICENSE`).
`design.sv` is built by `tools/flatten_ibex.py`:

- comments removed;
- the two `` `ASSERT `` macros expanded to the plain assertions the standard lowRISC macros
  produce;
- `` `ifdef DII_SIM `` resolved to the normal build;
- `tools/ibex_wrapper.sv` appended.

No logic was changed.

**Wrapper / environment.** `ibex_pf_top` instantiates the prefetch buffer with every input free,
plus two bus assumptions: `E_gnt` (grant only while requesting) and `E_rvalid` (a response only
while a granted request is pending, counted in `pending`). Without them the FIFO can be fed
responses nobody asked for.

**Targets.** lowRISC's own assertions in `u_pf.fifo_i`: `IbexFetchFifoPushFull` (in `case.json`)
and `IbexFetchFifoPushPopFull`. Both hold under E.

## Helper that closes both targets (checked)

With vq = `u_pf.fifo_i.valid_q`, out = `u_pf.rdata_outstanding_q`, disc =
`u_pf.branch_discard_q`, vrq = `u_pf.valid_req_q`, drq = `u_pf.discard_req_q`:

- `vq` is a thermometer code (000, 001, 011, 111), and so is `out` (00, 01, 11)
- `(disc & ~out) == 0` (only outstanding requests are discarded)
- `pending == $countones(out)`
- `$countones(vq) + $countones(out & ~disc) <= 3`
- `(vrq && !drq) |-> $countones(vq) + $countones(out & ~disc) <= 2`
- `vrq |-> !out[1]`

The capacity facts tie FIFO state to the prefetch buffer's request bookkeeping.

## Why the targets alone fail induction (checked)

FIFO full (`vq = 111`) with one live outstanding request (`out = 01`, `pending = 1`) satisfies
the targets but is unreachable. With all inputs idle it repeats; the response then pushes into a
full FIFO.

## Cuts

None in `cuts.json`. The targets sit inside `u_pf.fifo_i`, and the only other instance is the
enclosing `u_pf`. Use this case for the helper-only flow (BH).

## Checked in Yosys, `tools/yosys_check.py`

bmc: no failure within 12 cycles · escape state: violation reachable · helper: proved · wrong
helper: caught. The renamed variant passes the same checks.
