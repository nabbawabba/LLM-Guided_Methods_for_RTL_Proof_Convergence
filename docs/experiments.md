# Experiment policy

The experiments of the December study, with their drivers, pinned commits and collected results, are indexed in [experiments/README.md](../experiments/README.md). This page records the comparison and accounting policy.

## Comparisons

| Comparison | Question |
|---|---|
| B0 vs BH | Is global helper generation worth its total cost? |
| BC vs M1 | Does private helper assistance resolve contracts under the same contract flow? |
| BH vs M2 | Does a modular helper-proof path help enough to justify its cost? |
| BH vs M3 | With the same global helpers, does the final proof on the cut model (contract learned in parallel) help? |
| M1 vs M2 / M3 | Does interface-demand-first or global-helper-first search work better? |
| B0 vs the combined methods | Does the complete flow improve on the native prover? |

This is not a perfectly orthogonal 2x2 factorial study: decomposition can change helper scopes and available evidence. BC/M1 is the cleanest helper-switch comparison; other comparisons assess whole flows. The report's RQ1 compares each method with the baseline that differs by one thing: M1 with BC, M2 with BH and M3 with BH.

## Freeze before measurement

Fix sources/defines, original target bundles, E/reset/init, cuts and mappings, allowed candidate syntax, initial proof settings, retry/batch limits, model identity and resource policy. Do not inject known fixture answers, alter P/E, or shorten budgets to manufacture a desired route. Separate development controls from the evaluation set, retaining failures and unresolved cases.

Whole-case success requires every original target. Preserve per-target outcomes when a companion is unattempted or pending. A grouped B0 invocation and a single-target BH invocation are not automatically equal-budget comparisons. The reported comparison gives every method the same 1,800 s per instruction, including all learning and model calls, and eight engine jobs per Jasper call (report section 2).

## Resources and costs

The shared NFS gate caps **concurrent** Jasper sessions at ten; the number of sequential phases is separately bounded by the flow policy. Most toy phases use one engine job and read-only inventory uses one; the SERV library default is two, and the reported SERV experiments set eight per call. Every phase has a fresh run/project directory, queue limit and process watchdog. Native proof timeout is distinct from process termination.

Report end-to-end wall time, configured Jasper job limits, model invocations/tokens/cost and completed route. Treat Jasper as one external call; internal process/engine/CPU instrumentation is out of scope. Current runner `--jobs N` sets `set_proofgrid_max_jobs N` and `set_proofgrid_max_local_jobs N`, and records `engine_jobs`; these are configured limits, not measured core usage. Include preparation, compilation, queueing, CTI, generation, failed candidates, independent proofs, rechecks, replay, alignment, bridge, conditional retries and fallback. Unknown counters remain unknown. Do not sum session-cumulative billing totals repeatedly or use one accepted batch as proof of exactly one model invocation.

## Required task accounting

The opt-in recorder and offline summarizer have native acceptance at B0, BH, BC, M1 and M2 entry points, plus two actual standalone model calls. B0 has a prepared-case envelope; BH/BC/M1/M2 record standalone native calls across request/resume processes. Complete automatic coordination still needs integration, and these entry points do not instrument every diagnostic adapter. Classify backend and semantic purpose independently: Jasper original-P, CTI, support-property (H/C/local G), replay, alignment or bridge; model contract, helper or local-guarantee generation; framework preparation, validation, transfer and finalization. Track scope and iteration separately. Where a boundary lacks round/batch metadata, retain unknown values and join by native run ID to controller records. Preserve unsuccessful and cancelled work.

Each task has an experiment/case/arm/target identity, unique task ID, launch prerequisites and proof dependencies, start/finish timestamps, local monotonic durations, queue wait, outcome, artifact/request/response references, host and resource settings. Use independent task files with atomic completion records, not competing writers to one shared log. A model's local-guarantee request remains a distinct semantic purpose even if its transport schema says helper_candidates.

Session cost snapshots retain order within each task. Grouping them by task identity does not establish chronological order across tasks; random IDs and filenames must not be used to infer it. Incomplete or untrusted session evidence remains unattributed, and cumulative snapshots are never added as per-call charges.

Standalone tasks can declare a run group. Grouping includes case, arm and group so repeated jobs do not merge; cross-group parent links and conflicting ownership of one native run are refused. Groups carry no envelope or completeness guarantee. Recorded operation lists describe the script plan; native events establish which conditional operations actually occurred.

