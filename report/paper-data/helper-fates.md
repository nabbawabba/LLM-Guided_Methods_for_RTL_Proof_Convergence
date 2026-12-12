# Helper fates and helper proof call times, 27 BH units (draws 22–24)

Every helper proposed in the global helper loop of the 27 BH units (shared by BH and M2), one row per helper, in the order of the records. Round 1 = first helper round, round 2 = second. Fate: `proved`, `still unproved at 60 s` (the 60 s direct proof on the full design ended undetermined), `rejected before proof` (the admission gate rejected the text; its reason is shown). Jasper s = Jasper's own reported proof time of the helper's 60 s direct proof (two decimals); call wall s = the call's wall time including the queue (one decimal). Empty = no proof call.

| Unit | Round | Helper | Fate | Jasper s | Call wall s | Gate reason (rejected only) |
|---|---|---|---|---|---|---|
| add-22 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.16 | 6.4 |  |
| add-22 | 1 | `h_decode_and_regaddr_match_rvfi_insn` | proved | 0.50 | 7.2 |  |
| add-22 | 2 | `h_fetch_wait_idle` | proved | 0.36 | 6.9 |  |
| add-22 | 2 | `h_fetch_excl_and_add_retire_writes` | proved | 2.02 | 9.1 |  |
| xori-22 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.02 | 6.5 |  |
| xori-22 | 1 | `h_retire_flags_after_cnt_wrap` | proved | 0.02 | 6.2 |  |
| srai-22 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.16 | 6.4 |  |
| srai-22 | 1 | `h_rd_field_matches_rvfi_insn` | proved | 0.01 | 6.3 |  |
| srai-22 | 2 | `h_ibus_cyc_idle_counter` | proved | 0.28 | 7.4 |  |
| srai-22 | 2 | `h_no_new_irq` | proved | 0.02 | 6.1 |  |
| jalr-22 | 1 | `h_insn_decode_consistent` | proved | 0.05 | 6.3 |  |
| jalr-22 | 1 | `h_jalr_pc_at_done` | proved | 12.66 | 19.2 |  |
| jalr-22 | 2 | `h_fetch_implies_idle` | proved | 0.36 | 7.0 |  |
| jalr-22 | 2 | `h_counter_valid_shape` | proved | 0.16 | 6.1 |  |
| sw-22 | 1 | `h_dbgpc_tracks_ibus_adr` | proved | 5.45 | 11.9 |  |
| sw-22 | 1 | `h_pc_plus4_serial_progress` | still unproved at 60 s | 48.30 | 66.2 |  |
| bge-22 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.02 | 6.0 |  |
| bge-22 | 1 | `h_pc_shift_consistent` | still unproved at 60 s | 59.45 | 67.2 |  |
| andi-22 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.02 | 6.4 |  |
| andi-22 | 1 | `h_decode_immdec_match_rvfi_insn` | proved | 0.02 | 6.2 |  |
| andi-22 | 2 | `h_ibus_cyc_implies_idle_core` | proved | 0.39 | 7.1 |  |
| andi-22 | 2 | `h_no_fetch_while_counting` | proved | 0.41 | 7.1 |  |
| sb-22 | 1 | `h_rvfi_valid_cnt_pc_sync` | proved | 0.02 | 6.4 |  |
| sb-22 | 1 | `h_pc_tracks_ibus_adr` | proved | 6.61 | 13.3 |  |
| sb-22 | 2 | `h_cnt_onehot_fetch_idle_noirq` | proved | 0.24 | 6.4 |  |
| sb-22 | 2 | `h_no_spurious_new_irq` | proved | 0.02 | 6.1 |  |
| slt-22 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.96 | 7.3 |  |
| slt-22 | 1 | `h_pc_shift_tracks_debug_pc` | proved | 9.50 | 17.2 |  |
| add-23 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.11 | 6.4 |  |
| add-23 | 1 | `h_immdec_addr_matches_rvfi_insn` | proved | 0.30 | 6.3 |  |
| add-23 | 2 | `h_fetch_wait_is_idle` | proved | 0.36 | 7.2 |  |
| add-23 | 2 | `h_no_irq_and_cnt_consistent` | proved | 0.02 | 6.1 |  |
| xori-23 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.15 | 6.3 |  |
| xori-23 | 1 | `h_decode_opcode_funct3_match` | proved | 0.27 | 6.2 |  |
| xori-23 | 2 | `h_fetch_idle_counter_onehot` | proved | 0.08 | 6.2 |  |
| xori-23 | 2 | `h_fetch_only_when_idle` | proved | 0.42 | 7.0 |  |
| srai-23 | 1 | `h_retire_cycle_ctrl` | proved | 0.03 | 6.3 |  |
| srai-23 | 1 | `h_fetch_wait_idle` | proved | 0.28 | 7.2 |  |
| srai-23 | 2 | `h_decode_matches_rvfi_insn` | proved | 0.02 | 6.2 |  |
| srai-23 | 2 | `h_no_spurious_trap` | proved | 0.02 | 6.0 |  |
| jalr-23 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.05 | 5.9 |  |
| jalr-23 | 1 | `h_jalr_insn_regs_stable` | proved | 0.02 | 6.3 |  |
| sw-23 | 1 | `h_rvfi_valid_cnt_pcr` | proved | 0.02 | 6.3 |  |
| sw-23 | 1 | `h_pc_shift_track` | proved | 7.32 | 15.2 |  |
| bge-23 | 1 | `h_fetch_decode_consistent` | proved | 0.04 | 6.4 |  |
| bge-23 | 1 | `h_fetch_decode_pc_consistent` | proved | 0.04 | 6.2 |  |
| bge-23 | 2 | `h_no_spurious_irq` | proved | 0.02 | 6.2 |  |
| bge-23 | 2 | `h_no_irq_trap_source_consistent` | proved | 5.92 | 13.1 |  |
| andi-23 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.12 | 6.3 |  |
| andi-23 | 1 | `h_decode_rd_ctrl_consistent` | proved | 0.88 | 7.3 |  |
| sb-23 | 1 | `h_valid_cnt_wrapped` | proved | 0.02 | 6.4 |  |
| sb-23 | 1 | `h_valid_idle_pc_sync` | proved | 14.52 | 32.2 |  |
| slt-23 | 1 | `h_pc_shift_track` | still unproved at 60 s | 55.13 | 66.2 |  |
| slt-23 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.41 | 7.1 |  |
| add-24 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.03 | 5.9 |  |
| add-24 | 1 | `h_decode_and_rd_addr_match_rvfi_insn` | proved | 0.02 | 6.2 |  |
| add-24 | 2 | `h_fetch_only_when_idle_counter_onehot` | proved | 0.03 | 6.1 |  |
| add-24 | 2 | `h_retire_implies_idle_fetch` | proved | 0.35 | 7.1 |  |
| xori-24 | 1 | `h_update_rd_cnt_wrap` | proved | 0.02 | 6.0 |  |
| xori-24 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.15 | 6.2 |  |
| xori-24 | 2 | `h_fetch_excludes_execute` | proved | 0.32 | 7.2 |  |
| xori-24 | 2 | `h_no_timer_irq` | proved | 0.02 | 6.1 |  |
| srai-24 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.11 | 6.3 |  |
| srai-24 | 1 | `h_decode_and_regaddr_match_rvfi_insn` | proved | 0.23 | 6.2 |  |
| srai-24 | 2 | `h_ibus_idle_cnt_rf_handshake` | proved | 0.03 | 6.1 |  |
| srai-24 | 2 | `h_active_insn_decode_matches_rvfi` | proved | 0.06 | 6.1 |  |
| jalr-24 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.02 | 6.3 |  |
| jalr-24 | 1 | `h_decode_and_regaddr_match_rvfi_insn` | proved | 0.02 | 6.2 |  |
| sw-24 | 1 | `h_rvfi_valid_retire_ctx` | proved | 0.37 | 7.5 |  |
| sw-24 | 1 | `h_rvfi_valid_fetch_phase` | proved | 0.02 | 6.2 |  |
| sw-24 | 2 | `h_fetch_counter_exclusive` | proved | 0.03 | 6.6 |  |
| sw-24 | 2 | `h_no_new_irq` | proved | 0.02 | 6.2 |  |
| bge-24 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.16 | 6.3 |  |
| bge-24 | 1 | `h_serial_pc_plus4_progress` | rejected before proof |  |  | unsupported_form: unbalanced parentheses: 1 '(' left open |
| bge-24 | 2 | `h_no_spurious_timer_irq` | proved | 0.02 | 6.3 |  |
| bge-24 | 2 | `h_fetch_wait_quiescent` | proved | 0.45 | 7.0 |  |
| andi-24 | 1 | `h_decode_matches_rvfi_insn` | proved | 0.02 | 6.4 |  |
| andi-24 | 1 | `h_decode_and_regaddr_match_rvfi_insn` | proved | 0.02 | 6.3 |  |
| andi-24 | 2 | `h_fetch_idle_counter_rf_handshake` | proved | 0.03 | 6.2 |  |
| andi-24 | 2 | `h_cnt_onehot_and_fetch_idle` | proved | 0.41 | 6.1 |  |
| sb-24 | 1 | `h_cnt_ctrl_consistency` | proved | 0.17 | 7.4 |  |
| sb-24 | 1 | `h_pc_datapath_contract` | proved | 7.63 | 15.3 |  |
| slt-24 | 1 | `h_pc_serial_update_tracks_debug_pc` | proved | 6.86 | 14.3 |  |
| slt-24 | 1 | `h_rvfi_insn_matches_decode_and_no_spurious_jump_trap` | rejected before proof |  |  | candidate id (52 characters) does not match the native helper id h_[A-Za-z0-9_]{1,40} |

