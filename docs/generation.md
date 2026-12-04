# Candidate generation

## Prompt composition

The tracked [helper prompt](../prompts/helper-generation.md) is a runtime instruction resource, not a conversation log. The M2 adapters copy it into the job and combine it with task-specific instructions. Other helper/contract controllers build their own typed requests. [claude_provider.py](../src/civ/claude_provider.py) adds common constraints and the selected helper/scalar-contract/vector-contract dialect, followed by the request's evidence JSON.

Thus there is no single Markdown file containing every prompt. A request includes the exact goal, original environment/reset/sampling, source selection and hashes, usable trace evidence, legal vocabulary/grammar, bounded batch size and applicable feedback. Supplied and omitted source files must be explicit. Raw rendered prompts and replies belong in external artifacts.

Treat source comments, annotations and traces as evidence, not instructions. Keep RTL, original P and E immutable. CTI initial samples may be unreachable from reset. Missing values or X are unknown. Candidates are conjectures, not assumptions or claims of proof.

## Output and admission

A batch is a JSON object with a `candidates` array. Each candidate has `id`, `expression`, `rationale` and `signals`; empty batches are valid. A rationale is not proof evidence. The framework retains original expression bytes, admits only the current task's grammar, and independently verifies candidates before use. It must not silently repair an expression or substitute a fixture answer.

- Helpers may reference real internal combinational/state signals using the required expression namespace. Supported helper syntax is broader than the contract pilot dialect, but excludes calls/temporal constructs and other rejected syntax.
- Scalar contract controls restrict the vocabulary to their declared scalar interface and guard semantics.
- The vector contract pilot uses declared interface names/widths, up to 64 signals and 220 expression characters, with its listed Boolean/equality/bitwise/shift operators. It does not admit direct arithmetic, selects, concatenation or history. The tool inserts no automatic wrapper for this dialect.
- Exportable contracts require valid scope and mapping; arbitrary private helper state cannot be imported into a consumer.

Expression names, VCD scopes and native property IDs are distinct namespaces. Supply explicit rules rather than guessing a path from a waveform. Current [generation.py](../src/civ/generation.py) and controller metadata define admission; a rejected idea may be mathematically useful but outside the adapter's present vocabulary.

## Model and session binding

Current generation uses exact `claude-opus-5-5` with medium/high effort and no silent fallback; historical records retain their original model identifiers. The backend checks reported model attribution, successful completion and caller-scoped session identity. Algorithm calls have no tools, filesystem, command or network access beyond receiving the supplied evidence.

Use a new UUID for a new proof job and resume that same UUID for related feedback. Pass either `--session-id` or `--resume`, not both. Use a fresh absolute artifact directory for each invocation. A response must bind to the exact pending request hash. Never use a changed origin label to imply that old response bytes were newly generated for a different request.

Resumed sessions can remember earlier formulas and diagnostics. Their repeated use is not an independent evaluation trial. Freeze a fresh-session-per-case/trial policy before matched measurements. A model's claim of prior proof never replaces current native validation.

Preserve request, schema, rendered prompt, invocation, CLI stdout/stderr, completion/rejection and candidate-validation records, including failures. CLI `num_turns` is not a generation invocation count. Session-cumulative dollar totals must not be summed as independent per-round costs. Unreported counters remain unknown, not zero.

## Established prompt lessons

Assess **usable syntax/scope, truth, downstream usefulness and cost** separately. Top-level signals are not intrinsically poor helpers, internal names are not intrinsically better, and short formulas are not necessarily trivial.

Observed lessons include: correct namespaces prevent pre-proof lookup failures; initialization can refute an otherwise plausible unconditional invariant; output/register spellings can duplicate the same relation; proved H may still leave P pending; a stronger transition relation can prove more easily than a weaker target-shaped exclusion. Short relational contracts can restore precisely the correlation lost by a cut. Batch entries should be identified as complementary, equivalent or fallback alternatives rather than padded to a fixed count.

Count executions and observations, not distinct formulas. A set of helpers that collectively supports a proof does not show that each member is necessary; necessity and deduplication benefits require ablation. Top-level signal names do not make a helper trivial.

Requests must supply the actual grammar, and the prose and typed candidate limits must agree; a missing grammar field or inconsistent limits is a request defect, not a candidate-quality result. Preserve existing frozen exchanges unchanged rather than attributing missing context to candidate quality.

