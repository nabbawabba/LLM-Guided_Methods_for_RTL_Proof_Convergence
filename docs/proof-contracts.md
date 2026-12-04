# Proof contracts and trust boundaries

## Evidence identity

Bind every accepted result to its source/support hashes, model/top, original target, clock/sampling, initialization/reset, environment, Jasper version, run identity and dependency set. Recheck prepared inputs and active proof support around native execution. Keep source frozen while a job is active. A certificate for one context is not transferable merely because signal names or formulas look similar.

Only ordinary initialized, unbounded native proof can independently establish a candidate. Bounded passes, SST diagnostics, missing/duplicate target events, tool errors, watchdog termination, source changes or malformed artifacts do not establish proof. Original initialized CEX requires consistent native status and trace provenance. Unknown remains unknown.

| Evidence | Permitted conclusion |
|---|---|
| Initialized original-P CEX in original E | That target is refuted |
| Initialized helper/contract CEX | That candidate is false in its checked context; P is not thereby refuted |
| SST trace | An induction diagnostic, possibly starting outside initialized reachability |
| Bridge countermodel | The proposed local obligations/mapping are insufficient; global H may still be true |
| Conditional proof with open assumptions | A conditional result, not a completed original proof |
| All original targets proved with closed support | Whole-case proof |

## Cuts and replay

A cut must overapproximate original behavior under a documented projection. Verify the intended instance/ports, widths, alias classes, clock/reset and effective cut set. Reject unexpected cuts or cuts that alter the clock/reset interface. Retain original targets and distinguish task-local changes from modifications to the original model.

Replay an initialized local counterexample against the original connected design and E, preserving sample alignment and the violated target. A reachable violation is an original counterexample; an unreachable projected trace can motivate C; unknown replay cannot settle either claim. Preserve native traces byte-for-byte. Any normalized or projected derivative is separate, hashed and explicitly mapped.

Source files being separate does not make modules independently provable. Cross-module references, shared inputs, protocol assumptions and initialization may still couple them. Removing assumptions can be a conservative weakening, but may introduce spurious behavior or make obligations harder. Never add a new restriction solely to obtain a proof.

## Contracts and helpers

Prove provider C under its declared assumptions. Each assumption must come from original E or an already discharged guarantee, with no circular certification. Export requires valid vocabulary, widths, sampling/history and reset/init mapping. Relational guarantees over multiple providers may require a grouped obligation.

Private helpers may use real internal combinational or state signals. In M1 provider-private mode, independently proved H assists the provider's C retry and only certified C is exported. Consumer-local H are assumed only in that consumer's own retry and are never exported. Keep the complete H-to-C dependency chain and native attestations. Do not erase dependencies by relabeling a conditional proof as independent.

Separate named assertions are not automatically assumptions for one another. Record exactly what each query assumes. Solver sharing within one proof invocation does not establish cross-invocation reuse semantics.

## Modular H certificates

Local successes must compose into the exact selected H through valid projection and a sufficient bridge. Fixed source inspection plus hash pins can establish a checked mapping for one fixture; it is not general native mapping discovery. Passive observers must not constrain or drive original behavior, and their histories must align under the stated initialization and sampling.

The bridge imports only discharged local guarantees. Its conclusion is the literal returned H, not a substituted template answer. A modular certificate binds the request/response, selected text, context, version and all required local/alignment/bridge proofs. Final P may assume H only after that chain closes.

In generated-guarantee mode, the certificate also binds the second request/response, role IDs, exact local expressions and their local proof contexts. Reconstruct the second request from the accepted first H and pinned partition; refreshed hashes over a different obligation or partition cannot substitute for that binding. Native proof establishes the expression, not the model's natural-language rationale.

An initialized P counterexample found under a valid invariant H remains a real original-model trace: a true extra invariant restricts traces and cannot invent one. A false or unresolved support candidate must never be assumed in order to make that argument.

## Current scope

Native cuts and transfer certificates remain case-specific adapters. The module-boundary core uses the original selected provider and retained-context Q proof, with complete output coverage; on SERV it supports the `decode`, `alu`, `rf_ram` and `rf_ram_if` boundaries with bounded gate/proof/refinement coordination. The Shared-Gray fixed/grouped projections belong to the toy flows. Offline route coverage in the tests is not native evidence.

## Whole-instance cut evidence

