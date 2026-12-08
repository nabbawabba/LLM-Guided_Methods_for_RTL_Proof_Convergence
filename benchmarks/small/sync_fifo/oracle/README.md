# sync_fifo — oracle (never shown to the LLM)

**Design.** Textbook single-clock FIFO with the controllers split into modules: `sf_wr` (write
pointer, `full`), `sf_rd` (read pointer, `empty`), `sf_mem` (storage). Pointers carry one extra
wrap bit. The top keeps an occupancy counter `occ` (accepted pushes minus accepted pops).

**Target.** `P` in the top: `occ ≤ DEPTH`, `full ⇔ occ == DEPTH`, `empty ⇔ occ == 0`.

**Knobs.** `AW` (DEPTH = 2^AW), `W`. Defaults 4 / 8.

## Helper that closes P (checked)

```systemverilog
(occ == {1'b0, (AW+1)'(wptr - rptr)}) && ((AW+1)'(wptr - rptr) <= (AW+1)'(2**AW))
```

The casts matter: without them the difference is evaluated at 32 bits against the literal and
wraps, and Jasper finds a counterexample to the helper (seen in the first calibration run).

`wptr` and `rptr` are registers in two different modules; `occ` is in the top.

## Why P alone fails induction (checked)

`occ = 1, wptr = 2, rptr = 0` satisfies P (`full = 0`, `empty = 0`) but is unreachable. With
`push = pop = 0` it repeats; two pops drive `occ` below zero.

## Cuts (`cuts.json`) — expectations, not yet run in Jasper

| Cut | Freed outputs | Contract the consumer needs |
|---|---|---|
| `u_mem` | `rdata` | none: P does not depend on data. The "cheap cut" (like SERV's `rf_ram`) |
| `u_rd` | `rptr`, `empty`, `ren` | history: `rptr` advances by one exactly on `ren`, `ren = pop && !empty`, `empty = (wptr == rptr)` |
| `u_wr` | `wptr`, `full`, `wen` | the mirror image of `u_rd` |

## Checked in Yosys (AW = 2), `tools/yosys_check.py`

bmc: no failure within 14 cycles · escape state: violation reachable · helper: proved ·
wrong helper: caught. The renamed variant passes the same checks.
