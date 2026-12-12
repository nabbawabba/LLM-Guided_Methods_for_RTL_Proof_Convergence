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

## Results on SERV

Benchmark: the SERV RISC-V core with the riscv-formal checks for writeback data (RD) and next program counter (PC) of nine instructions, 18 properties in total. Each instruction has 1,800 s including all learning, eight engine jobs in every Jasper call, three draws per method. The main cut frees the outputs of the register file memory (`rf_ram`).

| Properties proved (of 18), draws 1 / 2 / 3 | B0 | BC | M1 | BH (= M2) | M3 |
|---|---|---|---|---|---|
| | 9 / 11 / 9 | 10 / 12 / 10 | 14 / 14 / 14 | 14 / 15 / 14 | 13 / 14 / 14 |

- Contract plus helpers on the cut (M1) proves ADD and XORI, RD and PC, in all three draws; without helpers they are proved in one draw each (ADD by B0, XORI by BC).
- M2 took its cut step in 3 of 27 runs and proves the same properties as BH, so it shares BH's column.
- Moving the final proof to the cut model (M3 against BH) changes proof times in both directions more than it changes what is proved.
- Up to four helper rounds instead of two: of 13 runs one gains a property (BGE) and none loses one; a run that uses the extra rounds starts its final proof later.
- BGE needs two specific helpers. A replay without the LLM shows that they are necessary, that the two alone suffice, and that adding them to each of the seven failed BGE runs proves RD and PC in 37–105 s.
- A deeper cut (`rf_ram_if`) needs a much harder contract and does not pay: learned from scratch it is not complete inside the budget; with the complete contract given, BC and M1 still prove fewer properties than at the main cut.
- Helpers are facts about the design. Shared across the nine instructions at second 600 (BH-S), BH proves 48 of 54 over the three draws against 43 alone, with no further LLM call; with learning continued under the shared pool (BH-S+), 52 of 54.

[Data reported in the paper](report/paper-data/README.md) · [Report of the study](report/all8-rerun-2026-12-07/REPORT.md) · [Every stored value with its record](report/all8-rerun-2026-12-07/raw/RAW-DATA.md) · [All tables](report/all8-rerun-2026-12-07/tables/)

An earlier series of the same study is reported in [report/REPORT.md](report/REPORT.md) ([short version with figures](report/REPORT-SHORT.md), [summary](docs/results.md)). In that series four steps of the global helper loop ran with two engine jobs; the report above repeats every affected method with eight in every step. The method descriptions and figures of the earlier report apply unchanged.

## Small benchmarks

Six small multi-module designs under [`benchmarks/small/`](benchmarks/small/README.md), each needing a cross-module helper (the target alone is not inductive). `credit_fifo`, `sync_fifo`, `rr_arbiter` and `ibex_prefetch` (from lowRISC Ibex) are easy for Jasper and serve as controls; `credit_fifo_order` and `sync_fifo_data` need helpers about memory contents and are the hard cases. They are used for two questions: how the BH flow does with different models, and how the proposed helpers should be proved.

- Models: the same prompt, schema and validation for Claude Opus 5.5 (Claude CLI) and for Kimi K2.5 and DeepSeek V4.1 Flash (OpenRouter backend, `src/civ/openrouter_provider.py`); three draws per case, 60 s per phase, 120 s for the final proof, eight engine jobs.
- Helper modes (`src/civ/helper_flow.py`): each helper proved alone (the default), earlier helpers assumed, or the helpers of a round proved jointly. The last two are replays of the stored Opus answers without a model call.

| Run | Hard cases proved (of 15) | Control (of 3) |
|---|---|---|
| Opus 5.5 | 4 | 3 |
| Kimi K2.5 | 0 | 3 |
| DeepSeek V4.1 Flash | 0 | 3 |
| Opus, earlier helpers assumed (replay) | 4 (3 + 1 diverged) | – |
| Opus, joint proof (replay) | 10 | – |

