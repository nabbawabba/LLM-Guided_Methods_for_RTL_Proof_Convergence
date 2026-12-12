# Stage 4 (all-8 rerun) — B0, BC and M1 of Table 1, draws 41 / 42 / 43 (protocol draft)

Drafted on December 7, 2026. No stage-4 cell had been launched and no model call was made while preparing it.
"Expectation" and "Registered readings" below were filled in before the first launch.

## Question

The B0, BC and M1 columns of Table 1 (Cut 1 = `wrapper.uut.rf_ram`, 1,800 s per instruction, nine instructions, three
draws) already ran every Jasper call at 8 engine jobs, so their settings do not change. They are drawn again, after
the all-8 reruns of BH / M3 (stages 1–3), so that every column of the new main table comes from the same period. Do
B0, BC and M1 give the same proved properties and comparable stamped times in three new draws with nothing changed
but the roots and the draw ids?

## Design

Nine instructions (ADD, XORI, SRAI, JALR, SW, BGE, ANDI, SB, SLT), two properties each (RD, PC), 1,800 s case clock,
three new draws per method. Every setting, tool byte and pinned source is that of the Table 1 cells (table below);
only the local and server roots, the cell ids and the draw ids differ. Helper rounds: M1 uses the stock local
helper loop of every earlier M1 draw (model-turn cap 4 shared by contract and helper turns, `--residual-depth 3`);
there is no separate helper-round flag in this flow. In the 27 Table 1 M1 cells at most 3 model turns were used (at most one
contract turn and at most two helper turns; turn directories under each cell's `runs/<cell>/case/turns`), i.e. at most two helper rounds, matching the
cap of 2 of the global methods.

| Method | Old stages of Table 1 (draws 1 / 2 / 3) | Settings matched (all identical in the new cells) |
|---|---|---|
| B0 | Six older cases: Stage G1 `b0-1800` (run 1); Stage Z `b0-1800-r2` (run 2; XORI: Stage T `xori-1800-rep`; ADD's run 2 not located, all ADD values are "—"). ANDI / SB / SLT: Stage U `b0-1800` (run 1), Stage Z `b0-1800-r2` (run 2). All nine: Stage AI `b0-1800-r3` (run 3). | `civ.serv_b0 run --seconds 1800 --jobs 8` (byte-identical command except `--out`, checked against all nine Stage AI calls and, by Stage AI, against runs 1 and 2), then `civ.serv_b0 audit`; worktree `boundary-rfram-20261201` at 55e06332, clean (the script refuses otherwise); kind b (connected design, no LLM). Script `tools/s4b0run.sh` = Stage AI `aib0run.sh` with area, draw argument and dry switch changed. |
| BC | Six older cases: Stage I (`ri-bc-*`) and Stage O (`ro-bc-*-1`). ANDI / SB / SLT: Stage U (`ru-bc-*-1`) and Stage Z (`ru-bc-*-2`). All nine: Stage AI (`rai-bc-*-3`). | Launcher `ri_local.py` (byte-identical copy, sha256 eac5f665…), frozen chain fwl_local / fresh_local / launch_cell / guarded_unattended unchanged (sha256 checked), pin 3bccd14 (worktree `rfram-stagei-3bccd14`, clean), boundary `rf_ram`, `start --engine-jobs 8`, init `--enable-capture --enable-prev`, 2 contract rounds × 3 candidates, turn cap 2, claude-opus-5-5 high, CLI 2.1.308, learning dispatch until 1,300 s, one cut final (`lfs_i.py --final cut --jobs 8`) for L = min(1,800, ⌊1,800 − t − 25⌋), credit by determination stamps. Case table widened as Stage U (andi → rd, sb → pc, slt → rd). |
| M1 | As BC (`ri-m1r-*`, `ro-m1r-*-1`, `ru-m1r-*-1/2`, `rai-m1r-*-3`). | As BC plus `--enable-m1 --residual-depth 3`, turn cap 4. |

How the sources were established: `tools/table1_sources.py` (output `preflight/table1-sources.json`) compares every
B0, BC and M1 value of Table 1 (as a multiset of the three draws per property) with the stored records named above:
all 108 match (whole seconds, ±1 s for rounding), except ADD's B0 run 2, whose record was not located (Stage AI made
the same note); all three ADD B0 values are "—". The B0 controls of other stages (Stage N / U 3,600 s, Stage T
1,200 / 2,400 / 7,200 s, the nominal-limit sweep) are not Table 1's and are not used. Two Table 1 draw-1 cells
(`ri-bc-srai-1`, `ri-m1r-xori-1`) ran on the earlier Stage I pin 11404b2 with the earlier wrapper; the other 34
draw-1 / draw-2 cells and all Stage AI cells ran on 3bccd14 with identical compared settings
(`preflight/settings-history.json`). Stage 4 uses 3bccd14, as Stage AI did.

## Cells (81, fixed now)

| Method | Cell ids | Command (one cell) |
|---|---|---|
| B0 | `a8-b0-<case>-<d>`; server `$A/b0-1800-d<d>/serv_insn_<case>` and `$A/b0-1800-d<d>-calls/<case>` | `ssh <h> "cd /; setsid nohup bash $A/b0-tools/s4b0run.sh b <case> 1800 <d> <gate> ..."` (no model) |
| BC | `a8-bc-<case>-<d>` | `python3 -B tools/s4_local.py run --label BC --case <case> --draw <d> --host <h>` (model calls) |
| M1 | `a8-m1r-<case>-<d>` | `python3 -B tools/s4_local.py run --label M1R --case <case> --draw <d> --host <h>` (model calls) |

`<d>` ∈ {41, 42, 43}; cases add, xori, srai, jalr, sw, bge, andi, sb, slt; `$A` =
`$FP/artifacts/all8-rerun-20261207/stage-4`. Local records: `stage-4/{cells,runs,lanes,reports,checks,logs,state}`.
Launcher: `tools/s4.py launch all` (dispatch order: draw 41, then 42, then 43; within a draw M1, BC, B0, cases in the
order above; B0 calls fill the session slots the one-cell-per-host BC / M1 lanes leave free).

Draw ids: 41–43 are new; no record on `rf_ram` uses them (stage 1 uses 21–26 for BH / M3). A registered technical
repeat of draw d is d + 10 (51–53): `s4_local.py run` refuses it unless the draw-d cell was attempted and
`stage-4/repeat-registered/<cell>` exists. A B0 repeat needs a new area and a registration (the script refuses a
second launch into the same call directory).

## Resources (launch rule; not a setting of any cell)

Shared gate (`$FP/.jasper-run-slots`, ten slots) ≤ 9 at launch, read again just before each spawn; host 1-minute load
≤ 24; least-loaded eligible host first; at most 10 stage-4 cells in flight, each holding at most one Jasper session at a
time; at most 3 stage-4 sessions per host (24 engine jobs); at most one BC / M1 cell per host (the frozen launcher's
host lane); eda-1..4 for both kinds. Every BC / M1 driver runs in its own session with `stage-4/bin` (ssh keep-alives)
first on PATH; every B0 call runs detached on the server. Meant to run alone after stages 1–3.

## Validity (fixed now, independent of results)

Checked for every finished cell by `tools/s4_check.py` (written to `stage-4/checks/<cell>.json`; the dispatcher logs
VALID / INVALID with every reason):

- **Width (any call not at 8 makes the cell invalid).** BC / M1: every learning native call in the launcher result at
  8 (at least one); the cut final (if dispatched) recorded, requested and run at 8; Stage I's `lfi_attrib --jobs 8`
  attributed (or the Stage U / Z / AI "no final needed" reading); and `s4_width.py` on the server over the cell and its
  final directory: every native run whose script lies there at 8 in manifest, `launch.tcl`, readback (where declared)
  and `jg.log`, and at least as many runs as the result lists. B0: `call.json` and `b0.json` at 8, width readback
  matches, and `s4_width.py` over the `--out` directory, which must contain `b0.json`'s run.
- **Settings equal to the old cell of the same method.** BC / M1 against Stage AI `rai-<arm>-<case>-3`: arm, case,
  kind; policy (total 1,800, learning 1,300, final cap 1,800, final minimum 30, reserve 25, 8 jobs per call, clock);
  boundary, final mode, cut share, clock, staged tool sha256, pin commit / worktree / branch, wrapper (ri_local) and
  fwl_local sha256; driving property, turn cap, residual depth, consumer limits, learning and final widths, final
  tool and controller sha256; source commit / repository, final tool and fresh_local sha256; case table; launcher
  record (arm, boundary, budget, case, commit, effort, model, jobs, execution class, m1, contract rounds, candidates,
  turn cap, shapes, launcher sha256); the start, init and coordinator commands after replacing ids and paths; claude
  CLI version; the local peer's per-file sha256. Fixed values besides: server source 3bccd14 and clean at launch,
  start and end; final source 3bccd14 clean; final limit = min(1,800, ⌊1,800 − elapsed − 25⌋). B0 against Stage AI's
  call of the same case: kind, nominal seconds, engine jobs, worktree, HEAD 55e06332, clean, command except `--out`;
  `draw` = d.
- **Cell.** BC / M1: Stage O / U / Z / AI rule unchanged — driver completed and lane released; final, if dispatched,
  completed with no refusal or problems; attributed. A cell whose two properties settle in learning (no final) is
  valid and credited from the learning stamps. B0: rc 0, audit rc 0, audit admissible with
  `classification_matches`.
- Technically invalid: any of the above fails; the driver died or was killed; a host or licence failure aborted a
  native call; the final was refused or did not complete for a tooling reason (an ssh exit 255 included). A launch
  refused before dispatch, with no cell directory and no model call, is not an attempt. Nothing is repeated because
  of its result; a technically invalid cell may be repeated once (draw d + 10) if the operator registers it.

## Credit rule (as before)

Per property, seconds on the 1,800 s case clock from stamped determination times: BC / M1 — the learning stamp when
learning credits it, otherwise the final dispatch offset plus the cut final's per-target `on_determined` stamp (a lower
bound by the final tool's ssh start-up); B0 — `b0.json` `determined_seconds_from_anchor` (`on_determined`). Settled
after 1,800 s is not credited. Not raw call-end times.

## Reader

`python3 -B tools/s4.py show [--draw D] [CASE ...]` (per draw, case and method: RD / PC, validity, s4 check, M1 helper
rounds and helpers proved); `python3 -B tools/s4.py finish` (checks every ended cell not yet checked, writes
`summary.json`); `python3 -B tools/llm_cost.py --stage4` (LLM cost per cell from the provider records).

## Expectation

Written at 05:53 PST, December 8, 2026, before any stage-4 timed cell exists. Basis: Table 1 of report-2026-12-03 (B0 9 / 10 / 9,
BC 10 / 10 / 9, M1 14 / 14 / 14 of 18); nothing in these three methods changes, so the expectation is a repeat.

1. **B0** proves 9 or 10 of 18 in every draw: ANDI RD, SLT RD and PC, SRAI RD and PC, SW RD, SB RD and PC, JALR PC in
   all three draws; ANDI PC in at most two; ADD, XORI, BGE (RD and PC), JALR RD and SW PC in none.
2. **BC** proves 9 or 10 of 18 in every draw, the same set as B0 up to ANDI PC; ADD and XORI in none.
3. **M1** proves 14 of 18 in at least two draws and 13–15 in the third: the B0 set plus ADD RD and PC, XORI RD and PC
   and ANDI PC; SW PC, BGE and JALR RD in none.
4. **Contract.** In all 54 BC / M1 cells the contract is complete after one round (the x0 law), 81–220 s into the
   case; no cell ends with a false counterexample still present.
5. **Times.** SLT, SB and SW RD are proved before 250 s by all three methods in every draw.
6. **Validity.** At least 79 of the 81 cells are technically valid on the first attempt.

## Registered readings

Registered at 05:53 PST, December 8, 2026, before the first launch.

- A property counts as proved only with a stamped determination time of at most 1,800 s on the case clock; counts are
  given per draw and as a total of 54 per method. An invalid cell is shown as invalid; it is repeated once (draw
  d + 10) only for a technical reason, never because of its result.
- **"Local helpers add ADD and XORI" (RQ1, BC against M1)** stands if M1 proves at least three of the four ADD / XORI
  properties in at least two draws and BC proves none of them in any draw. It is overturned if BC or B0 proves an ADD
  or XORI property in two or more draws, or M1 proves at least three of the four in at most one draw. Anything in
  between is reported as mixed.
- **"The contract alone adds almost nothing" (B0 against BC)** stands if the BC and B0 totals differ by at most 2 of
  54.
- **Against the all-8 BH / M3 columns (43 and 41 of 54):** totals are reported as they are; a difference of at most 2
  of 54 between two methods is read as no difference in count.
- **Against the stored Table 1 columns:** per property, the number of draws proved (of 3) is compared; a change of one
  draw is read as draw-to-draw variation, a change of two or three draws in any property is reported by name.
- A native call that waited more than 30 s at the shared gate is footnoted in the cell where it occurred.
- Every expectation point that turns out wrong is reported as wrong.
