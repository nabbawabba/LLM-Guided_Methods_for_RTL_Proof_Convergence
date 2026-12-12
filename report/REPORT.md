# LLM-learned interface contracts and CTI-guided helpers for modular formal verification

> Note: the numbers below come from runs in which four steps of the global helper loop (`p0`, `sst`, `gate`, `retry`) used 2 engine jobs, while helper proofs and finals used 8.
> The rerun with 8 engine jobs in every step is in [all8-rerun-2026-12-07/REPORT.md](all8-rerun-2026-12-07/REPORT.md).

Full version. Last updated December 3, 2026, 11:17 PST. No result is pending; the experiments were closed at 09:53 PST.
Each research question states what is compared and why, then gives one table shaped like the main table (rows =
instruction × property, columns = the conditions compared); supporting experiments follow it.
Section 6 (RQ4) is new and was not in the structure agreed for this report; it is placed after RQ3. Short presentation version: [REPORT-SHORT.md](REPORT-SHORT.md).

---

## 1. What we propose

Two things are learned by an LLM and proved by the model checker before they are used.

- **Contract (C).** Obtained on a cut model. The tool returns a counterexample; we replay its boundary values on the
  real module; if the module cannot produce them, the LLM writes a port-level property that excludes the trace. The
  property is proved on the module side with free inputs and then assumed on the cut side.
- **Helper (H).** Obtained from a counterexample to induction (CTI). The LLM proposes about two invariants per round;
  each is proved; the proved ones are added. A helper learned on the cut model is *local*; one learned on the full
  design is *global*.

We study three ways to combine them, against three baselines.

![Figure 1. The three proposed methods.](figures/fig02-methods.png)

*Figure 1. The three proposed methods.*

| Name | In one line | Cut | Contract | Helpers | Final proof on |
|---|---|---|---|---|---|
| B0 | Tool alone | no | — | — | full design |
| BC | Cut + contract only | yes | learned | — | cut model |
| BH | Helpers only | no | — | global | full design |
| **M1** | Decompose outside, CTI→helper inside | yes | learned | local | cut model |
| **M2** | CTI→helper outside, decompose inside | only to prove a helper that is stuck | only then | global | full design |
| **M3** | Helper learning and contract learning in parallel, then prove on the cut with both | yes | learned in parallel | global (same as BH) | cut model |

Arranged as a grid, every comparison in this report changes exactly one thing.

| Helper source ＼ Final proof on | Full design | Cut model (with contract) |
|---|---|---|
| No helpers | B0 | BC |
| Learned on the cut model | — | **M1** |
| Learned on the full design | BH (= **M2**) | **M3** |

M3 runs two tool sessions at once while the contract is learned (81–220 s); every other method runs one. For M3 we
therefore report clock time and *work time added* (clock time plus the length of the contract session), which
estimates the resource-equal sequential version.

## 2. Benchmark and setup

| Item | Setting |
|---|---|
| Design | SERV, a bit-serial RISC-V core |
| Properties | riscv-formal checker; per instruction, **RD** (value written to the destination register) and **PC** (next program counter) |
| Cases | 9 instructions: ADD, XORI, SRAI, JALR, SW, BGE, ANDI, SB, SLT (18 properties) |
| Tool | Cadence Jasper, 8 engine jobs per session |
| Budget | 1,800 s per instruction, including all learning and LLM calls |
| Repeats | Each cell of the main table three times (draws 1 / 2 / 3), because LLM output and engine scheduling vary |

### 2.1 Where we cut

![Figure 2. Modules, interface signals and the two cuts.](figures/fig01-modules-and-cuts.png)

*Figure 2. Modules, interface signals and the two cuts.*

The register file sits behind two modules. `rf_ram` is the memory. `rf_ram_if` is an adapter: the CPU is bit-serial,
so it asks for a register and then receives one bit per cycle; the adapter turns that into memory reads and writes.

We cut only at existing module boundaries. Cutting an instance means freeing its outputs; its logic then drops out of
the proof. A property proved on the cut model holds on the real design; the price is that the tool may find false
counterexamples that the real module could never produce.

| | Cut 1: `rf_ram` | Cut 2: `rf_ram_if` |
|---|---|---|
| Signals freed | `o_rdata` (2 bits) | 8 outputs, 27 bits. To the CPU: `o_ready`, `o_rdata0`, `o_rdata1`. To the memory: `o_raddr` (10), `o_ren`, `o_waddr` (10), `o_wen`, `o_wdata` (2) |
| Logic removed from the proof | 576 memory words | the same memory, plus 11 adapter registers and the request/ready handshake |
| What the properties need from it | one fact: register x0 reads zero | when `o_ready` rises, in which cycle each data bit arrives, and x0 |
| Contract proved on | `rf_ram` alone, inputs free | `rf_ram_if` + `rf_ram`, with the CPU's outputs free |

**Why Cut 1 needs one law.** The checker takes the design's reported read data as given for every register except
x0, which must read as zero.

```
(i_raddr >> 4) == 0  |=>  o_rdata == 0
```

**Why Cut 2 needs more.** The CPU now depends on timing as well: a read requested at cycle t is acknowledged at t+2,
the first data bit arrives at t+3, then one bit per cycle.

One learned law:

```
o_ready == (i_wreq | ($past(i_rreq, 2) & ~$past(i_rst, 2)))
```

A contract is never chosen in advance. Each round is triggered by one false counterexample to the property. The
contract is *complete* when the cut-side proof no longer returns a false counterexample; it is *incomplete* when the
rounds or the time run out while it still does.

---

## 3. RQ1. What does each method add over the baseline that differs by one thing?

**Experiment.** Cut 1, 1,800 s, 9 instructions × 2 properties, three draws.

**Table 1. Main result** (seconds on the case clock, draws 1 / 2 / 3; "—" = not proved; "n.a." = cell incomplete; M3
in clock time; M2 = BH column. See the note under the table for the third draw of BH and M3.)

| Case | Prop. | B0 | BC | M1 | BH | M3 |
|---|---|---|---|---|---|---|
| ADD | RD | — / — / — | — / — / — | 605 / 621 / 642 | 479 / 427 / — | 508 / 429 / — |
| ADD | PC | — / — / — | — / — / — | 876 / 903 / 927 | 1,675 / 1,549 / — | 1,352 / 671 / — |
| XORI | RD | — / — / — | — / — / — | 617 / 1,146 / 1,440 | — / 525 / 519 | — / 528 / 505 |
| XORI | PC | — / — / — | — / — / — | 1,080 / 1,752 / 1,565 | — / 1,499 / 938 | — / 1,338 / 755 |
| SRAI | RD | 183 / 224 / 115 | 211 / 208 / 192 | 192 / 197 / 202 | 557 / 579 / 574 | 212 / 208 / 198 |
| SRAI | PC | 981 / 1,493 / 968 | 1,155 / 1,068 / 1,187 | 1,180 / 1,146 / 1,065 | 1,353 / 1,368 / 1,364 | 1,211 / 649 / 607 |
| JALR | RD | — / — / — | — / — / — | — / — / — | — / — / — | — / — / — |
| JALR | PC | 444 / 846 / 444 | 582 / 593 / 585 | 546 / 707 / 330 | 438 / 518 / 435 | 429 / 506 / 427 |
| SW | RD | 34 / 32 / 34 | 145 / 144 / 147 | 158 / 155 / 157 | 68 / 68 / 68 | 68 / 68 / 68 |
| SW | PC | — / — / — | — / — / — | — / — / — | 481 / 619 / — | 514 / 624 / n.a. |
| BGE | RD | — / — / — | — / — / — | — / — / — | — / — / — | — / — / — |
| BGE | PC | — / — / — | — / — / — | — / — / — | — / — / — | — / — / — |
| ANDI | RD | 777 / 782 / 792 | 908 / 913 / 909 | 625 / 619 / 613 | 448 / 507 / 450 | 449 / 508 / n.a. |
| ANDI | PC | — / 1,404 / — | 1,744 / 1,504 / — | 911 / 894 / 843 | 889 / 940 / 877 | 670 / 749 / n.a. |
| SB | RD | 7 / 7 / 7 | 70 / 70 / 70 | 79 / 78 / 79 | 67 / 72 / 68 | 67 / 72 / 68 |
| SB | PC | 943 / 939 / 918 | 452 / 519 / 676 | 292 / 270 / 1,636 | 487 / 258 / 525 | 444 / 258 / 528 |
| SLT | RD | 44 / 47 / 62 | 209 / 197 / 208 | 212 / 201 / 202 | 423 / 307 / 529 | 210 / 199 / 203 |
| SLT | PC | 1,017 / 1,031 / 983 | 830 / 745 / 808 | 607 / 679 / 989 | 848 / 773 / 916 | 669 / 1,012 / 987 |
| **Proved (of 18)** | | 9 / 10 / 9 | 10 / 10 / 9 | 14 / 14 / 14 | 13 / 15 / 12 | 13 / 15 / 10 of 15 |
| **Both props (of 9)** | | 3 / 4 / 3 | 4 / 4 / 3 | 6 / 6 / 6 | 6 / 7 / 5 | 6 / 7 / 4 of 7 |

