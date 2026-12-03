# Project Proposal: Evaluating LLM-Guided Methods for RTL Proof Convergence

Members: Aparna Bhaskar & Jennifer Ren

## 1. Goals

Gain experience with Jasper proof engines, induction traces, and assume-guarantee
reasoning. Evaluate whether LLM-generated helper invariants and module contracts
improve RTL proof convergence, whether that be individually or in combination.

## 2. Proposed Approach

**Setting.** The design is a set of modules connected by wires, and the property P
is written on one of them. We call that module the *target* and the modules that
drive its inputs its *drivers*. For concreteness we write a for the target and b, c
for its drivers. The roles are relative: when a contract is later proved on b, b
becomes the target. The *full design* contains all modules. *Isolated m* is module m
alone, with the wires from its drivers left as free inputs.

```
   full design                    isolated a

 b ──► ┌───┐               free ──► ┌───┐
       │ a │ ── P                   │ a │ ── P
 c ──► └───┘               free ──► └───┘
```

A *helper* is an invariant over registers. A *contract* is a property over a
module's interface signals. A *CTI* is a state, usually unreachable, that satisfies
the property but leads to a violation one cycle later.

**Common proof target.** Both loops search for the same assume-guarantee proof:
(1) the isolated target, assuming contracts on its inputs, satisfies P together with
its helpers; (2) each contract is proved on the driver that produces those inputs.
An LLM proposes every helper and contract, Jasper checks each one, and P is reported
proved only when every contract it relies on is proved. Mutually dependent contracts
are handled with a standard circular assume-guarantee rule.
*(TODO: name the rule — induction over time, assuming the other module's contract up
to cycle t−1 — and state where it fails: combinational paths between modules.)*

### Loop 1: decompose-first

**Core idea.** Run CEGAR over the module hierarchy, and inside each isolated module
let the failed proof decide what the LLM writes: a counterexample asks for a
contract, a CTI asks for a helper.

```
Loop1(m, Q):                          # prove Q on isolated m; top-level call is Loop1(target, P)
  repeat:
    r ← Jasper(m, assert Q, assume the contracts on m's inputs)

    proved            → return        # final once those contracts are proved

    counterexample t  → replay the inputs of t on the full design (bounded)
        feasible      → the violated formula is false in the real design:
                        report a bug if it is P, otherwise discard it
        infeasible    → C ← LLM writes a contract on a driver of m that excludes t
                        assume C on m;  Loop1(driver, C)      # the driver is now the target

    CTI               → H ← LLM writes a helper over m's registers
                        Q ← Q ∧ H
```

A helper that fails on isolated m with an infeasible counterexample is kept. It
holds in the full design and was only missing a contract.

### Loop 2: invariant-first

**Core idea.** Find the invariant on the full design first, where the LLM sees all
modules at once, and then decompose the invariant instead of the design: split it
into per-module helpers and contracts, and prove those on isolated modules.

```
Loop2(P):
  repeat:
    if the isolated target proves P with its helpers, assuming the proved contracts → return proved

    cti ← one induction query on the full design          # bounded
    H   ← LLM writes a helper over any registers, guided by cti
          keep H only if BMC finds no counterexample and H excludes cti

    for each piece (m, F) in Split(H):                    # by the signals F mentions
        prove F on isolated m                             # unbounded
```

**Split** works by signals. With target a and driver b as the example: parts over
a's registers go to a as helpers. Parts over b's registers become local invariants
of b, and their consequences on b's outputs serve as contracts. Relations across
modules are restated over interface signals. The full design is used only for
bounded queries, so every unbounded proof runs on an isolated module.

### Choosing between helper and contract

Neither loop decides by whether a CTI mentions module inputs. The decision follows
from a check: trace replay in Loop 1, and the signals of an already filtered helper
in Loop 2. A wrong LLM guess therefore costs iterations but never soundness.
(Whether the simple "mentions inputs" heuristic would have agreed is measured as
RQ3 in `experiments.md`.)

### Configurations to compare

| Configuration | Evidence comes from | Unbounded proofs run on | LLM writes |
|---|---|---|---|
| Monolithic | none | full design | nothing |
| Helper alone | CTIs of the full design | full design | helpers |
| Decomposition alone | counterexamples of isolated modules | isolated modules | contracts |
| Decompose-first (Loop 1) | counterexamples and CTIs of isolated modules | isolated modules | contracts and helpers |
| Invariant-first (Loop 2) | CTIs of the full design | isolated modules | helpers, then split into contracts |

All configurations receive the same time and token budget. We report properties
proved, runtime, and LLM cost.

## 3. Resources / Literature Survey

1. Benveniste, Albert, et al. "Contracts for System Design." *Foundations and Trends
   in Electronic Design Automation* 12.2-3 (2018).
2. Xiao, Yifeng, et al. "Efficient Exploration of Cyber-Physical System Architectures
   Using Contracts and Subgraph Isomorphism." DATE 2024.
3. Su, Yuheng, et al. "CIll: CTI-Guided Invariant Generation via LLMs for Model
   Checking." arXiv:2602.23389 (2026).
4. Dai, Liangtao, et al. "SLED-IFV: Solver-Validated LLM-Guided Decomposition for
   Scalable Hardware Information-Flow Verification." arXiv:2609.25637 (2026).

## 4. Tentative Schedule

- **Week 1:** Meet with Yifeng to refine scope, select benchmarks, and learn the
  necessary Jasper commands. Run the initial proofs and record baseline results.
- **Week 2:** Develop the LLM prompts for helper and contract generation. Evaluate the
  approaches separately.
- **Week 3:** Integrate the approaches and compare the five configurations under the
  fixed budget.
- **Week 4:** Analyze results, failure cases, and limitations. Write the final report
  and presentation, and present.
