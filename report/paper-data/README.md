# Data reported in the paper: SERV experiments

This folder holds the numbers of the SERV experiments that the paper reports, and nothing else. Each file is a
summary table, followed by how its values are read and by links to the record files they are read from. Every path
is relative to the repository.

The complete study is larger than what the paper reports. Its report, all of its tables and the index of every
stored value are in [`../all8-rerun-2026-12-07/`](../all8-rerun-2026-12-07/); its protocols, tools and record files
are in [`../../experiments/all8-rerun-2026-12-07/`](../../experiments/all8-rerun-2026-12-07/). Nothing was removed
from either place; the results that the paper does not report are listed at the end of this file.

## Which file holds which part of the paper

Setting of every table: SERV with the riscv-formal checks for writeback data (RD) and next program counter (PC) of
nine instructions (18 properties), 1,800 s per instruction including all learning, eight engine jobs in every
Jasper call.

| Part of the paper | File | Content | Record folders (below `experiments/`) |
|---|---|---|---|
| Main comparison (Table 2 of the paper); proof times of BH and M3 | [main-comparison.md](main-comparison.md) | B0, BC, M1 (draws 41 / 42 / 43) and BH, M2, M3 (draws 22 / 23 / 24): time of every property in every draw; properties proved per method | `all8-rerun-2026-12-07/stage-4/` (B0, BC, M1), `all8-rerun-2026-12-07/stage-1/` (BH, M2, M3) |
| RQ3, combining contracts and helpers | [m3-contract-session.md](m3-contract-session.md) | Length of the contract session of M3 in each of the 27 units of draws 22–24; which units took the cut step of M2 | `all8-rerun-2026-12-07/stage-1/con/`, `all8-rerun-2026-12-07/stage-1/tools-global/` |
| RQ3, combining contracts and helpers | [helper-fates.md](helper-fates.md) | Every helper proposed in the 27 BH units of draws 22–24: outcome of its own proof and the time of that proof call | `all8-rerun-2026-12-07/stage-1/tools-global/` |
| RQ4, the two cuts | [rq4-two-cuts.md](rq4-two-cuts.md) | BC and M1 at Cut 2 (`rf_ram_if`), with the contract learned in the run (six instructions) and with the contract given (nine instructions); the two separate runs that learned the given contracts; when the contract is complete at Cut 1 | `boundary-rfram-2026-12-01/stage-x/` (Cut 2), `all8-rerun-2026-12-07/stage-4/` (Cut 1) |
| RQ5, more helper rounds | [rq5-helper-rounds.md](rq5-helper-rounds.md) | BH and M3 with at most four helper rounds, 13 runs: rounds used, helpers certified per round, RD and PC | `all8-rerun-2026-12-07/stage-3/` |
| RQ5, replay without the model | [rq5-replay.md](rq5-replay.md) | BGE with given helper sets, 22 runs: all six helpers of the successful run, each one left out, the two necessary ones alone, each failed run with its own helpers, each failed run with the two added | `all8-rerun-2026-12-07/stage-5/`, `all8-rerun-2026-12-07/server-runs/` |
| RQ6, sharing helpers across instructions | [rq6-sharing.md](rq6-sharing.md) | BH alone, BH-S and BH-S+ with the pool closed at second 600, draws 22 / 23 / 24; pool size; time to prove the pool again | `all8-rerun-2026-12-07/stage-2/`, `all8-rerun-2026-12-07/server-runs/` |
| RQ6, sharing helpers across instructions | [rq6-pool-helpers-and-cti.md](rq6-pool-helpers-and-cti.md) | Pool helpers that equate the monitored PC with the fetch address; for BGE, the two low PC bits of each counterexample to induction shown to the model and the helpers it answered | `all8-rerun-2026-12-07/stage-2/`, `all8-rerun-2026-12-07/stage-1/tools-global/`, `all8-rerun-2026-12-07/stage-3/tools-global/` |

## From a number to its record

- Each `.md` file ends with a "Records" section that links the record files of every run it shows.
- [paper-index.csv](paper-index.csv) has one row per value shown in this folder: the file it appears in
  (`paper_file`), the table column, instruction, quantity and draw, the value, and the record it is read from:
  `file` (path in the repository), `field` (JSON pointer, or `line:N` of a `.jsonl` file), and for values computed
  from more than one stored field the other fields (`operands`) and the rule (`formula`). The pointer syntax and
  the rules are described at the top of
  [`../all8-rerun-2026-12-07/tools/raw_verify.py`](../all8-rerun-2026-12-07/tools/raw_verify.py).
- The rows are a selection from
  [`../all8-rerun-2026-12-07/raw/raw-index.csv`](../all8-rerun-2026-12-07/raw/raw-index.csv), the index of the whole
  study; [`../all8-rerun-2026-12-07/raw/RAW-DATA.md`](../all8-rerun-2026-12-07/raw/RAW-DATA.md) is its readable
  form, with the reading rule of every table.

A stored record keeps the content it was written with, except that site paths are replaced by the placeholders
`<site-root>` and `<workspace>`.

## Checking and regenerating

From the repository root; Python 3 standard library only, no model checker and no model call.

```text
# re-read every indexed value of the study from its record file (prints the number of rows and of differences)
python3 -I report/all8-rerun-2026-12-07/tools/raw_verify.py report/all8-rerun-2026-12-07/raw/raw-index.csv

# rebuild this folder from the index (refuses if a selected value is missing or a cited record does not exist)
python3 -I report/all8-rerun-2026-12-07/tools/paper_data.py --stamp "$(date)"
```

The index itself is rebuilt from the record files by `report/all8-rerun-2026-12-07/tools/raw_book.py`.

## Results of the study that the paper does not report

They stay where the study wrote them.

| Result | Tables | Records (below `experiments/`) |
|---|---|---|
| Sharing with the pool closed at second 450, and every comparison of total time | `../all8-rerun-2026-12-07/tables/rq4-main.md`, `rq4-per-draw.md`, `rq4-draws-22-24.md`, `rq6-three-draws.md`, `rq6-pool-cost.md`; Table E of `RAW-DATA.md` (columns T = 450) | `all8-rerun-2026-12-07/stage-2/` (files and sessions named `T450`) |
| BH draws 25–27 and the six-draw tables built on them | `../all8-rerun-2026-12-07/tables/rq4-main.md`, `rq4-per-draw.md`, `rq6-pool-cost.md` | `all8-rerun-2026-12-07/stage-1/tools-global/roots/<case>-<25…28>/`, `all8-rerun-2026-12-07/stage-2/` |
| M1 with at most two and at most four helper rounds | `../all8-rerun-2026-12-07/tables/rq5-m1-rounds.md`; Table C2 of `RAW-DATA.md` | `boundary-rfram-2026-12-01/stage-i/`, `stage-o/`, `stage-w/` |
| Replay of the seven failed BGE runs with only the alignment helper added | `../all8-rerun-2026-12-07/tables/rq5-replay.md` (runs named `-align`); Table D of `RAW-DATA.md` | `all8-rerun-2026-12-07/stage-5/runs/*-align/` |
| The earlier series, in which four steps of the global helper loop ran with two engine jobs | `../REPORT.md`, `../REPORT-SHORT.md` | `boundary-rfram-2026-12-01/` |

The table files under `../all8-rerun-2026-12-07/tables/` keep the names they were generated with. Some of them
(`rq1-table1.md`, `rq2-cap4.md`, `rq4-main.md`, `rq4-per-draw.md`, `rq4-draws-22-24.md`) carry the question numbers
of the study's own stages, which differ from the numbers of the paper; the files in this folder use the paper's.