Reading rule. Proved-or-not is stable: in B0, BC and M1, 52 of 54 properties have the same outcome in all three
draws (the two exceptions are ANDI PC for B0 and for BC, proved close to the limit when proved; none for M1). BH and M3
vary more, because their helpers differ from draw to draw: ADD is proved in two of three draws, XORI in two of three.
Times are not stable: B0 alone varies by hundreds of seconds between reruns (SRAI PC 981 / 1,493 / 968), and M1's SB
PC took 1,636 s in the third draw against 292 and 270 s. A single difference below 250 s is therefore not read as a
ranking.

Where the third draw comes from.

- For B0, BC and M1 it is a new run with nothing changed.
- For BH and M3 it is the draw taken for the three-way comparison of section 5 (Table 7; the records call it
  draw 5): the only later draw that covers all nine instructions, with the same flow, the same budget and a
  helper-round cap of 2. It was chosen after its results were known. It is the weakest BH / M3 draw: ADD learned
  two helpers and SW none.
- Two of its M3 cells have no cut-model final, for tool reasons and not as a method result. SW learned no helper,
  and the tool does not run a cut-model final without helpers (SW PC is "n.a."; SW RD is credited from the shared
  early stage). ANDI's cut-model final was refused by the load guard of the chosen host (RD and PC "n.a."; BH
  proves both). Neither was rerun, so M3's third count is out of 15.

### 3.1 M1 vs BC (same cut, same contract; only helpers differ)

![Figure 3. BC and M1 on the architecture.](figures/cmp-bc-vs-m1.png)

*Figure 3. BC and M1 use the same cut model and contract; M1 adds helpers learned from CTIs of that model.*

| | BC | M1 |
|---|---|---|
| Properties proved | 10 / 10 / 9 | 14 / 14 / 14 |
| Properties B0 never proves | 0 | 4 (ADD, XORI; all three draws) |
| When M1 learns no helper (SLT, PC) | 830 / 745 / 808 | 607 / 679 / 989 (same as BC within noise) |

- **Why.** The contract and the helpers solve different problems. The contract removes false counterexamples created
  by the cut; one law is enough at Cut 1. The helpers supply facts about CPU-internal state that the inductive proof
  lacks, such as "the bit counter is one-hot" or "the serially computed PC + 4 is correct". No contract can supply
  those, because they are not about the memory.
- **Conclusion.** Cut plus contract alone proves nothing new; it only shrinks the model (SB PC 452 / 519 vs B0's
  943 / 939). CTI-guided helpers on the cut model are what prove ADD and XORI. When M1 learns no helper, it is BC.

### 3.2 M2 vs BH (same global helpers; only "cut when a helper is stuck" differs)

![Figure 4. BH and M2 on the architecture.](figures/cmp-bh-vs-m2.png)

*Figure 4. BH and M2 use the same full design and global helpers; M2 adds a cut step that is taken only when a helper cannot be proved directly.*

**Table 2.** All 47 fresh global runs of December 1–2.

| | |
|---|---|
| Helpers sent to a direct proof on the full design | 170 |
| Proved / refuted / undecided in 60 s | 166 / 3 / 1 |
| Proof time of the 166: median / 90th percentile / max | 6.3 / 8.2 / 60.1 s |
| Runs in which M2 differs from BH | 1 of 47 |

- **Why.** LLM-proposed helpers are easy to prove on the full design; most of the 6 s is tool start-up (the engines'
  own median is 0.1 s). The single undecided helper was later replayed: it proves on both routes (19.2 s on the full
  design given more time, 14.3 s on the cut).
- **A second occurrence.** In the eight later runs of RQ2 one more helper was undecided at 60 s (SW). Both routes
  then proved it, the cut in 26 s and the full design in 57 s, and PC followed at 533 s (M2) and 561 s (BH), a
  difference inside the noise.
- **Conclusion.** M2 = BH on this benchmark. Decomposition is not needed to prove helpers, so M2 has no column of its
  own. The useful place for the cut is the final proof of the property, which is M3.

### 3.3 M3 vs BH (same global helpers; only the place of the final proof differs)

M3 and BH share one helper-learning run. When it ends, the same helper set is given to two final proofs: BH's on the
full design, M3's on the cut model with the contract.

![Figure 5. BH and M3 on the architecture.](figures/cmp-bh-vs-m3.png)

*Figure 5. BH and M3 use the same global helpers; M3 proves the property on the cut model, with one module omitted and one contract added.*

**Table 3a. End to end** (the M3 and BH columns of Table 1; the 15 draws where both prove PC)

| | M3 clearly earlier | No clear difference | M3 clearly later |
|---|---|---|---|
| Clock time | 3 | 12 | 0 |
| Work time added | 2 | 12 | 1 |

Both prove the same properties in every draw.

**Controlled check with the helpers fixed.** In Table 1 each draw has different helpers and each cell is measured
once, so a faster M3 could be luck. This experiment removes both.

- A *helper set* is named by instruction and draw: `add-1` is the set that the shared BH / M3 learning run of ADD
  produced in draw 1. Each such run stored two final-proof scripts that use the same helpers: BH's (full design + H)
  and M3's (cut model + C + H).
- All 21 sets stored by December 2 are used: draws 1 and 2 of the nine instructions, and three further draws that
  exist for some instructions and are not in Table 1 (`add-3`, `xori-4`, `sw-3`).
- Each cell below is *first measurement / rerun*: the time the final proof took in the timed run, and the time when
  the unchanged script was run once more (no LLM, no learning). So every proof has two measurements.
- Times are seconds of the final proof alone, not on the case clock.

**Table 3b. PC final proof with the same helper set in both places** (seconds; first measurement / rerun)

| Helper set | Full design + H (BH's place) | Cut model + C + H (M3's place) | Verdict |
|---|---|---|---|
| add-1 | 1,204 / 1,148 | 850 / 773 | cut faster both times |
| add-2 | 1,127 / 1,136 | 243 / 243 | cut faster both times |
| add-3 | 1,080 / 1,074 | 1,085 / 1,071 | mixed |
| xori-2 | 984 / 965 | 816 / 739 | cut faster both times |
| xori-4 | 440 / 445 | 433 / 826 | mixed |
| srai-1 | 955 / 1,207 | 805 / 774 | cut faster both times |
| srai-2 | 937 / 833 | 211 / 663 | cut faster both times |
| sw-1 | 36 / 39 | 12 / 10 | cut faster both times |
| sw-2 | 11 / 11 | 8.7 / 6.5 | cut faster both times |
| sw-3 | 13 / 12 | 13 / 8.2 | cut faster both times |
| andi-1 | 446 / 446 | 222 / 222 | cut faster both times |
| andi-2 | 440 / 437 | 243 / 243 | cut faster both times |
| sb-1 | 57 / 65 | 7.5 / 8.6 | cut faster both times |
| sb-2 | 5.5 / 3.5 | 2.4 / 2.3 | cut faster both times |
| slt-1 | 436 / 433 | 250 / 247 | cut faster both times |
| slt-2 | 461 / 457 | 694 / 112 | mixed |
| jalr-1 | 20 / 22 | 4.6 / 3.4 | cut faster both times |
| jalr-2 | 21 / 19 | 3.2 / 3.7 | cut faster both times |
| xori-1, bge-1, bge-2 | — / — | — / — | proved in neither place |
| **18 sets proved in both places** | | | **cut faster both times 15, mixed 3, full design faster both times 0** |

- **Proved-or-not never depends on the place or on the rerun**: of 84 entries (set × property × place), none
  changes. When the helpers are not enough (xori-1, both BGE sets, JALR RD), neither place proves the property.
- **With identical helpers the cut makes the final proof faster.** The cut model no longer contains the 576 memory
  words, so the same helpers converge sooner. Of the 11 sets whose full-design proof takes more than 100 s, the cut
  is faster both times in 8 and mixed in 3.
- **The cut is faster but less steady.** Three cut-model proofs differ by hundreds of seconds between the two
  measurements (xori-4, srai-2, slt-2); the full design repeats within 20 s in 15 of 18 sets. The one cell of
  Table 1 where M3 is later than BH (SLT, draw 2) is the slow measurement of slt-2: the rerun takes 112 s.
- **Helper quality matters more than the place.** The three ADD sets take about 800, 243 and 1,075 s on the cut and
  1,075–1,204 s on the full design: the cut pays most when the helpers are good.
- **Conclusion.** End to end, M3 proves what BH proves, is never clearly slower on the clock, and is sometimes much
  faster (ADD 671 vs 1,549 s).
- **Limits.**
  - M3 uses a second session while the contract is learned; under equal resources M3 and BH are roughly level
    (Table 3a, second row), and the large wins remain.
  - Helper learning can fall short: in the third draw ADD (two helpers) and SW PC (none) are not proved by BH or
    M3. They are proved in 3 of the 4 draws that exist for these instructions.
  - Two measurements per proof, taken on different hosts under different loads (recorded per run).

### 3.4 M3 proves on an abstract model: what about false counterexamples?

BH proves on the real design. M3, like BC and M1, proves on a model in which one module's outputs are free.

- **Proofs stay valid.** Freeing outputs only adds behaviours, so a property proved on the cut model holds on the
  real design.
