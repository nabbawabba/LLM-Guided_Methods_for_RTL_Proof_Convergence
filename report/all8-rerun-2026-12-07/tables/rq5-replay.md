**Stage 5. BGE replay on the all-8 draws** (no model call; full design, 8 engine jobs; one Jasper session per run; seconds of the session from its start)

**(i) Necessity: the successful draw (bge-35), all six helpers and each one left out**

| Run | Helper set | RD | PC |
|---|---|---|---|
| B-35-all | all six | 60.9 | 60.9 |
| B-35-wo1 | all but h_decode_matches_rvfi_insn | 57.6 | 57.6 |
| B-35-wo2 | all but h_decode_and_pc_tracking | 34.7 | not proved in 300 s |
| B-35-wo3 | all but h_ibus_cyc_implies_idle | 55.7 | 55.7 |
| B-35-wo4 | all but h_fetch_retire_protocol | 45.0 | 45.1 |
| B-35-wo5 | all but h_no_timer_irq | 45.3 | 45.3 |
| B-35-wo6 | all but h_pc_word_aligned | not proved in 300 s | not proved in 300 s |

**(ii) Sufficiency: the two necessary helpers alone**

| Run | Helper set | RD | PC |
|---|---|---|---|
| C-35-nec | `h_decode_and_pc_tracking`, `h_pc_word_aligned` | 70.4 | 70.4 |

**(iii) Transfer: each failed unit's own helpers, plus the alignment helper, plus both necessary helpers** (RD / PC)

| Unit | Own helpers | Own only | + `h_pc_word_aligned` | + both necessary helpers |
|---|---|---|---|---|
| bge-31 | 7 | not proved in 300 s / not proved in 300 s | 59.0 / not proved in 300 s | 88.6 / 88.6 |
| bge-32 | 1 | not proved in 300 s / not proved in 300 s | not proved in 300 s / not proved in 300 s | 94.2 / 94.2 |
| bge-33 | 6 | not proved in 300 s / not proved in 300 s | 48.4 / 48.4 | 70.7 / 70.7 |
| bge-34 | 1 | not proved in 300 s / not proved in 300 s | 110.0 / not proved in 300 s | 82.0 / 82.0 |
| bge-22 | 1 | not proved in 300 s / not proved in 300 s | 89.3 / not proved in 300 s | 104.6 / 104.6 |
| bge-23 | 4 | not proved in 300 s / not proved in 300 s | 47.0 / 47.0 | 52.6 / 52.6 |
| bge-24 | 3 | not proved in 300 s / not proved in 300 s | 33.1 / not proved in 300 s | 37.4 / 37.5 |

Notes.

- Source: `experiments/all8-rerun-2026-12-07/stage-5/checks/s5-results.json` (29 runs, all valid, width read back as 8 at the start and end of every session); protocol `experiments/all8-rerun-2026-12-07/stage-5/PROTOCOL.md`. Runs are one measurement each.
- Seconds are session seconds: from the session's start mark (first `cf_mark` `script_start`) to the property's determination stamp (first `cf_determined` of the target), both in milliseconds in the run's `events.jsonl` (copied from the server to `server-runs/<run directory>`), rounded once, half up, to 0.1 s. The stage tool stored them rounded to 0.01 s; rounding that stored value again would show a different tenth for: B-35-wo4 PC: 45.1 s (stored 45.05, which would show 45.0). Each helper of the set is first proved alone (60 s each, none assumed), then RD and PC are proved with the proved helpers assumed, with a 300 s limit; "not proved in 300 s" refers to that final proof. Final-proof seconds alone are in the JSON (`result.<RD|PC>.final_s`).
- Own helpers: the helpers the unit certified (a helper left pending at a fork is not included). bge-31 to bge-34 are cap-4 units (RQ2), bge-22 to bge-24 the cap-2 units of the main table.
- The set with both necessary helpers (runs E) was added after the leave-one-out (B) and the sufficiency run (C) were seen (protocol, addendum 2); it is a follow-up, not a registered reading.
- The two necessary helpers, verbatim from bge-35's records (`experiments/all8-rerun-2026-12-07/stage-3/tools-global/q/roots/bge-35/client/cells/a8q-g-bge-35/final-shared.json`):
  - `h_decode_and_pc_tracking`: `((wrapper.uut.cpu.gen_debug.debug.rvfi_insn == 0) || ((wrapper.uut.cpu.decode.opcode == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 2) & 31)) && (wrapper.uut.cpu.decode.funct3 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 12) & 7)) && (wrapper.uut.cpu.decode.op20 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 20) & 1)) && (wrapper.uut.cpu.decode.op21 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 21) & 1)) && (wrapper.uut.cpu.decode.op22 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 22) & 1)) && (wrapper.uut.cpu.decode.op26 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 26) & 1)) && (wrapper.uut.cpu.decode.imm30 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 30) & 1)) && (wrapper.uut.cpu.immdec.gen_immdec_w_eq_1.imm31 == ((wrapper.uut.cpu.gen_debug.debug.rvfi_insn >> 31) & 1)))) && (wrapper.uut.i_rst || wrapper.uut.cpu.ctrl_pc_en || wrapper.uut.cpu.gen_debug.debug.rvfi_valid || (wrapper.uut.cpu.gen_debug.debug.pc == wrapper.uut.cpu.ctrl.o_ibus_adr))`
  - `h_pc_word_aligned`: `(((wrapper.uut.cpu.gen_debug.debug.pc & 3) == 0) && (wrapper.uut.i_rst || wrapper.uut.cpu.ctrl_pc_en || ((wrapper.uut.cpu.ctrl.o_ibus_adr & 3) == 0)))`
