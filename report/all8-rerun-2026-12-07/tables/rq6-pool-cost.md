**BH-S: cost of re-proving the shared pool, and PC-alignment facts** (draws 22–27; T = time at which the pool is closed; one BH-S session per instruction)

| Draw | T | Sessions | Pool size | Re-proof seconds, median (range) | Pool helpers stating PC alignment |
|---|---|---|---|---|---|
| 22 | 450 | 8 | 24 | 66.4 (60.6–74.6) | none |
| 22 | 600 | 7 | 26 | 73.8 (63.5–79.7) | none |
| 23 | 450 | 8 | 23 | 86.6 (78.6–93.6) | none |
| 23 | 600 | 7 | 25 | 94.7 (79.8–96.7) | none |
| 24 | 450 | 7 | 20 | 44.6 (43.8–45.0) | none |
| 24 | 600 | 7 | 26 | 56.9 (56.5–57.2) | none |
| 25 | 450 | 6 | 23 | 51.9 (51.5–52.1) | none |
| 25 | 600 | 6 | 25 | 56.8 (55.4–56.9) | none |
| 26 | 450 | 8 | 18 | 39.8 (38.9–40.7) | none |
| 26 | 600 | 8 | 24 | 50.8 (50.4–52.0) | none |
| 27 | 450 | 7 | 17 | 39.7 (39.3–40.7) | none |
| 27 | 600 | 6 | 24 | 52.3 (51.8–53.6) | none |

**BH-S+ (schedule C, T = 600): the BGE cell's first learning round**

| Draw | Candidates in round 1 | Stating PC alignment (result on the full design) | Certified | BGE RD / PC |
|---|---|---|---|---|
| 22 | 2 | `h_pc_word_aligned` (proved_global), `h_pc_tracks_ibus_adr` (refuted_global) | 1 | 1,030 / 1,030 |
| 23 | 2 | `h_debug_pc_tracks_ibus_adr` (refuted_global) | 1 | — / — |
| 24 | 2 | `h_pc_aligned_tracks_ibus` (proved_global) | 2 | 1,035 / 1,035 |
| 25 | 2 | `h_dbg_pc_aligned` (proved_global), `h_pc_rotation_aligned` (proved_global) | 2 | 1,026 / 1,026 |
| 26 | 2 | `h_ibus_adr_rotating_alignment` (proved_global), `h_pc_shadow_and_alignment` (proved_global) | 2 | 1,035 / 1,035 |
| 27 | 2 | `h_pc_word_aligned` (proved_global), `h_pc_shadow_matches_ibus` (proved_global) | 2 | 965 / 965 |

Notes.

- Sources: `experiments/all8-rerun-2026-12-07/stage-2/bhs/collect.json` (one record per BH-S session: `pool`, `pool_size`, `pool_phase_s`), `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-helpers.json` (the helper expressions), `experiments/all8-rerun-2026-12-07/stage-2/p2/cells/s2c-d<d>-bge/cell.json` (`rounds[0].candidate_list`, `rounds[0].direct`, `credits`).
- Re-proof seconds = `pool_phase_s`: the time the session spends proving the pool helpers on the instruction's own design before its final proof; median and range over the instructions run at that T. Every pool helper was proved in every session.
- Each session's re-proof seconds are read from its run directory, copied from the server to `server-runs/<run directory>` (the one named in `collect.json` `run_dir`, matched by its last path component): `epoch_ms` / 1000 of the last `cf_mark` `prove_start` in `events.jsonl` minus the session start (`manifest.json` `created_utc` + `queue_seconds`), rounded once, half up, to 0.1 s (median and range from these values). `collect.json` stores `pool_phase_s` rounded to 0.01 s; rounding that stored value again would show a different tenth for: S-d22-T600-bge: 77.6 s (stored 77.65, which would show 77.7); S-d22-T600-andi: 75.4 s (stored 75.35, which would show 75.3); S-d25-T600-jalr: 56.7 s (stored 56.75, which would show 56.8); S-d26-T450-xori: 40.4 s (stored 40.45, which would show 40.5); S-d26-T600-srai: 50.7 s (stored 50.65, which would show 50.6); S-d27-T450-xori: 39.7 s (stored 39.65, which would show 39.6).
- "Stating PC alignment" is a search of the expressions, not of the names: an expression that constrains the two low bits of a signal whose name contains `pc` or `adr` (`[1:0]`, bit 0 or 1, `& 3`, `% 4`).
- BGE RD / PC: the BH-S+ credit (`credits.<rd|pc>.case_s`, case clock; "—" = not credited). In every proved draw the credit came from the learning lane's retry after the alignment helper was certified (`how`: retry).
- Open BGE: draw 23: the alignment candidate `h_debug_pc_tracks_ibus_adr` was refuted on the full design (`refuted_global`: the whole expression is false in the original design, which also states more than alignment; the record does not say which part fails). Later rounds: round 2: the model returned no candidate (`empty_batch`); round 3: not requested, the counterexample to induction repeated (`repeated_cti`). The learning lane ended (`lanes_ended`, lane A `repeated_cti`) at session second 631; the pool final did not prove BGE.
