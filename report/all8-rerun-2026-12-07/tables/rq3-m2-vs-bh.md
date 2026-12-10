**Helper outcomes of the global helper loop, draws 22 / 23 / 24** (shared by BH and M2; each cell: proposed / proved on the full design within 60 s / pending at 60 s / other)

| Case | Draw 22 | Draw 23 | Draw 24 |
|---|---|---|---|
| ADD | 4 / 4 / 0 / 0 | 4 / 4 / 0 / 0 | 4 / 4 / 0 / 0 |
| XORI | 2 / 2 / 0 / 0 | 4 / 4 / 0 / 0 | 4 / 4 / 0 / 0 |
| SRAI | 4 / 4 / 0 / 0 | 4 / 4 / 0 / 0 | 4 / 4 / 0 / 0 |
| JALR | 4 / 4 / 0 / 0 | 2 / 2 / 0 / 0 | 2 / 2 / 0 / 0 |
| SW | 2 / 1 / 1 / 0 | 2 / 2 / 0 / 0 | 4 / 4 / 0 / 0 |
| BGE | 2 / 1 / 1 / 0 | 4 / 4 / 0 / 0 | 4 / 3 / 0 / 1 |
| ANDI | 4 / 4 / 0 / 0 | 2 / 2 / 0 / 0 | 4 / 4 / 0 / 0 |
| SB | 4 / 4 / 0 / 0 | 2 / 2 / 0 / 0 | 2 / 2 / 0 / 0 |
| SLT | 2 / 2 / 0 / 0 | 2 / 1 / 1 / 0 | 2 / 1 / 0 / 1 |
| **All 27 units** | 84 / 79 / 3 / 2 | | |

**Proof time of the 79 proved helpers** (each proved alone on the full design, 60 s limit, 8 engine jobs)

| Measure | Median (s) | Max (s) |
|---|---|---|
| Jasper-reported proof time | 0.11 | 14.52 |
| Call wall time, queue included | 6.3 | 32.2 |

**Other outcomes**

| Unit | Helper | Outcome | Gate record |
|---|---|---|---|
| bge-24 | `h_serial_pc_plus4_progress` | not proved (no direct result) | inadmissible_grammar: unsupported_form: unbalanced parentheses: 1 '(' left open |
| slt-24 | `h_rvfi_insn_matches_decode_and_no_spurious_jump_trap` | not proved (no direct result) | inadmissible_grammar: candidate id (52 characters) does not match the native helper id h_[A-Za-z0-9_]{1,40} |

**Units where the routes of BH and M2 fork** (a helper pending at 60 s; BH proves it on the full design, M2 under the contract on the cut; seconds on the case clock)

| Unit | Fork at (s) | BH RD | BH PC | M2 RD | M2 PC |
|---|---|---|---|---|---|
| sw-22 | 410.5 | 68.6 (p0) | 873.3 (final-bh); stamp 867.2 | 68.6 (p0) | 607.8 (cfinal-m2); stamp 601.2 |
| bge-22 | 350.8 | — | — | — | — |
| slt-23 | 374.1 | 66.6 (p0) | 1,783.0 (cfinal-bh); stamp 464.6 | 66.6 (p0) | 1,784.4 (cfinal-m2); stamp 461.4 |

Notes.

- Sources: `experiments/all8-rerun-2026-12-07/stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/cell.json` (`b2.batch1`, `b2.child`: candidates and `direct` result per candidate; `pair`), the call outputs `calls/*-h-proof-<id>.out` and `calls/*-child-h-proof-<id>.out` (`native_events[].time`, Jasper's own seconds), `stages['h-proof-<id>'].call.elapsed_seconds_including_queue` (call wall), and the gate outputs `calls/*-gate.out` / `*-child-gate.out` (`admission.candidates[]`).
- Proposed = candidates the model returned in round 1 and the child round (two rounds at most). Proved = `proved_global`; pending = `pending_global` at the 60 s limit. Other = a candidate with no direct result (`null`): the gate record says why.
- Fork units: times from `pair.arms.<bh|m2>.credited` (the stage named in brackets). `p0` is the shared stage before the fork, its time is the call end. Other stages after a fork are branch times: the shared prefix plus the branch's own elapsed time, at the call end. "stamp" = the determination stamp of the final: for a BH final (`final-bh`, `final-shared`) from `experiments/all8-rerun-2026-12-07/stage-2/pools/d<d>-p2list.json` (`bh_alone`), for a conditional final (`cfinal-bh`, `cfinal-m2`) by the rule below; the report's tables use the stamp. "—" = nothing credited.
- Conditional finals: a property credited in a conditional final (stage `cfinal-bh` or `cfinal-m2`) is credited at its verdict stamp on the case clock, as the stage-2 protocol does for every other final: the final's `branches.<bh|m2>.cfinal.dispatch_t` in the unit's cell.json + (t of the last verdict line of the property − t of the `wrapper_start` line) in `experiments/all8-rerun-2026-12-07/stage-1/global/<unit>/stamps/a8-g-<unit>-cfinal-<bh|m2>.jsonl`. The stage tools stored the call end for these calls; the generator applies the stamp and changes no record. Calls: M2 sw-22 PC (`cfinal-m2`): stamp 601.2 s, stored call end 607.8 s; BH slt-23 PC (`cfinal-bh`): stamp 464.6 s, stored call end 1,783.0 s; M2 slt-23 PC (`cfinal-m2`): stamp 461.4 s, stored call end 1,784.4 s.
