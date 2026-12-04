# Architecture

## Two proof obligations

Select one existing RTL instance b inside a(b,c). Keep a, c, their wiring and b's input connections. In the abstract consumer, replace b's complete driven output interface with free signals. In the provider, prove an interface guarantee C on the original b with matching effective parameters and a checked local initialization context. The SERV provider uses all-X state and free inputs, an overapproximation of its connected behavior.

The reusable operation is **b proves C; the retained context assuming C proves Q**. BC and M1 use Q=P, an original property. M2 can use Q=H, a generated global helper, then separately prove original P on the connected design under certified H. This needs no source flattening, register partition search, module-body copying, or independent contract for every instance.

The flow uses unconditional guarantees under the pinned clock/initialization. Conditional A/G cycles and general partition search are outside scope. Helpers may use the declared local/internal vocabulary; only a proved interface C is exported from a provider.

## Shared refinement

```text
prove Q in the retained context
  proved -> close the proof with every imported dependency
  initialized CEX -> replay jointly on the original connected design
    reachable violation -> Q refuted (a refuted H does not refute P)
    unknown -> unresolved
    unreachable -> generate interface C to exclude this witness
      syntax/vocabulary admission -> hard witness-blocking check
        not blocked / unknown -> generation feedback
        blocked -> independent provider proof
          proved -> import C, validate old-witness exclusion, retry Q
          refuted -> refine C; this is not an original-design bug
          pending -> M1 may try provider-private helpers; BC stays bounded
  pending -> M1 may try consumer-local helpers; BC has no helper search
```

One connected replay preserves shared inputs, histories and feedback. Independent feasible b/c traces do not establish a jointly feasible original counterexample. A valid blocking C may leave another spurious CEX; that is normal refinement.

## Blocking and validity

Generation prompts require C/H to exclude the supplied witness. The hard gate declares independent finite cover queries in one matching native context: the old witness alone, and the witness constrained by each candidate. Baseline **covered** is mandatory. Candidate **unreachable** means blocked; **covered** means not blocked; incomplete results stay unknown. The initial policy admits individually blocking candidates, not members of a jointly blocking batch by association.

Initialized CEXs use the same abstract cut, initialization, environment and prior supports. CTIs use the same transition context with arbitrary initial state and the induction hypothesis; H constrains only the induction prefix. Current SST2 has one prefix sample even if its exported trace is longer. H=P must not pass merely by contradicting the failure endpoint. Known partial bits are preserved; unknown bits remain existential. One-step HOLD constrains only complete adjacent pairs inside the finite window.

A false candidate can block a witness. Independent initialized validity proof is still mandatory before import, with no silent peer assumptions. After proof, progress may reuse a gate with identical bindings and authorized import. Retaining every old assumption and adding independently certified same-scope supports also preserves exclusion. Dropping/changing assumptions or context requires rechecking. A different next CEX hash alone is not progress evidence.

## Arms

| Arm | Main work | Assistance |
|---|---|---|
| B0 | Original P on the complete connected RTL | No generated C/H |
| BH | Global CTI, H generation, independent global H proof, P retry | No contract search |
| BC | Local P, spurious CEX, required C, provider proof, P retry | No CTI-guided private helpers |
| M1 | Same contract loop as BC | Local/provider CTI helpers assist stalled obligations |
| M2 | Global CTI and H search | Ordinary direct H attempt, then bounded Q=H contract core if naturally pending |
| M3 | Global CTI and H search as in BH, with the contract learned in parallel | Final P proof on the cut model under certified C and H |

The toy M1 implementation can park a pending provider C, obtain its CTI, prove private H independently, and retry that exact C. Only certified C returns to the consumer. A consumer-local helper retry yielding an initialized CEX can return to connected replay and contract refinement. Local H are dropped from active assumptions on that return, while evidence is preserved. The subsequent C gate uses the weaker future import context and still requires a covered baseline.

Real SERV has an integrated consumer-M1 controller. At a natural ordinary pending target, after the configured number of C rounds, it may spend one H batch. H must individually block the attributed CTI and prove independently under exactly the certified C and original E/init, without P or peer H. On retry-CEX return, this SERV implementation retains local H only when its exact proof context and complete C dependency set remain valid. The next C gate, import and old-witness-exclusion checks include those local supports. This differs from the toy's explicit drop-H policy above. Connected replay always uses the original uncut design without C/H. No real provider-H trigger has been observed, so that SERV extension remains deferred.

An opt-in M1 setting, `residual_depth`, allows exactly one further H batch after a productive batch whose retry left the same driving target pending with no C step left. It is driven from that retry consumer at a longer SST depth with the proved local H assumed; gate, independent C-only proof and lifting are otherwise unchanged. The default remains one batch.

A second opt-in M1 setting, `repair_refuted`, allows exactly one further H batch after a batch whose gated candidates were all refuted by their independent initialized local proofs (each with its native trace) with no C step left. It reuses the same consumer and paid SST/CTI and adds those refutations as `local_refuted` prior attempts with their counterexample values; admission, gate and proof are otherwise unchanged.

BC and M1 share one total C budget: default two rounds, optionally more (BC up to ten, M1 up to four), at most three candidates per round. M1 has one separate batch of at most two H by default and never resets C after it; the opt-in `--h-batch-cap N` (with `--residual-depth`, N ≤ 6) keeps requesting H batches while no C step is possible and the driving target is pending. A nonproductive H attempt returns to available contract refinement; changed evidence or uncertain native calls fail closed. Threshold and budgets are fixed at initialization. Offline tests of the H-to-C return are not native recovery evidence.

