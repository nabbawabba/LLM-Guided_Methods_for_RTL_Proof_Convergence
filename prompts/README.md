# Prompts

One template per file, so git records which prompt produced which result and the
prompt ablations (RQ7) are just different files.

| File | Used by | Inputs |
|---|---|---|
| `helper_from_cti.md` | helper-only, Loop 1 (CTI case), Loop 2 | RTL, CTI trace, rejected attempts |
| `contract_from_cex.md` | decomposition-only, Loop 1 (cex case) | target + driver RTL, counterexample trace |
| `split_helper.md` | Loop 2 | helper, module boundaries, interface signals |

Not written yet — draft them in Week 2 using the hand-proof answers in
`benchmarks/*/props/` as the target the prompts should lead to.
