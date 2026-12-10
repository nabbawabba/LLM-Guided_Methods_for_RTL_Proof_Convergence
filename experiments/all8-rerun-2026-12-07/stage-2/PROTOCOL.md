# Stage 2 of the all-8 rerun — RQ4 on the new draws: BH-S and BH-S+ (draft)

Draft of December 7. "Expectation" and "Registered readings" below were written before the first timed session
or cell.

## Question

On the stage-1 draws 22, 23 and 24 (BH + M3 units, every Jasper call at 8 engine jobs), does sharing the helpers
certified by second T in any of the nine BH cells of the draw:

- **BH-S** (no LLM; T = 450 and T = 600): re-prove the pool, then prove RD and PC under the proved pool helpers;
- **BH-S+** (schedule C, one learning lane, T = 600): the same pool final to the end of the budget, beside one
  learning lane that starts only if a property is still open 60 s after the final was dispatched;

prove more of the 18 properties inside 1,800 s, and in less total time, than BH alone on the same draw? This is the
stored RQ4 (Stage AW draws 16 and 17, Stage AV draws 14 and 15) repeated with every Jasper call at 8 engine jobs.
Draws 25–27 (BH-only, stage-1 `a8_gb.py`, series "bh-only") use the same tools and rules. Draw 21 is void (stage-1 tool fault: finals refused); every stage-2 verb refuses it.

## Design

### Inputs (no Jasper, no model)

- **BH cells.** The nine stage-1 BH global cells `a8-g-<case>-<d>` of the draw, read from the stage-1 local records
  (`stage-1/tools-global/roots/<case>-<d>/client/cells/a8-g-<case>-<d>/`) and, read only, their server cells and
  determination stamps. `s2_gather.py` refuses a record without Stage AE's `b2` / `pair` layout and refuses to gather
  before all nine cells have finished.
- **Certified helpers** (Stage AR / AU rule, unchanged): each cell's `direct_global` helpers, batch 1 then child, in
  stored order; certification time `t_cert` = `t_rel` of the single telemetry ssh record (rc 0) labelled
  `h-proof-<id>` / `child-h-proof-<id>`; when the server cell has `final-shared/request.json`, its certificates and
  script lines must equal the local list.
- **Pool P(d, T)**, T = 450 and 600: helpers with `t_cert <= T` from any of the nine cells, in case order (add xori
  srai jalr sw bge andi sb slt) then stored order; exact duplicate expressions dropped (first kept).
- **BH alone** per instruction × property: the cell's own credit (Stage P `bh_times`), counted only if <= 1,800 s.
  Source: stage-1 cell.json `pair.arms.bh.credited.<rd|pc>` {stage, t}. For a stage starting with `final`, that t is
  the final's call-end time and is replaced by the determination stamp `branches.<branch>.final.dispatch_t` +
  (verdict-line t − `wrapper_start` t) from the server file `<server parent>/stamps/<cell>-final-<branch>.jsonl`; P0
  and retry credits keep cell.json's t (the end of that 60 s step, as stored in Stages P / AW). A cell that ended at
  P0 with both properties proved (`a8_gd.py`, natural_completion_p0) has no helper and BH alone = `stages.p0.end_t`.
  Example (stage-1 rehearsal a8-g-add-91): cell.json t 1,785.19 s (call end); stamp 274.29 + 18.87 = 293.16 s.
- **Lists.** BH-S at T and BH-S+ at T: every instruction with RD or PC not determined by its own BH cell at case
  second <= T.

Outputs: `stage-2/pools/d<d>-{helpers,pools,p2list,pools-T450,p2list-T450}.json`, written once.

### BH-S sessions (no LLM)

Stage AV's session type, unchanged (`s2_bhs_server.py derive`; re-derives all 16 stored Stage AW draw-16 scripts byte
for byte): the Stage AG connected header with the instruction's prepared design, every pool helper asserted and
proved at 60 s in pool order and assumed if proven, then RD and PC with limit floor(1,800 − T − seconds used since the
script started), determination stamps (`on_determined`). One Jasper session per run, ids `S-d<d>-T<T>-<case>`.

### BH-S+ schedule-C cells (LLM in the learning lane only)

Stage AW's controller with `--lanes 1 --T 600` (`s2_cell.py`), unchanged in schedule: t0 = case second 600, session
budget 1,200 s; re-certification of P(d, 600) (60 s per helper, accepted helpers become the seed file); track F = one
Jasper session proving RD and PC under the seeds with the full remaining limit, never cut short, polled every 10 s;
track L starts 60 s after F's dispatch if a property is still open, and not if only the non-driving property is open
(`driver_proved_by_F`); L is one stock lane (init with the seeds, P0, helper rounds up to round cap 4, at most 2
candidates per answer, standard prompt, model claude-opus-5-5 effort high, turn cap 300 s, learning mark at case
second 1,600, 60 s retry after a certifying round); a retry that proves the open properties ends the cell and stops F;
if learning ends without closing and some helper was certified, F2 (seeds + certified helpers, full remaining limit)
runs beside F. Peak 2 Jasper sessions per cell. Ids `s2c-d<d>-<case>`.

