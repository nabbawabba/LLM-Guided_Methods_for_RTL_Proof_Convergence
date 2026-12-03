# Related Work Notes

## CIll (Su et al., arXiv:2602.23389) ≈ our "Helper alone"

- Alternates BMC correctness checks and inductiveness checks on LLM-written helpers.
  When induction fails, the CTI goes to the LLM, which proposes helpers that rule it out.
- Effectiveness check: one k-step SAT query confirms the stored CTI no longer violates
  the helper set. This is where Loop 2's filter comes from.
- The LLM queries the CTI through tools (regex signal search, stepwise values) instead
  of receiving the full trace. Lifting with UNSAT cores shrinks the trace. k = 3.
- Rules for the LLM: no edits outside designated regions, no new `assume`s, no changes
  to design or original assertions. Our harness should enforce the same.
- Setup: ChatGPT-5.2, built into rIC3; RISCV-Formal checks (nerv, serv, picorv32); the
  76 instances the baselines leave unsolved.
- Engine time is only ~15–55% of runtime → report wall-clock including the LLM.
- Failures: SERV (counterexamples ~100 cycles long make BMC checks weak) and bit-level
  32-bit multiplication.
- Gaps we can fill: no ablation study, no run-to-run variance.

## SLED-IFV (Dai et al., arXiv:2609.25637) ≈ our "Decomposition alone"

- Information-flow properties via self-composition (two copies of the design).
- **F (functional simplification):** replace a hard module M with an over-approximate
  summary M#. Ob1: M satisfies the summary. Ob2: the property holds with M# in place.
  = our contract proved on the driver + target proved assuming it.
- **R (relational strengthening):** an invariant relating the two copies, proved
  together with the property. = our helper.
- **F+R:** on mini_cipher, only F+R proves within 12 h (13.0 s); F alone and R alone
  time out. Supports our combined configurations.
- Borrow: negative controls (false-law canary, deliberately leaky design must fail);
  typed failure categories; ablation tables of the form "component on/off → correct
  decisions out of N".
- Caveats: ABC backend, LLM latency excluded from speedups, decomposition one level deep.

## ContrArc (Xiao et al., DATE 2024)

- CPS architecture exploration: MILP proposes a candidate, contracts check it, failures
  add constraints. Same counterexample-guided shape as our loops.
- One failure prunes all isomorphic embeddings → idea: generalize a helper/contract
  found on one lane of a symmetric design to all lanes.
- Ablation "isomorphism only / decomposition only / complete" mirrors our
  configuration table (complete ≈ 28× faster than decomposition only).
- Check the satisfaction definition in the PDF: should be [[M]] ⊆ G ∪ ¬A.

## Benveniste et al., Contracts for System Design (2018)

Read selectively: Ch. 2 (vocabulary), Ch. 5 (A/G contracts: saturation, composition,
refinement), Ch. 6 (synchronous Moore interfaces: why feedback between registered
modules is not circular), Ch. 7 (rely/guarantee). Skip Ch. 9–11.

## To add

- Bradley, "SAT-Based Model Checking without Unrolling" (IC3/PDR), 2011
- "Large Lemma Miners" (arXiv:2511.02521): LLM-written induction lemmas for SystemVerilog
- A reference for the circular assume-guarantee rule we use
