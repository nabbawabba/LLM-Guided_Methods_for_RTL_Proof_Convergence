**BC and M1 at two cuts** (RD / PC; seconds on the case clock; "—" = not proved in 1,800 s; "false" = the contract rounds ran out with a false counterexample still present; "n.r." = not run. Cut 1: draws 41 / 42 / 43 of the all-8 rerun; Cut 2: one draw per cell, December 2)

| Case | Row | BC, Cut 1 | BC, Cut 2 from scratch | BC, Cut 2 contract given | M1, Cut 1 | M1, Cut 2 from scratch | M1, Cut 2 contract given |
|---|---|---|---|---|---|---|---|
| ADD | RD | — / — / — | false | — | 614 / 603 / 604 | false | 554 |
|  | PC | — / — / — | 1,517 | — | 1,357 / 1,066 / 1,322 | 1,718 | — |
|  | Contract complete at | 195 / 206 / 206 | not complete (4 rounds; final from 764) | 134 | 207 / 200 / 203 | not complete (4 rounds; final from 887) | 140 |
| XORI | RD | — / 1,038 / — | false | — | 562 / 599 / 599 | false | 516 |
|  | PC | — / 1,614 / — | false | — | 1,215 / 884 / 1,232 | 1,518 | 1,266 |
|  | Contract complete at | 211 / 202 / 191 | not complete (4 rounds; final from 697) | 135 | 203 / 201 / 204 | not complete (4 rounds; final from 853) | 140 |
| SRAI | RD | 203 / 202 / 197 | false | 242 | 196 / 209 / 212 | false | 1,115 |
|  | PC | 1,301 / 968 / 1,077 | 1,611 | 1,401 | 1,163 / 1,021 / 1,145 | 1,609 | — |
|  | Contract complete at | 203 / 202 / 197 | not complete (4 rounds; final from 907) | 132 | 196 / 209 / 212 | not complete (4 rounds; final from 887) | 139 |
| JALR | RD | — / — / — | false | — | — / — / — | false | — |
|  | PC | 589 / 589 / 605 | false | 593 | 337 / 339 / 332 | false | 329 |
|  | Contract complete at | 140 / 140 / 157 | not complete (4 rounds; final from 759) | 133 | 157 / 162 / 149 | not complete (4 rounds; final from 735) | 140 |
| SW | RD | 141 / 153 / 140 | false | 134 | 154 / 150 / 156 | false | 140 |
|  | PC | — / — / — | false | — | — / — / — | false | — |
|  | Contract complete at | 141 / 153 / 140 | not complete (4 rounds; final from 748) | 134 | 154 / 150 / 156 | not complete (4 rounds; final from 722) | 140 |
| BGE | RD | — / — / — | false | — | — / — / — | false | — |
|  | PC | — / — / — | false | — | — / — / — | false | — |
|  | Contract complete at | 146 / 152 / 156 | not complete (4 rounds; final from 825) | 152 | 155 / 159 / 163 | not complete (4 rounds; final from 718) | 156 |
| ANDI | RD | 917 / 910 / 639 | n.r. | — | 626 / 617 / 610 | n.r. | 539 |
|  | PC | 1,516 / 1,639 / 1,116 | n.r. | — | 1,094 / 1,101 / 887 | n.r. | 1,196 |
|  | Contract complete at | 201 / 194 / 192 | n.r. | 142 | 215 / 209 / 214 | n.r. | 143 |
| SB | RD | 71 / 71 / 70 | n.r. | 136 | 80 / 80 / 78 | n.r. | 140 |
|  | PC | 449 / 230 / 498 | n.r. | 1,036 | 855 / 285 / 665 | n.r. | — |
|  | Contract complete at | 71 / 71 / 70 | n.r. | 136 | 80 / 80 / 78 | n.r. | 140 |
| SLT | RD | 201 / 201 / 198 | n.r. | 134 | 195 / 202 / 210 | n.r. | 135 |
|  | PC | 731 / 693 / 963 | n.r. | 1,224 | 1,032 / 776 / 751 | n.r. | 1,222 |
|  | Contract complete at | 201 / 201 / 198 | n.r. | 134 | 195 / 202 / 210 | n.r. | 135 |
| **Proved** | | 10 / 12 / 10 of 18 | 2 of 12 | 8 of 18 | 14 / 14 / 14 of 18 | 3 of 12 | 11 of 18 |

Notes.

- Cut 1 (`rf_ram`): stage-4 cells `a8-<bc|m1r>-<case>-<41|42|43>` (the registered technical repeat draw 53 replaces draw 43 where stage 4 registered one); RD / PC from the cell's own record `experiments/all8-rerun-2026-12-07/stage-4/cells/<cell>/fresh.json` (`credit.<prop>.offset_seconds`) rounded once to a whole second, as in Table 1.
- Cut 2 (`rf_ram_if`), December 2 cells under `experiments/boundary-rfram-2026-12-01/stage-x/cells/` (`fresh.json` credit): from scratch = `rx-<bc|m1r>-<case>-rcasf-1` (ADD: `-rcasf-2`; draw 1 ended in an infrastructure failure of the final); contract given = `rx-<bc|m1r>-<case>-rcasfs-bge-1` (BGE: `-rcasfs-add-1`): a complete contract set learned earlier on another instruction, every law proved again in the cell on the case clock. ANDI, SB, SLT were not run from scratch.
- Contract complete at = case-clock end of the first controller step after which no contract round is started (read from the cell's `guard.jsonl`; an upper bound, the step also contains the run after the consumer check), provided no property of the cell ends with a false counterexample. For "contract given" this step contains the re-proof of the given laws and the first check of the cut model; its time does not include the time it took to learn the set in a separate 3,600 s run (BGE set 1,539 s, ADD set 1,305 s; the December 3 report (`report/REPORT.md`), Table 8). "not complete" = the rounds ran out; the final then started at the time given.
- Cross-check of the Cut 2 columns against Table 6 of the December 3 report (`report/REPORT.md`): all entries agree.
- Stage-4 expectation 4 (`experiments/all8-rerun-2026-12-07/stage-4/PROTOCOL.md`: "In all 54 BC / M1 cells the contract is complete after one round (the x0 law), 81–220 s into the case; no cell ends with a false counterexample still present"): 48 of 54 cells took one contract round; 6 took 0 (no round needed: SB); the contract was complete at 70.0–215.2 s (not all inside the expected 81–220 s); every cell completed its contract; no cell ends with a false counterexample. Expectation 4 is wrong as stated in the number of rounds and the time range.