M2 checks H against its global CTI before either validity route. Direct success skips decomposition. A natural modular route requires a native pending direct attempt of the exact same H. A SERV forced development entry (`serv_bc_loop init --forced-development`) may also run the Q=H route for a directly proved H. It is labelled `forced_development` throughout and is a mechanism exercise, not M2 evidence. The contract core proves Q=H with provider C, closing the modular argument without an arbitrary bridge synthesizer. A final connected P proof remains necessary. Exhausted or unsupported attempts stay unresolved; there is no additional local-helper search inside minimal M2.

## Active implementation

| Component | Entry point and role |
|---|---|
| Finite witness queries | `civ.blocking`: context/window validation, queries and individual verdicts |
| Toy operations | `civ.hierarchy_pilot`: full proof, whole-instance cut, replay, C refinement, local/provider H, dependency audit |
| Bounded toy M2 controller | `civ.m2_driver`: P, CTI, model request/resume, H gate, direct/modular H, P retry |
| Module-boundary SERV backend | `civ.serv_hierarchy_native`: preparation, consumer, replay, blocking, provider, certified import |
| SERV model boundary | `civ.serv_hierarchy_request`: source/trace feedback, exact admission, single-cycle and opt-in HOLD/capture templates |
| Bounded SERV contract controller | `civ.serv_bc_loop`: original P or one bound Q=H goal, replay, driving witness, model pause, gate/proof/retry and progress |
| SERV helper request | `civ.serv_helper_request`: explicit global/consumer vocabulary, pinned RTL/CTI packaging and textual admission |
| Shared SERV CTI operations | `civ.serv_cti`: SST export attribution, finite witness projection, arbitrary-state gate and strict native results |
| Connected SERV helper route | `civ.serv_global`: original P baseline, global CTI/H, independent H proof, certificate revalidation and both-P retry |
| Model execution | `civ.measured_claude_provider`: actual tool-free Claude invocation, request/response and timing evidence |
| Native execution | `civ.runner`, `civ.gate`, `support/civ.tcl`: isolated runs, concurrency ceiling, evidence and configured jobs |

The toy uses native `stopat dut.b`; SERV cuts every declared output of one existing instance (`cpu.decode`, `cpu.alu`, `rf_ram` or `rf_ram_if`; `civ.serv_hierarchy.BOUNDARIES`) and validates complete coverage. Provider wrappers bind parameters/ports without rewriting the implementation. The `rf_ram_if` provider is proved behind the cut: on the connected testbench with all outputs of `cpu` freed, because its data laws hold only together with the RAM behind it. These are fixed case adapters, not a universal hierarchy extractor.

Controllers advance automatically between model request/resume boundaries. The SERV BC/M1 unattended coordinator invokes the local measured model and remote proof backend across these boundaries, with separate contract/helper reservations and same-case session continuation. This is not a universal coordinator for all arms; the reported experiments are sequenced by the drivers under [experiments](../experiments/README.md). Provider and consumer-local operations exist on the toy; natural real stalled-provider recovery and integrated native local-retry-CEX return remain unobserved. Diagnostic toy success does not establish efficiency.

CIll informs CTI/helper search and finite old-witness checks; CHASE informs contract composition. Neither is this Jasper flow's execution backend. The Shared-Gray adapters (`civ.shared_gray_*`) belong to the toy designs; they are not the SERV module-boundary architecture.

## Resources and deferred work

Each Jasper call records full external duration and configured jobs. Independent runs may use the four EDA hosts with separate directories and a shared maximum of ten calls. Dependent proofs remain ordered. Summed call time, model service time, manual pauses and wall time are distinct; internal Jasper processes need no separate accounting.

Top-down A/G generation remains a future contract-search strategy, not M2. JEV ranking, seed banks, arbitrary partitioning and extra helper layers remain deferred.

## Connected SERV helpers and Q=H

The connected helper route preserves both original targets and all five environment assumptions. It tries both P with the ordinary 60-second policy, then queries SST2 for a naturally pending target. The request includes pinned RTL, declared DUT signal vocabulary and the actual CTI; global vocabulary may include signals private to the cut instance. Candidate generation and native validation are separate.

Each admitted H must individually block the finite CTI with a covered baseline. It is then proved alone on the original initialized design, without P, other H or interface C as assumptions. Direct proof certifies H; refutation rejects H; an ordinary pending proof may enter the existing contract core with Q equal to the exact H expression. A helper reading private state of the cut instance stays on the global route. A Q counterexample is replayed in the original design: covered refutes H, not P; unreachable drives the same interface-C refinement as BC.

A modular certificate requires the Q proof and every imported C's gate, provider proof and parameter/clock/initialization transfer. The final connected retry uses only revalidated certified H and checks both original P. The default is one staged batch. An optional second batch uses a completed root retry as its predecessor, with no additional P0: SST and blocking assume the certified parent H, while each new H still proves independently under original initialization and E. The child retry uses the revalidated union. Without further options there are no grandchildren and no additional local-helper layer. The opt-in batch cap (`serv_global init --parent P --h-batch-cap N --batch n`, 2 ≤ n ≤ N ≤ 6) extends the chain to at most N batches; each later batch assumes every helper certified so far. The helper-round-cap experiments of the report use it. The library has no unattended global/M2 controller; the experiment drivers sequence these stages.
