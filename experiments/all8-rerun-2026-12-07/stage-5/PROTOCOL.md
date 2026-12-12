# Stage 5 — BGE replay on the all-8 draws (no LLM)

Written at 14:24 PST, December 9, 2026, before any tool for this stage existed and before any run.
Existing results and reports are not touched; everything of this stage lives under
`all8-rerun-2026-12-07/stage-5/` and, on the server, `artifacts/all8-rerun-20261207/stage-5/`.

## Question

The December 3 report (section 4.2, Table 4c) says: BGE is proved by the one draw whose helpers state "the PC is
word aligned", and each failed BGE draw proves RD and PC in 14–37 s once that one helper is added to its own
helpers. Does this hold for the BGE draws of the all-8 rerun?

Known from the records before this stage: bge-35 is the one cap-4 draw that proves
BGE; its third round certified `h_pc_word_aligned` and `h_no_timer_irq`.

## Runs (no model call; Jasper only; 8 engine jobs; full design; 300 s limit per run; one measurement each)

Each run proves, in one Jasper session, the given helper set and then BGE RD and PC with the proved helpers
assumed, the way the stored BH final does. Helpers are taken verbatim from the stored records of the unit; only
helpers that the unit certified are "own helpers" (a helper left pending at a fork is not included).

- **A. The four failed cap-4 draws** (bge-31, bge-32, bge-33, bge-34), two runs each:
  own helpers only; own helpers + `h_pc_word_aligned` of bge-35. 8 runs.
- **B. The successful draw** (bge-35): all six helpers; then six runs with one helper left out. 7 runs.
- **C. The necessary helpers alone**: after B, the set of helpers whose removal left a property unproved, alone.
  1 run (skipped, and said so, if B finds no or all helpers necessary).
- **D. The cap-2 BGE units of the main table** (bge-22, bge-23, bge-24), two runs each, as in A. 6 runs.

A run counts only if its audit shows 8 engine jobs and the helper set intended. A run that is cut or invalid for a
technical reason is repeated once and marked. Times are tool seconds of the session from its start (not the case
clock); a property not proved within 300 s is "not proved in 300 s". Sessions go through the shared gate; at most
eight of ours at once.

## Expectations (written before the runs)

1. A and D, own helpers only: no unit proves RD or PC in 300 s.
2. A, own + alignment: bge-31 (7 helpers, among them two about the bit counter and fetch) and bge-33 (6 helpers,
   among them a one-hot counter fact and a fetch-idle fact) prove RD and PC within 60 s. bge-32 and bge-34 forked
   after round 1 and have one certified helper each; the December 3 leave-one-out found that the alignment fact
   needs a counter / fetch-idle fact beside it, so we expect at most one of these two to prove anything.
3. B: all six helpers prove RD and PC within 60 s. Without `h_pc_word_aligned` neither property is proved in 300 s.
   At least one more helper is necessary (we expect `h_ibus_cyc_implies_idle` or `h_fetch_retire_protocol`);
   `h_no_timer_irq` and `h_decode_matches_rvfi_insn` can each be dropped.
4. D, own + alignment: proved in at least one of the three units (bge-22 forked after round 1 and is expected to
   stay open).

## Readings fixed before the runs

- "The successful draw needs the alignment fact" holds if B without `h_pc_word_aligned` proves neither property.
- "The failed draws lacked that one fact" holds on the all-8 draws if, in A, own helpers only prove nothing in all
  four and own + alignment proves RD and PC in at least three of four. If it does so in two of four, the reading is
  "holds for the draws that completed their rounds; the forked draws lack more than one fact". With fewer than two,
  it does not hold as stated, and the report says which further fact is needed where the records show it.
- D is secondary and is reported beside A without changing the reading.

## Not part of this stage

No LLM call, no new helper learning, no change to any stored record. The December 3 replay (other draws, the
December 3 helper sets) is not repeated.

## Addendum, 14:35 PST, December 9 (after reading the tool, before any registered run)

- How the limit applies in the tool: in one session each helper of the set is first proved alone (60 s each, none
  assumed, stored order), the proved helpers are then assumed, and RD and PC are proved together with the 300 s
  limit. "Not proved in 300 s" refers to that final proof. The table gives session seconds (helper proofs included);
  final-proof seconds are in the JSON.
- The helper named `h_pc_word_aligned` in bge-35 states alignment of both `debug.pc` and the fetch address
  (`o_ibus_adr`) outside reset and PC update; it is added as stored, not reduced to `pc[1:0] == 0`.
- bge-33's `h_fetch_wait_idle` has the same text as bge-35's `h_ibus_cyc_implies_idle` (found by the tool's
  sha256 listing). This does not change the expectations: expectation 2 already expects bge-33 to prove with the
  alignment helper.
- The rehearsal's two sessions were audited invalid for a missing width read-back file; the call script was
  corrected. One more rehearsal session checks the correction before the registered runs.

## Addendum 2, 14:58 PST, December 9 (after the 22 runs, before any run of set E)

Set E is added after seeing B and C, so it is not part of the registered readings above and is reported as a
follow-up. The method is the one of the December 3 analysis, stated in three steps: (i) necessity, by leaving one
helper out of the successful draw (B); (ii) sufficiency, by the necessary helpers alone (C); (iii) transfer, by
adding the helpers found in (i) to each failed draw's own helpers. Step (iii) was run above with the alignment
helper only; B found two necessary helpers.

- **E. The seven failed units** (bge-31, 32, 33, 34, 22, 23, 24), one run each: own helpers +
  `h_decode_and_pc_tracking` and `h_pc_word_aligned` of bge-35, both verbatim. Same session form, 8 engine jobs,
  300 s limit. 7 runs.
- **Expectation.** C proves RD and PC with the two helpers alone (70 s), and more assumed helpers cannot make a
  property unprovable, only change engine time: RD and PC are proved in all seven units within 120 s of session
  time.
- **Reading.** "The helpers found by the leave-one-out are what the failed draws lacked" holds if RD and PC are
  proved in at least six of the seven units. Which of the two parts of `h_decode_and_pc_tracking` (decode fields
  equal the monitored instruction; monitored PC equals the fetch address) is the needed one is not separated by
  this stage.
