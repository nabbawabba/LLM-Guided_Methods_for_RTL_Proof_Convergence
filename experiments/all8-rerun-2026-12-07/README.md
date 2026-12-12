# Rerun with eight engine jobs in every step (December 7–9)

The December 1–3 study (`../boundary-rfram-2026-12-01/`) ran most Jasper calls at 8 engine jobs, but the four 60 s
steps of the global helper loop (`p0`, `sst`, `gate`, `retry`, in the root and in every later batch), the BH
continuation on a fork, the premise H queries and the M2 "cut when stuck" query ran at 2. This study repeats every
method that uses the global helper loop with every step at 8 engine jobs, and draws B0, BC and M1 again in the same
period, so that every column of the main table comes from one setting. The width is the only intended change: the
rules, prompts, model, caps, clocks and credit rules are those of the stored series each stage repeats.

Setting, as in the December study: SERV, riscv-formal RD and PC checks for nine instructions (ADD, XORI, SRAI, JALR,
SW, BGE, ANDI, SB, SLT), Cut 1 (`rf_ram`), 1,800 s per instruction including all learning, at most ten concurrent
Jasper sessions project-wide through the shared gate.

## Stages

| Stage | Question | Methods | Draw ids | Model calls |
|---|---|---|---|---|
| `stage-1` | RQ1: M3 against BH with every call at 8 | BH (global helpers, final on the connected design) and M3 (global helpers plus the learned contract, final on the cut), started together on one case clock; BH-only draws for more BH samples | 22, 23, 24 (BH + M3); 25, 26, 27 (BH only; SLT of draw 25 repeated as 28); 21 void | yes |
| `stage-2` | RQ4: helpers shared across the nine instructions of a draw | BH-S (pool of helpers certified by second T in any BH cell of the draw, T = 450 and 600) and BH-S+ (schedule C: the pool final beside one learning lane, T = 600) | the stage-1 draws 22–27 | BH-S: no; BH-S+: in the learning lane only |
| `stage-3` | RQ2: more helper rounds in the same budget | BH and M3 with a helper-round cap of 4 instead of 2 | 31, 32 (ADD, XORI, SW, BGE, JALR driven by RD); 33, 34, 35 (BGE) | yes |
| `stage-4` | Main table: B0, BC and M1 drawn again | B0 (connected design, no LLM), BC, M1, settings unchanged | 41, 42, 43 (technical repeats 51–53) | BC and M1 |
| `stage-5` | BGE replay: which helpers the successful BGE draw needs, and whether they close the failed draws | Jasper only: own helpers, own helpers plus the helpers found necessary, leave-one-out on the successful draw | BGE units of stage 3 (31–35) and stage 1 (22–24) | no |

Each stage's `PROTOCOL.md` gives the question, the design, the validity rules, the credit rule, and the expectation
and registered readings written before the first timed run, with every later deviation and addendum dated. The
question numbers in the stage table are those of the study's stages; the paper numbers its questions differently.

## Which folder holds which part of the paper

The numbers the paper reports are collected in [`report/paper-data/`](../../report/paper-data/README.md), one table
per part of the paper, each value with the path of its record file. The records behind them:

| Part of the paper | Runs | Folder | Table in `report/paper-data/` |
|---|---|---|---|
| Main comparison: B0, BC, M1 | draws 41, 42, 43 (registered repeat 53 for BC ADD, XORI, SRAI, JALR) | `stage-4/` | `main-comparison.md` |
| Main comparison: BH, M2, M3; RQ3 (combining contracts and helpers) | draws 22, 23, 24 | `stage-1/` | `main-comparison.md`, `m3-contract-session.md`, `helper-fates.md` |
| RQ4 (the two cuts) | Cut 2: one draw per cell, December 2; Cut 1: the stage-4 draws | `../boundary-rfram-2026-12-01/stage-x/`, `stage-4/` | `rq4-two-cuts.md` |
| RQ5 (more helper rounds) | BH and M3 with at most four rounds: draws 31, 32 (ADD, XORI, SW, JALR, BGE) and 33, 34, 35 (BGE) | `stage-3/` | `rq5-helper-rounds.md` |
| RQ5 (replay without the model) | 22 of the 29 replay runs | `stage-5/`, `server-runs/` | `rq5-replay.md` |
| RQ6 (sharing helpers across instructions) | BH-S and BH-S+ with the pool closed at second 600, on draws 22, 23, 24 | `stage-2/`, `server-runs/` | `rq6-sharing.md`, `rq6-pool-helpers-and-cti.md` |

Not reported in the paper; their records that the data index reads are kept here unchanged: BH draws 25–27 (and SLT 28) of stage 1 and everything stage 2 built
on them; the stage-2 pools and sessions closed at second 450; the seven stage-5 runs named `-align`; draw 21 (void).
`report/paper-data/README.md` lists these with their tables.

## Layout

