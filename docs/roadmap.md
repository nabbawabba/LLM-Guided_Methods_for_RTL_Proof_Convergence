# Project status

| Component | Verified capability | Remaining limitation |
|---|---|---|
| Native proof | Ordinary proof, explicit induction-witness query, isolated Jasper run directories, shared ten-call gate and per-call timing | A timeout can leave the witness unavailable. Jasper's internal PDR state is not a public dependency of the flow. |
| Contracts | Free a complete existing child output interface, replay the abstract counterexample on the connected design, test each candidate on the old witness, certify it on the provider and retry | Local replay alone cannot establish that multiple children can produce correlated histories together. |
| Helpers | Generate from scoped RTL and a real CTI, hard-check witness blocking, prove from the actual initialization and release only certified facts | A helper can be true and block the witness yet leave the original proof open. |
| Six methods | Toy mechanism checks and a nine-instruction SERV comparison at 1,800 s per instruction, three draws, with two cuts at the register-file boundary (`rf_ram`, `rf_ram_if`) | Findings on one CPU and one register-file boundary have limited external validity. |
| Resource measurements | Whole-case wall, task and proof timing, configurable engine jobs per Jasper call (eight in the reported experiments) | M3 runs a second session while the contract is learned; its clock time and work time added are reported separately. |

Open questions after the report: M2's cut step triggered in 1 of 47 runs, so it equals BH on this benchmark; at the deeper `rf_ram_if` cut the contract is not complete within the budget, so M1 does not reach its helper rounds there; and helpers learned per instruction are the main inefficiency, since a pool shared across instructions proves more in less time. [Results](results.md) · [Report](../report/REPORT.md)

For reproduction, run the explanatory toy first, then start with a fresh directory and the registered SERV case and resource policy. Keep model calls and failed draws, audit all imported facts, and count only original properties determined inside the case budget. [Usage](usage.md) · [Experiment design](experiments.md) · [Experiments](../experiments/README.md)
