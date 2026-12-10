# All-8 rerun, stage 1: RQ1 BH and M3 with every Jasper call at 8 engine jobs

Draft of December 7. The Expectation and the Registered readings below were filled in before the first cell.

## Question

Do BH (global helpers, final on the connected design) and M3 (global helpers plus the learned contract, final on the cut) prove the same properties, at the same credited times, when every Jasper call runs at 8 engine jobs? The Stage AE draw-5 cells and the earlier RQ1 draws ran several steps at 2.

The rerun repeats the RQ1 comparison M3 vs BH, with the width the only intended change.

## Design

- **Units.** Nine instructions (ADD, XORI, SRAI, JALR, SW, BGE, ANDI, SB, SLT) × three new draws, **21, 22 and 23**: 27 units.
  - A unit is one BH global cell `a8-g-<case>-<d>`, plus the M3 side: learner `a8-c-<case>-<d>` and cut final `a8-m2c-<case>-<d>`.
  - Both sides are started together and share one case clock.
- **Flow and settings.** As the Stage AE draw-5 cells (stage-ae/PROTOCOL.md):
  - boundary `rf_ram`, case clock 1,800 s, learning cutoff 1,300 s, final reserve 25 s, allowance cap 300 s;
  - helper rounds: the root batch plus one child batch (cap 2);
  - stock `strengthen` helper request, Opus 5.5 high, the v2 fork controller with the Stage P prem.py fix, pinned driving target per case;
  - M3: the stock BC contract loop (turn cap 2, pin 1b2a138), the v2 real-time waiter, and the `lfs_l.py` cut final on the full remaining clock with the BH final's directly proved helpers imported.
  - Not part of stage 1: the Stage AE `rf_ram_if` re-proof and third final.
- **What changes: the width.** Every Jasper call runs at 8.

  | step | Stage AE width | stage 1 width | how |
  |---|---|---|---|
  | P0, SST, gate, retry (root and child batch) | 2 | 8 + native readback | `serv_global init --consumer-jobs 8` (core b5c2476) |
  | direct H proof | 8 + readback | 8 + readback | `--h-proof-jobs 8` (unchanged) |
  | BH long continuation (stock fork) | 2 | 8 + readback | server `lccw8u.py` (fixed_retry FINAL_JOBS 8, readback; check bound to 8) |
  | premise H query, BH side (`bh` verb) | 2 | 8 + readback | server `pscw8u.py` |
  | M2 "cut when stuck" query (premise `m2` verb), stock Q=H loop phases | 2 | 8 (manifest; native phases have no readback) | `serv_hierarchy_native start --engine-jobs 8` (job width) |
  | BH finals (shared / bh / m2 / conditional) | 8 + readback | 8 + readback | unchanged (`bgcl8.py` through `bgcl8a8u.py`, `pscw` final verbs) |
  | M3 learner (BC loop), M3 cut final | 8 | 8 | unchanged |

- **Code.** Server-local branch `feat/all8-consumer-width-20261207` (3844f11 + two commits, tip b5c2476), worktree `worktrees/all8-rerun-20261207`.
  - All the opt-ins of 3844f11 are present but none other than the widths is switched on. The Stage AE cells ran 1dd8587, an ancestor of 3844f11.
  - The older stage tools run as byte copies under `stage-1/m/`, pinned in `stage-1/tools/pins.json`. Their only stage-1 changes are made in this process by `a8_g.py` and `a8_con.py`: ids, areas, pin, widths, and the two M3 rules below. Every change is listed in each file's header.

### M3 gets a cut final in every unit

Stage AE skipped the M3 final for two tool reasons. Both are rule decisions of the protocol: the tools implement the handling below and record which path each cell took.

1. **No helper learned.** The BH final's request lists no `direct_global` certificate (Stage AE `ae-m2c-sw-5`: driver error).
   - Stage-1 rule (`--no-helper-final run`, the default): the cut final runs with the learned contracts and no imported helper. This is `lfs_l.py` without `--imports-spec`, the Stage I cut final. The record's `imports.source` says so.
   - `skip` restores the Stage AE behaviour.
   - **Note.** In such a unit M3 is "contract only". It is still M3's own final on its own clock, not a copy of BC: the learner is the M3 learner, and the final starts at max(F, C).
