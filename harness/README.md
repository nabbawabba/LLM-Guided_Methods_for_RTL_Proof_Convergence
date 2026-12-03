# Harness (Python)

Build in layers; each must work before the next. Start after the hand proof in
Jasper, so the parser matches real Jasper output.

| File | Purpose | Order |
|---|---|---|
| `jasper.py` | Run a Tcl script; parse proved / cex / CTI / undetermined; export traces | 1 |
| `log.py` | Append one JSON line per Jasper/LLM call (schema in `docs/experiments.md`) | 1 |
| `llm.py` | LLM calls with token counting; reads prompts from `prompts/` | 2 |
| `loops/monolithic.py` | Baseline: prove P on the full design | 2 |
| `loops/helper_only.py` | CTI → helper → BMC + effectiveness filter (CIll-style) | 3 |
| `loops/decomp_only.py` | Isolated target → cex → contract on driver | 4 |
| `loops/loop1_decompose_first.py` | Loop 1 from `docs/proposal.md` | 5 |
| `loops/loop2_invariant_first.py` | Loop 2 from `docs/proposal.md` | 5 |

Rules every loop enforces on LLM output (as in CIll): no edits to the RTL, no new
`assume`s except contracts the loop itself manages, no changes to P.
