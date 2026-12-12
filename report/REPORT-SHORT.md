# LLM-learned contracts and CTI-guided helpers for modular formal verification

> Note: the numbers below come from runs in which four steps of the global helper loop (`p0`, `sst`, `gate`, `retry`) used 2 engine jobs, while helper proofs and finals used 8.
> The rerun with 8 engine jobs in every step is in [all8-rerun-2026-12-07/REPORT.md](all8-rerun-2026-12-07/REPORT.md).

Short version for presenting. Last updated December 3, 2026, 11:19 PST. No result is pending. Full version with
all tables and limits: [REPORT.md](REPORT.md). Each research question states what is compared and why, then shows
one table shaped like the main table.

---

## 1. Three methods

![Three methods](figures/fig02-methods.png)

| | Helpers learned on | Final proof on |
|---|---|---|
| **M1** decompose outside, CTI→helper inside | the cut model | the cut model |
| **M2** CTI→helper outside, decompose inside | the full design | the full design |
| **M3** helpers and contract in parallel | the full design | the cut model |

Baselines: B0 (tool alone), BC (cut + contract), BH (helpers only). Every LLM output is proved before use.

## 2. Benchmark: SERV, and where we cut

![Modules and cuts](figures/fig01-modules-and-cuts.png)

9 instructions × (RD, PC) = 18 properties. Jasper, 1,800 s per instruction including all learning. Three draws.

---

## 3. RQ1: what does each method add over the baseline that differs by one thing?

| Properties proved (of 18), draws 1 / 2 / 3 | B0 | BC | M1 | BH (= M2) | M3 |
|---|---|---|---|---|---|
| | 9 / 10 / 9 | 10 / 10 / 9 | 14 / 14 / 14 | 13 / 15 / 12 | 13 / 15 / 10 of 15 |

M3's third draw has two cells without a result for tool reasons (SW learned no helper; ANDI's final was refused by
a host load guard), so it is out of 15. Per-instruction times: Table 1 of the full version.

### M1 vs BC (same cut, same contract; only helpers differ)

![BC vs M1](figures/cmp-bc-vs-m1.png)

- BC 9–10 → M1 14 in all three draws: ADD and XORI, which the tool alone never proves.
- The contract removes false counterexamples; helpers supply missing CPU-state facts.

### M2 vs BH (only "cut when a helper is stuck" differs)

![BH vs M2](figures/cmp-bh-vs-m2.png)

- 166 of 170 helpers prove directly on the full design (median 6.3 s). The cut step triggers in 1 of 47 runs.
- M2 = BH.

### M3 vs BH (same helpers; only the place of the final proof differs)

![BH vs M3](figures/cmp-bh-vs-m3.png)

End to end they prove the same properties. To rule out luck, the helpers are fixed: `add-2` is the helper set that
ADD's learning run produced in draw 2; its two stored final proofs (BH's place, M3's place) are each measured
twice (timed run / rerun, no LLM).

| PC final proof, seconds (first / rerun) | Full design + H (BH) | Cut model + C + H (M3) |
|---|---|---|
| add-1 | 1,204 / 1,148 | 850 / 773 |
| add-2 | 1,127 / 1,136 | 243 / 243 |
| andi-1 | 446 / 446 | 222 / 222 |
| srai-2 | 937 / 833 | 211 / 663 |
| slt-2 | 461 / 457 | 694 / 112 |
| **All 18 sets proved in both places** | | **cut faster both times 15, mixed 3, full design faster both times 0** |

- The cut makes the final proof faster with the same helpers; it never changes what is proved.

**M3 proves on an abstract model. What about false counterexamples?**

- A proof on the cut model is valid on the real design; a counterexample may be false.
- Each false counterexample triggers one contract round. At Cut 1 one law is enough (81–220 s); no M3 final ended
  on a false counterexample.
- If a contract is not complete in time, M3 falls back to the full design with the same helpers, which is BH. M1
  has no such fallback: its helpers are learned on the cut model.

---

## 4. RQ2: do more helper rounds help in the same budget?

**Compared:** the same method and budget; the cap on helper rounds is 2 or 4. A further round is taken only while
the property is still unproved.
**Shown:** a later round can supply the missing fact; its price is that the final proof starts later.
**Where:** the four instructions that still had an unproved property at cap 2.

