# credit_fifo — oracle (never shown to the LLM)

**Design.** `credit_src` sends only while it holds a credit (starts with DEPTH). `credit_fifo`
has no input backpressure. `credit_ret_pipe` returns one credit LAT cycles after each pop.

**Target.** `P` in `u_fifo`: no push while the FIFO is full.

**Knobs.** `DEPTH` (power of two), `LAT` (≥ 1), `W`. Defaults 16 / 2 / 8.

## Helper that closes P (checked)

```systemverilog
u_src.credits + u_fifo.count + $countones(u_ret.pipe) == DEPTH
```

Credits are conserved: free credits + occupied slots + credits in flight. It spans all three
modules.

## Why P alone fails induction (checked)

From `credits = DEPTH, count = DEPTH, pipe = 0` (satisfies P, not reachable) with `want = 0,
out_ready = 0` the state repeats; with `want = 1` the next push overflows.

## Cuts (`cuts.json`) — expectations, not yet run in Jasper

| Cut | Freed outputs | Contract the consumer needs |
|---|---|---|
| `u_ret` | `credit_ret` | history: a credit returns only LAT cycles after a pop |
| `u_src` | `valid`, `data` | history: sends minus returned credits never exceed DEPTH |

Neither is a single-cycle law, so both cuts are "expensive" in the sense of the SERV report.

## Checked in Yosys (DEPTH = 4, LAT = 2), `tools/yosys_check.py`

bmc: no failure within 14 cycles · escape state: violation reachable · helper: proved ·
wrong helper: caught. The renamed variant passes the same checks.