A complete output cut must cover every bit of every driven port. An unindexed whole-port stop counts; an indexed subset does not count as the full vector. Toy semantic controls additionally show the cut b output can reach3 while retained c cannot. Parameters and clock aliases are validated before importing any C; provider all-X initialization is an explicit overapproximation of connected initialization.

Native evidence is re-derived from the retained exact script, candidate bytes, runner manifest/results/events and policy before reuse. A self-declared `certified` list is not a proof. Toy helper import also checks the exact H target and its closed contract dependencies before P is retried. The request bridge only constructs candidate prompts; it requires prior native revalidation and never certifies its output.

Connected replay constrains the joint cut-output history and the original violation endpoint in the original E/init. Missing waveform terms are recorded and omitted, weakening the replay. An unreachable weakened replay still excludes the observed projection; unknown never becomes unreachable. A reachable cover requires the original violation endpoint and remains a distinct result from any isolated module counterexample.

The new toy helper paths bind the SST predecessor, proof scope, candidate identity and final dependency chain. Full H proves without peer H. M1 consumer-local H proves under certified C only and remains local; Q is retried under C and proved local H. A final `audit` re-derives these facts rather than trusting a saved summary.

SERV `hold_v1` is opt-in and admits exactly one fixed non-overlapping implication template over interface ports. Explicit shape metadata participates in binding and revalidation. Unmarked temporal text, unknown shapes and malformed templates are unsupported, never assumed. Positive proof, deliberately false polarity and nonvacuity controls were checked on an enabled-register toy and on the decoder before generated contracts were admitted. The same clock and initialization projection remains required; no implicit reset guard is added.

Optional `capture_v1` relates a one-bit input enable and input expression at cycle t to whole output ports at t+1. Each expression reads only declared non-clock inputs. The same projection argument applies: every connected port trace is a trace of the isolated module with free inputs and all-X initial state. Independent provider proof, unchanged parameters/clock and exact shape/text binding are required before import. In a finite blocking window, the template constrains only complete in-window adjacent pairs; no constraint is added at the first sample or beyond the last sample. Known bits of partially unknown values remain pinned. Generic native controls cover positive/false formulas, nonvacuity, widths, temporal boundaries and invalid baselines.

Optional `prev_v1` relates an interface-port predicate at cycle t to another at t+1 under the same clock. It is proved alone in the isolated provider (module as top, all state X, every input free, including any reset input) and imported verbatim with its shape metadata, so the same port-trace projection makes it hold on every connected cycle, reset cycles included. In a blocking window, every frame after the first receives `(!$past(P) || Q)`; the first frame receives nothing. A false formula may still block a witness; only the independent provider proof certifies it. Native controls on the SERV ALU boundary cover a positive proof, a false formula refuted in a separate run, nonvacuity and reset-cycle covers, connected import with a closed transfer, and both gate polarities.

Replay consumes every frame of the native-exported counterexample and retains its original endpoint. There is no default64-frame adapter cap; ordinary proof and process timeouts still apply. An explicitly supplied frame guard refuses an oversized trace rather than truncating it. Frozen proof sources must remain available: changing a worktree path can change absolute initialization paths in rendered scripts, so old evidence is revalidated with its original source, not silently relabeled under new code.

## Pre-proof witness gate and progress

The gate binds the original request/response bytes, exact admitted formula, driving native witness, source, context and finite window. Re-derive admission and native evidence before reuse; stored `blocked` or `certified` labels alone are insufficient. SERV retains stable original request/response/provider-artifact paths for this validation.

Declare a baseline finite witness cover and independent candidate-constrained covers in the same context. Baseline must be covered. With it, candidate unreachable means blocked, covered means not blocked, and incomplete means unknown. Candidate constraints live inside the finite sequence, not as global assumptions extending beyond it. Known bits of partial values remain constraints; unknown bits stay existential. Initialized abstract CEX checks use their abstract context, not already-unreachable connected replay. CTI checks remove initialized reachability and constrain H only on the declared induction prefix, retaining the target hypothesis and bad endpoint.

A blocking result is not candidate validity. Prove each accepted C/H independently in its authorized initialized context, without peer conjectures. The initial policy admits individually blocking members only. A false C may pass the gate and must then fail provider proof/import; native controls establish this separation. An infeasible baseline is inconclusive context, never successful blocking.

Post-import progress may reuse the exact validated gate plus a closed candidate proof/transfer. Retaining every old assumption while adding independently certified same-scope support preserves exclusion by monotonicity. Changed/dropped assumptions or changed scope do not qualify. A changed next CEX alone proves nothing about exclusion. Valid blocking support with unresolved P is a normal refinement result.