Each cell: draw 1 / draw 2 (the two caps are separate runs). **Bold** = a run that took a third or fourth round,
and what it changed. M3 shares BH's learning.

| Case | Row | M1, cap 2 | M1, cap 4 | BH, cap 2 | BH, cap 4 | M3, cap 2 | M3, cap 4 |
|---|---|---|---|---|---|---|---|
| ADD | RD (s) | 605 / 621 | 885 / 628 | 479 / 427 | 349 / 498 | 508 / 429 | 349 / 517 |
| | PC (s) | 876 / 903 | **1,420** / 913 | 1,675 / 1,549 | 1,122 / 1,438 | 1,352 / 671 | 1,134 / 736 |
| | Rounds | 2 / 2 | **3** / 2 | 2 / 2 | 1 / 2 | | |
| | Final proof starts (s) | 624 / 641 | **917** / 647 | 459 / 410 | 361 / 509 | | |
| XORI | RD | 617 / 1,146 | 609 / 627 | — / 525 | 443 / 286 | — / 528 | 466 / 286 |
| | PC | 1,080 / 1,752 | 1,204 / 1,249 | — / 1,499 | 902 / 899 | — / 1,338 | 1,126 / 545 |
| | Rounds | 2 / 2 | 2 / 2 | 2 / 2 | 2 / 1 | | |
| | Final proof starts | 636 / 623 | 631 / 644 | 423 / 504 | 454 / 291 | | |
| SW | RD | 158 / 155 | 163 / 159 | 68 / 68 | 67 / 68 | 68 / 68 | 67 / 68 |
| | PC | — / — | **894** / — | 481 / 619 | 255 / 561 | 514 / 624 | 255 / — (tool gap) |
| | Rounds | 2 / 2 | **3 / 4** | 2 / 2 | 1 / 1 | | |
| | Final proof starts | 583 / 583 | in learning / **1,118** | 434 / 598 | 262 / 518 | | |
| BGE | RD | — / — | — / **1,016** | — / — | — / **916** | — / — | — / **980** |
| | PC | — / — | — / — | — / — | — / **916** | — / — | — / **980** |
| | Rounds | 2 / 2 | **4 / 4** | 2 / 2 | **4 / 3** | | |
| | Final proof starts | 528 / 572 | **1,020 / 1,064** | 420 / 490 | **849** / in learning | | |
| **Proved (of 8)** | | 5 / 5 | 6 / 6 | 4 / 6 | 6 / 8 | 4 / 6 | 6 / 7 |

- **Gain** (bold runs only): SW PC and BGE RD for M1; all of BGE for BH and M3, the first time any method proves
  BGE. Over five draws BGE is proved once.
- **Price:** a run with a third or fourth round starts its final proof at 849–1,118 s, against 410–641 s. M1's ADD
  draw 1: PC at 1,420 s instead of about 900 s. M1's SW draw 2: four rounds, eight helpers, PC still open.
- Runs that took one or two rounds (BH on ADD, XORI, SW) say nothing about the cap: their differences are helper
  quality between draws.
- More helpers is not better helpers. The four failed BGE draws lacked one fact ("the PC is word aligned"); adding
  it (no LLM) proves BGE in 14–37 s, 4 of 4. The bottleneck is which helper the LLM proposes.
- JALR RD stays open even with four rounds driven by RD; M3's JALR PC then comes at 1,307–1,505 s instead of
  about 430–500 s.
- Limits: four instructions only; cap 2 and cap 4 are different draws.

---

## 5. RQ3: how much does the choice of cut matter?

![Cut 1 vs Cut 2](figures/cmp-cut1-vs-cut2.png)

**Compared:** the same methods and budget, cut at `rf_ram` (Cut 1) or at `rf_ram_if` (Cut 2).
**Why:** Cut 2 removes 11 more registers but needs a much harder contract (handshake timing and data rules, about
ten laws, against one law).

| Condition | Contract | Time spent on it | Then |
|---|---|---|---|
| Cut 1 (main table) | learned in the run | 1 round, 81–220 s | prove (M1: helpers first) |
| Cut 2, from scratch | learned in the run, 4 rounds | 700–900 s, not complete | false counterexamples remain |
| Cut 2, contract given | learned earlier on another instruction, re-proved here | about 70 s (learning not charged) | as at Cut 1 |

