# Stage 3 protocol (draft): RQ2, helper-round cap 4, BH and M3, every Jasper call at 8 engine jobs

Draft of December 7, 2026 (PST). "Expectation" and "Registered readings" below were filled in and stamped before any
launch. Nothing in this stage had called a model when the draft was written.

## 1. Question

RQ2 of report-2026-12-03 (section 4, Tables 4 and 4b), rerun with 8 engine jobs in every Jasper call: within the
same 1,800 s budget, do more rounds of helper generation (cap 4 instead of cap 2) help BH and M3?

The stored series ran the four 60 s steps of the global helper loop (`p0`, `sst`, `gate`, `retry`, in the root, the
stock child and every later round) at 2 engine jobs. The `retry` after each productive round decides whether another
round is taken, so the width can change the flow.

## 2. Design (what is the same as the stored series, and what changes)

Same method as Stage AG / AJ / AK (boundary-rfram-2026-12-01/stage-ag/PROTOCOL.md section 2 and section 6; stage-ak
PROTOCOL.md for the JALR driver):

- **Rule.** Stage W section 2 with N = 4 rounds: batch 1 at the root, the stock child as batch 2, later batches up to
  4 while the pinned driving target is pending and the 200 s child guard fits before t0 + 1,300 s; a productive batch
  below the cap gets a 60 s retry, a retry that proves the driving target ends learning; an unproductive batch does
  not end learning; a repeated SST CTI (vs the preceding batch) ends learning with no model turn; no retry after the
  batch at the cap; the stock fork only at batches 1 and 2.
- **Unchanged.** ≤ 2 candidates per batch; the gate; the model, prompts and 300 s per model turn; the 1,800 s case
  clock, the 1,300 s learning mark, the 25 s reserve; the full remaining clock for every final; the credit rules.
- **BH.** The connected final assumes every certified helper of every level (root, child, later batches).
- **M3.** The same learning, plus the concurrently learned `rf_ram` interface contract (the stock BC contract loop,
  pin 1b2a138), and the final on the cut model with the contract plus the BH final's directly certified helpers;
  dispatched when the BH final starts, limit floor(1,800 − offset − 25). Both Stage AG waiter fixes (contract-only
  final; load-guard fallback) and the record-only `helpers_passed` field (Stage AJ) are kept.
- **JALR.** Driven by RD (Stage AK setting: the one labelled change of the driving target, for the global cell and
  for the M3 learner alike). All other cases use the frozen driver table (ADD, XORI by RD; SW, BGE by PC).

Changes (width and locations only):

| | stored series | this stage |
|---|---|---|
| `p0`, `sst`, `gate`, `retry` (root, child, every batch n) | 2 jobs | 8 (`serv_global init --consumer-jobs 8`) |
| direct helper proofs | 8 | 8 (`--h-proof-jobs 8`) |
| M2 "cut when stuck" query (Q=H loop of the fork) | 2 | 8 (`serv_hierarchy_native start --engine-jobs 8`) |
| BH continuation on a fork, premise H queries | 2 | 8 (stage-1 `lccw8u.py`, `pscw8u.py`, entered through stage-3 `lccw8c.py`, `pscw8c.py`) |
| re-read of the root P0 / retry inside every final (BH final, fork continuation, sibling) | checked at 2 | checked at the root's declared width 8 (stage-3 `bgcl8g.bind_original_width`; without it every final at 8 is refused before its first Jasper call, found in rehearsal a8r-g-bge-91) |
| BH final, M3 cut final, contract learner | 8 | 8 |
| core | bd91ea3 (`worktrees/rfram-stageag-bd91ea3`) | b5c2476 (`worktrees/all8-rerun-20261207`, contains bd91ea3) |
| local records | `boundary-rfram-2026-12-01/stage-ag`, `-aj`, `-ak` | `all8-rerun-2026-12-07/stage-3/` |
| server artifacts | `artifacts/boundary-rfram-20261201/stage-ag|aj|ak/` | `artifacts/all8-rerun-20261207/stage-3/` |

## 3. Cells (13 units; each unit = BH global cell + M3 learner + M3 waiter)

| Draw id | Case | Driver | Cell ids (global / learner / M3 final) | Stored counterpart |
|---|---|---|---|---|
| 31, 32 | add | RD | `a8q-g-add-<d>` / `a8q-c-add-<d>` / `a8q-m2c-add-<d>` | Table 4, draws 6, 7 |
| 31, 32 | xori | RD | `a8q-*-xori-<d>` | Table 4, draws 6, 7 |
| 31, 32 | sw | PC | `a8q-*-sw-<d>` | Table 4, draws 6, 7 |
| 31, 32 | bge | PC | `a8q-*-bge-<d>` | Table 4, draws 6, 7 |
| 33, 34, 35 | bge | PC | `a8q-*-bge-<d>` | Table 4b, draws 8–10 (Stage AJ) |
| 31, 32 | jalr | **RD** (override; table default PC) | `a8k-g-jalr-<d>` / `a8k-c-jalr-<d>` / `a8k-m2c-jalr-<d>` | Table 4b, Stage AK draws 6, 7 |