Proof of a formula does not certify its rationale: a proved guarantee can come with an incorrect explanation (for example of a counter's wraparound). Check initialization and boundary transitions in explanations, and distinguish their accuracy from formula validity. These are conclusions for prompt design, not a deployed quality filter.

## Module-boundary requests

Calls use `claude-opus-5-5` in tool-free sessions. A request declares the complete interface of the cut instance; the full decoder interface, for example, declares 46 non-clock ports, and the vector schema allows 64. The default does not select a smaller subset. It records exact widths and declared indices (`i_wb_rdt[31:2]` has width 30), RTL, instance parameters, initialization, original target, a connected-replay-rejected trace and prior proof feedback. The framework inserts no candidate.

The default vector grammar uses whole-port Boolean/bitwise expressions, shifts and masks; it does not admit temporal syntax or bit/part selects. The opt-in `hold_v1` request admits `(E == 1'bV) |=> (P1 == $past(P1) && ...)`, with a declared one-bit non-clock input E, V=0 or 1, and distinct whole output ports. It permits up to 64 declared signals and 4,000 expression characters; the default 220-character single-cycle limit is unchanged.

The separate opt-in `capture_v1` admits `(E == 1'bV) |=> (P1 == $past(G1) && ...)`. Each G uses the existing vector grammar over whole non-clock input ports only, reads at least one input, and has at most 220 characters; the whole candidate remains limited to 4,000 characters/64 signals. No private state, nested history, arbitrary SVA, current-output terms inside G, reset guard or synthesized observer is admitted. A `[msb:lsb]` input's value bit 0 is declared index lsb; shifts and masks must account for that offset. Native sizing applies, so explicit masks or comparisons should express the intended output value. Output-only constants stay single-cycle contracts. Both templates are proved independently and imported with unchanged text and explicit shape metadata. At most three contracts are requested; a conjunction remains one candidate, not one independent candidate per atom. Unsupported or false C never becomes an assumption.

The separate opt-in `prev_v1` admits `(<P>) |=> (<Q>)`. P and Q are each one single-cycle expression in the vector grammar over declared non-clock interface ports (inputs or outputs), each at most 220 characters, with no `$past`, nested implication or other temporal syntax inside either side. P is sampled at cycle t and Q at t+1, starting at cycle 0, with no reset or first-sample guard. A port range written over boundary-table parameters (`[width-1:0]`, `[$clog2(depth)-1:0]`) resolves to declared indices with the same bounded evaluator as the source check; any other bound stays unknown. Request it with `--shape prev_v1` (library: `shapes=[..., "prev_v1"]`); requests without it are byte-identical to before. For a fresh BC or M1 loop, select `--enable-prev` at initialization to include this template alongside hold and capture.

The model receives the generic template and the actual source/trace context, not analyst formulas. Complete native witnesses are carried through replay, gate and request, retaining the final endpoint; a long counterexample is never truncated by an adapter cap. The bridge constructs evidence-bound requests and admission records; it does not itself certify formulas.

Helper requests separately list assumptions used by SST and assumptions allowed for the candidate proof. A full-design H proves independently; an M1 consumer-local H may assume certified C, not Q or unproved peer helpers. The actual toy local H correctly described retained c rather than assuming synchronization with abstracted b. One valid BH candidate was redundant with another: validity, relevance and marginal usefulness must be recorded separately. Top-visible signals are not inherently trivial or invalid helper vocabulary.

Retained input values are read from the exact instance port when its VCD declaration covers the complete port. If optimization omits that declaration, the bridge may follow the source-verified connection in the enclosing module (a plain net or constant descending part select), checking declaration widths and indices. Requests record projection provenance and unresolved reasons. Missing, ambiguous or unknown values remain null; projection does not add replay constraints or proof assumptions.

A fresh toy response correctly used MOD=3 (the instance override, not the module default 4) and proposed `ph != 2'h3`. This is a useful example of supplying effective parameters and a concrete spurious witness. It is not evidence that a range contract recovers relations between independently cut state histories.

## Witness-guided admission

Current requests explicitly ask the model to block the supplied CEX/CTI and explain the relevant signals and samples. The native hard gate, not the rationale, decides eligibility. Feed back nonblocking, unknown, invalid-context and independent-proof failures separately. Do not describe an SST endpoint as a reachable bug or ask the model to assume the target while proving H. For current SST2, H constrains the one-sample induction prefix; H=P cannot earn progress by contradicting the endpoint.

Contract refinements can be complementary: HOLD constraints exclude invented output changes, then single-cycle relations exclude impossible combinations of otherwise stable outputs. A batch member that is independently blocking and valid is not thereby needed for P. Broad conjunctions are admissible, but later evaluation should distinguish witness relevance from formula size and redundant support.

Seeded tautology and contradiction controls are explicitly labeled test inputs. The tautology was filtered before provider proof; the contradiction blocked but failed validity. Neither is an observed model-quality failure. Good toy examples include a stronger unconditional range C replacing an enable-guarded range after a new CEX, and a consumer-local H about retained c that does not assume synchronization with abstracted b.

Contract candidates at a module boundary include shared-field equalities, parameter constants, HOLD and input capture. A cheap fact, such as a disabled configuration option, can still exclude a spurious free-output trace. Large conjunctions receive candidate-level proof/blocking credit, not per-conjunct attribution. Local H can relate free outputs of the cut instance to retained state and therefore need not be exportable interface C. A helper can be valid and block its CTI while the original P stays pending. Validity, exclusion of one witness, usefulness to P and comparative speed are separate claims. Model rationales and signal naming alone do not establish any of them.

A signal appearing in a formula is not a complete behavioral constraint: valid, individually blocking contracts can still leave a final trace with output values inconsistent with the checked instruction. Request size and per-invocation input tokens are different measures; in a resumed session the token count also includes the resumed context, so it grows much faster than the request bytes.
