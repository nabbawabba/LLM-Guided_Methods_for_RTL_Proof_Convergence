# Usage and development

## Jasper engine-job limits

The reported experiments use eight engine jobs per Jasper call (report section 2). The runner and helper-screen flags configure separate calls, so set each one explicitly. If two jobs run concurrently, report each call's wall time and the elapsed case time through discharge of all dependencies.

The native runner accepts a fixed cap from one through eight with `python3 -m civ.runner --jobs N`. Its default is two. This cap applies to each Jasper call. A wide-grant experiment can admit up to 32 only with the explicit opt-in `--allow-wide-jobs` (Python `allow_wide_jobs=True`); its manifest then records `allow_wide_jobs` and `max_engine_jobs_admitted`. The shared workspace separately admits up to ten concurrent calls. For a resource study, the Python runner option `width_readback=True` writes the requested and effective global and local proofgrid limits at the start and end of each successful call to `width-readback.txt` in the run directory. Jasper's cumulative count of jobs started can exceed the simultaneous cap.

For a high-resource BH/M2 run, append `--h-proof-jobs 8` to each `python3 -m civ.serv_global init` invocation, including a separately initialized child. This sets the cap for that run's initialized, connected proofs of candidate helpers. The option accepts 2, 4 or 8. Omitting it or specifying 2 keeps the default proof records. At 4 or 8 the verifier checks the declared cap against the native manifest and Jasper's beginning and ending global and local proofgrid settings before accepting a certificate. Set the connected final and B0 caps separately when comparing high-resource methods. Record the case deadline, each call's cap, and the number of concurrent Jasper calls.

## Clean checkout for toy and native SERV stages

Needs Python 3.9+ (standard library only) and Cadence Jasper with `jg` on `PATH` (on the project hosts, source `$CIV_SITE_ROOT/cadencerc`). SERV cases also need the upstream CIll checkout at commit `a61258b1b6abe1d2bdd6966e09485977777f901b` (`https://github.com/gipsyh/cill-exp`; submodules are not needed). Live generation also needs the Claude CLI with a credential. Set `CIV_WORKSPACE_ROOT` to a writable directory shared by all concurrent users: the runner keeps its ten-session gate in `$CIV_WORKSPACE_ROOT/.jasper-run-slots` and every native run under `$CIV_WORKSPACE_ROOT/artifacts/runs`. Use fresh absolute job directories.

```sh
export CIV_WORKSPACE_ROOT=/absolute/shared/workspace
export CIV_CILL_EXP=/absolute/path/to/cill-exp          # checked out at a61258b
PYTHONPATH=.:src:tests python3 -m unittest discover -s tests     # offline; evidence-dependent tests skip
# toy B0, one native call (seconds): outcome proved_full
PYTHONPATH=src python3 -m civ.hierarchy_pilot full --arm B0 --target P_TRUE --route natural \
  --time-limit 30 --jobs 2 --job /absolute/fresh/toy-b0 --workspace-root "$CIV_WORKSPACE_ROOT"
# SERV XORI at Cut 1 (rf_ram): preparation and global init make no native call
PYTHONPATH=src python3 -m civ.serv_hierarchy_native start --case serv_insn_xori --boundary rf_ram \
  --serv-cill-exp "$CIV_CILL_EXP" --job /absolute/fresh/xori --workspace-root "$CIV_WORKSPACE_ROOT"
PYTHONPATH=src python3 -m civ.serv_global init --job /absolute/fresh/xori \
  --workspace-root "$CIV_WORKSPACE_ROOT" --out /absolute/fresh/xori-global --helper-objective strengthen
# connected P0 on both original targets, 60 s policy
PYTHONPATH=src python3 -m civ.serv_global p0 --out /absolute/fresh/xori-global
```

A prepared job records `prepared_case_sha256` in `job.json`, so two preparations of the same case can be compared. What the tree provides per arm:

