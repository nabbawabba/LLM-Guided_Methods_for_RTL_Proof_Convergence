# sync_fifo_data — oracle (never shown to the LLM)

**Design.** `sync_fifo` (split write / read / memory modules) plus a one-shot tracker in the top:
when the free input `trk` is high on an accepted push and no item is being tracked, the tracker
records the pushed data (`tdata`) and how many items are ahead of it (`ahead`). Each accepted pop
counts `ahead` down; the pop with `ahead == 0` is the tracked item leaving (`hit`).

**Target.** `P_data`: `hit |-> rdata == tdata` (data integrity: the tracked item comes out
unchanged and in order). `P` from `sync_fifo` is still in the design.

**Knobs.** `AW` (DEPTH = 2^AW), `W`. Defaults 4 / 8.

## Helper that closes P_data (checked)

```systemverilog
(occ == {1'b0, (AW+1)'(wptr - rptr)}) && ((AW+1)'(wptr - rptr) <= (AW+1)'(2**AW)) &&
(!tracking || (({1'b0, ahead} < occ) && (u_mem.mem[AW'(rptr + ahead)] == tdata)))
```

The pointer relation from `sync_fifo` plus: while tracking, the tracked item is still inside the
FIFO, and the memory slot `ahead` places past the read pointer holds it. The helper spans the top
(`occ`, tracker), `u_wr`, `u_rd` and `u_mem`.

## Why P_data alone fails induction (checked)

`tracking = 1, ahead = 0, tdata = 5`, FIFO empty: no assertion fails and with `push = pop = 0`
it repeats, but it is unreachable (a tracked item cannot be ahead of nothing). Push any data
other than 5 and pop it: `hit` with `rdata != tdata`.

## Cuts (`cuts.json`) — expectations, not yet run in Jasper

| Cut | Contract the consumer needs |
|---|---|
| `u_mem` | data: the word read at address `a` is the last word written at `a`. Unlike for `P`, this is not a cheap cut |
| `u_rd` / `u_wr` | as for `sync_fifo` |

## Checked in Yosys (AW = 2), `tools/yosys_check.py`

bmc: no failure within 14 cycles · escape state: violation reachable · helper: proved ·
wrong helper (`ahead == 0` while tracking): caught. The renamed variant passes the same checks.