- **Counterexamples may be false.** The cut model can show a trace that the real module could never produce.
- **How the flow handles it.** Each false counterexample triggers one contract round: its boundary values are
  replayed on the real module, the LLM writes a port-level law that excludes the trace, the law is proved on the
  module side with free inputs, and only then assumed. The contract is *complete* when the cut model no longer
  returns a false counterexample for the two properties.
- **At Cut 1 this costs one round.** The single law (x0 reads zero) is learned in the first round, 81–220 s into
  the case, in every cell. No M3 final proof at Cut 1 ended on a false counterexample, and none of the 76 helpers
  of the main table mentions logic inside the cut-away module.
- **Where the risk is real.** At Cut 2 the contract is not complete after four rounds, and every cell still has a
  false counterexample on RD (section 5).
- **M3 has a fallback that M1 lacks.** M3's helpers are learned on the full design and do not depend on the
  contract. If the contract is not complete in time, the same helpers are used on the full design; that is exactly
  BH's final proof, which the shared run produces anyway. So M3 cannot prove less than BH. M1 learns its helpers on
  the cut model: with an incomplete contract it never reaches the helper stage (section 5), and its fallback is
  the tool alone.
- **The price** is the second session during contract learning, which Table 3a's second row charges.

---

## 4. RQ2. Within the same budget, do more rounds of helper generation help?

**What is compared.** The same method and the same 1,800 s; only the cap on helper rounds changes, from 2 to 4.
One round = one CTI → about two candidates from the LLM → each candidate proved or dropped. "Helpers proved" is the
number of candidates the tool proved in that run, over all the rounds it took.

- **Cap 2:** a run takes at most two rounds and then starts the final proof. In the four instructions below every
  cap-2 run used both.
- **Cap 4:** a run takes another round only while the property that drives learning is still unproved and time
  remains. BH / M3 test this with a 60 s proof attempt after each round, so a run can also stop after one round.

**What the comparison should show.** A later round can supply a fact the first rounds did not. Its price is time:
each round takes about 130–310 s, and the final proof starts that much later.

**Which instructions.** The four that still had an unproved property at cap 2 under some method: ADD, XORI, SW, BGE.
The other five were not run at cap 4 (see the limits in section 4.3).

### 4.1 The comparison