2. **Load guard.** The final host is at or above 0.35 × cores (Stage AE `ae-m2c-andi-5`: refused).
   - Stage-1 rule: the other hosts are probed, never the BH final's host. The final runs on the least-loaded host under the guard, after the BH final's files are visible there.
   - If no host is under the guard:
     - `--load-fallback refuse` (the default) refuses, as before;
     - `--load-fallback launch` runs on the least-loaded host, with the load recorded in `m2c.json` (`load.over_guard_launched`). This one changes the validity rule.

## Validity

A unit is technically valid when all of the following hold:

- the global cell's report says `technically_valid`;
- `a8_g.py audit` is ok: every native run of the BH server cell is at 8 by manifest, with native readback where declared, and readback is required outside job phases. `flow.json` declares consumer_jobs 8 and h_proof_jobs 8, and `job.json` declares engine_jobs 8;
- `a8_con.py audit` is ok: rp_con's audit plus the same width audit on the learner cell and the M3 final directory;
- no driver error, transport failure or disconnect cut off a step.

The width audit fails loudly on any run at 2 (tested on a stored Stage AE cell: five runs at 2 listed). A cell is also stopped at once (`width_binding`) when any stage's call record shows a width other than 8.

An invalid unit is repeated once with the next free draw id, recorded as a technical repeat.

## Credit (unchanged)

Credit is the stamped determination time on the case clock, as in Stage AE:

- BH final: detstamp sidecar `<area>/stamps/<cell>-<final-dir>.jsonl`, i.e. the final dispatch offset plus elapsed at the verdict line;
- prefix proofs (P0, retry): the end of the call that returned them;
- M3: the earliest of prefix, learner and cut final (`on_determined` stamps plus dispatch).

Seconds shown before finish or gather are raw call-end times and are not quoted as results.

## Dispatch

`stage-1/tools/a8_dispatch.py run` is started by the operator:

- three drivers per unit, each in its own session;
- A ≠ B from eda-2..4, with one live global and one live learner per host;
- at most 3 units in flight;
- the shared gate must be at 6 or fewer before a launch (a unit holds at most two sessions, which leaves two of the ten for the other all-8 stages);
- 1-minute load at 24 or less;
- draw-major order, BGE, ADD, JALR, XORI, SW, SRAI, ANDI, SB, SLT within each draw.

Zero-model audits run after each unit.

## No-model rehearsal before the run

`tools/server/a8_rehearse.py` ran on the new core in fresh jobs under `artifacts/all8-rerun-20261207/stage-1/rehearsal/`. The provider binding was stubbed in that process only, and the helper candidates were read-only copies of stored responses. These records are not evaluation evidence.

| Rehearsal | Stored input | Reached | Width |
|---|---|---|---|
| reh-add-1 | ae-g-add-5 | P0, SST, gate (no candidate blocked) | all 8 with readback; audit ok (4 runs) |
| reh-slt-1 | slt-transfer-20261201 slt-g | P0 only: RD proved at 8 in P0 | 8 with readback; audit ok (1 run) |
| reh-sb-1 | transfer-eval-20261201 txg-sb | P0, SST, gate, 1 H proof, retry (PC open), child init, child SST, child gate (no candidate blocked) | all 8 with readback; audit ok (8 runs) |
| reh-sw-1 | fresh-route-overlap-20261201 fro-sw-1 | P0, SST, gate, 2 H proofs, retry (PC open), child init, child SST, child gate, 1 child H proof, child retry (3 certificates) | all 8 with readback; audit ok (11 runs) |

In every rehearsal, start wrote job width 8 and one stock job consumer phase ran at 8 (manifest only, no readback). A child init that did not state the width was refused; one that stated 8 passed.

## Expectation

Written at 23:08 PST, December 7, 2026, before any stage-1 cell exists. First written at 22:11 PST in the
working notes; point 4 and the driver rule were sharpened after the no-model rehearsal (SLT RD proved in P0 at 8).