RD / PC seconds. "false" = rounds ran out with a false counterexample still present. Cut 1 is draw 1; Cut 2 has
one draw.

| Case | BC, Cut 1 | BC, Cut 2 from scratch | BC, Cut 2 given | M1, Cut 1 | M1, Cut 2 from scratch | M1, Cut 2 given |
|---|---|---|---|---|---|---|
| ADD | — / — | false / 1,517 | — / — | 605 / 876 | false / 1,718 | 554 / — |
| XORI | — / — | false / false | — / — | 617 / 1,080 | false / 1,518 | 516 / 1,266 |
| SRAI | 211 / 1,155 | false / 1,611 | 242 / 1,401 | 192 / 1,180 | false / 1,609 | 1,115 / — |
| JALR | — / 582 | false / false | — / 593 | — / 546 | false / false | — / 329 |
| SW | 145 / — | false / false | 134 / — | 158 / — | false / false | 140 / — |
| BGE | — / — | false / false | — / — | — / — | false / false | — / — |
| ANDI | 908 / 1,744 | not run | — / — | 625 / 911 | not run | 539 / 1,196 |
| SB | 70 / 452 | not run | 136 / 1,036 | 79 / 292 | not run | 140 / — |
| SLT | 209 / 830 | not run | 134 / 1,224 | 212 / 607 | not run | 135 / 1,222 |
| **Proved** | 10 of 18 | 2 of 12 | 8 of 18 | 14 of 18 | 3 of 12 | 11 of 18 |

1. **Cut 1 vs from scratch:** the method as it is almost stops working. Every RD ends on a false counterexample;
   M1 never reaches its helper rounds.
2. **From scratch vs given:** contract learning is the bottleneck. With the contract given no false counterexample
   appears in 18 cells and M1 learns helpers again.
3. **Cut 1 vs given:** even with the contract for free, the deeper cut proves less (8 and 11 against 10 and 14)
   and its PC is 250–600 s later (SB 452 → 1,036; SLT 830 → 1,224).

| M3, same helpers, final proof in three places (RD / PC s) | BH (full design) | M3 at Cut 1 | M3 at Cut 2 (given) |
|---|---|---|---|
| XORI | 519 / 938 | 505 / 755 | 511 / 1,275 |
| SRAI | 574 / 1,364 | 198 / 607 | 572 / 1,672 |
| JALR | — / 435 | — / 427 | — / 444 |
| SB | 68 / 525 | 68 / 528 | 68 / 531 |
| SLT | 529 / 916 | 203 / 987 | 512 / 1,125 |

- Same properties in all three places; Cut 2 is never earlier.
- The harder contract can be learned (5 of 6 instructions, 17–35 minutes, not inside 1,800 s) and reused on other
  instructions (576 of 576 re-proofs pass).
- "Given" means every law is proved again in the cell and no false counterexample was returned in the run; it is
  observed, not a guarantee for properties that stay unproved.
- **A good cut removes a large module the property barely depends on.**

---

## 6. RQ4 (new): do helpers learned on one instruction serve the others?

**Compared:** BH as in the main table (each instruction learns and uses its own helpers) against BH with the
helpers of all nine instructions shared.
**Why it can work:** the nine instructions are checked on the same design; a helper is a fact about CPU state.

- **Whose helpers:** the global helpers of BH's learning (shared with M3), from all nine instructions, pooled
  without selection (23–30 helpers).
- **How the target is proved:** one new tool session per instruction on the full design, no cut, no contract. It
  proves every pooled helper again on this instruction (about 2 s each, none failed), assumes them, then proves RD
  and PC directly. No further helper or contract round, no LLM.
- **Time:** as in the main table, 1,800 s per instruction including learning. The nine learn in parallel and share
  at second 600. A property proved by then keeps its own time; otherwise 600 s + the pool session.

Seconds on the case clock, draws 1 / 2 / 3. **Bold** = proved only with the pool. The seven properties not listed
have the same times in both columns (BGE RD and PC are unproved in both).

