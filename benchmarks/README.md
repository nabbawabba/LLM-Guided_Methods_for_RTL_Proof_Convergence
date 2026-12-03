# Benchmarks

Every benchmark folder has the same layout, so the harness can run any of them:

```
<name>/
├── README.md     # diagram, roles (target / drivers), knobs, what it tests
├── rtl/          # the design; P lives in the target under `ifdef JASPER_FV`
├── props/        # hand-written answers (oracle helpers and contracts) — never shown to the LLM
├── jasper/       # Tcl scripts for the hand proofs
└── check/        # optional open-source sanity check (Yosys)
```

| # | Benchmark | Status | Coupling | What it tests |
|---|---|---|---|---|
| 1 | `credit_fifo` | Built, Yosys-checked | Tight | One fact (credit conservation) spans three modules |
| 2 | `valid_ready_chain` | To write | Loose | Each stage needs only a single-cycle handshake contract |
| 3 | `mutex_handshake` | To write | Circular | Two clients whose contracts depend on each other |
| 4 | Ibex prefetch buffer + fetch FIFO | To check | Realistic | Public hand-written RTL |
| (5) | `rr_arbiter` | Optional | Symmetric | Do contracts generalize across identical modules? |

Final set to be confirmed with Yifeng.
