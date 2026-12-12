# Experiments

Drivers, dispatchers, readers and collected result data of the December study reported in
[report/REPORT.md](../report/REPORT.md) (short version: [report/REPORT-SHORT.md](../report/REPORT-SHORT.md)), and of its
rerun with eight engine jobs in every step, reported in
[report/all8-rerun-2026-12-07/REPORT.md](../report/all8-rerun-2026-12-07/REPORT.md). The rerun has its own index:
[all8-rerun-2026-12-07/README.md](all8-rerun-2026-12-07/README.md); the rest of this file describes the earlier series.

Setting: SERV, riscv-formal RD and PC checks for nine instructions (ADD, XORI, SRAI, JALR, SW, BGE, ANDI, SB,
SLT), Cadence Jasper with eight engine jobs per call, 1,800 s per instruction including all learning.
Cut 1 frees the outputs of `rf_ram`; Cut 2 frees the outputs of `rf_ram_if`.

## Layout

```text
experiments/
├── all8-rerun-2026-12-07/stage-*/       the rerun: protocols, tools and the records its reported values are read from
├── boundary-rfram-2026-12-01/stage-*/   one folder per experiment stage behind the earlier report
│   ├── tools/, tools-global/            drivers, server-side tools, readers, pins, unit tests
│   ├── dispatch*.py                     launch orchestration for a whole stage
│   ├── seeds/, contracts/, sets/        small inputs of no-model replays (stages X, R, AD)
│   ├── *.json, *.tsv                    collected results of the stage
│   └── reports/                         per-cell reader output (stages I, O, U, W, AI)
├── matched-serv-2026-11-29/             support code of November that the December drivers import
├── mechanism-iteration-2026-11-30/      (same)
├── report-evaluation-2026-11-30/        (same)
└── serv-proof-pilot-2026-11-29/         (same)
```

This tree mirrors the research workspace the experiments ran from. Drivers find each other by relative path
(`experiments/` plays the role of the workspace root), and a stage usually imports the driver of an earlier stage
unchanged, checks its sha256, and changes a few settings in its own process. The files therefore keep their
original relative layout; do not move or reformat them. The versions that ran are in the project archive. The
four folders of November dates are not studies of this repository: they hold only the files reached by that
import chain.

Docstrings and comments mention `PROTOCOL.md`, `RESULTS.md`, `LOG.md` and similar notes of each stage. Those are
research notes kept in the project archive, not in this repository.

Not in the repository: raw Jasper runs, logs and traces, model transcripts, per-cell working records and the
research notes. They are kept in the project archive outside Git.

