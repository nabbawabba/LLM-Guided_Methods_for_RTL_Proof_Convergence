# Experiment Plan

## Success criteria

**Soundness (non-negotiable).** A property counts as proved only when P and every
contract it relied on are proved. Mutated designs (planted bugs) must never be
reported as proved by any configuration.

**Headline metrics** (same time and token budget for every configuration):

| Metric | Notes |
|---|---|
| Properties proved within budget | Main comparison |
| Largest size proved | For parametric benchmarks, e.g. max DEPTH/LAT |
| Wall-clock time to proof | **Including** LLM time |
| LLM cost | Tokens (and $) |
| Iterations | Number of LLM proposals |

Each LLM configuration is run 3–5 times; report median and range.

**Diagnostic metrics:** proposal outcomes (syntax error / false / true but useless /
helpful, for helpers and contracts separately), Split success rate (Loop 2),
heuristic accuracy (RQ3), failure categories.

## Research questions

Priority: **core** = must do, **add** = if time, **stretch**.

| RQ | Question | Priority |
|---|---|---|
| RQ1 | Which configuration proves the most under a fixed budget? Does the ranking change as the budget grows? | core |
| RQ2 | Do proved contracts amortize across several properties on the same design? | stretch |
| RQ3 | Does "CTI mentions inputs → write a contract" agree with what the check finds? (confusion matrix) | core |
| RQ4 | How often does Loop 2's Split produce pieces that prove on isolated modules, and why does it fail? | add |
| RQ5 | How sensitive is Loop 1 to the bounded-replay depth? | stretch |
| RQ6 | What fraction of LLM proposals are useful, by type? | core |
| RQ7 | Prompt-context ablation (RTL only / + CTI / + rejected attempts; module vs. whole design) | stretch |
| RQ8 | Does LLM success drop when signal names are obfuscated? | add |
| RQ9 | Oracle (hand-written answers) and template (non-LLM) baselines | add (oracle) |
| RQ10 | Which design features favor which loop? (coupling, depth, width) | core (2–3 designs) |
| RQ11 | Planted bugs: no false proofs; time to report the bug | core |

## Hypotheses

1. Some LLM configuration proves properties the monolithic baseline cannot within the
   same budget.
2. The combined loops beat helpers alone and contracts alone (SLED-IFV's F+R result on
   mini_cipher suggests this can happen).
3. Loop 2 wins on tightly coupled designs (credit_fifo); Loop 1 wins on loosely coupled
   ones (valid/ready chain).

## Logging schema (fix before writing the loops)

One JSON object per line in `results/<run_id>/log.jsonl`:

| Field | Example |
|---|---|
| `run_id`, `config`, `benchmark`, `params`, `seed` | `loop1`, `credit_fifo`, `{"DEPTH":16,"LAT":2}` |
| `t_start`, `t_end` | wall-clock seconds |
| `kind` | `jasper` or `llm` |
| Jasper: `module`, `query` (`prove`/`bmc`/`replay`), `bound`, `result` (`proved`/`cex`/`cti`/`undetermined`), `trace_path` | |
| LLM: `prompt_file`, `tokens_in`, `tokens_out`, `proposal`, `outcome` (`syntax`/`false`/`useless`/`helpful`) | |
| CTI bookkeeping: `cti_id`, `heuristic_label` (`helper`/`contract`), `actual_fix` | for RQ3 |

## Plots for the report

- Cactus plot: properties proved vs. time (and vs. tokens), one line per configuration
- Scaling plot: largest size proved per configuration, per parametric benchmark
- Table: benchmark × configuration → result / time / cost
- Bar chart: failure categories
