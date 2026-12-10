**Where the pool helpers come from (T = 600, draws 22–24)**

| Draw | Pool size | ADD | XORI | SRAI | JALR | SW | BGE | ANDI | SB | SLT |
|---|---|---|---|---|---|---|---|---|---|---|
| 22 | 26 | 4 | 2 | 4 | 4 | 1 | 1 | 4 | 4 | 2 |
| 23 | 25 | 4 | 4 | 4 | 2 | 2 | 4 | 2 | 2 | 1 |
| 24 | 26 | 4 | 4 | 4 | 2 | 3 | 2 | 4 | 2 | 1 |

**Pool helpers with a clause equating the monitored PC with the fetch address**

| Draw | Helper | Contributed by | Certified at (s) |
|---|---|---|---|
| 22 | `h_dbgpc_tracks_ibus_adr` | SW | 340.1 |
| 22 | `h_pc_tracks_ibus_adr` | SB | 231.2 |
| 22 | `h_pc_shift_tracks_debug_pc` | SLT | 361.6 |
| 23 | `h_pc_shift_track` | SW | 434.2 |
| 23 | `h_fetch_decode_pc_consistent` | BGE | 337.1 |
| 23 | `h_valid_idle_pc_sync` | SB | 225.6 |
| 24 | `h_pc_serial_update_tracks_debug_pc` | SLT | 295.4 |

**Pool helpers stating PC alignment (two low bits zero)**

| Draw | Helpers |
|---|---|
| 22 | none |
| 23 | none |
| 24 | none |

**BH alone, BGE unit: candidates stating alignment proposed before T = 600**

| Draw | Candidates (round, proposed at, fate) |
|---|---|
| 22 | none |
| 23 | none |
| 24 | none |

Notes.

- Pools: `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-pools.json` (`d<d>-T600.pool`: contributing instruction, helper id and certification second on the case clock), expressions from `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-helpers.json`.
- Helpers are identified by their expression, not by a replay: a match says the helper states the clause, not that the final proof uses it.
- PC = fetch address: the expression contains `<...>debug.pc == <...>ctrl.o_ibus_adr` (either order; whole signals, no bit select, no offset; the clause may sit inside a condition, as in SLT draw 22). SB draw 24 (`h_pc_datapath_contract`) relates the fetch address to `debug.rvfi_pc_rdata + 4`, not to `debug.pc`, and is not counted. Alignment: the expression constrains the two low bits of a signal whose name contains `pc` or `adr` (`[1:0]`, bit 0 or 1, `& 3`, `% 4`), the rule of `rq6-pool-cost.md`.
- BGE unit under BH alone: `experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-<d>/client/cells/a8-g-bge-<d>/` (`h-response.json`, `h2-response.json`). Proposed at = start of the round's gate call (the first step after the model's answer), case clock. Fate: the verdict of the candidate's own helper proof (`calls/*-h-proof-<id>.out`, `child-` for round 2: certified = `proved_global`, refuted = `refuted_global`, pending = `pending_global`), else the round's gate record.
