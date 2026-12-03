# Toy benchmark: credit-based producer/FIFO

Three modules, one property. This is the hand-proof benchmark for Week 1.

```
want ──► credit_src ──valid/data──► credit_fifo ──► out  (out_ready free)
             ▲                           │ pop
             └──── credit_ret_pipe ◄─────┘   (LAT-cycle delay)
```

| File | Role |
|---|---|
| `rtl/credit_fifo.sv` | **Target.** Holds P (`P_no_overflow`: no push while full). No input backpressure. |
| `rtl/credit_src.sv` | Driver of the FIFO. Sends only while it holds a credit. |
| `rtl/credit_ret_pipe.sv` | Driver of `credit_src`. Returns each credit LAT cycles after a pop. |
| `rtl/top.sv` | Full design. |
| `props/oracle.md` | Hand-written answers: the helper and candidate contracts. Not shown to the LLM. |
| `jasper/*.tcl` | Monolithic, monolithic + helper, isolated FIFO. |
| `check/` | Open-source (Yosys) sanity check, not part of the benchmark. |

**Knobs:** `DEPTH` (FIFO size, power of two) and `LAT` (credit return delay). Larger
values mean longer counters and more credits in flight.

**Known answer (the oracle helper):**
`credits + count + popcount(pipe) == DEPTH`, i.e. credits are conserved.
It spans all three modules, so it is a good test of whether Loop 2's Split works.

## What has been checked (Yosys `sat -tempinduct`, DEPTH=4, LAT=2)

- BMC: no counterexample to P up to depth 12.
- k-induction on P alone: fails for every k up to 12. A helper is needed.
- P together with the helper: proved, 1-inductive.

Not yet run in Jasper. Jasper's PDR engines may prove the small configs without a
helper. Sweeping DEPTH and LAT to find where they stop converging is the first
Jasper task.

## Next by hand

1. `run_mono.tcl`: sweep DEPTH ∈ {4, 16, 64, 256} and LAT ∈ {1, 2, 4, 8}, record time/result.
2. Pull one CTI (or an undetermined trace) and check it violates the helper.
3. `run_with_helper.tcl`: confirm the helper closes the proof at the hard settings.
4. `run_isolated_fifo.tcl`: get the counterexample and try to write a contract that blocks it.