### What differs from the stored RQ4 runs (width and location only)

| Item | Stored (Stage AW / AV) | Stage 2 |
|---|---|---|
| Learning lane P0, SST, gate, retry | 2 engine jobs | 8 (`init --consumer-jobs 8`, child init too) |
| Direct helper proofs, recert, F, F2, union retry, BH-S | 8 | 8 (unchanged) |
| Native width readback | none for recert / F / F2 / BH-S (console line only) | every run (`s2_runner.py`: `civ.runner.run(..., width_readback=True)`) |
| Core | 3844f11 (C cells), bd91ea3 (BH-S) | b5c2476, worktree `all8-rerun-20261207`, for both |
| C cell job | `start` without width | `start --engine-jobs 8` (no native phase of the job is used by a C cell) |
| Pool source | AW phase-1 BH cells (stock BH, in-cell fork) | stage-1 BH cells of the BH + M3 units (all 8) |
| Draw ids | 16, 17 | 22, 23, 24 (25–27 BH-only, later; 21 void) |
| Server root | `artifacts/boundary-rfram-20261201/stage-aw/...` | `artifacts/all8-rerun-20261207/stage-2/...` (tools refuse anything else) |

Nothing else changes: pool rule, lists, session scripts, schedule, clock, prompt, model, caps and credit rule are the
stored ones.

### Order of launches for one draw (operator)

1. After the nine stage-1 BH cells of the draw have ended: `s2_launch.py gather --draw d` (no Jasper).
2. `s2_launch.py bhs --draw d` (T = 450 and 600; no model), then `s2_launch.py c --draw d` (T = 600, one lane; model
   calls). `s2_launch.py p2 --draw d` does both in this order. At most 10 Jasper sessions project-wide (shared gate);
   room rule in `s2_launch.py`.
3. After every session and cell of the draw has ended: `s2_launch.py finish --draw d` (validity, width audit, table).

## Validity

A BH-S session counts only if `s2_bhs_server.py collect` (Stage AV's `one()` plus the width rules) finds it valid:
runner completed rc 0, worktree b5c2476 clean, manifest script = plan, every pool helper event in order, assume roster
= accepted helpers + 5 environment assumptions, proof policy present, property events for RD and PC, a determination
stamp for every proven property, and the width rules below.

A schedule-C cell counts only if `s2_show.py check <cell> --ssh-host H --save` returns VALID (Stage AW's rules: no
controller stop; server head b5c2476 clean, peer and tools equal at preflight; pool files unchanged; recert valid;
frozen driver; every launched track ended valid, a stopped track had a stop request; every track credit stamped;
every Jasper step rc 0 unless a round rule rules it out; request cap 2, no anomaly listing, no seed expression shown;
every model turn accounted for and its process group gone; peak Jasper sessions <= 2) and the width rules below. A
check without `--ssh-host` is LOCAL-ONLY and does not count.

Width rules (any failure makes the session or cell invalid; nothing at another width is counted):
- every `serv_global init` of the lane returned `consumer_jobs` 8 and `h_proof_jobs` 8; every stage with a call.json
  (P0, SST, gate, h-proof, retry) recorded `engine_jobs` 8 — the controller stops the cell (`width_binding`) at the
  first that does not;
- on the server, every lane run's flow.json pins both at 8, the cell's job.json `engine_jobs` 8, and every native run
  the cell references (call.json, result.json, seeds.json, flow.json under the server cell) has manifest
  `engine_jobs` 8, console `proofgrid_max_jobs` 8 only, and a native readback of 8 (`max_jobs` and `max_local_jobs`) at
  start and end; a track stopped by the controller may lack the end readback (outcome `interrupted`, start line at 8
  present); a stopped track with no start line fails; a cell that references no run fails;
- `finish` also runs stage-1's `a8_audit.py` on each C server cell and each BH-S run directory (`stage-2/bhs/runs/<id>`).
  That audit requires start and end lines on every run; its only complaint `s2_show` accepts is a stopped F / F2 of a
  stage-2 cell whose readback is exactly the start line at 8, and only when our own audit passed (recorded as a note);
  any other complaint makes the cell invalid.
- BH-S: manifest 8, call 8, console 8, native readback 8 at start and end.

An invalid session or cell is repeated once with the same id suffixed `r` and reported as a repeat. A draw's RQ4
sessions run only when its nine BH cells are valid by stage-1: acceptance.json `technically_valid` true (it reads
audit-all8.json; the leftover `width` block of acceptance.json is not read). `gather` refuses otherwise.

## Credit

- BH alone: the BH cell's own credit (above).
- BH-S at T: the own BH time if <= T; else T + the session's seconds at the determination stamp (session start =
  run directory creation + gate queue), if <= 1,800; else not proved.