| Case | Prop. | BH alone (own helpers) | BH + shared pool |
|---|---|---|---|
| ADD | RD | 479 / 427 / — | 479 / 427 / **656** |
| ADD | PC | 1,675 / 1,549 / — | 672 / 665 / **656** |
| XORI | RD | — / 525 / 519 | **668** / 525 / 519 |
| XORI | PC | — / 1,499 / 938 | **668** / 665 / 655 |
| SRAI | PC | 1,353 / 1,368 / 1,364 | 689 / 685 / 669 |
| JALR | RD | — / — / — | **674 / 674 / 660** |
| SW | PC | 481 / 619 / — | 481 / 697 / **705** |
| ANDI | PC | 889 / 940 / 877 | 667 / 665 / 655 |
| SLT | PC | 848 / 773 / 916 | 668 / 666 / 658 |
| **Proved (of 18)** | | 13 / 15 / 12 | **16 / 16 / 16** |
| **Total time of the nine instructions (s)** | | 11,133 / 10,606 / 11,820 | **6,806 / 6,775 / 6,983** |

- **16 of 18 in every draw, nothing lost.** JALR RD, which no timed run of any method proved, is proved in all
  three draws.
- **Fair two ways:** per instruction nobody exceeds 1,800 s and no LLM call is added; summed over the benchmark,
  which charges everybody's learning, sharing needs 36–41 % less time.
- A replay on stored runs, not yet a running arm. Sharing at 300 s is too early for one draw (16 / 16 / 13).

Supporting experiments (no LLM):

- **It is transfer:** with the target's own helpers left out, the pool still proves 7 of 9 open properties
  (own helpers: 3).
- **One fact carries most of it:** "bit counter one-hot, idle during fetch" alone proves 6 of 7.
- **BGE needs one more fact,** "the PC is word aligned". The six helpers of the one successful BGE draw prove all
  18 properties.
- **With strong helpers the cut rarely matters:** cut model vs full design, 18 comparisons: no practical
  difference 12, cut faster 4, slower 1, proved only on the cut 1.

---

## 7. Discussion

**M1 vs M3.** Helpers learned on the cut or on the full design: M1 is steadier (14 / 14 / 14 vs 13 / 15 / 10 of 15).
M3 tolerates a hard contract better, because its helpers do not depend on it.

**Carrying the contract back to the full design.**

![Cut vs full with C](figures/cmp-cut-vs-full-with-c.png)

Every learned law is true on the real design, so a contract can be used there with no false counterexamples. Does
it help the proof?

| PC final on the full design, contract added to the helpers | Sets | Faster | Same | Slower | Lost |
|---|---|---|---|---|---|
| Cut 1 contract | 16 | 3 | 2 | 8 | 3 |
| Cut 2 contract set | 18 | 4 | 2 | 11 | 1 |

- No. The gain of the cut comes from removing the module, not from stating its contract.
- So when a contract is not complete in time, fall back to the full design with helpers only, which is BH.

**Strong helpers and the cut.** The main table compares methods given what one instruction can learn by itself.
The larger lever is the helper set: share proved helpers first, cut where a proof is still slow.

**Why the LLM rarely proposes the fact BGE needs** (50 stored rounds). RD-driven CTIs carry nothing about the PC;
in 12 of 13 rounds that showed a misaligned PC, the LLM fixed another anomaly of the same CTI. Asking for "one fact
per anomaly" raises it from 1 to 4 of 13 rounds, and to 4 of 7 timed runs, but proves nothing more inside one
instruction's budget (BGE whole in 1 of 3). The same helpers pooled across instructions prove all 9 open
properties: the missing piece is the sharing step, not a better prompt for one instruction.

## 8. Take-aways

1. Contract + CTI-guided helpers on the cut (M1) proves what the tool alone cannot (ADD, XORI), in all three draws.
2. Cutting to prove helpers (M2) is never needed here.
3. Cutting for the final proof (M3) is faster with the same helpers, and M3 can always fall back to BH.
4. More helper rounds can find the missing fact (BGE, first time), at the price of final-proof time.
5. The cut must remove much and require little; a harder contract can be learned and reused but does not pay.
6. Helpers are design facts. Shared across instructions inside the same budget: 16 of 18 in all three draws
   (BH alone 13 / 15 / 12), with 36–41 % less total time. Share helpers instead of learning per instruction.
