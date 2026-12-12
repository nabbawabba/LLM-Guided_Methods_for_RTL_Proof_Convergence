| Run | Unit | Helper set | Helpers proved / not | RD s | PC s | Gate wait s | Valid |
|---|---|---|---|---|---|---|---|
| A-31-own | bge-31 | own (7) | 7 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| A-31-align | bge-31 | own (7) + h_pc_word_aligned of bge-35 | 8 / 0 | 59.0 | not proved in 300 s | 0.02 | yes |
| A-32-own | bge-32 | own (1) | 1 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| A-32-align | bge-32 | own (1) + h_pc_word_aligned of bge-35 | 2 / 0 | not proved in 300 s | not proved in 300 s | 0.03 | yes |
| A-33-own | bge-33 | own (6) | 6 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| A-33-align | bge-33 | own (6) + h_pc_word_aligned of bge-35 | 7 / 0 | 48.4 | 48.4 | 0.02 | yes |
| A-34-own | bge-34 | own (1) | 1 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| A-34-align | bge-34 | own (1) + h_pc_word_aligned of bge-35 | 2 / 0 | 110.0 | not proved in 300 s | 0.01 | yes |
| B-35-all | bge-35 | all six | 6 / 0 | 60.9 | 60.9 | 0.01 | yes |
| B-35-wo1 | bge-35 | all but h_decode_matches_rvfi_insn | 5 / 0 | 57.6 | 57.6 | 0.01 | yes |
| B-35-wo2 | bge-35 | all but h_decode_and_pc_tracking | 5 / 0 | 34.7 | not proved in 300 s | 0.01 | yes |
| B-35-wo3 | bge-35 | all but h_ibus_cyc_implies_idle | 5 / 0 | 55.7 | 55.7 | 0.02 | yes |
| B-35-wo4 | bge-35 | all but h_fetch_retire_protocol | 5 / 0 | 45.0 | 45.0 | 0.02 | yes |
| B-35-wo5 | bge-35 | all but h_no_timer_irq | 5 / 0 | 45.3 | 45.3 | 0.02 | yes |
| B-35-wo6 | bge-35 | all but h_pc_word_aligned | 5 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| D-22-own | bge-22 | own (1) | 1 / 0 | not proved in 300 s | not proved in 300 s | 0.01 | yes |
| D-22-align | bge-22 | own (1) + h_pc_word_aligned of bge-35 | 2 / 0 | 89.3 | not proved in 300 s | 0.01 | yes |
| D-23-own | bge-23 | own (4) | 4 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| D-23-align | bge-23 | own (4) + h_pc_word_aligned of bge-35 | 5 / 0 | 47.0 | 47.0 | 0.02 | yes |
| D-24-own | bge-24 | own (3) | 3 / 0 | not proved in 300 s | not proved in 300 s | 0.02 | yes |
| D-24-align | bge-24 | own (3) + h_pc_word_aligned of bge-35 | 4 / 0 | 33.1 | not proved in 300 s | 0.02 | yes |
| C-35-nec | bge-35 | necessary alone: h_decode_and_pc_tracking, h_pc_word_aligned | 2 / 0 | 70.4 | 70.4 | 0.01 | yes |
| E-31 | bge-31 | own (7) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 9 / 0 | 88.6 | 88.6 | 0.02 | yes |
| E-32 | bge-32 | own (1) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 3 / 0 | 94.2 | 94.2 | 0.02 | yes |
| E-33 | bge-33 | own (6) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 8 / 0 | 70.7 | 70.7 | 0.01 | yes |
| E-34 | bge-34 | own (1) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 3 / 0 | 82.0 | 82.0 | 0.02 | yes |
| E-22 | bge-22 | own (1) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 3 / 0 | 104.6 | 104.6 | 0.02 | yes |
| E-23 | bge-23 | own (4) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 6 / 0 | 52.6 | 52.6 | 0.02 | yes |
| E-24 | bge-24 | own (3) + h_decode_and_pc_tracking, h_pc_word_aligned of bge-35 | 5 / 0 | 37.4 | 37.5 | 0.02 | yes |

Times: seconds of the Jasper session from its start (script_start mark) to the property's determination stamp; the helper proofs (alone, 60 s each) come first in the session. Final-proof seconds (from prove_start) and Jasper's own times are in s5-results.json.