- BH-S+ (C, T = 600): the own BH time if <= 600; else 600 + session seconds of the earliest determination from any
  track (F, F2, the lane's P0 or retry by their call-end time, as stored), if <= 1,800; else not proved.
- Bottom rows per column: proved of 18; total time of the nine instructions = sum over instructions of max(RD, PC)
  when both have a time, else 1,800.

## Expectation

Written at 23:15 PST, December 7, 2026, before any stage-1 unit has ended and before any stage-2 session.
Reference (stored fresh draws 4 / 5 / 6, global loop at 2 jobs): pools at T = 600 of 32 / 23 / 26 helpers; BH alone
13 / 11 / 14 of 18; BH-S 16 / 16 / 18 (totals 7,172 / 6,793 / 5,950 s); BH-S+ 16 / 18 / 18.

1. Pool at T = 600: 15–28 helpers per draw, smaller on average than the stored 23–32, because cells whose 8-job
   retry proves the driving property stop learning after round 1.
2. BH-S at T = 600 proves at least as many properties as BH alone in every draw, and 15–18 of 18.
3. BGE PC under BH-S is proved in at most one of the three draws (it needs a pool helper that states PC alignment).
4. BH-S total time is at least 25 % below BH alone's total in every draw.
5. BH-S+ (schedule C) proves at least as many as BH-S in every draw (16–18 of 18); its learning lane starts for at
   most three instructions per draw.
6. BH-S at T = 450 and at T = 600 differ by at most one property per draw.

## Registered readings

Registered at 23:15 PST, December 7, 2026.

- (a) Sharing helps at 8 jobs if BH-S+ proves more properties than BH alone in at least two of the three draws.
  Every property that BH alone proves and BH-S or BH-S+ does not is named.
- (b) The stored RQ4 conclusion stands if BH-S gains at least two properties over BH alone in at least two of the
  three draws. If BH alone at 8 jobs already proves 16 or more in a draw, the smaller gain in that draw is reported
  as such: part of the stored gap was then due to the 2-job loop.
- (c) A point of the expectation that fails is reported as a wrong expectation, with the numbers.
- (d) A draw is used only when all nine BH cells passed the stage-1 audit (every Jasper call at 8) and every stage-2
  session or cell passed this stage's validity rules; the `a8_stopped_only` exception (a controller-stopped F / F2
  whose only readback line is the start line at 8) is valid and is counted and noted.

## Limits known before the run

- The stage-1 BH cells ran beside M3 units (two sessions per unit), the stored AW phase-1 cells beside nothing of
  their own; host load and gate contention at a cell's T differ. The pools are what those cells certified by T.
- BH-S and C cells of a draw start after all nine BH cells have ended; each session's clock starts at its own t0,
  credited as case second T (as in Stages AR, AT2, AU, AV, AW).
- The sidecar `t4watch.py` stops after the first completed proof (as in the stored runs: `watch_session_s` was empty
  there too); it is not used for any credit.

## Expectation and readings for draws 25–27 (addendum)

Written at 14:08 PST, December 8, 2026, after the BH cells of draws 25 and 26 ended (preliminary BH alone 15 and 13 of 18; draw 27 not complete) and before any stage-2 session of these draws. Reference: draws 22–24 at 8 jobs gave BH alone 14 / 15 / 14, BH-S at T = 600 16 / 16 / 16, BH-S+ 18 / 16 / 18, BH-S totals 31 / 41 / 46 % below BH alone.

1. Points 2, 4, 5 and 6 of the expectation above are expected to hold in each of draws 25–27 (BH-S at T = 600 at least BH alone and 15–18 of 18; BH-S total at least 25 % below BH alone; BH-S+ at least BH-S; T = 450 and T = 600 within one property).
2. BH-S at T = 600 proves 16 of 18 in at least two of the three draws; BGE RD and BGE PC stay unproved under BH-S in all three.
3. Draw 26: SW PC and SB PC, which BH alone left open, are proved under BH-S.
4. Draw 25: the gain of BH-S over BH alone is at most one property, because BH alone already proves 15.

Readings over the six draws (22–27), registered now: (a) sharing helps at 8 jobs if BH-S+ proves more than BH alone in at least four of six draws; (b) the stored conclusion stands if BH-S at T = 600 gains at least two properties over BH alone in at least four of six draws, otherwise it is reported as weakened, with the per-draw gains; (c) and (d) as above. Draw 25's SLT is the registered repeat slt-28 (slt-25 stopped by the controller with PC open after round 1); the report says that this can flatter BH alone on SLT PC in draw 25 and therefore can only reduce the measured gain of sharing in that draw.
