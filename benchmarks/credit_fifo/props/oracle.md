# credit_fifo: hand-written answers (oracle)

Not shown to the LLM. Used as the oracle baseline (RQ9) and to judge LLM proposals.

## Property

`P_no_overflow` (in `rtl/credit_fifo.sv`): `in_valid |-> count < DEPTH`

## Helper (full design)

```
H: u_src.credits + u_fifo.count + $countones(u_ret.pipe) == DEPTH
```

Credits are conserved: free credits + occupied slots + credits in flight.
Checked with Yosys (DEPTH=4, LAT ∈ {1, 2}): P ∧ H is 1-inductive. P alone fails
k-induction for every k ≤ 12.

## Contracts (decomposition) — to be worked out in the hand proof

| Driver → receiver | Candidate contract | Status |
|---|---|---|
| `credit_ret_pipe` → `credit_src` | `credit_ret |-> $past(pop, LAT)` | to try |
| `credit_src` → `credit_fifo` | needs history: e.g. ghost counter of sends minus credits returned ≤ DEPTH | open (RQ4) |

Open question: no single-cycle formula over the FIFO's inputs rules out the isolated
overflow counterexample, because the number of free slots lives in the FIFO's own
`count`. Record what works here.