```text
all8-rerun-2026-12-07/
├── stage-N/PROTOCOL.md              protocol of the stage
├── stage-N/tools/                   launchers, cell drivers, server-side tools (tools/server/), readers, audits,
│                                    pins (pins.json) and the stage's unit tests (test_*.py)
├── stage-N/tools-global/            roster files of the global cells (stage 1: also the registration of the
│                                    SLT repeat; stage 3: q/ for the cap-4 units, k/ for JALR driven by RD)
├── stage-1/tools-rehearsal*/        rosters and stored model responses of the no-model rehearsals
├── stage-1/bin/, stage-4/bin/       ssh wrapper with keep-alives, put first on PATH by the launchers
├── stage-3/m-edits/, m-edited.json  the six recorded edits of the stage-3 mirror (see below)
└── stage-3/m/…                      the six edited mirror files themselves
```

Stored records keep the layout they were written in: a record path in the report's data index, relative to the
research workspace, is the same path below `experiments/`. Site paths in stored records are replaced by the
placeholders `<site-root>` (the project root on the EDA hosts) and `<workspace>` (the client workspace); nothing
else in a record is changed. Host names are recorded as `eda-N.EECS.Berkeley.EDU`.

## Records

The tree holds the record files that the reported values are read from, next to the tools, at the paths they were
written to: the cell records of the global cells of stage 1 and stage 3
(`stage-N/tools-global/…/roots/<unit>/client/cells/…`, with the output of the helper proof calls and the model
responses that a reported value is read from), the M3 cells (`stage-1/m2c/`, `stage-1/con/`), the BC and M1 cells and
the B0 runs of stage 4 (`stage-4/cells/`, `stage-4/b0-1800-d4x/`, `stage-4/checks/`), the pools and sessions of
stage 2 (`stage-2/pools/`, `stage-2/bhs/`, `stage-2/p2/`, `stage-2/checks/`), the replay runs of stage 5
(`stage-5/runs/`, `stage-5/checks/`), the determination stamps of the final proofs
(`stage-N/global/<unit>/stamps/`) and the manifest and event log of the model-checker runs they refer to
(`server-runs/`). `report/all8-rerun-2026-12-07/raw/raw-index.csv` names the file and field of every value shown in
the report's tables, `report/all8-rerun-2026-12-07/tools/raw_verify.py` re-reads them, and
`report/all8-rerun-2026-12-07/tools/raw_book.py` rebuilds the index from these files.

The files of a run folder that the index and its generator do not read are not in the tree: most requests shown to
the model and their responses, the per-step command, status and result files of the drivers, audits, telemetry and
per-cell reader reports. The complete run folders are in this repository's history at commit `5f66e0e`. Three
things need that complete tree: rebuilding the report's tables and `REPORT.md` with
`report/all8-rerun-2026-12-07/tools/make_tables.py`, which reads the whole run folders and refuses to run without
them; and the stage unit tests and the stage-3 rehearsal, which read stored records that are not all in the
tree.

## How the tools find the older stages

Stages 1 and 3 run the earlier stage tools (Stage AE, I, P, U, AG, AJ, AK and the November support code they import)
as byte copies under `stage-1/m/<path>` and `stage-3/m/<path>`, where `<path>` is the file's path below
`experiments/`. The older launchers compute every path from their own file, so a copy inside `m/` reads and writes
only inside `m/`. `stage-1/tools/mirror.py` and `stage-3/tools/mirror3.py` build the mirror from `experiments/`; the
launchers refuse to start unless every mirrored file matches `tools/pins.json`. The pin list in
`stage-1/tools/pins.json` covers the mirrored files that are in this repository. The mirror of the original runs also
held files of earlier studies that these tools do not reach (found by static analysis of their imports and paths);
those files and their pins are not included. No run with the model checker has been made from this repository's
tree. Stage 3 changes six mirrored files
(recorded as diffs in `stage-3/m-edits/`); those six are stored in `stage-3/m/`. Stage 2 copies the tools it reuses
(the original paths and sha256 are listed in `stage-2/tools/pins.json`). Stage 4 holds byte copies of the six
Stage I tools and of the Stage I launcher in `stage-4/tools/`.

## What a run needs

The site settings and host layout of `../README.md` apply (`CIV_SITE_ROOT` or `~/.civ_site_root`, `CIV_CLAUDE_BIN`
or `claude` on `PATH`, the four EDA hosts, the shared gate). The global cells pass `--consumer-jobs 8` and
`--h-proof-jobs 8` to `civ.serv_global init` and `--engine-jobs 8` to `civ.serv_hierarchy_native start`; the drivers
check that the returned `flow.json` and `job.json` declare 8 and stop a cell at the first call recorded at another
width. Commit ids named in the drivers (for example b5c2476 for the global cells, 1b2a138 for the M3 contract
learner, 3bccd14 for BC and M1, 55e06332 for B0) are the commits the runs used. The stages have no-model modes
(rehearsal on stored responses, plan checks, dry runs), used before the timed runs. The unit tests and the stage-3
rehearsal read stored records of this study and of earlier stages (Stage AE, AI, AW, O, P, U); the complete set of
those records is in the tree of commit `5f66e0e`, at their original paths below `experiments/`.