**Summary** (counted from the table above)

| Quantity | Value |
|---|---|
| Helpers proposed | 84 |
| Fate `proved` | 79 |
| Fate `still unproved at 60 s` | 3 |
| Fate `rejected before proof` | 2 |
| Median call wall s (n = 82; mean of the two middle values 6.3 and 6.4) | 6.35 |
| Median Jasper s (n = 82; mean of the two middle values 0.12 and 0.15) | 0.135 |

## How the values are read

`E` = `experiments/all8-rerun-2026-12-07`; unit cell = `E/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/`.

- **Helpers and fate**: unit cell `cell.json`, `/b2/batch1/candidates` (round 1) and `/b2/child/candidates` (round 2); fate = `/b2/<batch1|child>/direct/<helper>`: `proved_global` -> proved, `pending_global` -> still unproved at 60 s, `null` -> rejected before proof (reason: the round's gate output `calls/*-gate.out`, `/admission/candidates/[id=<helper>]/reason`).
- **Jasper s**: `calls/NNN-h-proof-<helper>.out` (round 2: `NNN-child-h-proof-<helper>.out`), the JSON object after the first `{`, `/native_events/0/time`.
- **Call wall s**: `cell.json`, `/stages/<h-proof-<helper>|child-h-proof-<helper>>/call/elapsed_seconds_including_queue`.

## Records

Per unit: its `cell.json` and the directory of its call outputs. `paper-index.csv` names the file and field of every single value.

| Unit | Record files |
|---|---|
| add-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-22/client/cells/a8-g-add-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-22/client/cells/a8-g-add-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-22/client/cells/a8-g-add-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-22/client/cells/a8-g-add-22/calls/) |
| xori-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-22/client/cells/a8-g-xori-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-22/client/cells/a8-g-xori-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-22/client/cells/a8-g-xori-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-22/client/cells/a8-g-xori-22/calls/) |
| srai-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-22/client/cells/a8-g-srai-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-22/client/cells/a8-g-srai-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-22/client/cells/a8-g-srai-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-22/client/cells/a8-g-srai-22/calls/) |
| jalr-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-22/client/cells/a8-g-jalr-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-22/client/cells/a8-g-jalr-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-22/client/cells/a8-g-jalr-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-22/client/cells/a8-g-jalr-22/calls/) |
| sw-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-22/client/cells/a8-g-sw-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-22/client/cells/a8-g-sw-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-22/client/cells/a8-g-sw-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-22/client/cells/a8-g-sw-22/calls/) |
| bge-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-22/client/cells/a8-g-bge-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-22/client/cells/a8-g-bge-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-22/client/cells/a8-g-bge-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-22/client/cells/a8-g-bge-22/calls/) |
| andi-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-22/client/cells/a8-g-andi-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-22/client/cells/a8-g-andi-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-22/client/cells/a8-g-andi-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-22/client/cells/a8-g-andi-22/calls/) |
| sb-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-22/client/cells/a8-g-sb-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-22/client/cells/a8-g-sb-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-22/client/cells/a8-g-sb-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-22/client/cells/a8-g-sb-22/calls/) |
| slt-22 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-22/client/cells/a8-g-slt-22/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-22/client/cells/a8-g-slt-22/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-22/client/cells/a8-g-slt-22/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-22/client/cells/a8-g-slt-22/calls/) |
| add-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-23/client/cells/a8-g-add-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-23/client/cells/a8-g-add-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-23/client/cells/a8-g-add-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-23/client/cells/a8-g-add-23/calls/) |
| xori-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-23/client/cells/a8-g-xori-23/calls/) |
| srai-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-23/client/cells/a8-g-srai-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-23/client/cells/a8-g-srai-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-23/client/cells/a8-g-srai-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-23/client/cells/a8-g-srai-23/calls/) |
| jalr-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-23/client/cells/a8-g-jalr-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-23/client/cells/a8-g-jalr-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-23/client/cells/a8-g-jalr-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-23/client/cells/a8-g-jalr-23/calls/) |
| sw-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-23/client/cells/a8-g-sw-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-23/client/cells/a8-g-sw-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-23/client/cells/a8-g-sw-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-23/client/cells/a8-g-sw-23/calls/) |
| bge-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-23/client/cells/a8-g-bge-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-23/client/cells/a8-g-bge-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-23/client/cells/a8-g-bge-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-23/client/cells/a8-g-bge-23/calls/) |
| andi-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-23/client/cells/a8-g-andi-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-23/client/cells/a8-g-andi-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-23/client/cells/a8-g-andi-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-23/client/cells/a8-g-andi-23/calls/) |
| sb-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-23/client/cells/a8-g-sb-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-23/client/cells/a8-g-sb-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-23/client/cells/a8-g-sb-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-23/client/cells/a8-g-sb-23/calls/) |
| slt-23 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-23/client/cells/a8-g-slt-23/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-23/client/cells/a8-g-slt-23/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-23/client/cells/a8-g-slt-23/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-23/client/cells/a8-g-slt-23/calls/) |
| add-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-24/client/cells/a8-g-add-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-24/client/cells/a8-g-add-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-24/client/cells/a8-g-add-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/add-24/client/cells/a8-g-add-24/calls/) |
| xori-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-24/client/cells/a8-g-xori-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-24/client/cells/a8-g-xori-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-24/client/cells/a8-g-xori-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/xori-24/client/cells/a8-g-xori-24/calls/) |
| srai-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-24/client/cells/a8-g-srai-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-24/client/cells/a8-g-srai-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-24/client/cells/a8-g-srai-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/srai-24/client/cells/a8-g-srai-24/calls/) |
| jalr-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-24/client/cells/a8-g-jalr-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-24/client/cells/a8-g-jalr-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-24/client/cells/a8-g-jalr-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/jalr-24/client/cells/a8-g-jalr-24/calls/) |
| sw-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-24/client/cells/a8-g-sw-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-24/client/cells/a8-g-sw-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-24/client/cells/a8-g-sw-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sw-24/client/cells/a8-g-sw-24/calls/) |
| bge-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-24/client/cells/a8-g-bge-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-24/client/cells/a8-g-bge-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-24/client/cells/a8-g-bge-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-24/client/cells/a8-g-bge-24/calls/) |
| andi-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-24/client/cells/a8-g-andi-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-24/client/cells/a8-g-andi-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-24/client/cells/a8-g-andi-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/andi-24/client/cells/a8-g-andi-24/calls/) |
| sb-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-24/client/cells/a8-g-sb-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-24/client/cells/a8-g-sb-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-24/client/cells/a8-g-sb-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/sb-24/client/cells/a8-g-sb-24/calls/) |
| slt-24 | [experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-24/client/cells/a8-g-slt-24/cell.json](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-24/client/cells/a8-g-slt-24/cell.json)<br>[experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-24/client/cells/a8-g-slt-24/calls/](../../experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/slt-24/client/cells/a8-g-slt-24/calls/) |

Generated by `report/all8-rerun-2026-12-07/tools/paper_data.py` from `report/all8-rerun-2026-12-07/raw/raw-index.csv` at Fri Dec 11 20:54:51 PST 2026.