**Table 4. Helper-round cap 2 against cap 4** (each cell: draw 1 / draw 2; seconds on the case clock; "—" = not
proved. The two caps are separate runs with their own draws. M3 shares BH's helper learning, so its rounds, helpers
and start of the final proof are BH's. **Bold** marks a run that took a third or fourth round, and what it changed.)

| Case | Row | M1, cap 2 | M1, cap 4 | BH, cap 2 | BH, cap 4 | M3, cap 2 | M3, cap 4 |
|---|---|---|---|---|---|---|---|
| ADD | RD | 605 / 621 | 885 / 628 | 479 / 427 | 349 / 498 | 508 / 429 | 349 / 517 |
| | PC | 876 / 903 | **1,420** / 913 | 1,675 / 1,549 | 1,122 / 1,438 | 1,352 / 671 | 1,134 / 736 |
| | Rounds taken | 2 / 2 | **3** / 2 | 2 / 2 | 1 / 2 | | |
| | Helpers proved | 4 / 4 | 6 / 4 | 4 / 4 | 2 / 3 | | |
| | Final proof starts | 624 / 641 | **917** / 647 | 459 / 410 | 361 / 509 | | |
| XORI | RD | 617 / 1,146 | 609 / 627 | — / 525 | 443 / 286 | — / 528 | 466 / 286 |
| | PC | 1,080 / 1,752 | 1,204 / 1,249 | — / 1,499 | 902 / 899 | — / 1,338 | 1,126 / 545 |
| | Rounds taken | 2 / 2 | 2 / 2 | 2 / 2 | 2 / 1 | | |
| | Helpers proved | 4 / 4 | 4 / 3 | 2 / 4 | 3 / 2 | | |
| | Final proof starts | 636 / 623 | 631 / 644 | 423 / 504 | 454 / 291 | | |
| SW | RD | 158 / 155 | 163 / 159 | 68 / 68 | 67 / 68 | 68 / 68 | 67 / 68 |
| | PC | — / — | **894** / — | 481 / 619 | 255 / 561 | 514 / 624 | 255 / — (a) |
| | Rounds taken | 2 / 2 | **3 / 4** | 2 / 2 | 1 / 1 | | |
| | Helpers proved | 3 / 4 | 5 / 8 | 4 / 4 | 2 / 2 | | |
| | Final proof starts | 583 / 583 | (b) / **1,118** | 434 / 598 | 262 / 518 | | |
| BGE | RD | — / — | — / **1,016** | — / — | — / **916** | — / — | — / **980** |
| | PC | — / — | — / — | — / — | — / **916** | — / — | — / **980** |
| | Rounds taken | 2 / 2 | **4 / 4** | 2 / 2 | **4 / 3** | | |
| | Helpers proved | 4 / 4 | 7 / 8 | 4 / 4 | 4 / 6 | | |
| | Final proof starts | 528 / 572 | **1,020 / 1,064** | 420 / 490 | **849** / (c) | | |
| **Proved (of 8)** | | 5 / 5 | 6 / 6 | 4 / 6 | 6 / 8 | 4 / 6 | 6 / 7 |

(a) Tool gap, not a method result: one helper of this run was proved by the "cut when stuck" step (section 3.2)
and was not passed on to M3's final proof. (b) Both properties were settled during learning, at 894 s; no separate
final proof. (c) Proved by the 60 s attempt after round 3, at 916 s; M3's final proof started at 968 s.

How to read it.

- **Gains come only from the bold runs.** Three properties that cap 2 never proved appear: SW PC (M1, one draw),
  BGE RD (M1, one draw) and all of BGE (BH and M3, one draw).
- **The price is in the row "Final proof starts".** A run that took a third or fourth round starts its final proof
  at 849–1,118 s; cap-2 runs start at 410–641 s. Where the extra round did not supply the missing fact, that time
  is lost: M1's ADD draw 1 took a third round and proved PC at 1,420 s (876 and 903 s at cap 2); M1's SW draw 2
  took four rounds, proved eight helpers and still left PC open.
- **Runs that took one or two rounds are not evidence about the cap.** All six ADD / XORI / SW cells of BH did so:
  the 60 s attempt proved the driving property and learning stopped by itself. Their better counts against cap 2
  (XORI was not proved in draw 1 of Table 1) are draw-to-draw helper quality.
- **More helpers is not the same as better helpers.** M1 proved eight helpers on SW and on BGE in draw 2 and left a
  property open in both; the BGE run that succeeded had six.
- **No property is lost by the higher cap in these four instructions**; the cost is time.

### 4.2 BGE and JALR: more draws, and the one fact BGE needs

**Table 4b. Follow-up on the two hardest instructions** (BH and M3, cap 4; RD / PC seconds)

| Run | Rounds taken | Helpers proved | BH | M3 |
|---|---|---|---|---|
| BGE, draw 1 of Table 4 | 4 | 4 | — / — | — / — |
| BGE, draw 2 of Table 4 (the successful one) | 3 | 6 | 916 / 916 | 980 / 980 |
| BGE, third draw | 4 | 5 | — / — | — / — |
| BGE, fourth draw | 4 | 7 | — / — | — / — |
| BGE, fifth draw | 4 | 4 | — / — | — / — |
| JALR, learning driven by RD, draw 1 | 4 | 7 | — / 543 | — / 1,505 |
| JALR, learning driven by RD, draw 2 | 4 | 7 | — / 502 | — / 1,307 |
| JALR at cap 2, learning driven by PC (Table 1) | 2 | 4 | — / 438, 518, 435 | — / 429, 506, 427 |

- **BGE is proved whole in 1 of 5 draws.** Before this, no method had proved BGE PC. In the successful draw the
  third round's helpers state that the program counter is word aligned ("the PC's low two bits are zero"); with the
  six helpers RD and PC are proved in 24 s of tool time. M3's final on the cut model proves both independently.
- **JALR RD stays open.** In every earlier run JALR's rounds were driven by counterexamples for PC, never for RD.
  Driving them by RD gives four rounds and seven proved helpers in both draws, and RD is still unproved. The cost
  shows in M3: its final proof waits for learning to end, so PC comes at 1,307–1,505 s against about 430–500 s.

**Which helpers the BGE proof needs** (no LLM: the six stored helpers of the successful draw, leave-one-out, ten
runs of 300 s). Two facts are needed together: the round-1 helper "the bit counter is one-hot and idle during a
fetch", and "the PC is word aligned", which either round-3 helper supplies. With both, RD and PC are proved in
about 15 s; without either one, nothing is proved in 300 s. Each of the other three helpers can be dropped.

**Table 4c. The four failed BGE draws were missing exactly that one fact** (no LLM; each failed draw's own stored
helpers, with and without the alignment helper of the successful draw; 300 s limit)

| Draw | Own helpers only | Own helpers + "PC is word aligned" |
|---|---|---|
| BGE, draw 1 of Table 4 (4 helpers) | pending | RD and PC proved, 23 s |
| BGE, third draw (5 helpers) | pending | RD and PC proved, 37 s |
| BGE, fourth draw (7 helpers) | pending | RD and PC proved, 14 s |
| BGE, fifth draw (4 helpers) | pending | RD and PC proved, 33 s |
| The two necessary helpers alone | | RD and PC proved, 20 s |

So BGE is not hard for the model checker once one design fact is stated. It is hard for the LLM to propose that
fact from the CTIs it is shown: it did so in one of five draws (section 7.4).

### 4.3 Conclusion and limits

- **More rounds can help.** They help when the missing fact appears only in a later round's CTI: SW PC and BGE RD
  for M1, all of BGE for BH and M3. Our pre-registered reading for the global flow ("the two-round budget was
  limiting") is met, carried by one instruction; over five draws that instruction is proved once.
- **They cost final-proof time.** Each extra round moves the start of the final proof by 130–310 s. In the 12 runs
  that took a third or fourth round (five of M1, five BGE, two JALR), three gained a property, three were clearly
  later (M1 ADD draw 1; M3's JALR PC twice), and six changed nothing because the property was unproved either way.
- **A higher cap is worth allowing, because the flow stops by itself** when the driving property is proved. It does
  not replace good helpers: the bottleneck is which helper the LLM proposes, not how many it proposes or how hard
  they are to prove.
- **Limits.**
  - Only four instructions (and JALR, driven by RD) were run at cap 4. SRAI, ANDI, SB, SLT and PC-driven JALR
    were not, so "no property is lost" is shown for the four only. In an instruction whose final proof is long
    (SRAI PC takes more than 1,000 s), a 60 s attempt would fail and extra rounds would be taken; whether that
    costs a property was not measured.
  - Cap 2 and cap 4 are different draws, not the same run stopped at two points. A paired check (the final proof
    with the helpers available after each round of one run) was not run.
  - For BH / M3 the cap-4 flow also adds the 60 s attempt after each round, which the cap-2 flow lacks; this is
    why some cap-4 runs take a single round and credit RD earlier.
- For BGE the missing fact is one the LLM almost never proposes. For the other open properties the picture is
  different: the facts they need are proposed routinely, in the runs of other instructions (section 6).

---

## 5. RQ3. How much does the choice of cut matter?

![Figure 6. The two cut models.](figures/cmp-cut1-vs-cut2.png)

*Figure 6. What each cut removes from the model and what contract it needs.*

**What is compared.** The same methods (BC, M1, M3) and the same 1,800 s, with the cut moved from `rf_ram` (Cut 1)
to `rf_ram_if` (Cut 2).

**Why.** Where to cut is the user's choice. Cut 2 removes a little more logic (11 adapter registers on top of the
memory) and needs a much harder contract: handshake timing over two to three cycles plus the data rules, against
one law at Cut 1. The question is whether the methods survive a harder contract, and whether the deeper cut is
worth it.

**Three conditions.** One condition is not enough, because at Cut 2 two things change at once: the contract is
harder to learn, and the model is different. The third condition separates them.

**Table 5. What happens inside the 1,800 s in each condition**

| Condition | Where the contract comes from | Time spent on the contract | Then |
|---|---|---|---|
| **Cut 1** (the columns of Table 1) | learned from scratch in the run | 1 round, 81–220 s | BC proves; M1 learns helpers, then proves |
| **Cut 2, from scratch** | learned from scratch in the run, at most 4 rounds | 700–900 s, and still not complete | the cut model still returns false counterexamples; M1 never reaches its helper rounds |
| **Cut 2, contract given** | a complete set learned earlier on another instruction; every law is proved again on this instruction's module side | about 70 s (clean cut at about 140 s) | as at Cut 1: BC proves; M1 learns helpers, then proves |

- "Contract given" does **not** charge the time it took to learn the set (1,305–1,539 s, in a separate 3,600 s
  run; Table 8). It charges only the re-proof. Its contract overhead is therefore about the same as Cut 1's, which
  is what makes it comparable with Cut 1.
- The contract loop stays switched on in "contract given": a false counterexample would start a contract round. In
  all 18 cells no round was needed.

**Table 6. BC and M1 in the three conditions** (RD / PC seconds on the case clock; "—" = not proved in 1,800 s;
"false" = the rounds ran out with a false counterexample still present, so the property has no result; "n.r." =
not run. Cut 1 is draw 1 of Table 1; proved-or-not is the same in its other two draws except BC's ANDI PC. Cut 2
has one draw per cell.)

| Case | BC, Cut 1 | BC, Cut 2 from scratch | BC, Cut 2 contract given | M1, Cut 1 | M1, Cut 2 from scratch | M1, Cut 2 contract given |
|---|---|---|---|---|---|---|
| ADD | — / — | false / 1,517 | — / — | 605 / 876 | false / 1,718 | 554 / — |
| XORI | — / — | false / false | — / — | 617 / 1,080 | false / 1,518 | 516 / 1,266 |
| SRAI | 211 / 1,155 | false / 1,611 | 242 / 1,401 | 192 / 1,180 | false / 1,609 | 1,115 / — |
| JALR | — / 582 | false / false | — / 593 | — / 546 | false / false | — / 329 |
| SW | 145 / — | false / false | 134 / — | 158 / — | false / false | 140 / — |
| BGE | — / — | false / false | — / — | — / — | false / false | — / — |
| ANDI | 908 / 1,744 | n.r. | — / — | 625 / 911 | n.r. | 539 / 1,196 |
| SB | 70 / 452 | n.r. | 136 / 1,036 | 79 / 292 | n.r. | 140 / — |
| SLT | 209 / 830 | n.r. | 134 / 1,224 | 212 / 607 | n.r. | 135 / 1,222 |
| **Proved** | 10 of 18 | 2 of 12 | 8 of 18 | 14 of 18 | 3 of 12 | 11 of 18 |
| Final proof starts | | 697–907 | 143–163 | | 718–887 | 146–577 |

The table answers three questions.

1. **Cut 1 against "Cut 2, from scratch": what happens to the method as it is?** This is the like-for-like
   comparison, and at Cut 2 the method almost stops working. All 12 RD entries end on a false counterexample; a
   few PC proofs finish close to the limit. The loop learns the handshake laws first (rounds 1–2), then the
   serial-shift law, and reaches the x0 data laws that RD needs only in rounds 5–8. Four rounds end where they
   begin, 700–900 s into the case, and M1 has learned no helper.
2. **"From scratch" against "contract given": is contract learning the bottleneck?** Yes. With the contract given,
   no false counterexample appears in any of the 18 cells, M1 reaches its helper rounds for the first time at this
   cut (29 local helpers proved, none refuted), and the counts rise from 2 and 3 of 12 to 8 and 11 of 18.
3. **Cut 1 against "contract given": with the contract no longer the problem, is the deeper cut a better model?**
   No, and this is the main point of the section. BC loses ANDI; M1 loses ADD PC, SRAI PC and SB PC. Where both
   cuts prove PC with the contract alone, Cut 2 is later by 250–600 s: SB 452 → 1,036 s, SLT 830 → 1,224 s, SRAI
   1,155 → 1,401 s; only JALR is equal (582 and 593 s). M1 still beats BC at Cut 2 (11 against 8), as in RQ1.

**Table 7. M3: the same fresh global helpers, final proof in three places** (RD / PC seconds, one draw; Cut 1
contract learned in the run, Cut 2 contract given)

| Case | Helpers proved | A helper names registers inside `rf_ram_if` | BH (full design) | M3 at Cut 1 | M3 at Cut 2 |
|---|---|---|---|---|---|
| ADD | 2 | no | — / — | — / — | — / — |
| XORI | 3 | yes | 519 / 938 | 505 / 755 | 511 / 1,275 |
| SRAI | 4 | yes | 574 / 1,364 | 198 / 607 | 572 / 1,672 |
| JALR | 4 | yes | — / 435 | — / 427 | — / 444 |
| BGE | 2 | no | — / — | — / — | — / — |
| SB | 4 | no | 68 / 525 | 68 / 528 | 68 / 531 |
| SLT | 4 | yes | 529 / 916 | 203 / 987 | 512 / 1,125 |
| SW | 0 | – | 68 / — | n.r. | n.r. |
| ANDI | 4 | not evaluated | 450 / 877 | n.r. | n.r. |

SW and ANDI have no cut-model final for tool reasons (see the note under Table 1).

- The three places prove the same properties in the seven complete cells.
- **Cut 2 is never earlier.** Its PC is later than Cut 1's in 5 of 5 cells (by 520, 1,065, 17, 3 and 138 s; clearly
  in two) and later than BH's in 5 of 5.
- The cells that lose most are those whose helpers name registers inside `rf_ram_if`. Such a helper keeps the
  cut-away logic in the proof. Five points; consistent with this explanation, not proof of it.

**Supporting experiments.**

**Table 8. Can the loop learn the Cut 2 contract at all?** (diagnostic, not scored: contract only, up to ten
rounds, 3,600 s)

| Case | Learning ended | Contract rounds | Time until complete (s) | Laws proved | RD | PC |
|---|---|---|---|---|---|---|
| ADD | complete | 5 | 1,305 | 13 | — | — |
| XORI | complete | 9 | 2,089 | 14 | — | — |
| SRAI | ten rounds used | 10 | not complete | 15 | false | proved |
| JALR | complete | 7 | 1,397 | 12 | — | proved |
| SW | complete | 5 | 994 | 8 | proved | — |
| BGE | complete | 8 | 1,539 | 10 | — | — |

The loop completes the contract in 5 of 6 cases, in 17–35 minutes; 27 of the 44 rounds re-learn the x0 data law in
a form that is true but too narrow.

**Table 8b. Is a learned set reusable on other instructions?** (no LLM; every law proved again on the target's
module side, then a 60 s run of the cut model: "clean" = no false counterexample on RD or PC)

| Source set | Laws | Re-proved on the 8 other instructions | Clean on the six learned instructions | Clean on ANDI / SB / SLT |
|---|---|---|---|---|
| ADD | 13 | all | 6 of 6 | 3 of 3 |
| XORI | 14 | all | 6 of 6 | 3 of 3 |
| BGE | 10 | all | 6 of 6 | 3 of 3 |
| JALR | 12 | all | 4 of 6 | 2 of 3 |
| SW | 8 | all | 4 of 6 | 2 of 3 |
| SRAI (not complete) | 15 | all | 0 of 6 | 1 of 3 |

All 576 re-proofs pass: a contract describes the boundary, not the instruction. Three sets are clean everywhere,
so the learning cost can be paid once per cut instead of once per instruction. "Contract given" in Tables 6 and 7
uses the BGE set (BGE itself uses the ADD set).

**What "contract given" does and does not guarantee.**

- Every law is proved on the module side in the cell itself (186 of 186 in Table 6), so each is sound and a proof
  on the cut model is a valid proof.
- "Complete" is observed, not proved: in these 18 cells the cut model returned no false counterexample for RD or
  PC. For a property that is still unproved at 1,800 s we know only that no counterexample was returned in that
  time.
- The source set was chosen after the 60 s screen of Table 8b, and not every learned set is sufficient (JALR's and
  SW's leave false counterexamples on three instructions).

**If the contract is not complete when the budget ends.** The proof can go back to the full design, where there
are no false counterexamples. Section 7.2 tests whether the learned contract helps there: it does not, so the
fallback is the full design with the helpers only, which is BH.

**How the from-scratch flow at Cut 2 was arrived at.** The numbers above are its final form. Two general changes
to what the LLM is shown were needed before the loop learned the handshake reliably: a report of the cycle and output
at which the false counterexample first departs from the real module, with the source of every module in the
proved scope; and not treating the memory's read data as a fixed input in that report. Across all forms, RD was
proved in none of 42 cells. Two attempts to make the x0 law general in one round (dropping guard terms; one added
paragraph in the request) were tested offline and not adopted. A hand-written four-law contract served only as a
reference that Cut 2 is workable when the contract is known.

**Conclusion.**

- The contract loop can learn a multi-cycle, multi-law contract, and the result is reusable across instructions.
  It cannot do so inside 1,800 s.
- Even with the contract given, the deeper cut proves less and is not faster. So the loss at Cut 2 is not only the
  cost of learning: the cut itself is a poor trade.
- A good cut removes a large module on whose behaviour the property barely depends. `rf_ram` is that case: 576
  words removed for one law. `rf_ram_if` is the opposite: 11 more registers removed, for about ten laws that
  nearly restate the module.
- M3 tolerates a hard contract better than M1, because its helpers do not depend on the contract (section 3.4).
- **Limits.** One draw per cell at Cut 2; "from scratch" covers six instructions. In "from scratch" BC proves ADD
  PC (1,517 s) and in "contract given" it does not: single runs close to the limit, not read as an effect.

---

## 6. RQ4. Do helpers learned on one instruction serve the others?

This question was not in the original plan. It came out of the BGE analysis of section 4.2: the two facts BGE needs
are not about branches.

**What is compared.** BH as in Table 1, where every instruction learns and uses only its own helpers, against BH
with the helpers of all instructions shared.

**Why it can work.** The nine instructions are checked on the same SERV design; they differ only in the checker
that is attached. A helper states a fact about CPU-internal state, so nothing ties it to the instruction whose CTI
led to it. We do not rely on that argument: every shared helper is proved again on the target instruction before
it is assumed, so each result is sound for that instruction.

**Setting.**

- **Whose helpers.** Global helpers from BH's learning (the run that BH and M3 share): learned from CTIs of the
  full design, one instruction at a time. M1's local helpers, learned on the cut model, are not included.
- **How they are combined.** The union of the helpers of the nine instructions, exact duplicates removed, with no
  selection: 23–30 helpers.
- **How the target is proved.** One new tool session per instruction on the full design, with no cut and no
  contract. The session first proves every pooled helper on this instruction (60 s limit each; a helper that
  failed would be dropped) and assumes the proved ones; then it proves RD and PC directly. There is no further
  helper round, no contract round and no LLM call.

```
per instruction (x 9):   full design -> CTI -> LLM candidates -> proved -> global helpers     (BH's learning)
                                                   |
                              union of the nine instructions' helpers ("pool")
                                                   |
per target instruction:  prove every pool helper again on this instruction -> assume it
                                                   |
                         full design + pool -> prove RD and PC          (BH's final proof; no cut, no contract)
```

### 6.1 The main comparison: BH alone against BH with a shared pool

**How time is counted.** As in Table 1: 1,800 s per instruction, learning included. The nine instructions learn in
parallel as usual. At second 600 of the case clock, every helper certified so far in any instruction goes into the
pool, and each instruction starts its pool session. A property that the instruction's own run proved by second 600
keeps its own time; any other property is credited at 600 s plus the seconds of the pool session.

This is a replay on three stored BH draws (draws 1, 2 and 3 of Table 1), not a running arm: no LLM is called, and
the pool is what the stored runs had certified by second 600 (30, 29 and 23 helpers). The reading was fixed before
the runs: "at least 2 more properties than BH alone in at least two of the three draws" means sharing proves more
in the same budget. We expected 16 of 18 in every draw (everything except BGE).

**Table 10. BH alone against BH with a shared pool** (seconds on the case clock, draws 1 / 2 / 3; "—" = not
proved; **bold** = proved only with the pool)

| Case | Prop. | BH alone (own helpers) | BH + shared pool |
|---|---|---|---|
| ADD | RD | 479 / 427 / — | 479 / 427 / **656** |
| ADD | PC | 1,675 / 1,549 / — | 672 / 665 / **656** |
| XORI | RD | — / 525 / 519 | **668** / 525 / 519 |
| XORI | PC | — / 1,499 / 938 | **668** / 665 / 655 |
| SRAI | RD | 557 / 579 / 574 | 557 / 579 / 574 |
| SRAI | PC | 1,353 / 1,368 / 1,364 | 689 / 685 / 669 |
| JALR | RD | — / — / — | **674 / 674 / 660** |
| JALR | PC | 438 / 518 / 435 | 438 / 518 / 435 |
| SW | RD | 68 / 68 / 68 | 68 / 68 / 68 |
| SW | PC | 481 / 619 / — | 481 / 697 / **705** |
| BGE | RD | — / — / — | — / — / — |
| BGE | PC | — / — / — | — / — / — |
| ANDI | RD | 448 / 507 / 450 | 448 / 507 / 450 |
| ANDI | PC | 889 / 940 / 877 | 667 / 665 / 655 |
| SB | RD | 67 / 72 / 68 | 67 / 72 / 68 |
| SB | PC | 487 / 258 / 525 | 487 / 258 / 525 |
| SLT | RD | 423 / 307 / 529 | 423 / 307 / 529 |
| SLT | PC | 848 / 773 / 916 | 668 / 666 / 658 |
| **Proved (of 18)** | | 13 / 15 / 12 | **16 / 16 / 16** |
| **Total time of the nine instructions (s)** | | 11,133 / 10,606 / 11,820 | **6,806 / 6,775 / 6,983** |

- **Result.** With the pool, 16 of 18 properties are proved in every draw, against 13, 15 and 12: +3, +1 and +4.
  By the reading fixed beforehand, sharing proved helpers across instructions proves more inside the same budget
  than learning per instruction. The expectation is met in all three draws, and no property is lost in any draw.
- **What is gained.** JALR RD in all three draws, which no timed run of any method proved (Table 1); XORI in
  draw 1; ADD and SW PC in draw 3. These are the properties a draw's own helpers never closed.
- **Times.** PC proofs that take 1,350–1,675 s with the instruction's own helpers (ADD, SRAI, XORI) end at
  655–690 s. One property is later with the pool: SW PC in draw 2, 697 s against 619 s; that is 78 s, below the
  250 s we read as a difference.
- **Cost of the sharing step.** All pool helpers were proved again on every target (none dropped in 54 sessions),
  at about 2 s each. The pool phase takes 48–66 s and most final proofs end 5–40 s after it.
- **BGE stays open in all three draws.** None of the 91 helpers of these draws states PC alignment (section 6.4).

**Is the comparison fair?** Two ways of counting, both in the table.

- **Per instruction** (each cell). No instruction uses more than its 1,800 s, and no LLM call is added. What can
  be objected is that an instruction benefits from the learning done in the other eight budgets.
- **For the whole benchmark** (last row). Each instruction is counted until both of its properties have a result
  or its budget is used up, and the nine are summed. This charges everybody's learning. Sharing still needs 36–41 %
  less time (about 6,800 s against 10,600–11,800 s) and proves 1–4 more properties. This row was computed
  from the table after the runs and was not a registered reading; it assumes an instruction stops its own run when
  its pool session takes over at second 600.

**An earlier meeting point is not safe** (second cut-off, 300 s, registered as counts only): 16 / 16 / 13 of 18.
In draw 3 the pool then holds only the 11 first-round helpers. JALR RD and SW PC stay open, and SRAI PC, which BH
alone proves at 1,364 s, is not proved by the pool session: one property lost, although the count is still above BH
alone (13 against 12). The likely cause is that this draw's second-round helpers (certified at 395–505 s) were not
yet in the pool; this was not tested. A running arm should therefore keep learning after it shares, or share more
than once.

**Limits.** A replay, not a running arm: the learning sessions were not stopped at 600 s, and the nine instructions
are assumed to learn in parallel and to meet at second 600, which a real arm would have to synchronise. The BH side
is the one stored run per draw; one measurement per session.

The next four subsections support this result: that the gain comes from other instructions' helpers (6.2), which
fact carries it (6.3), what BGE still needs (6.4), and what is left of the cut (6.5).

### 6.2 Is the gain from the other instructions' helpers?

The pool of Table 10 contains the target's own helpers. This experiment leaves them out, so that only transfer
is measured, and gives the proof a full limit with no learning time charged.

**Experiment** (no LLM; full design, no cut). The third BH draw of Table 1 (cap 2) certified 27 helpers over the nine
instructions (ADD 2, XORI 3, SRAI 4, JALR 4, SW 0, BGE 2, ANDI 4, SB 4, SLT 4); none is about PC alignment. For each
of the six instructions that have an open property, the pool is the 19–23 helpers of the **other eight**
instructions. Each pool helper is proved again on the target's design (60 s limit), then RD and PC are proved with
the pool assumed (1,800 s limit). The reading was fixed before the runs: nine properties are open in these six
instructions; that draw proved three of them with each instruction's own helpers.

**Table 11. Final proof with the pooled helpers of the other eight instructions** (seconds; **bold** = open
property; own = that BH draw on its case clock, learning included; pool = the proof alone)

| Target | Pool helpers re-proved | Own helpers, RD / PC | Pool, RD / PC |
|---|---|---|---|
| ADD | 21 of 21 | — / — | **8 / 8** |
| XORI | 21 of 21 | 519 / 938 | **7 / 7** |
| JALR | 20 of 20 | — / 435 | **11** / 11 |
| SW | 23 of 23 | 68 / — | 38 / **57** |
| ANDI | 19 of 19 | 450 / 877 | 7 / **7** |
| BGE | 21 of 21 | — / — | **— / —** |
| **Open properties proved (of 9)** | | **3** | **7** |

- **All 125 pool helpers were proved again on their targets**, the slowest in 2.2 s. A helper learned on one
  instruction is a fact about the design.
- **The pool proves 7 of the 9 open properties, in 7–57 s; the instruction's own helpers proved 3.** By the reading
  fixed beforehand, the helpers of an ordinary draw serve other instructions about as well as their own. We had
  expected the pool to be close to the own count; it is well above it.
- **Gains:** ADD RD and PC (which the draw did not prove at all), SW PC (it certified no SW helper), and JALR RD,
  again without any helper learned on JALR. **Losses:** none.
- **BGE stays open.** The pool has no alignment fact, and BGE needs it (section 6.4).
- **Why the pool beats the own set.** In 1,800 s an instruction certifies two to four helpers, driven by its own
  CTIs. The facts it still lacks are certified in the same draw by other instructions, whose CTIs happen to expose
  them. This is our interpretation; which pool members are necessary was not measured.
- **Limits.** One draw; the pool run has no learning time and a full limit, so only proved-or-not is compared here.
  Table 10 charges the learning time.

### 6.3 Which fact carries the transfer

**Experiment** (no LLM; full design; 300 s limit). Each of the two necessary BGE helpers alone, on the five
instructions with open properties other than BGE.

**Table 12. One helper alone** (RD / PC seconds; **bold** = open property; "—" = not proved in 300 s)

| Case | "Counter one-hot, idle during fetch" alone | "PC is word aligned" alone |
|---|---|---|
| ADD | **15 / 15** | **— / —** |
| XORI | **15 / 16** | **— / —** |
| JALR | **25** / 25 | **—** / — |
| SW | 11 / **—** | 37 / **—** |
| ANDI | 5 / **14** | — / **—** |
| **Open properties proved (of 7)** | **6** | **0** |
| BGE (section 4.2) | needs both | needs both |

- We had expected the alignment fact to carry the transfer. It is the reverse: **the counter fact alone proves six
  of the seven**, the alignment fact alone none. By the reading fixed beforehand this is "mixed": neither registered
  sentence applies.
- So ADD, XORI, ANDI PC and JALR RD were never short of a rare fact. They need a statement about the bit counter
  and the fetch handshake that the LLM proposes often, in one form or another, somewhere in every draw. Only BGE
  needs the alignment fact as well.

### 6.4 What BGE still needs: the helpers of the one successful BGE draw

No pool of an ordinary draw proves BGE, because none contains "the PC is word aligned" (section 4.2). One draw
does contain it: the successful BGE draw of Table 4. Its six helpers are a pool with that one more fact, so we
used them on the other eight instructions.

**Experiment** (no LLM, no learning; full design, no cut; 8 engine jobs). In each of the other eight instructions:

1. the six stored BGE helpers are proved again on that instruction's design, 60 s limit each;
2. RD and PC are proved with the re-proved helpers assumed, 900 s limit, once with the two necessary helpers
   ("pair") and once with all six.

The reading was fixed before the runs: seven properties are open in these eight instructions (unproved by the tool
alone in the main table); three or more of them proved means "helpers learned on one instruction transfer to
others", none means "the BGE helpers are specific to BGE".

**Step 1.** All six helpers were proved again in all eight instructions, 48 of 48, in 0.0–12.9 s each (about 18 s
for the six together).

**Table 13. Final proof on the full design with the BGE draw's helpers** (seconds; **bold** = open property, that
is, unproved by B0 in both draws or in one; "—" = not proved. The B0 and BH columns are Table 1: case-clock times of
draws 1 / 2 in 1,800 s, BH with the instruction's own helpers and its learning time included. The last two columns
are the proof alone, 900 s limit, one measurement.)

| Case | Prop. | B0 | BH, own helpers | BGE pair (2 helpers) | All six BGE helpers |
|---|---|---|---|---|---|
| ADD | **RD** | — / — | 479 / 427 | **26** | **12** |
| ADD | **PC** | — / — | 1,675 / 1,549 | **26** | **23** |
| XORI | **RD** | — / — | — / 525 | **25** | **11** |
| XORI | **PC** | — / — | — / 1,499 | **25** | **11** |
| JALR | **RD** | — / — | — / — | **16** | **14** |
| JALR | PC | 444 / 846 | 438 / 518 | 16 | 14 |
| SW | RD | 34 / 32 | 68 / 68 | 10 | 38 |
| SW | **PC** | — / — | 481 / 619 | **—** | **142** |
| ANDI | RD | 777 / 782 | 448 / 507 | 4 | 9 |
| ANDI | **PC** | — / 1,404 | 889 / 940 | **4** | **22** |
| SRAI | RD | 183 / 224 | 557 / 579 | 591 | 149 |
| SRAI | PC | 981 / 1,493 | 1,353 / 1,368 | 643 | 25 |
| SB | RD | 7 / 7 | 67 / 72 | 2 | 4 |
| SB | PC | 943 / 939 | 487 / 258 | 124 | 22 |
| SLT | RD | 44 / 47 | 423 / 307 | 32 | 17 |
| SLT | PC | 1,017 / 1,031 | 848 / 773 | 32 | 11 |
| **Open properties proved (of 7)** | | 0 / 1 | 4 / 6 | **6** | **7** |
| **All proved (of 16)** | | 9 / 10 | 13 / 15 | 15 | 16 |

- **Result: 7 of 7 open properties are proved**, six of them by the pair alone. By the reading fixed beforehand,
  helpers learned on one instruction transfer to others. We had expected one to four.
- **JALR RD is proved**, in 16 s; in time order this was the first run that proved it. No method proved it in any earlier run, including two draws
  whose four helper rounds were driven by JALR RD itself.
- **With BGE itself, the six helpers of one draw prove all 18 properties of the benchmark on the full design**, each
  in under 150 s; the best column of Table 1 proves 15. The pair proves 17 (SW PC needs one of the other four).
- **A second check on JALR.** Adding only "the PC is word aligned" to the seven helpers of each RD-driven JALR draw
  proves RD in one of the two (754 s; the other is still open at 900 s). The BGE pair alone does it in 16 s, so the
  alignment fact is not what JALR RD was missing (section 6.3).
- **What it would cost.** The BGE draw finished at 916 s on its case clock. Re-proving its six helpers takes about
  18 s per instruction and the eight finals above take 398 s together. That is about 1,450 s of proof work for all
  18 properties, against nine separate 1,800 s budgets. This is a sum of measured parts (session start-up not
  counted), not a timed run.
- **Limits.** One helper set, from the one successful draw of five, with the pair picked afterwards; one measurement
  per run; 900 s limit. Each set is sound in each instruction because it is proved there before it is assumed.

### 6.5 With strong helpers, does the cut still matter?

**Experiment** (no LLM). The two helper sets of section 6.4 (pair, all six) on the Cut 1 model with its contract, 900 s limit,
nine instructions, compared with the full-design times of Table 13 (BGE from section 4.2). The rule was fixed before
the runs: both sides under 60 s is "no practical difference"; otherwise "faster" means at most half the time and at
least 30 s less.

**Table 14. Later of RD and PC, cut model against full design** (18 pairs = 9 instructions × 2 helper sets)

| | Pairs |
|---|---|
| No practical difference (both under 60 s) | 12 |
| Cut faster | 4 (SRAI with either set: 30 vs 643 s and 23 vs 149 s; SW with six: 18 vs 142 s; SB with the pair: 7 vs 124 s) |
| Cut slower | 1 (ADD with the pair: 808 vs 26 s) |
| Proved only on the cut | 1 (SW PC with the pair: 12 s; open on the full design at 900 s) |

- All 36 properties are proved on the cut model. By the reading fixed beforehand (12 or more pairs without a
  practical difference): **with strong helpers the cut no longer matters for the final proof.**
- Where a difference remains it mostly favours the cut, and the cut closes the one property the pair leaves open
  on the full design. The single slow case (ADD with the pair) is one measurement in which the tool's own proof time
  for RD was 4 s; we did not repeat it.

### 6.6 Conclusion

- Proved helpers are facts about the design and can be reused on every instruction after a re-proof of a few
  seconds.
- Learning per instruction, as every arm of Table 1 does, is the main inefficiency of our flows: each instruction
  spends its budget rediscovering, or failing to discover, facts that another instruction certified in the same
  draw. With the learning time charged, a pool shared at second 600 gives 16 of 18 in each of three draws, against
  13, 15 and 12 for BH alone, with no property lost and 36–41 % less total time (Table 10).
- The gain is transfer, not the instruction's own helpers: with its own helpers left out, a pool still proves 7 of
  the 9 open properties (Table 11). One frequently proposed fact, about the bit counter and the fetch handshake,
  carries most of it (Table 12).
- BGE needs one further fact (the PC is word aligned) that an ordinary pool does not contain. With it, one helper
  set proves all 18 properties (Table 13). Why the LLM rarely proposes it, and what changes that, is discussed in
  section 7.4.
- With helpers this strong, the choice between the full design and the cut model stops mattering for most
  properties (Table 14, section 7.3).
- What was not built: a timed arm that shares helpers while it runs. The 16 of 18 comes from a replay.

---

## 7. Discussion

### 7.1 M1 vs M3: where helpers are learned

Both end on cut + contract + helpers; they differ in whether the helpers come from CTIs of the cut model or of the
full design. Proved counts are 14 / 14 / 14 vs 13 / 15 / 10 of 15. M1 is the steadier of the two: it proves ADD and XORI in all
three draws, where the global helpers of BH and M3 miss one of them in two draws. M3 gets SW PC when a SW helper is
learned, which M1 never does.

### 7.2 Carrying the contract back to the full design

![Figure 7. Cut model against full design with the contract kept.](figures/cmp-cut-vs-full-with-c.png)

*Figure 7. M3's final proof on the cut model, and the alternative on the full design with the contract kept as a proved fact.*

M1 and M3 share one weakness: with an incomplete contract the cut-side proof is stuck on false counterexamples. At
Cut 2 this is what makes the from-scratch flow fail inside 1,800 s. Contracts are proved on the module side with free
inputs, so every law, including each law of a partial set, is true on the real design and can be added to the full
design as a proved fact. The full design has no false counterexamples, so the contract need not be complete.

The open question was whether such laws help the full-design proof, the way a lemma would.

**Experiment** (no LLM, no learning). For the stored helper sets of Table 3b, the final proof was run on the full
design with the helpers plus the Cut 1 contract, and with the helpers plus the Cut 2 contract set, and compared with
the two stored repeats of "full design + helpers only".

**Table 9. PC final proof on the full design with a contract added**

| Added to "full design + H" | Sets | Faster than both repeats | Within | Slower than both | Not proved in the limit |
|---|---|---|---|---|---|
| Cut 1 contract (1 law) | 16 | 3 | 2 | 8 | 3 |
| Cut 2 contract set (about 10 laws) | 18 | 4 | 2 | 11 | 1 |

| Example (PC final, seconds) | Full + H | Full + H + Cut 1 C | Full + H + Cut 2 C | Cut 1 model + C + H |
|---|---|---|---|---|
| ADD, set 2 | 1,127 / 1,136 | 1,136 | 1,108 | 243 / 243 |
| XORI, set 4 | 440 / 445 | 1,007 | 1,000 | 433 / 826 |
| ANDI, set 1 | 446 / 446 | 493 | 1,022 | 222 / 222 |
| SLT, set 2 | 461 / 457 | 443 | 901 | 694 / 112 |

- **Result.** By the reading fixed before the runs (at most 4 sets faster means "no lemma effect"), the contract does
  not act as a lemma on the full design, at either boundary. It is more often slower, and a few proofs that
  "full design + H" completes are lost inside the same limit. Against the cut model it is slower in 12 of 13 (Cut 1
  contract) and 16 of 17 (Cut 2 set) decided comparisons.
- **Why.** On the full design the memory and the adapter are still in the model, so the tool can already derive what
  the contract says; assuming it adds constraints without removing any logic. The speed-up of Table 3b comes from
  removing the module, not from stating its contract.
- **What this means for the methods.**
  - The fallback is safe but should drop the contract: if the contract is still incomplete when its budget ends,
    prove on the full design with the helpers only. For M3 that fallback is exactly BH's final proof, so M3 never
    has to prove less than BH.
  - A partial contract at Cut 2 cannot be cashed in on the full design. A deep cut pays only if its contract can be
    completed inside the budget, which is the conclusion of RQ3 from another side.
- **What was and was not run.** The replays use complete contracts (the one Cut 1 law; the complete learned Cut 2
  set) together with stored helpers. A contract that is only partly learned is equally sound on the full design,
  because each law is proved by itself on the module side, but it was not tested separately; nor was the full
  design with a contract and no helpers, nor a timed cell that switches to the full design when its contract
  budget ends.
- **Load control.** The replays shared the hosts with timed cells, so "full design + H" was rerun afterwards, under
  the same conditions, for the four sets with the largest slow-downs. Three reruns reproduce the stored times
  (XORI set 4: 444 s against 440 / 445; ANDI sets 1 and 2: 454 and 441 s against 446 / 446 and 440 / 437), so those
  slow-downs come from the added contract. The fourth (SLT set 2) took 1,051 s against 461 / 457 without any
  contract; by the reading fixed beforehand that set is confounded and is not used.

### 7.3 Strong helpers and the role of the cut

Section 6 changes how the main table should be read. Every arm of Table 1 learns its helpers per instruction and
ends with two to four of them. With a strong helper set the full design needs no cut and no contract: a shared pool
proves 16 of 18 properties in each draw, and the six helpers of the successful BGE draw prove all 18, most in under
30 s.

- The differences between the columns of Table 1 are differences between methods **given the helpers one
  instruction can learn by itself in 1,800 s**. M1's and M3's gains over BC and BH are real under that condition
  (sections 3.1 and 3.3).
- The larger lever is the helper set. Sharing proved helpers across instructions is worth more than the cut, the
  contract or two more rounds, and costs about a minute of re-proving per instruction, as the contract does at
  Cut 2 (section 5). With the learning time charged, BH with a shared pool reaches 16 of 18 in all three draws
  (Table 10), against 14 / 14 / 14 for M1 and 13 / 15 / 12 for BH in Table 1. The 16 comes from a replay and
  the columns of Table 1 from timed runs, so it is not yet a like-for-like column.
- The cut and the helpers are not alternatives: the cut removes logic the property does not need, the helper states
  what the induction lacks. Measured on the same strong helper sets (Table 14), the cut makes no practical
  difference in 12 of 18 comparisons, is faster in 4, slower in 1, and proves one property the full design does not.
  With weak helpers the cut decides whether a proof finishes in the budget (Table 3b); with strong helpers both
  finish in seconds.
- For the method this suggests an order: share helpers first, cut where a proof is still slow.

### 7.4 Why the LLM so rarely proposes the fact BGE needs

Section 6 leaves one property pair open, BGE, for want of one fact. This subsection asks why that fact is rare
and whether a general change to the request makes it less rare.

**Analysis** (stored records only; no proof and no LLM call). For 50 helper rounds of the global flow (the third draw of Table 1, the
cap-4 draws, the extra BGE and JALR draws; 92 candidates) we read what the LLM was shown and what it answered.

**Table 15. The PC in the CTI shown to the LLM, and what was proposed**

| What the round showed | Rounds | A candidate about the PC's low bits |
|---|---|---|
| PC not available: not in the exported trace, so not an allowed name | 18 | 0 (could not be written) |
| PC shown and word aligned in this CTI | 19 | 0 |
| PC shown and **misaligned** in this CTI | 13 | **1** (the successful BGE draw, round 3) |

- **Cause 1: an RD-driven CTI says nothing about the PC register.** By default the tool saves only the part of the
  design that the driving property depends on, and the flow allows only names that appear in the saved trace. For
  every RD-driven round (ADD, XORI, ANDI, SLT, SRAI) the PC register is outside that part: the LLM could not name
  it. We then regenerated six of these CTIs with all 165 registers of the CPU exported (no LLM): the CTIs are
  unchanged on the signals they had, and the PC register reads as an aligned value in all six. So allowing the
  register is not enough by itself: a CTI for RD carries no evidence about it. The fact can only be learned from a
  PC-driven round.
- **Cause 2: the LLM blocks one anomaly per CTI.** In 12 of the 13 rounds with a visible misaligned PC, the same CTI
  also had another impossible value (a counter that is not one-hot, a fetch during execution, decode fields that
  disagree with the instruction). The LLM explained the violation through that one and proposed a helper for it. In
  one round it quoted the misaligned PC value in its reasoning and still did not state the fact. The format is not
  the obstacle: the PC was shown in full on every frame.
- **Why it worked once.** In the successful BGE draw, the four helpers of rounds 1 and 2 had already removed the
  other anomalies, so the round-3 CTI could fail only through the misaligned PC. The failed draws saw a misaligned
  PC only in round 2, next to another anomaly; their later CTIs had an aligned PC.
- **A general remedy, tested on the stored rounds** (26 LLM calls, no proof time). The 13 rounds with a visible
  misaligned PC were replayed twice: unchanged, and with one added instruction that names no signal: list every
  impossible-looking value in the CTI and propose one fact for each, up to four.

  | 13 rounds with a visible misaligned PC | Rounds with a helper about the PC's low bits |
  |---|---|
  | Stored run | 1 |
  | Replay, prompt unchanged | 1 (the same round) |
  | Replay, "one fact per anomaly" | 4 (the same round, one SB round, round 4 of both RD-driven JALR draws) |

  All of the proposed alignment helpers are proved by the tool in 3–14 s. By the reading fixed before the replay
  (6 or more of 13 = effective, 3 or fewer = not), 4 of 13 is **inconclusive**; we had expected 5–10. The unchanged
  replay hits the same single round as the stored run, so the original miss was not luck of the draw.
- **The same remedy in timed runs** (global flow on the full design, 1,800 s, up to four rounds, up to four
  candidates per round; seven fresh cells).

  | Cell | A helper about the PC's low bits is certified | RD / PC (s) | Reference without the change |
  |---|---|---|---|
  | BGE, draw A | yes, from round 1 | 584 / — | whole in 1 of 5 draws; |
  | BGE, draw B | no | — / — | such a helper in 1 of 5 |
  | BGE, draw C | yes, round 3 | 1,371 / 1,371 | |
  | JALR (RD-driven), draw A | yes, round 3 | — / 619 | RD in 0 of 2; no such helper |
  | JALR (RD-driven), draw B | no | — / 638 | |
  | SW (cost check) | yes, round 3 | 68 / 1,394 | 67 / 255 and 68 / 561 |
  | ADD (cost check) | no | 578 / 1,207 | 349 / 1,122 and 498 / 1,438 |

  By the readings fixed before the runs: BGE is whole in 1 of 3 draws, "the same rate as without the change; no
  evidence of a gain"; for JALR "the fact is found but is not sufficient inside the budget"; no property is lost on
  SW and ADD, but SW PC is about 800 s later.
  The instruction does change what is learned: the alignment fact is certified in 4 of 7 cells (1 of 13 without
  it), also on SW and JALR, and 71 of 76 candidates were certified. It does not change what is proved in 1,800 s.
  With four candidates a round takes 230–700 s and three rounds end at 900–1,200 s, but time is not the main
  reason: rerun without the learning clock (their own helpers, 900 s, no LLM), none of the four cells that failed
  proves its open property, including the two that hold the alignment fact. Each instruction's set still lacks
  something that another instruction's set has (Table 16).

**Table 16. The helpers of those seven timed cells, used across instructions** (no LLM; full design; 900 s limit;
seconds for RD / PC; **bold** = open property)

| Helpers assumed | Result |
|---|---|
| A failed cell's own 9–12 helpers (BGE draws A and B, JALR draws A and B) | open property proved in **0 of 4** |
| Pool of the cells of the *other* instructions (36–61 helpers, all re-proved on the target in 100–140 s) | **9 of 9 open properties**: ADD **4 / 3**, XORI **7 / 6**, SW 46 / **48**, JALR **15** / 15, ANDI 7 / **6**, BGE **14 / 14** |
| The ordinary pool of section 6.2 for BGE (21 helpers; BGE open) + one alignment helper learned on JALR | BGE **12 / 12** |
| The same + one alignment helper learned on SW | BGE **12 / 12** |

By the readings fixed beforehand: the helper sets of single cells "are not sufficient even without the learning
clock" (we had expected the two with the alignment fact to succeed); "sharing helpers learned with one fact per
anomaly closes every open property of the benchmark"; and "an alignment fact learned on another instruction closes
BGE when added to the pool of an ordinary draw". The pool here comes from seven cells of four instructions and has
no time accounting; only proved-or-not is read.

- Cause 1 points to a second change, taking CTIs from both properties and not only from the driving one. Not tested.
- **Limits.** Global flow only (the M1 rounds on the cut model and the first two draws were not read); "PC not
  available" was verified in the tool's files for one round and read from the prompt for the others.

---

## 8. Limitations

- One design, one LLM, three draws per cell in the main table (one at Cut 2), one boundary with full-case gains.
- B0 is sensitive to tool scheduling: with a different time-slice setting it proves XORI alone in about
  1,000–1,200 s. ADD stays beyond 1,800 s under every B0 setting tried, so ADD is the main example of "proves what the
  tool alone cannot".
- JALR RD is not proved by any method end to end, including two draws with a helper-round cap of 4 whose learning
  was driven by RD. BGE is proved only with a cap of 4, in one of five draws (section 4.2). JALR RD is proved in
  seconds with helpers learned on other instructions, and BGE with one more fact (section 6), so both are limits of
  per-instruction learning and of what the LLM proposed, not of the model checker.
- The cross-instruction results of section 6 are replays on stored helpers (three ordinary draws, one lucky draw,
  seven timed cells with the changed request), one measurement per run. Only Table 10 charges the learning time,
  and it assumes that the nine instructions learn in parallel and meet at second 600. Only global helpers were
  shared; M1's local helpers were not tried. A timed arm that shares helpers while it runs was not built.
- The helper-round cap of 4 (section 4) was run on four instructions, with draws separate from the cap-2 draws.
- "One fact per anomaly" (section 7.4) was tried in seven timed cells of four instructions; by our own reading it
  shows no gain inside one instruction's budget.
- M2's inner route ran end to end in one replay and one fresh run (SW, section 3.2).
- The Cut 2 columns of Table 6 and all of Table 7 have one draw per cell.

## 9. Take-aways

1. A learned contract plus CTI-guided helpers on the cut model (M1) proves two full instructions that the tool alone
   does not prove in the same budget, in all three draws. The contract alone does not.
2. Decomposing only when a helper is hard to prove (M2) never differs from helpers alone in practice.
3. With identical helpers, the final proof on the cut model is faster than on the full design in 15 of 18 controlled
   comparisons and never consistently slower (M3).
4. More helper rounds can find the missing fact: with a cap of 4, BGE is proved whole for the first time (BH and M3,
   one of five draws). The price is final-proof time: a run that takes a third or fourth round starts its final
   proof at 849–1,118 s instead of 410–641 s. Because a round is taken only while the property is still open, the
   higher cap costs little where it is not needed.
5. Helpers are facts about the design, not about one instruction. Re-proved in seconds on another instruction, the
   pooled helpers of one ordinary draw prove 7 of the 9 properties no baseline proves, including JALR RD, which no
   method proved in a timed run; the instruction's own helpers prove 3. With the learning time charged, a pool
   shared at second 600 gives 16 of 18 in each of three draws (BH alone: 13, 15, 12), with nothing lost and 36–41 %
   less total time. Learning per instruction is the main inefficiency of all our flows; proved helpers should be
   shared.
6. BGE needs one more fact (the PC is word aligned), proposed by the LLM in 1 of 50 rounds. Asking for one fact per
   anomaly makes the LLM find it in 4 of 7 timed runs, but no single instruction's helper set proves BGE or JALR RD
   even then; the same helpers pooled across instructions prove all nine open properties in under a minute each.
7. With strong helpers the cut makes no practical difference in 12 of 18 comparisons; it matters when helpers are
   weak.
8. The contract loop can learn a multi-cycle, multi-law contract and the result is reusable, but the cut is only
   worth it where the property depends on little of the removed module.