[Benchmarks and checks](benchmarks/small/README.md) · [Commands, run times and expected results](REPRODUCE.md) · [BH on the small cases](benchmarks/small/flows/README.md) · [Stored results](benchmarks/small/results/)

## Read the project

| Document | Purpose |
|---|---|
| [Data reported in the paper](report/paper-data/README.md) | The SERV numbers the paper reports, one table per part of the paper, each value with the path of its record file |
| [Report of the rerun](report/all8-rerun-2026-12-07/REPORT.md) | Current numbers: main table, helper rounds, the BGE replay, helper sharing; generated tables and every stored value with its record |
| [Earlier report](report/REPORT.md) | Methods, benchmark, four research questions, discussion and limitations (earlier series) |
| [Experiments](experiments/README.md) | How each method and experiment is run, stage index, pinned commits, collected results |
| [Architecture](docs/architecture.md) | Method, control and data architecture, shared components and implementation boundaries |
| [Usage](docs/usage.md) | Clean-checkout quick start, server setup, entry points and request/resume operation |
| [Proof contracts](docs/proof-contracts.md) | Evidence, initialization, replay, transfer, bridge and dependency rules |
| [Generation](docs/generation.md) | Prompt composition, candidate schemas, model/session binding and established lessons |
| [Small benchmarks](benchmarks/small/README.md) | The six small designs, what was checked on them, the rules that keep hints out of the prompts |
| [Reproducing the small-benchmark experiments](REPRODUCE.md) | Setup, commands, run times, cost and expected results of the model comparison and the helper modes |
| [Benchmarks](docs/benchmarks.md) | Toy roles, SERV structure, retained semantics and the cut boundaries |
| [Experiment policy](docs/experiments.md) | Resource policy, cost accounting and fair comparison requirements |
| [Roadmap](docs/roadmap.md) | Component status |

## Repository

```text
src/civ/        the framework: runner, contract and helper loops, cut construction, model client
tests/          offline unit tests
examples/, benchmarks/, support/, prompts/   toy designs, SERV case manifests, Tcl support, prompt resource
benchmarks/small/   six small multi-module designs with their flows, calibration, cut experiments and results
experiments/    drivers, dispatchers, readers and collected results of the reported experiments
report/         the data reported in the paper (paper-data/), the report of the study with its tables, the earlier report
docs/           design and operating documentation
```

The toy designs under `examples/` exercise the core proof, contract and helper mechanisms on small designs, as a check that the flow works before it is run on SERV.

Run the offline tests with `PYTHONPATH=.:src:tests python3 -m unittest discover -s tests`.

Use the shared runner for every Jasper invocation. It enforces a global maximum of ten concurrent sessions, isolates run artifacts, and releases a run slot only after the run's process group has drained. See [usage](docs/usage.md) for commands and prerequisites.

The features added for the reported experiments (the `rf_ram` and `rf_ram_if` boundaries, the helper round cap, the divergence report and seed contracts of the contract loop, the wider engine grant) are opt-in flags that are off by default.

Raw Jasper runs, logs, traces and the research notes are kept in the project archive outside Git. The record files that the reported values are read from (cell records, check records, determination stamps, outputs of proof calls) are stored under `experiments/` with site paths replaced by placeholders. The tree holds only the record files that the data index `report/all8-rerun-2026-12-07/raw/raw-index.csv` and its generator read; the complete run folders (every request shown to the model and its response, the drivers' per-step command and status files, audits) are in this repository's history at commit `5f66e0e`. On the EDA hosts the experiments use one project root, the site root (set by `CIV_SITE_ROOT` or `~/.civ_site_root`; see [experiments](experiments/README.md#site-settings)):

```text
<site-root>/
├── artifacts/                  # native runs, model and proof evidence
├── worktrees/<name>            # detached worktrees at pinned commits
├── references/                 # pinned upstream checkouts, e.g. references/cill-exp
├── research-notes/workspace/   # mirror of this repository's experiments/ directory, read by drivers on the hosts
└── cadencerc                   # Cadence setup script
```