| Arm | Toy (`examples/hierarchy_toy`) | SERV |
|---|---|---|
| B0 | `hierarchy_pilot full --arm B0` | `serv_b0 run` for the budgeted raw proof of both original properties. `serv_global p0` is the 60-second initial check used by the global-helper flow. |
| BH | `cti`, `resume-helper`, `full --arm BH` (staged) | `serv_global` stages with `serv_helper_request build` and `civ.measured_claude_provider` (staged, below) |
| BC | `start` / `resume` (request/response) | `civ.serv_bc_loop` driven by `civ.unattended` (automatic model orchestration) |
| M1 | `prove-local`, `prove-provider` and the returns | the same loop with `--enable-m1` (automatic) |
| M2 | `civ.m2_driver` | `serv_global` stages plus a Q=H `serv_bc_loop` (`--goal-*`, optional `--goal-query-seconds`) (staged) |

### Budgeted SERV runs

From a clean checkout on an EDA host, set `CIV_WORKSPACE_ROOT` and `CIV_CILL_EXP` as above. Choose a fresh absolute output path whose parent exists. The B0 entry prepares the original circuit and launches one native proof of RD and PC. It starts the clock before preparation; the time includes queueing and solver startup. The reported B0 cells were run by the stage scripts listed in [experiments](../experiments/README.md).

```sh
PYTHONPATH=src python3 -B -m civ.serv_b0 run --case serv_insn_sw \
  --workspace "$CIV_WORKSPACE_ROOT" --cill-exp "$CIV_CILL_EXP" \
  --out "$CIV_WORKSPACE_ROOT/artifacts/sw-b0-new" --seconds 1800 --jobs 8
PYTHONPATH=src python3 -B -m civ.serv_b0 audit \
  --out "$CIV_WORKSPACE_ROOT/artifacts/sw-b0-new"
```

`--jobs` accepts 2, 4 or 8. `--dry-run` prepares and renders without launching Jasper. Check `classification.targets` in `b0.json`: a case can finish with RD proved and PC pending. The B0 audit rechecks the prepared inputs, exact generated script, runner manifest, recorded events, Tcl width readback and per-target deadline classification. The exit codes are 0 for admissible evidence, 1 for inadmissible evidence, 2 for a refused input, 3 for an infrastructure failure and 4 for a failed audit.

The learned arms also charge the model calls and controller time to the same clock. The drivers of the reported experiments, which combine the entry points of this page with the case clock, are under [experiments](../experiments/README.md). A fresh run takes fresh model draws; to replay a particular recorded result, retain its original source revision, model response and native run artifacts.

## Workspace and source identity

