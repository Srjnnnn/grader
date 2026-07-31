# The adapter contract binds what scorers read, and forbids inference

## Status

accepted — governs every adapter admitted by ADR-0006.

## Context and decision

One adapter is a set of judgement calls; two adapters are a correctness problem. The
LangGraph adapter decides, implicitly, what becomes a `tool_call`, what counts as a failure,
where ids come from, and where tool declarations come from. Adapter #2 re-litigates every
one of those, and if it answers differently the **same agent behaviour yields a different
Score** — which is the one thing a tool sold on provable verdicts cannot allow.

So the contract's job is **score portability**: a Score means the same thing regardless of
which adapter produced the trace. It is deliberately *not* justified by `grader diff`
comparability — a CI diff compares two runs through the *same* adapter, so adapter
disagreement cancels out there. Portability is the wider and stricter requirement, and
comparability falls out of it.

The contract binds two tiers:

**Tier 1 — semantic rules over the fields scorers read.** Derived from the built-in scorer
set, not invented: `step.kind`, `tool_call.tool` / `.args` / `.error`, step order within a
trajectory, trajectory membership, and `session.tools` (`ToolSpec.name`, `ParamSpec.name` /
`.type` / `.required`). Four rules:

- **Ids.** Adapters never set `id`; grader assigns positionally. A provider's own id goes to
  `metadata.source_id`.
- **Errors.** `error` means *the source runtime reported that the invocation returned no
  usable result*. Adapters never inspect payload contents. A call with no recorded result is
  an error, not a pass.
- **Step kind.** Follows the source's own classification — a tool invocation is `tool_call`,
  provider-marked thinking is `reasoning`, everything else is `message`. Never inferred from
  content text.
- **Tool declarations.** Only from the source's statement of what was *available*. Never
  derived from the calls observed.

**Tier 2 — no silent loss over everything else.** `MessageStep.content`, `.role`,
`ReasoningStep.content`, `tool_call.output`, `session.input`, `trajectory.goal` and all
`metadata` are read by no scorer today. Rather than invent untestable mapping rules for them,
the contract binds one meta-rule: an adapter carries source information or declares it
dropped (ADR-0014).

## Why

**Two tiers, because the fields scorers read is the honest binding surface today and the
wrong one tomorrow.** LLM-judge scorers are in-scope on the roadmap, and a judge reads
exactly the tier-2 columns. Pinning only tier 1 would leave the contract wrong the moment
judges land, by which point four adapters exist — the "cheap now, expensive at four" argument
turned against its own scope. But writing mapping rules for fields nothing reads means
guessing what a judge will need and testing none of it. No-silent-loss is the rule that stays
correct whichever scorer arrives.

**Ids positional, provider id in metadata, because "both cannot be true" was a false
dilemma.** They cannot both be the `id` *field*; `metadata` is untouched by every scorer and
carries the source id losslessly. Ids are consumed in exactly three places — trajectory
attribution (`report.py`'s `owner` map), coverage's distinct-unit count, and error display —
and **none needs cross-run stability**, because ADR-0008 already ruled per-unit cross-run
comparison out of scope. What they *do* need is session-wide uniqueness, which positional
assignment gives by construction and provider ids do not: a reused `tool_call_id` across two
trajectories silently overwrites the attribution map and under-counts coverage. Silent wrong
attribution is the worst failure mode available to this project.

**Errors are transport-only, because payload shapes are per-tool, not per-framework.** An
adapter guessing at `{"error": ...}` conventions is unbounded work with no stable answer, and
it is the single likeliest place for two adapters to disagree. A user who wants business-level
errors judged writes a scorer over `output`, where the judgement is visible and testable.

**A call with no result is an error rather than a pass, because the alternative fails in the
wrong direction.** Today `failed` is `error is not None`, so a call that never came back —
truncated capture, agent killed mid-call — scores as a passing `no_tool_errors`, and a
trajectory ending on one reports `ended_cleanly: True`. An evaluator that calls a crashed run
clean is worse than one that overstates a failure.

**Tool declarations are never inferred, because inference makes the verdict
unfalsifiable.** `known_tool` asks "did the agent call a tool that was actually available?"
If the available set is derived from what was called, the answer is `True` by construction,
forever — and unlike an abstention it would not even surface as silent in coverage. It would
read as a healthy, well-covered run. The same argument voids `arg_validity`: params inferred
from observed args always validate. This is the vacuous-truth failure ADR-0010 and the
Abstention entry already rejected. When declarations are absent, the three tool scorers
abstain and coverage makes that legible.

## Considered and rejected

- **Justify the contract by `diff` comparability** (the framing the ticket opened with) —
  under-covers, because it only needs to pin what reaches an aggregate, and only bites on
  cross-framework diffs, which are rare.
- **Bind the whole schema now**, including content flattening and role assignment — maximally
  future-proof, and untestable: rules for fields nothing reads, guessing at a judge's needs.
- **Bind only what scorers read today** — fully derivable and honest, but has to be reopened,
  with every adapter revisited, when judges land.
- **Adapters surface payload-level errors** — catches real failures the runtime called
  success, at the cost of per-tool heuristics inside adapters.
- **An explicit `incomplete` outcome** distinct from `error` — more truthful than reporting an
  unknown as a failure, and a schema change plus a ruling on how every scorer treats a third
  state. Deferred; see Consequences.
- **Infer tool declarations but mark them inferred** — keeps the trace complete for other
  readers, and adds an inferred/declared distinction every scorer must then respect.
- **Permit heuristic `reasoning` inference** where a source does not mark it — captures more
  on formats with no reasoning concept, and reopens the portability hole it exists to close.

## Consequences

- **The LangGraph adapter is not conformant today.** Four defects, each with a defined fix:
  `_text()` silently drops every non-text content block, including thinking blocks, and the
  adapter never emits a `reasoning` step at all; the example capture's own `_comment` records
  dropping `usage`, `additional_kwargs` and `response_metadata`; provider `tool_call_id`s are
  used as `id`, so a single trace carries mixed id schemes; and an unmatched `tool_call` stays
  `pending` and scores as clean.
- `tests/test_langgraph_adapter.py`'s `s.id == "call_1"` assertions move to
  `metadata.source_id`.
- **A known limitation, deliberately taken:** a never-completed call is reported as *errored*
  when the truth is *unknown*. The `incomplete` third state remains available as a follow-up
  if the conflation ever misleads.
- Trajectory boundaries are **not** settled here — they belong to the boundary ticket, and
  until it lands the conformance suite ships with no multi-trajectory scenario. That gap is
  known, not overlooked.