M1 provider-private H stays local; only its certified C is exported. Diagnostic after-proved provider chains cannot discharge a naturally parked C. The toy consumer-local retry-CEX return drops local H from active assumptions; its next C gate uses that weaker future import context and still requires a covered baseline. Preserve prior helper evidence without silently reusing it.

The integrated SERV consumer-M1 policy instead retains a local H through C refinement only after re-deriving its exact independent proof, job/cut/source/init/E and complete certified-C dependencies. Its proof assumes no original P or peer H. Both the old gate context and retry consumer bind their local support records; missing or changed supports cannot certify monotone old-witness exclusion. Reused consumer contexts must retain exactly the validated H set, including verifying that an expected empty set is actually empty. Connected replay remains original, initialized and uncut, with no C/H assumptions. The address-guard convention is checked before SST/helper gates, independently of whether a prior replay occurred.

One total configured C bound is shared with BC and never reset after the one H batch. Pending means an ordinary supported time-limit result, not a malformed/unclean run. Scope restrictions, failed gates/proofs and missing CTIs are distinct outcomes; an unproductive H attempt may return to remaining C without manufacturing a certificate. These rules are implemented and tested offline.

## SERV global-helper identity and Q=H

`serv_global.revalidate_helper(job, workspace, global_run_dir, candidate_id)` re-derives `{identity, helper_key, direct}`. The key hashes the exact expression/references, global scope, request/response/provider identity, prepared source and original context, P0/SST records and passing individual gate. The original-target address-guard convention is checked by the existing pinned-header validator. Export selection requires the matching native trace event and all selected operand declarations; declared unknown values remain existential. Retained exports are read-only and must still match their native files.

A direct proof must be an ordinary native proof of H alone under the original initialization and five E. Pending means an explicit supported time-limit result, not a missing, malformed, watchdog-killed or unclean record. A Q binding contains only `global_run_dir`, `candidate_id` and `helper_key`. The modular route requires the same job/source, exact expression, individually blocked gate, ordinary pending direct proof at the unchanged policy, and no cut-private references. The only other binding is the explicit forced development entry: the same three keys plus `route: forced_development`. It also accepts a direct proof that is `proved_global` at the unchanged policy; every other requirement is the same. The route stays in the goal, the certificate binding and the retry record, so a forced result is never natural modular recovery. Dropping the label makes the certificate re-derive a different goal, and it is refused. A `route: trigger_control_short_h_budget` binding instead requires a direct proof that is pending under a recorded opt-in shorter limit (`h-proof --proof-seconds`, 1–59 s). Every other natural rule applies, and the label propagates the same way.

`serv_hierarchy_native.verify_modular(job, workspace, certificate)` revalidates the Q consumer and its complete C dependency chain. The certificate contains `kind: modular_q_eq_h`, the helper key, global binding and final consumer phase. A closed proof certifies H only. Global `verify_certificate` accepts this identity or a re-derived `direct_global` proof. It does not rerun or relabel a pending direct proof to manufacture modular closure.

Default BC has no goal key and retains its existing scripts, requests and proof records. Consistent but ineligible Q bindings yield a recorded scope/ineligibility outcome before any launch; inconsistent source or identity remains a refusal. Each global batch has one final P retry. Reserve it until the intended modular attempts finish, then pass all selected direct/modular certificates explicitly. BH may instead finish with its directly proved subset.

An optional child batch requires a root on the same frozen source/job/workspace, one or two revalidated certified H, and a clean retry with at least one ordinary pending P and no violation/error. The root retry script and exact assumption roster must match its certificates. Child origins in the parent certificate list are refused before recursive validation; child-of-child runs are also refused, except in a chain started with the opt-in batch cap (`--h-batch-cap N`, at most N ≤ 6 batches, ancestry walked and bounded by N). This bounds the supported chain without a dependency-graph manager.

The child's request identity binds the parent retry, exact assumed H, and their keys. Its feedback states certified parent H and the still-open retry; other rejected parent candidates are not automatically included. SST and gate assume exactly those H, with a separately covered gate baseline. New H proof remains independent under original initialization and five E. Child retry accepts new certificates only from that child, verifies them and the parent certificates, and uses their union. No new certificate means no new retry; the parent result stands. Read-only validation cost is included in the observed workflow overhead.