The shared project root on the EDA hosts is the site root, `$CIV_SITE_ROOT` (see [site settings](../experiments/README.md#site-settings)). The four EDA hosts share files. Use a fresh absolute job directory for each run and an isolated feature worktree for code changes. Preserve the original checkout of a proof job: exact scripts, source bytes and support paths are revalidated on resume. Do not repin old proofs to a newer checkout.

```sh
source "$CIV_SITE_ROOT/cadencerc"
export CIV_WORKSPACE_ROOT="$CIV_SITE_ROOT"
export CIV_CILL_EXP="$CIV_WORKSPACE_ROOT/references/cill-exp"
export CIV_SERV_RTL="$CIV_CILL_EXP/serv/rtl"
PYTHONPATH=.:src python3 -m unittest discover -s tests
```

Python3.9 standard-library compatibility is retained. Offline tests do not need Jasper; source-specific tests need the pinned reference checkout. Use `civ.runner` for every native call, never an unmanaged Jasper process. Its shared gate limits concurrent sessions to ten; configured jobs and external elapsed time are recorded. Do not clear another task's slot or project. After a run, the runner kills its process group and waits up to 60 s, with backoff, for it to drain; the time is recorded as `drain_seconds`. A group still alive at that deadline makes the run unclean (`runner_error`) and keeps the slot, and controllers do not read verdicts from an unclean run. Treat such a run as a recorded outcome; heavy host load can slow process exit, so record host load at launch.

## Toy operations

Run `PYTHONPATH=src python3 -m civ.hierarchy_pilot --help` and the selected verb's help. Required arguments differ by operation.

| Verb | Operation |
|---|---|
| `full` | B0, direct H, or connected P under certified H |
| `start`, `resume` | Whole-instance BC/M1/M2 Q core and exact contract response |
| `request`, `status` | Read the pending request/hash or durable state |
| `cti --after-job` | Separate SST query and helper request; does not alter the predecessor verdict |
| `resume-helper` | Exact helper admission and one native blocking batch; not validity proof |
| `prove-local` | M1 consumer-local independent H proofs and Q retry |
| `prove-provider` | M1 provider-private independent H proofs and exact C retry |
| `resume-provider` | Return a naturally parked provider C to the core |
| `resume-local` | Return a local retry CEX to connected replay and C refinement |
| `blocking-gate` | Re-derive one admitted helper's gate result, without another native call |
| `audit` | Re-derive a completed final proof and dependencies |

Use the explicit arm and truthful route/origin labels. SST after an already proved goal is `diagnostic_after_proved`. A provider diagnostic cannot authorize the natural parked-C return. Selecting an H for full or modular proof requires its bound CTI job and candidate identity. Natural modular M2 also requires the exact natively pending direct-H job.

## Bounded toy M2 controller

```sh
PYTHONPATH=src python3 -m civ.m2_driver init \
  --driver "$CIV_WORKSPACE_ROOT/artifacts/m2/new-case" \
  --workspace-root "$CIV_WORKSPACE_ROOT"
PYTHONPATH=src python3 -m civ.m2_driver step \
  --driver "$CIV_WORKSPACE_ROOT/artifacts/m2/new-case" \
  --workspace-root "$CIV_WORKSPACE_ROOT"
```

`step` advances until completion or a helper/contract request. When awaiting a response, supply `--response`, `--request-sha256` and `--response-origin` to the same `step`. `status` re-derives the next action without launching proof. Direct P success ends immediately. `init --forced-diagnostic` creates an explicitly separate mechanism control; never use it to claim a naturally triggered modular benefit.

The default allows one helper round; the supported maximum is two, with two candidates per round and four imported H total. Contract refinement has a separate two-round bound. This toy controller uses a shorter direct-H proof limit than P; the real SERV path below keeps the ordinary60s policy for H, except in the labelled short-budget control. The gate already ran during helper admission; the controller revalidates that result instead of issuing a duplicate blocking call.

## Module-boundary SERV BC

Choose the boundary with `--boundary` when preparing the job with `civ.serv_hierarchy_native start`. Its optional `--driving-property rd` or `--driving-property pc` pins which original target drives witness selection. Both original assertions remain in connected checks. An unavailable nominated witness leaves the learning step without that witness. The same start command accepts `--local-helper-objective strengthen`, a variant of the local-helper request wording; omit it for the stock M1 setup. These options are recorded at job creation.

Prepare one supported case with `civ.serv_hierarchy_native start --case serv_insn_add --serv-cill-exp "$CIV_CILL_EXP" --job /absolute/fresh/job --workspace-root "$CIV_WORKSPACE_ROOT"`. `prepare-suite --root /absolute/fresh/root` prepares the pinned small suite without proving it. Inspect the native module's help for required arguments and supported boundaries. `start --boundary` selects one existing instance: `decode` (default), `alu`, `rf_ram` (Cut 1) or `rf_ram_if` (Cut 2). The `rf_ram` cut frees the 2-bit read data of the whole register-file RAM and keeps its 1,152 memory bits X in both contexts; a single-cycle C over its ports cannot state read-after-write, so a Q=H consumer there is an abstraction with no or trivial C. The `rf_ram_if` cut frees its 8 outputs (27 bits); its provider is proved behind the cut, and its contracts need the opt-in `--enable-hist` template ([benchmarks](benchmarks.md)). The connected `serv_global` stages do not depend on the boundary; it matters only for a Q=H consumer and for `goal_scope`.

```sh
PYTHONPATH=src python3 -m civ.serv_bc_loop init \
  --loop /absolute/fresh/loop --job /absolute/prepared/job \
  --workspace-root "$CIV_WORKSPACE_ROOT"
PYTHONPATH=src python3 -m civ.serv_bc_loop step \
  --loop /absolute/fresh/loop --workspace-root "$CIV_WORKSPACE_ROOT"
```

The loop tries both original RD/PC targets, replays their complete abstract counterexamples, and selects a usable driving witness for a request (RD first when both qualify). It defaults to two total C rounds of at most three candidates; a fresh loop may explicitly set `--max-c-rounds` (1..10 for BC, 1..4 for M1). A fair comparison gives BC and M1 the same C budget; neither resets it after H. This controller's fixed default enables HOLD in addition to ordinary single-cycle formulas. Add `--enable-capture` to `init` for a fresh loop to allow the supported one-cycle input-capture template beside HOLD; it does not alter an existing loop's policy. `--enable-prev` likewise allows the one-clock `prev_v1` template beside HOLD and capture for a fresh loop. The lower-level request API defaults to single-cycle and accepts repeatable `--shape hold_v1` / `--shape capture_v1` / `--shape prev_v1`. This is a fixed-template exception, not general temporal syntax. See [generation](generation.md) for the exact vocabulary and limits.

Copy the exact request to the model host and retain its reported hash. After measured generation, copy the unchanged response **and provider artifact directory** to stable server paths before admission. Continue with `step --response /absolute/response.json --request-sha256 HASH --response-origin claude-cli:claude-opus-5-5 --artifacts /absolute/provider-artifacts`. The bridge re-derives original request/response admission; copied formulas must not be edited.

The controller runs the hard blocking gate, proves only eligible C, imports only independently certified C, retries both targets, and records old-witness exclusion. Valid C with unresolved P is normal bounded refinement. A nonblocking/unknown candidate does not reach the provider; a blocking but false C cannot be imported. Reuse of unchanged consumer/replay evidence avoids unnecessary duplicate calls. Exhaustion is reported as unresolved, not unsafe or proved.

Lower-level `consumer`, `replay`, `blocking`, `provider` and request/response commands remain available for diagnostics. Production import uses `--require-gate`; a provider phase without eligible proved C is refused. `--certified` names provider phase directories, not editable summaries. These lower-level diagnostic paths are not substitutes for controller gating.

## Actual model calls and measurement

### Unattended local-model / server BC execution

`civ.unattended` drives a prepared SERV BC loop from the model host. Deploy identical source locally and in an isolated server worktree, prepare a fresh job, and initialize its loop as above. The local case directory must be fresh and absolute on the first invocation. For example, after setting absolute `LOCAL_CASE`, `SERVER_REPOSITORY` and `SERVER_LOOP` paths:

```sh
PYTHONPATH=src python3 -m civ.unattended run \
  --case-dir "$LOCAL_CASE" --host eda-3 \
  --workspace "$CIV_WORKSPACE_ROOT" --repository "$SERVER_REPOSITORY" \
  --loop "$SERVER_LOOP" --case-id serv_insn_add \
  --model claude-opus-5-5 --effort high --claude /absolute/path/to/claude \
  --model-timeout 240 --ssh-timeout 3600 --max-turns 2 \
  --execution-class development_control
```

The coordinator reads the exact remote request, invokes the measured tool-free model locally, verifies the response and retained provider artifacts, stages them with a final manifest, and advances the existing server controller. A fresh case gets a fresh algorithm session; subsequent rounds resume it. A source/configuration fingerprint, exclusive local lock and remote ownership claim prevent accidental mixing. The BC turn budget cannot exceed its initialized C bound (maximum ten; four for M1); M1 additionally has one separately counted helper batch. Independent cases use separate directories, loops and sessions; proof calls remain serial within each case.

Retain `case.json`, `turns/`, `accounting/` and `segments/`. A successful process exit means the bounded flow finished, which may be unresolved; inspect `final_status.outcome`. Failed or unverified reserved model turns are not automatically regenerated. If an SSH step ends uncertain, the coordinator retains `inflight.json` and refuses to continue. First establish that the remote step has ended, inspect its retained state, then use `reconcile --case-dir ... --confirm-no-remote-step --note ...` before rerunning the identical command. Reconciliation does not invent missing timing or proof evidence. A transport timeout does not prove that the remote process stopped.

The measured envelope begins at execution of the prepared empty loop, after setup/source checks/ownership claim, and ends at validated outcome. Preparation is outside this boundary. SSH step spans enclose native spans; model process spans enclose wrapper spans. Never add those nested measurements. Interrupted/resumed segments retain their limitations instead of claiming one uninterrupted envelope. This entry point supports SERV BC and opt-in consumer M1, not a universal scheduler for all arms.

### Opt-in SERV consumer M1

On a fresh prepared job, initialize the same contract controller with:

```sh
PYTHONPATH=src python3 -m civ.serv_bc_loop init \
  --job "$JOB" --loop "$SERVER_LOOP" --workspace-root "$CIV_WORKSPACE_ROOT" \
  --enable-m1 --h-after-c-rounds 1 --max-c-rounds 2 --max-candidates 3 \
  --max-helpers 2 --enable-capture --m1-label development_pilot
```

Use the unattended command above with `--arm M1 --max-turns 3` and the chosen model timeout. For a predeclared four-C trial, initialize `--max-c-rounds 4` and allow at most `--max-turns 5`; earlier runs retain their own source identities and caps. The extra slot is H, never a fifth C. An existing loop/case cannot silently change policy. Two is still the default C budget, and H is one batch of at most two.

Optional M1 residual depth (opt-in, default off): add `--residual-depth 3` (any SST depth 2..6) to the M1 `init` line. After a productive H batch whose retry consumer leaves the same driving target strictly pending and no C step remains, the loop takes exactly one more H batch from that retry consumer: SST at the given depth with the proved local helpers assumed, a request with the existing `sst_depth` block plus a facts-only residual block, the shared gate on depth - 1 prefix frames, and the unchanged C-only local proof (namespace `civ_lh2_`). The target is the job driving order (RD before PC, or the `--driving-property` pin). Its helper turn counts toward `--max-turns`: use `--max-turns 4` for the two-C default; a four-C loop needs `civ.unattended run --arm M1 --residual-turn --max-turns 6`, an explicit setting fixed when the case is first bound (a four-C one-batch loop stays at 5, BC at 4). Without these flags the loop, requests, records and turn bounds are unchanged.

```sh
PYTHONPATH=src python3 -m civ.serv_bc_loop init --job "$JOB" --loop "$SERVER_LOOP" \
  --workspace-root "$CIV_WORKSPACE_ROOT" --enable-capture --enable-m1 --residual-depth 3
# then the unattended command above with: --arm M1 --max-turns 4
```

Optional M1 refutation repair (opt-in, default off): add `--repair-refuted` to the M1 `init` line. When a spent H batch had every gated candidate refuted by its independent initialized local proof, each with its own retained native trace, and no C step remains, the loop takes exactly one more H batch on the same consumer and the same paid SST/CTI (no new SST). Its request is the unchanged bundle plus one existing-verdict `local_refuted` prior attempt per refuted candidate, carrying that proof's counterexample values in `evidence.counterexample`. Admission (which rebuilds this request), the hard gate, the C-only local proof, retries and the connected final are unchanged. A pending, proved, untraced or mixed batch never triggers it, and the original proof run ids stay in the repair batch's `repair` record. Its helper turn counts toward `--max-turns` (use `--max-turns 4` for the two-C default). Without the flag, the loop, requests, records and turn bounds are unchanged.

The coordinator distinguishes `generate_contract` and `generate_helper`, reserves separate turn artifacts, checks matching model prompt/schema source across hosts for M1, and resumes the same case session. A natural ordinary pending goal is required for H. Nonproductive H leaves available C refinement intact. If manually transporting a helper response, additionally provide `--declared-model`, `--declared-effort` and `--declared-session` to `step`; contract responses do not accept these helper-only flags. Prefer the coordinator's checked transport.

The interruption guard covers each whole remote coordinator step. The bare low-level `step` CLI is not a crash-recovery protocol: after uncertainty, inspect retained processes/artifacts and never blindly repeat it. Real provider-private H is not enabled by this consumer-M1 option.

### Individual model calls

Use `civ.measured_claude_provider --help` with actual `--model claude-opus-5-5`, chosen medium/high effort, fresh absolute artifact directory, exact `--bound-request-sha256`, and truthful accounting metadata. It accepts the request on stdin and emits the unchanged verified response on stdout. Algorithm calls are tool-free.

Resume the same algorithm UUID within related refinement. Use fresh sessions across independent evaluation cases/trials; resumed sessions that remember earlier formulas are not clean repeated measurements. Never overlap resumes of one UUID. Retain launch, request, rendered prompt, output, completion and rejection files. Session-cumulative billing is not per-turn cost.

Each model and Jasper call is measured independently. Controller request pauses include transfer and idle time; they are not model service duration. The unattended BC entry point above supplies its own explicitly scoped envelope; manual request/resume controls do not establish an uninterrupted envelope. B0's `civ.experiments` and offline `civ.accounting_summary` provide the other prepared-case accounting entry points; consult their help and [experiment policy](experiments.md).

## Toy flows and artifacts

The `shared_gray_*` and `helper_flow` entry points belong to the toy designs and fixed-cut flows. Their cuts, budgets and contracts must not be relabeled as the module-boundary flow. Use their CLI help for arguments.

Git contains code, the runtime prompt and curated English conclusions. Raw proof and model evidence lives under `$CIV_SITE_ROOT/artifacts/`; research notes are kept in the project archive.

## Staged connected SERV helpers and Q=H

Use one fresh prepared hierarchy job and one fresh global-run directory with the same frozen absolute source tree throughout. Old proof-source worktrees must remain available. These commands expose stages; they do not by themselves run an unattended experiment. The drivers under [experiments](../experiments/README.md) sequence them.

```sh
PYTHONPATH=src python3 -m civ.serv_global init --job "$JOB" --workspace-root "$CIV_WORKSPACE_ROOT" --out "$GLOBAL_RUN"
PYTHONPATH=src python3 -m civ.serv_global p0 --out "$GLOBAL_RUN"
PYTHONPATH=src python3 -m civ.serv_global sst --out "$GLOBAL_RUN"
PYTHONPATH=src python3 -m civ.serv_global bundle --out "$GLOBAL_RUN"
PYTHONPATH=src python3 -m civ.serv_helper_request build --bundle "$GLOBAL_RUN/request-bundle.json" --out "$REQUEST"
```

Proceed to SST only with an ordinary pending P, and to generation only with a usable attributed CTI. Invoke the measured tool-free model on the exact request using a fresh case/arm session; retain its complete artifact directory. Use the existing measured-provider instructions above. Helper generation produces at most two single-cycle candidates; global and consumer scopes are distinct request identities.

Two opt-in `init` options change the global request; both are pinned in `flow.json`, carried in every bundle and request of that run, and leave all bytes unchanged when omitted. A child batch states its own options at its own `init`.

- `--helper-objective strengthen` appends one instruction: each candidate must still exclude the CTI, and beyond that should be sufficient to make the pending target inductive, may relate datapath, register and PC state across modules, and must not restate certified helpers. The gate, grammar, candidate count and budgets are unchanged. Label such runs as a prompt variant. Its model turns can be several times longer than default turns, so choose the model timeout (a transport setting) before the run.
- `--sst-depth k` (2–6, default 2) runs the global SST as `-sst k`; the bundle declares k−1 prefix frames and the gate assumes each candidate on all of them, so a candidate must exclude a longer prefix rather than one arbitrary frame. It affects only the global SST, bundle and gate, not the M1 local SST or the Q=H consumer. A candidate that omits a reset guard can then be refuted at the initial cycle; that is a recorded outcome, not a defect.

With both options, the instructions are the global text, then the depth sentence, then the strengthen addendum.

```sh
PYTHONPATH=src python3 -m civ.serv_global gate --out "$GLOBAL_RUN" --request "$REQUEST" --response "$RESPONSE" --artifacts "$MODEL_ARTIFACTS" --model claude-opus-5-5 --effort high --session-id "$SESSION"
PYTHONPATH=src python3 -m civ.serv_global h-proof --out "$GLOBAL_RUN" --candidate "$HELPER_ID"
PYTHONPATH=src python3 -m civ.serv_global summary --out "$GLOBAL_RUN"
```

Only individually blocked H with a covered baseline reach proof. Independent helper proofs can run in parallel in their separate stage directories. A naturally pending eligible H can initialize `civ.serv_bc_loop` with `--goal-run-dir`, `--goal-candidate` and `--goal-key`, using the existing contract request/resume process and optional capture policy. A completed Q route supplies a `modular_q_eq_h` certificate; it never reports original-P completion.

Optional first-query limit (opt-in, Q=H only): add `--goal-query-seconds S` (an integer 61..300) to that `init` to give the loop's FIRST abstract consumer, the Q=H query with no C, a native prove limit of S seconds with watchdog S + 90. The consumer record stores `prove_seconds: S`. Script, run manifest, `proof_policy` readback, `revalidate_consumer`, replay and `verify_modular` all check that phase's own limit; the shared budget table is not changed. Every later consumer (after a C round) keeps 60 s, and a record without the field is the unchanged 60 s phase. Without the flag the loop, scripts and records are unchanged. Spending is the caller's responsibility: give CEGAR only what remains of the modular window after this query.

A forced development Q=H exercise adds `--forced-development` to that `init`. It requires the three `--goal-*` flags and accepts an eligible H whose direct proof at the ordinary policy is pending or proved. Gate, scope (`unresolved_h_scope`), provider, transfer and `verify_modular` checks are unchanged. Success ends with `h_certified_by_forced_decomposition`, not the natural outcome. The certificate binding and any retry using it record `route: forced_development`. This never counts as natural modular recovery. Revalidation requires the global run's own source tree, so start a fresh job and global run from the same source as the loop. An old global run cannot be bound from a newer worktree. Choose an H whose names are legal for the job's boundary; an H whose cone does not reach the cut outputs is certified with zero C, which exercises no contract step. A root has exactly one retry, so run a forced loop before that retry; if H is not certified, run the ordinary retry without `--certificate`, which uses the default direct certificates.

For a short-budget trigger control, run `serv_global h-proof --proof-seconds N` with N from 1 to 59. This shortens only that direct-H limit. P0, SST, the gate, the Q consumer and the retry keep 60 s. The h-proof record keeps the shorter `policy.prove_seconds` and `route: trigger_control_short_h_budget`. If that H is pending under N, initialize the loop with `--trigger-control-short-h-budget` and the three `--goal-*` flags. All other Q=H rules are natural. Success ends with `h_certified_by_trigger_control_decomposition`. The certificate and retry carry the route, and the result is a trigger control, never an evaluation result. The two route flags cannot be combined, and a forced entry requires a 60 s direct record.

For the global-only finish, `serv_global retry --out "$GLOBAL_RUN"` uses directly proved H. For M2, reserve the single retry until modular attempts finish, then call `retry --out "$GLOBAL_RUN" --certificate <direct-or-modular.json>` with repeated certificate arguments as needed. Each certificate is re-derived; the retry assumes the exact H and proves both original targets under the unchanged policy. Do not consume this once-only stage early and then overwrite it to add a later modular H.

All stages preserve failed and incomplete evidence. They refuse changed source/context or reused stage directories. A native gate or proved helper alone is not a completed original case. Per-call configured jobs, external time, model task time and whole-run wall time remain separate.

### Optional second global batch

Use one root plus one selected child per bounded trial, at most two generated H per batch. The parent must have a clean completed retry with one or two certified H and an ordinary pending original target. Root and child must use the same frozen source, prepared job and workspace. Old runs created under another source version cannot be migrated into this chain.

```sh
PYTHONPATH=src python3 -m civ.serv_global init --job "$JOB" --workspace-root "$CIV_WORKSPACE_ROOT" --parent "$GLOBAL_RUN" --out "$CHILD_RUN"
PYTHONPATH=src python3 -m civ.serv_global sst --out "$CHILD_RUN"
PYTHONPATH=src python3 -m civ.serv_global bundle --out "$CHILD_RUN"
```

Do not run child P0: the revalidated parent retry is its predecessor. Build a fresh request from the child's bundle and resume the same algorithm session once, using a fresh model artifact directory. Follow the gate/proof/modular/retry stages above with the child directory. The child request explicitly distinguishes prior-H assumptions in SST/gate from independent new-H proof. It includes certified parent-H feedback, not every rejected parent candidate.

Reserve the child's once-only retry until all intended modular attempts finish. Explicit new certificates must originate in this child; parent certificates are added automatically. If no new H certifies, retain the parent's retry result. A child cannot be another child's parent, except in a chain started with the opt-in batch cap (`init --parent P --h-batch-cap N --batch n`; see `civ.serv_global --help`). Native stage names are reused only in separate directories; never overwrite either batch. Record per-batch costs and outcomes; manual staging does not imply an uninterrupted experiment envelope.
