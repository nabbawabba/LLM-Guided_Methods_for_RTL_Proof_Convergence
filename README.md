# LLM-Guided Methods for RTL Proof Convergence

Members: Aparna Bhaskar, Jennifer Ren, Wei Hsu Chen

We test whether LLM-written **helper invariants** (facts about registers) and
**module contracts** (promises at module boundaries) help Cadence Jasper prove
properties on multi-module RTL, alone or combined. Five configurations are
compared under the same time and token budget:

| Configuration | LLM writes | Unbounded proofs run on |
|---|---|---|
| Monolithic | nothing | full design |
| Helper alone | helpers | full design |
| Decomposition alone | contracts | isolated modules |
| Loop 1 (decompose-first) | contracts and helpers | isolated modules |
| Loop 2 (invariant-first) | helpers, split into contracts | isolated modules |

See `docs/proposal.md` for the method and `docs/experiments.md` for the research
questions and metrics.

## Layout

| Folder | Contents |
|---|---|
| `docs/` | Proposal, experiment plan, reading notes, Jasper notes |
| `benchmarks/` | One folder per design: `rtl/`, `props/` (hand-written answers), `jasper/`, `check/` |
| `harness/` | Python: Jasper wrapper, LLM calls, logging, the five loops |
| `prompts/` | Prompt templates as text files, so every change is versioned |
| `configs/` | Budgets and which benchmarks/parameters a run uses |
| `results/` | Raw run logs (`.jsonl`); large logs are not committed |
| `analysis/` | Scripts that turn logs into plots and tables |

## Status

- [x] Benchmark 1: `benchmarks/credit_fifo` (Yosys-checked, not yet run in Jasper)
- [ ] Hand proof of credit_fifo in Jasper (`docs/jasper_notes.md`)
- [ ] Benchmarks 2–4 (see `benchmarks/README.md`)
- [ ] Harness: Jasper wrapper → helper-only → decomposition-only → Loop 1 / Loop 2
- [ ] Experiments and analysis

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then put your LLM API key in .env (never commit it)
```

Running a benchmark by hand (on the Jasper machine):

```bash
cd benchmarks/credit_fifo/jasper
jg run_mono.tcl
```
