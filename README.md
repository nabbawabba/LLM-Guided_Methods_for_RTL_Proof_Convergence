# CTI and decomposition guided formal verification

We study whether interface contracts and CTI-guided helper invariants, both proposed by an LLM and proved by the model checker before use, complement each other in multi-module RTL verification, and where in the flow each should be learned and used.

| Method | Strategy |
|---|---|
| B0 | Jasper on the complete connected design |
| BC | Cut at a module boundary and learn an interface contract; no helpers |
| BH | Global CTI-guided helpers on the full design; no cut |
| M1 | Cut and contract outside; helpers learned on the cut model |
| M2 | Helpers learned on the full design; the cut is used only to prove a helper that is stuck |
| M3 | Helpers learned on the full design and the contract learned in parallel; final proof on the cut model |

Decomposition follows an existing RTL instance boundary. The provider proves an interface guarantee C; the retained design may then assume C while proving its target. Every generated fact passes a witness-blocking check and an independent validity proof before it is used.

## Results

Benchmark: the SERV RISC-V core with the riscv-formal checks for writeback data (RD) and next program counter (PC) of nine instructions, 18 properties in total. Each instruction has 1,800 s including all learning, eight engine jobs per Jasper call, three independent draws. The main cut frees the outputs of the register file memory (`rf_ram`).

| Properties proved (of 18), draws 1 / 2 / 3 | B0 | BC | M1 | BH (= M2) | M3 |
|---|---|---|---|---|---|
| | 9 / 10 / 9 | 10 / 10 / 9 | 14 / 14 / 14 | 13 / 15 / 12 | 13 / 15 / 10 of 15 |

- Contract plus helpers on the cut (M1) proves ADD and XORI, which the tool alone never proves, in all three draws.
- The cut step of M2 triggered in 1 of 47 runs, so M2 equals BH on this benchmark.
- With the same helpers, the final proof is faster on the cut model than on the full design (M3 against BH) and proves the same properties.
- A further helper round can supply a missing fact, at the price of a later final proof.
- A deeper cut (`rf_ram_if`) needs a much harder contract; it can be learned and reused but does not pay.
- Helpers are facts about the design. Shared across the nine instructions inside the same budget, BH proves 16 of 18 in all three draws (a replay on stored runs).

[Full report](report/REPORT.md) · [Short version with figures](report/REPORT-SHORT.md) · [Result summary](docs/results.md)

## Read the project

| Document | Purpose |
|---|---|
| [Report](report/REPORT.md) | Methods, benchmark, four research questions, discussion and limitations |
| [Experiments](experiments/README.md) | How each method and experiment is run, stage index, pinned commits, collected results |
| [Architecture](docs/architecture.md) | Method, control and data architecture, shared components and implementation boundaries |
| [Usage](docs/usage.md) | Clean-checkout quick start, server setup, entry points and request/resume operation |
| [Proof contracts](docs/proof-contracts.md) | Evidence, initialization, replay, transfer, bridge and dependency rules |
| [Generation](docs/generation.md) | Prompt composition, candidate schemas, model/session binding and established lessons |
| [Benchmarks](docs/benchmarks.md) | Toy roles, SERV structure, retained semantics and the cut boundaries |
| [Experiment policy](docs/experiments.md) | Resource policy, cost accounting and fair comparison requirements |
| [Roadmap](docs/roadmap.md) | Component status |

## Repository

```text
src/civ/        the framework: runner, contract and helper loops, cut construction, model client
tests/          offline unit tests
examples/, benchmarks/, support/, prompts/   toy designs, SERV case manifests, Tcl support, prompt resource
experiments/    drivers, dispatchers, readers and collected results of the reported experiments
report/         the report, its short version and figures
docs/           design and operating documentation
```

The toy designs under `examples/` exercise the core proof, contract and helper mechanisms on small designs, as a check that the flow works before it is run on SERV.

Run the offline tests with `PYTHONPATH=.:src:tests python3 -m unittest discover -s tests`.

Use the shared runner for every Jasper invocation. It enforces a global maximum of ten concurrent sessions, isolates run artifacts, and releases a run slot only after the run's process group has drained. See [usage](docs/usage.md) for commands and prerequisites.

The features added for the reported experiments (the `rf_ram` and `rf_ram_if` boundaries, the helper round cap, the divergence report and seed contracts of the contract loop, the wider engine grant) are opt-in flags that are off by default.

Raw Jasper runs, logs, traces, model transcripts and the research notes are kept in the project archive outside Git. On the EDA hosts the experiments use one project root, the site root (set by `CIV_SITE_ROOT` or `~/.civ_site_root`; see [experiments](experiments/README.md#site-settings)):

```text
<site-root>/
├── artifacts/                  # native runs, model and proof evidence
├── worktrees/<name>            # detached worktrees at pinned commits
├── references/                 # pinned upstream checkouts, e.g. references/cill-exp
├── research-notes/workspace/   # mirror of this repository's experiments/ directory, read by drivers on the hosts
└── cadencerc                   # Cadence setup script
```