Measure one wall interval per external Jasper invocation. Multiple properties or mixed operations inside it do not create multiple copies of that duration. Keep mixed calls identifiable; do not change proof batching for accounting convenience. Enclosing (group) intervals must not be summed with the intervals inside them. Existing native property times are optional diagnostics, not substitutes for full call latency.

The case envelope measures actual completion latency. Backend task-time sums measure accumulated work intervals, not CPU time or parallel latency. Two independent 10 s and 20 s calls launched together contribute 30 s of task time but approximately 20 s plus overhead to completion; a downstream 5 s step extends the latter to approximately 25 s. Use the coordinator's monotonic envelope rather than subtracting clocks across hosts. Manual pauses must be disclosed; component sums cannot stand in for an interrupted run's end-to-end time.

Within BC, M1, BH and M2 the per-case flow is serial. M3 learns the contract in a second session in parallel with BH's helper rounds; the report gives its clock time and its work time added (clock time plus the length of the contract session). The retained side stays conditional until the exact C and mapping are certified. Record execution and acceptance dependencies separately. Fix process concurrency, per-call jobs, hosts and model concurrency for each evaluation setting; the global ten-session guard alone is not a fair per-case resource policy.

The current B0 envelope begins at `experiments.execute` on an already prepared case and ends after outcome validation. Benchmark staging before invocation and SSH launch transport are outside this boundary. Job-limit settings are retained; native readback of the applied limit is currently unknown. Default execution without the opt-in recorder retains the prior proof behavior and output schema.

Record whether completion was direct, modular, fallback or forced-control. A timeout followed by success is an interaction observation, not causal evidence of speedup without matched controls. Repeated runs and targeted ablations are needed before claims about helper necessity, equivalence handling or performance variance.

## Harness and artifacts

`civ.experiments` currently runs B0 from a pinned unbounded-safety manifest. Other arms use their documented controllers. The library has no universal scheduler for all arms; the reported experiments were sequenced by the drivers under [experiments](../experiments/README.md). Manifests list every compiled dependency and environment file with hashes and native policy; bounded harnesses require explicit separate semantics.

Native artifacts retain script/source identities, context, event records, raw traces, tool results and dependencies. Model artifacts retain exact inputs/outputs and failed attempts. Keep these under `$CIV_SITE_ROOT/artifacts/`; research notes are kept in the project archive. Git keeps code and curated conclusions. Do not rewrite old run identities after a code or documentation change.

The SERV BC/M1 `civ.unattended` coordinator provides a prepared-loop envelope across local measured model calls and remote native phases. It excludes job preparation, loop initialization and ownership/source preflight explicitly. Its summary separates SSH spans, native calls, model process/wrapper spans and controller pauses. M1 records contract/helper purpose and reservation counts separately; one H slot never permits another C. SSH steps enclose native work; wrappers are inside model processes. Do not add nested spans or infer residual overhead by subtracting durations measured on different hosts. Failed model reservations and uncertain remote steps remain recorded, with incomplete timing labeled. This is an execution facility for those arms, not a matched evaluation of all arms. Compare BC/M1 only with the same total C bound; runs with a four-round C budget are not comparable to two-round runs.

JEV routing/ranking and unrestricted candidate grouping remain deferred extensions. Reused (seed) contracts enter the contract loop only through the opt-in `serv_bc_loop init --seed-contracts`.

## Controller measurement notes

Native records carry external-call elapsed time (including queue), purpose, run ID, proof budget and configured jobs; candidate calls use the measured `claude-opus-5-5` wrapper with separate session identities. Parallel case preparation/proof probes do not form a matched performance comparison. Full case envelopes and universal accounting integration are not implied by these adapter records. Toy helper runs that follow an already proved original goal are labeled diagnostic, and a forced modular route is labeled as such; source-derived diagnostic properties are separate from actual model outputs.

The witness-gated SERV BC controller and the bounded toy M2 controller each record per-call spans and request pauses. Each gate is a distinct native task category; multiple independent candidate queries inside one call count once. Their totals do not establish an uninterrupted experiment envelope. SERV's `model_pause_seconds` includes all time awaiting a response, including transfer and idle time, and must not be substituted for measured model service duration.

Preserve failed/negative-control timing in raw records while excluding explicitly seeded diagnostics from performance-arm totals. Pre-proof filtering changes cost, so matched arms must share the same applicable gate policy. Use fresh algorithm sessions across independent trials; resumed sessions that remember earlier candidates are labeled development controls.