Dispatch order (fixed now): add-31, xori-31, sw-31, bge-31, jalr-31, add-32, xori-32, sw-32, bge-32, jalr-32,
bge-33, bge-34, bge-35. A unit holds at most two Jasper sessions at a time; the project ceiling of ten sessions is
kept by the shared gate (`final_project/.jasper-run-slots`); the stage launcher launches a unit only when the gate
holds ≤ 8 and the host loads pass, with at most 4 of this stage's Jasper sessions per host.

## 4. Validity (fixed before results)

A unit is valid when all of the following hold; otherwise it is technically invalid and may be repeated once if the
operator registers the repeat. Nothing is repeated because of its result.

**Width (new).** The stage-1 audit (`stage-1/tools/a8_audit.py`) over the BH server cell (every round directory
`root/`, `child/`, `batch<n>/`, the job, the finals, any `long-*` / `sib-*` fork directories), the M3 learner cell
and the M3 final returns `ok: true`: every native run recorded at 8 engine jobs, a native readback of 8 where the
manifest declares one, `flow.json` of every round with `consumer_jobs` 8 and `h_proof_jobs` 8, `job.json` with
`engine_jobs` 8. One Jasper call at any other width, or a referenced run with no record, makes the unit invalid.
The stage-3 check (`stage-3/tools/c4_check.py`) additionally requires every `batch<n>/flow.json` found on the
server to be covered by the audit and every `ag<n>-*` stage call in the local cell record at 8.

**BH.** As Stage AG section 4: report technically valid; every `ag<n>-init` carries `--h-batch-cap 4 --batch n
--sst-depth 3 --h-proof-jobs 8 --consumer-jobs 8`; every later level in the final passes `bgcl8g`'s server-side
certificate check; a credit from a later retry stands only if the extension audit re-derives it (now including its
width at 8).

**M3.** As Stage AG: the learner completed; the route is complete; the M3 audit is ok, or there is a rule outcome
(`no_open_target`, `global_cell_ended_without_a_bh_final`, `no_room`); a contract-only final is valid when its
command has no `--imports-spec` and ends with the recorded `--offset`.

**Not an attempt.** A launch refused before dispatch (no cell directory, no model call).

**Repeats.** An ssh drop that voids a driver makes the unit technically invalid.

## 5. Credit rule (unchanged)

Times are case-clock seconds from the global t0. A property's time is its stamped determination time: detstamp for
BH finals, the `on_determined` stamps for the M3 cut final, the retry's own end for a property proved at a 60 s
retry (credited only through the extension audit), as in Stage AG. Seconds shown before finish / gather are raw
call-end times and are not results. Readout per unit: rounds started / requested / productive, helpers certified per
round, the end reason, RD / PC for BH and for M3 with the credited stage (child retry, a later round's retry, the
final), final-proof start.

## 6. Expectation

Written at 03:31 PST, December 8, 2026, before any stage-3 unit is launched. References. Stored cap-4 series (global loop at
2 jobs; report-2026-12-03 Tables 4 and 4b): BH / M3 ADD, XORI and SW ended learning after one or two rounds; BGE took
3 or 4 rounds in all five draws and was proved whole in one; RD-driven JALR took four rounds in both draws with RD
open and M3's PC at 1,307 and 1,505 s. This rerun's cap-2 draws 22 / 23 / 24 (all calls at 8 jobs): ADD RD and PC
proved in 3 of 3 (BH PC 1,238–1,553 s); XORI RD 3 of 3, PC 2 of 3; SW RD 3 of 3, PC 2 of 3; BGE 0 of 6 properties;
JALR (PC-driven) RD 0 of 3, PC 3 of 3 at 284–500 s.

1. ADD and XORI (RD-driven, four units): learning ends by round 2 in every unit, because the 8-job retry proves RD;
   no unit takes a third round. The cap is not reached.
2. SW (PC-driven, two units): at least one unit takes a third round; PC is proved in at least one of the two.
3. BGE (five units): at least four take a third or fourth round; RD and PC are proved whole in at most one of five.
4. JALR driven by RD (two units): four rounds in both, RD proved in neither; PC proved by BH and by M3 in both, M3's
   PC later than 1,000 s in both.
5. In a unit with a third or fourth round the final proof starts at 800–1,200 s.
6. BH and M3 prove the same properties in at least 11 of the 13 units.

## 7. Registered readings

Registered at 03:31 PST, December 8, 2026.

- (a) Only units that started a third or fourth round count as evidence about the cap. Units that ended by round 2
  are listed as "cap not reached" and are not read as an effect of the cap.
- (b) Each counted unit is classed per method (BH, M3) against the same instruction's cap-2 draws 22–24 of this
  rerun: **gained** = proves a property that the method proved in none of the three cap-2 draws; **later** = a
  property proved in all three cap-2 draws arrives more than 300 s after the latest of them, or is not proved;
  otherwise **no change**. JALR is compared with the PC-driven cap-2 JALR and labelled as a change of driver as well
  as of cap.
- (c) The stored conclusion (more rounds rarely help; they delay the final) stands if at most one third of the
  counted units are "gained". If more than half are "gained", the stored conclusion does not hold at 8 jobs and is
  reported as overturned.
- (d) A point of the expectation that fails is reported as a wrong expectation, with the numbers.
- (e) A unit is used only if it passes section 4. Any Jasper call that waited more than 30 s at the shared gate is
  footnoted with its wait.
- (f) Cap 2 and cap 4 are different draws; a difference of one unit is not read as an effect.