Basis: stored records only. In the 27 BH cells of the old Table 1 the 2-job retry after round 1 proved a property in
2 cells; 16 properties were proved 17–61 s after the 8-job final started although the last 2-job retry had left them
open (ADD RD, XORI RD, SW PC, SB PC, SLT RD twice each; JALR PC and ANDI RD three times each).

1. Retry: the 8-job retry after round 1 proves a property, and the second round is skipped, in at least 10 of the 27
   units (stored: 2 of 27).
2. Proved count, BH: 12–15 of 18 in each draw (stored six draws: 11–15). JALR RD and both BGE properties stay
   unproved in all three draws.
3. Times, BH: in units where round 2 is skipped, the easier property is credited at least 100 s earlier than the
   median of the stored draws. For the harder property no direction is expected (earlier final, fewer helpers).
4. P0: SLT RD is proved in P0 in at least one of three draws; SW RD and SB RD in P0 in all three.
5. M3 against BH: in units where both prove PC, M3's PC is earlier in more than half.
6. Helpers: fewer helpers certified per unit than in the stored draws, because fewer second rounds are taken.

## Registered readings

Fixed at 23:08 PST, December 7, 2026, before any stage-1 cell.

- (a) "The width changed the flow" if point 1 holds.
- (b) "The width did not change what is proved" if every draw's BH count is inside 11–15 and no property changes
  from proved in all stored draws to unproved in all new draws, or the reverse.
- (c) Every point of the Expectation that fails is reported as a wrong expectation.
- Rule decisions (method, not width), taken before the run and reported with the results:
  1. M3 with no helper: the cut final runs with the learned contract and no imported helper (`--no-helper-final
     run`). Such a cell is marked in the table.
  2. Load guard: the M3 final moves to the least-loaded other host under the guard; if none, it refuses
     (`--load-fallback refuse`) and the unit is repeated once.
  3. Driving property: the pinned target per case is kept (ADD, XORI, SRAI, ANDI, SLT: RD; JALR, BGE, SW, SB: PC).
     If the pinned target is already proved in P0 and the other is open, the open one drives. This is the rule the
     pins of SW and SB already express at width 2; at width 8 it can also apply to SLT. SLT units are not launched
     until the tool is confirmed to behave this way. Each unit's record says which property drove.
- Dispatch chosen before the run: at most 4 units in flight, shared gate at 8 or fewer before a launch, hosts
  eda-1..4 (one global and one learner per host). The 24 units without SLT are launched first.

## Deviation registered at 00:00 PST, December 8, 2026 (before any unit of draws 22–24 is launched)

- Draw 21 is void as a whole (decided at 23:20 PST, December 7, when only the two failed units jalr-21 and add-21 were known): the server final tool re-read the root P0 / retry against the 2-job budget and refused every final, and the client cell audit failed `retry_rederived` for the same reason. The five launched units (bge, add, jalr, xori, sw) are kept as records and are not used; M3 in those units ran without imported helpers. The three BH + M3 draws of this stage are 22, 23, 24; the later BH-only draws are 25, 26, 27.
- Fix (wrapper layer only; core and the mirror under m/ unchanged): a8o.py binds the re-read to the root's declared width; AUDIT_WIDTH_PREFIX does the same in the cell audit; the report reads audit-all8.json. A manifest at any other width than the declared one still fails (tools/test_a8fix.py).
- Evidence checked in the records before this launch (no model): jalr-91 (retry at 8 proves PC, cell audit ok, final launched and completed at 8, technically_valid true, 7 runs at 8) and add-91 (retry at 8 does not prove, child batch at 8, final at 8 with root and child helpers, cell audit ok, technically_valid true, 11 runs at 8).
- SLT units run through a8_gd.py: when P0 proves the pinned driver (RD) and PC is open, PC drives (the rule registered above). The M3 learner stays pinned on the cut.
- The expectation and the registered readings above are unchanged and now refer to draws 22–24. Observation from the void draw, not a result: the 8-job retry proved JALR PC (case second 368).
- Seconds in cell.json for a property proved in the final are call-end times; table times use the determination stamps, as in the stored series.
