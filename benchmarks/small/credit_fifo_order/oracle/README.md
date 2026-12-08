# credit_fifo_order — oracle (never shown to the LLM)

**Design.** `credit_fifo` (credit source `u_src`, FIFO `u_fifo`, credit return pipe `u_ret`) plus
a counter `expect_q` in the top that counts accepted pops. The source sends its sequence number
`seq` as data, so items must come out as 0, 1, 2, ... (mod 2^W).

**Target.** `P_order`: `out_valid |-> out_data == expect_q` (the FIFO neither drops, repeats nor
reorders items, and overflow never overwrites one). `P` from `credit_fifo` is still in the design.

**Knobs.** `DEPTH` (power of two here), `LAT`, `W`. Defaults 16 / 2 / 8.

## Helper that closes P_order (checked)

```systemverilog
(u_src.credits + u_fifo.count + $countones(u_ret.pipe) == DEPTH) &&
(AW'(u_fifo.wptr - u_fifo.rptr) == AW'(u_fifo.count)) &&
(W'(u_src.seq - expect_q) == W'(u_fifo.count)) &&
for every slot i: (CW'(AW'(i - u_fifo.rptr)) >= u_fifo.count) ||
                  (u_fifo.mem[i] == W'(expect_q + AW'(i - u_fifo.rptr)))
```

The credit invariant from `credit_fifo` (no overflow), the pointer relation, the sequence gap,
and: every occupied slot holds `expect_q` plus its distance from the read pointer. One term per
slot, so the helper grows with DEPTH (a generate loop or `foreach` in SVA).

## Why P_order alone fails induction (checked)

FIFO empty, credits full, `seq = 1, expect_q = 0`: nothing is valid, so no assertion fails, and
with `want = out_ready = 0` it repeats, but it is unreachable (the sequence gap must equal the
count). The next item sent is 1 while 0 is expected.

## Cuts (`cuts.json`) — expectations, not yet run in Jasper

| Cut | Contract the consumer needs |
|---|---|
| `u_src` | now also data: `seq` starts at 0 and increments exactly on `valid` |
| `u_ret` | as for `credit_fifo` (pops come back as credits after LAT cycles) |

## Checked in Yosys (DEPTH = 4), `tools/yosys_check.py`

bmc: no failure within 14 cycles · escape state: violation reachable · helper: proved ·
wrong helper (`seq == expect_q`): caught. The renamed variant passes the same checks.