Of the stored records, the tree holds the files that the data index
(`report/all8-rerun-2026-12-07/raw/raw-index.csv`) and its generator read. The other files of the run folders are
in this repository's history at commit `5f66e0e`; see
[all8-rerun-2026-12-07/README.md](all8-rerun-2026-12-07/README.md#records).

## Site settings

The drivers read two site settings.

- **Site root.** The project root on the EDA hosts is read from the environment variable `CIV_SITE_ROOT`,
  otherwise from the one-line file `~/.civ_site_root`. A script stops with a message when neither gives an
  absolute path. The value is the project root on the hosts, also when it is set on the launching (client)
  machine, because the drivers use it to build remote commands. ssh does not forward the environment, so the
  hosts need the `~/.civ_site_root` file (the hosts share one home directory).
- **Model client.** The `claude` command-line client is taken from `CIV_CLAUDE_BIN`, otherwise from `PATH`.

Consequences:

- Importing a driver, running a stage's own unit tests, or asking a driver for `--help` needs the site root
  setting, because it is read when the module loads.
- A site root path that contains spaces is not supported by the shell scripts.
- The host names `eda-1` to `eda-4` in the drivers are ssh aliases of the site. Stored records name the host a
  cell ran on by its full name (`eda-N.EECS.Berkeley.EDU`).
- Continuing an old local run directory whose stored config recorded another `claude` path needs
  `CIV_CLAUDE_BIN` set to that recorded value.

Layout below the site root:

```text
<site-root>/
├── artifacts/                  native runs, model and proof evidence
├── worktrees/<name>            detached worktrees at pinned commits
├── references/                 pinned upstream checkouts, e.g. references/cill-exp
├── research-notes/workspace/   mirror of this repository's experiments/ directory; several drivers read it on the hosts
└── cadencerc                   Cadence setup script
```

## What a run needs

- The four EDA hosts with the shared site root, Jasper and the site settings above.
- A checkout of the repository at the commit a driver pins, in two places: next to the driver on the launching
  machine (`stage-*/client*`) and as a detached worktree on the hosts (`<site-root>/worktrees/<name>`). Each
  driver's docstring names its pin file and both locations.
- All Jasper calls go through `civ.runner` and the shared gate (at most ten concurrent sessions project-wide).
- Arms that learn (BC, BH, M1, M3) call the LLM. Their candidates differ from run to run, so a rerun reproduces the
  procedure and not the exact times; the report gives three draws for this reason. Stages marked "no" below call
  no model and replay stored proof scripts or stored helper sets.

The commit ids the drivers pin (about 25 worktree names and commits; stage X alone ran on six code versions) belong
to the development history, which is kept in the project archive and is not part of this repository's history.
Reproducing a recorded run exactly therefore needs the archived worktrees at those commits, the `experiments/`
mirror on the hosts, and the original artifacts. Running a driver against a current checkout with updated pins is
a new experiment, not a reproduction.

Each driver documents its usage in its docstring; most have a `plan-check` or `--dry` mode that starts nothing.

Caution: the stage dispatchers (`stage-*/dispatch*.py`) are launch scripts. Several of them (stages O, P, U, V, W,
X, Z, AD, AE, AH) need no arguments and begin their preflight and launch loop as soon as they are executed. Read a
dispatcher before running it, and do not import or execute one to inspect it.

The tests next to the drivers (`test_*.py`, `test_*.sh`) are a mix of offline unit tests and checks that read
stored run records over ssh or need the pinned client checkout. All need the site root setting, and the second
kind fails without the project archive. Read a test before running it.

## Stored records

In the stored result records (collected JSON, plans, stored proof scripts) the site root is written as
`<site-root>` and the launching machine's workspace as `<workspace>`; numbers and verdicts are unchanged. Hash
values recorded inside result records describe the files as they ran, with the real paths. The stored plans and
proof scripts (for example `stage-ad/sets/*/`) are therefore copies for reading and must not replace the
originals in the artifact area on the hosts. The sha256 values that scripts use to check each other (pin files,
constants) and the derivation diffs next to derived scripts (`*.diff`) match the files in this repository.

## How each method is run (Cut 1)

| Method | Entry point | What it does |
|---|---|---|
| B0 | `stage-z/tools/zb0run.sh`, `stage-ai/tools/aib0run.sh` | `civ.serv_b0` on the full design, RD and PC, 1,800 s |
| BC | `stage-i/tools/ri_local.py run --label BC --case <case> --host <host>` | contract rounds on the cut model, then the final proof on the cut model |
| M1 | `stage-i/tools/ri_local.py run --label M1R ...`; round cap 4: `stage-w/tools/rw_local.py run ...` | BC plus helper rounds on the cut model |
| BH (= M2 here) | `stage-p/tools-global/sp.py` (first six instructions: `stage-i/tools-global/si.py`; all nine: `stage-u/tools-global/su_g.py`), subcommands `verify, check, stage, preflight, run, attrib, report` with `--root <case>-<draw>` (`si.py`: `--root <case>`) | helper rounds on the full design, final proof on the full design; a stuck helper would be retried on the cut (M2), which happened in 1 of 47 runs |
| M3 | the BH cell, plus `stage-p/tools/rp_con.py learn` and `stage-p/tools/rp_m2c2.py m2c` | the contract is learned in parallel with BH's helper rounds; a waiter starts the final proof on the cut model once helpers and contract both exist |

Whole-stage launchers: `stage-z/dispatch.py` (second draws), `stage-ai/dispatch-ai.py m1 bc b0` (third draw of M1,
BC, B0), `stage-ae/dispatch-ae.py` (third draw of BH and M3, with a third final on Cut 2).

## Stage index

"Pinned" lists the repository commits the stage's drivers ran on. These ids are provenance: they name commits of
the archived development history (see above), not of this repository. "Model" says whether the stage calls the LLM.

### Main comparison at Cut 1 (report section 3)

| Stage | Content | Model | Pinned |
|---|---|---|---|
| I | all arms, first draw, six instructions | yes | 1dd8587, 3bccd14, 11404b2 |
| O | second draw of BC and M1 | yes | 3bccd14 |
| P | BH and M3 on a shared learning prefix | yes | 1dd8587, 1b2a138 |
| U | ANDI, SB, SLT, all arms | yes | 3bccd14, 1b2a138, 1dd8587 |
| Z | second draws | yes | as I, P, U; B0 at 55e0633 |
| AI | third draw of M1, BC and B0 | yes (B0: no) | 3bccd14, 55e0633 |
| AE | third draw of BH and M3, plus M3 at Cut 2 (report Table 7) | yes | 1dd8587, 1b2a138, 2081ff8 |
| AF | proof times of every helper candidate; how often the cut step of M2 triggers (Table 2) | no | reads stored runs |
| AA | every stored helper set, final proof repeated on the full design and on the cut model (Table 3b) | no | stored scripts |
| L, M | earlier forms of M3; kept: the global-helper tools the report's runs used and the support files stage P's tests need | yes | 1dd8587, 1b2a138 |
| Y | one exercise of M2's fork step by replay of a stored stage-M fork (not a fresh draw) | no | stored run |

### More helper rounds (section 4)

| Stage | Content | Model | Pinned |
|---|---|---|---|
| W | M1 with a round cap of 4 | yes | 62f5e4b |
| AG | BH and M3 with a round cap of 4 | yes | bd91ea3, 1dd8587, 1b2a138 |
| AJ | three more BGE draws at cap 4 | yes | bd91ea3, 1b2a138 |
| AK | JALR with RD as the driving target, cap 4 | yes | bd91ea3 |

### Cut 2, `rf_ram_if` (section 5)

| Stage | Content | Model | Pinned |
|---|---|---|---|
| R | three hand-written reference contract sets (`stage-r/contracts/{r1x,r2,r3}.json`) and the classifier `stage-r/tools/rana.py` | no | 1b2a138 |
| V | contract rounds on Cut 2 from scratch | yes | 464dd60 |
| X | contract rounds with a divergence report, relevance filter, scope sources, feedback inputs, up to ten rounds, and reused (seed) contracts | yes | 87a07f1, fa7ffe0, dfd6a61, bd4bd94, aab12d1, 2081ff8 |
| AB | learned contract set against a hand-written reference set | no | 1b2a138 |
| AC | reuse of a learned contract set on other instructions | no | aab12d1 |
| AD | stored global helper sets on the Cut 2 model with the reused contract set | no | stored scripts |
| AH | contracts added as assumptions on the full design (section 7.2) | no | stored scripts |

### Helper sharing and helper quality (sections 6 and 7)

| Stage | Content | Model | Pinned |
|---|---|---|---|
| AR | BH plus a helper pool shared across the nine instructions, three draws | no | bd91ea3 |
| AL | which helpers of the successful BGE draw the proof needs | no | bd91ea3 |
| AM, AN | transfer of helper sets to other instructions; leave-own-helpers-out; cut model against full design with strong helpers | no | bd91ea3 |
| AS | helper sets of stage AQ without the learning clock, and shared | no | bd91ea3 |
| AO | census of stored CTIs and the facts proposed for them | no | none |
| AP | stored helper requests asked again with state export and "one fact per anomaly" | yes | bd91ea3, 0ef5890 |
| AQ | timed BH cells with "one fact per anomaly" | yes | bd91ea3, f3bb16a |

### Shared files from development stages

Of these stages only the files that later stages use are in the repository.

| File | Used by |
|---|---|
| `stage-c/tools/rc_extract.py` | run over ssh by `stage-i/tools/ri_report.py` |
| `stage-g1/tools/g1brun1800.sh` | the first-draw B0 command (1,800 s, eight jobs); base of stage N's script |
| `stage-n/tools/nb0run.sh` | base of stage U's B0 script `stage-u/tools/ub0run.sh`; `stage-u/tools/test_ub0.sh` compares the two commands and `stage-u/tools/test_su.py` checks its sha256 |
| `stage-t/tools/t2run.sh`, `stage-t/tools/t4watch.py` | stages AA and AH run copies of them on the hosts (later no-model stages call through stage AA's copies) |
| `stage-q/tools/q2.py` | imported by `stage-r/tools/rana.py` |
| `stage-l/tools-global/`, `stage-m/tools-global/`, `stage-m/tools/rm_con.py` and its support files | the global-helper tools of the report's runs; `rm_con.py` is imported by `stage-p/tools/test_rp.py` |

## Reading results

Every stage has a reader that prints its tables from the collected data or from the server records, for example:

```bash
python3 -B stage-ar/tools/ar_show.py --ssh-host eda-3                    # helper pool (report Table 10)
python3 -I stage-aa/tools/aa_show.py --ssh-host eda-3                    # fixed helper sets (Table 3b)
python3 -B stage-ag/tools/ag_show.py --summary --ssh-host eda-3           # BH and M3 at cap 4
python3 -B stage-ae/tools/ae_show.py --summary --ssh-host eda-3           # third BH / M3 draw
```

Run them from `experiments/boundary-rfram-2026-12-01/` with the site settings in place. Readers given
`--ssh-host` read the stored run records in the project archive on the server.

## Reproducing a no-model experiment

The no-model stages are the quickest check that a setup reproduces the report. Stage AR, as an example:

```bash
python3 -I stage-ar/tools/ar_server.py plan        # on an EDA host: what would be built, writes nothing
python3 -B stage-ar/dispatch-ar.py --all --dry     # what would be launched
python3 -B stage-ar/dispatch-ar.py --all           # build the pools, run one session per instruction and draw
python3 -B stage-ar/tools/ar_show.py --ssh-host eda-3
```

The helper list `stage-ar/helpers.json` was gathered from stored helper runs of earlier stages (`stage-ar/tools/ar_gather.py`), and the server tool proves against the pinned worktree, so the run needs the project archive on the hosts. Verdicts should match
`stage-ar/collect.json`; times vary by a few seconds between repeats.
