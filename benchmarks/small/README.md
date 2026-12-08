# Small multi-module benchmarks for the model comparison

Six small designs, each needing a cross-module helper (the target alone is not inductive).
The first four are easy for Jasper and serve as controls; the two data benchmarks need helpers
about memory contents and are the hard cases.

| Benchmark | Origin | Target | Cut candidates | Flows |
|---|---|---|---|---|
| `credit_fifo` | ours | no push while full | `u_ret`, `u_src` | BH, BC, M1 |
| `sync_fifo` | ours (textbook design, split controllers) | occupancy matches `full`/`empty` | `u_mem` (cheap), `u_rd`, `u_wr` | BH, BC, M1 |
| `rr_arbiter` | ours | at most one client busy | `u_ptr` (cheap), one client, `u_arb` | BH, BC, M1 |
| `ibex_prefetch` | lowRISC Ibex (Apache-2.0) | lowRISC's `IbexFetchFifoPushFull` | none | BH |
| `credit_fifo_order` | ours (`credit_fifo` + checker) | items come out in order (sequence numbers) | `u_ret`, `u_src` | BH, BC, M1 |
| `sync_fifo_data` | ours (`sync_fifo` + tracker) | a tracked item comes out unchanged (data integrity) | `u_mem`, `u_rd`, `u_wr` | BH, BC, M1 |

## Layout

```
<name>/
├── design.sv            the design — the only RTL that goes into a prompt (no comments)
├── design_renamed.sv    same design, every identifier neutral (m0, s3, p1, ...) — for name-leak runs
├── case.json            in the format of examples/cti/flow/case.json (rtl, top, target, clock, reset)
├── case_renamed.json    the same for design_renamed.sv
├── cuts.json            instance paths that can be cut (for the harness, not the prompt)
└── oracle/              NEVER in a prompt: description, hand-written helper, expected contracts,
                         Yosys check config, rename map
tools/
├── yosys_check.py       runs the four checks for one benchmark
├── check_renamed.py     slang + the same Yosys checks on the renamed variant
├── make_renamed.py      regenerates design_renamed.sv / case_renamed.json / oracle/rename_map.json
├── sanitize.py, strip_comments.py
├── flatten_ibex.py      rebuilds ibex_prefetch/design.sv from a pinned Ibex checkout
└── ibex_wrapper.sv      the Ibex environment (bus assumptions), appended by flatten_ibex.py
```

## Rules so the LLM gets no hints

- Prompts may contain `design.sv` (or `design_renamed.sv`) and the tool's own traces only.
- Never `oracle/`, never this README.
- The RTL has no comments. Names are ordinary design names (`credits`, `wptr`); the renamed
  variant removes even those.
- The Ibex design keeps lowRISC's original assertion names, as in upstream.

## What was checked (from this folder: `python3 tools/yosys_check.py <name>`)

| Check | Meaning | All six |
|---|---|---|
| bmc | no assertion fails within 12–14 cycles of reset | yes |
| escape | a state that satisfies the target, is unreachable, can repeat, and leads to a violation: plain induction fails at every depth | yes |
| helper | target + hand-written helper (`oracle/README.md`) is inductive | yes |
| wrong | a deliberately false helper is caught (shows the checker reads the right signals) | yes |

Also: `slang` parses and elaborates every `design.sv` and `design_renamed.sv` with no errors or
warnings. Each renamed variant passes the same four checks with its names mapped back.

## Other folders

- `calibration/`: Jasper alone, with oracle helpers, and with cuts, at each size.
- `flows/`: BH with each model (see `flows/README.md`).
- `cuts/`: cut experiment without models.

Requirements for the checks: `pip install yowasp-yosys pyslang`.
