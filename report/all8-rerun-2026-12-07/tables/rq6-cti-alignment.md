**What the LLM was shown and what it answered, BGE, per helper round** (CTI PC = the two low bits of the monitored PC in the CTI's first frame)

**(a) BH alone, no pool: draws 22–24 (main table) and 31–35 (four rounds)**

| Draw | Round | CTI PC[1:0] | Word aligned | Answered | Candidates stating alignment (fate) |
|---|---|---|---|---|---|
| 22 | 1 | 00 | yes | yes | none |
| 23 | 1 | 00 | yes | yes | none |
| 23 | 2 | 10 | no | yes | none |
| 24 | 1 | 00 | yes | yes | none |
| 24 | 2 | 10 | no | yes | none |
| 31 | 1 | 00 | yes | yes | none |
| 31 | 2 | 00 | yes | yes | none |
| 31 | 3 | 00 (frames differ) | yes | yes | none |
| 31 | 4 | 00 | yes | yes | none |
| 32 | 1 | 00 | yes | yes | none |
| 33 | 1 | 00 (frames differ) | yes | yes | none |
| 33 | 2 | 10 | no | yes | none |
| 33 | 3 | 00 | yes | yes | none |
| 33 | 4 | 10 | no | empty answer | none |
| 34 | 1 | 00 | yes | yes | none |
| 35 | 1 | 00 | yes | yes | none |
| 35 | 2 | 10 | no | yes | none |
| 35 | 3 | 10 | no | yes | `h_pc_word_aligned` (certified) |

| a | Rounds | Misaligned CTI | Answered | Answered, misaligned | States alignment | States alignment, misaligned CTI | Fates |
|---|---|---|---|---|---|---|---|
| Round 1 | 8 | 0 | 8 | 0 | 0 | 0 | — |
| Later rounds | 10 | 6 | 9 | 5 | 1 | 1 | certified |

**(b) BH-S+ (schedule C), pool assumed: draws 22–24**

| Draw | Round | CTI PC[1:0] | Word aligned | Answered | Candidates stating alignment (fate) |
|---|---|---|---|---|---|
| 22 | 1 | 10 | no | yes | `h_pc_word_aligned` (certified), `h_pc_tracks_ibus_adr` (refuted) |
| 23 | 1 | 10 | no | yes | `h_debug_pc_tracks_ibus_adr` (refuted) |
| 23 | 2 | 10 | no | empty answer | none |
| 24 | 1 | 10 | no | yes | `h_pc_aligned_tracks_ibus` (certified) |

| b | Rounds | Misaligned CTI | Answered | Answered, misaligned | States alignment | States alignment, misaligned CTI | Fates |
|---|---|---|---|---|---|---|---|
| Round 1 | 3 | 3 | 3 | 3 | 3 | 3 | certified, refuted, refuted, certified |
| Later rounds | 1 | 1 | 0 | 0 | 0 | 0 | — |

Notes.

- Records: for each round k, the request the LLM was shown (`h-request.json` for round 1, `h<k>-request.json` after) and its answer (`h-response.json`, `h<k>-response.json`), in the cells `experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/bge-<d>/client/cells/a8-g-bge-<d>/` (draws 22–24), `experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/bge-<d>/client/cells/a8q-g-bge-<d>/` (draws 31–35) and `experiments/all8-rerun-2026-12-07/stage-2/p2/cells/s2c-d<d>-bge/` (BH-S+). A round exists when its request file exists.
- Word aligned: in the request's CTI (`context.trace.frames`), frame 0 (the first prefix frame, the state the induction step starts from), the value of `wrapper.uut.cpu.gen_debug.debug.pc` has its two low bits 00. "(frames differ)" marks a CTI whose later frames have other low bits.
- Answered: the response file holds at least one candidate ("empty answer": a response with none).
- States alignment: a candidate expression constrains the two low bits of a signal whose name contains `pc` or `adr` (`[1:0]`, bit 0 or 1, `& 3`, `% 4`), the rule of `rq6-pool-cost.md`. On every candidate in this table a stricter rule (those bits compared with zero) gives the same result.
- Fate: the verdict of the candidate's own helper proof on the full design (`calls/*-<prefix>h-proof-<id>.out`, prefix none / `child-` / `ag<k>-` for round 1 / 2 / k; certified = `proved_global`, refuted = `refuted_global`, pending = `pending_global`), else the round's gate record.
- Draws 25–27 are available in the code (`collect_cti(a_draws=..., b_draws=...)`) and are not in this table.
