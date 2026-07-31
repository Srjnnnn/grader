# grader

The ubiquitous language of `grader`, an evaluator-only platform that ingests recorded
agent traces in a canonical schema and scores them at three levels. Glossary only — no
implementation details.

## Trace hierarchy

**Session**:
A whole recorded interaction, holding one or more trajectories. The outermost trace unit.
_Avoid_: run, conversation, transcript

**Trajectory**:
The ordered path of steps taken to pursue one goal. A session has one or more; one is the
common case.
_Avoid_: path, episode, rollout

**Step**:
A single unit of agent activity within a trajectory. Comes in kinds — `tool_call`,
`message`, `reasoning` — the finest-grained trace unit.
_Avoid_: event, action, turn

**Unit**:
Any single addressable node in the trace tree — a session, trajectory, or step. The thing
a scorer is invoked over.

**ToolSpec**:
A tool the session declared as available, carried in the trace itself — its name and the
specs of its parameters. Declaring tools is what makes tool-name and arg checks
reference-free (the trace is self-describing).
_Avoid_: tool schema, function definition

**ParamSpec**:
One declared parameter of a tool — its name, an optional JSON `type`, and whether it is
`required`. A lightweight contract, deliberately not full JSON Schema.
_Avoid_: field, property, argument schema

## Evaluation

**Scorer**:
A registered callable that inspects one unit at a declared level and emits zero or more
Scores. Carries an [[Effect]]: `pure` scorers are deterministic and do no I/O (every
built-in today); `model` scorers may call a model. The engine itself never does — only a
scorer may.
_Avoid_: check, metric, evaluator, judge

**Effect**:
A scorer's declared purity — `pure` (deterministic, no I/O) or `model` (may call a model /
do I/O). The default is `pure`. The harness keeps a **pure core**: a Run over only `pure`
scorers is a pure function with byte-identical output; `model` verdicts are labelled in the
Report as non-deterministic. This is what lets `grader` admit LLM judges later without the
core losing its provable-verdict guarantee.
_Avoid_: purity flag, side-effect, kind (already taken by Score/Step)

**Level**:
The trace tier a scorer targets — `step`, `trajectory`, or `session`. A step scorer may
further narrow to a step `kind` (e.g. `tool_call`).

**Score**:
A single judgement a scorer emits about a unit — `{ name, value, kind, rationale?, metadata? }`
where `kind` is `numeric[0,1] | boolean | categorical`. Every Score is one of two species,
told apart by nothing but whether it carries a [[Gate]]:

- a **Verdict** carries one, and can therefore fail a build;
- a **Measurement** carries none, and is only ever reported.

`no_tool_errors` is a Verdict; `terminal_step_kind` is a Measurement.
_Avoid_: result, rating, grade

**Gate**:
The threshold a Score carries, above which it is healthy. A gated Score **fails when
`value < threshold`** — one direction, always, which is what [[Positive polarity]] buys.
A boolean is the two-point case (`True` is 1.0, `False` is 0.0), so gating one at `1.0`
means "`False` fails". A categorical has no position on that line and so is structurally
incapable of gating — a Measurement by construction, needing no opt-out.
_Avoid_: threshold (that's the gate's value, not the concept), severity, polarity

**ScoringContext**:
The read-only surroundings handed to a scorer alongside its unit — the unit's ancestors
(trajectory, session) and its position among siblings. Carries no mutable state.
_Avoid_: env, scope

**Abstention**:
A scorer declining to judge a unit it has nothing to say about. Recorded as nothing —
never a zero or a null Score. A [[Roll-up scorer]] abstains only when **every** member of its
population abstains; it never reports an empty population as healthy. "All the calls were to
known tools" is not true of a session that made no calls — it is unanswered, and a Verdict
that passes without having checked anything is worse than no Verdict at all.
_Avoid_: skip, null result, vacuous truth

**Coverage**:
How much of what a scorer was *offered* it actually judged — the units matching its level
(and step kind) against the units it emitted a Score for. The counterweight to
[[Abstention]]: because abstaining is recorded as nothing, a run where every scorer stayed
quiet is otherwise indistinguishable from one where every check passed. Coverage is always
reported; enforcing it is a separate, opt-in act.
_Avoid_: completeness, applicability

**Silent scorer**:
A scorer that was offered units and judged none of them. Not an error — `known_tool` is
correctly silent on a trace that declares no tools — but never something to read as health.
A [[Report]] naming its silent scorers is what makes "nothing was checked" legible next to
"everything passed".
_Avoid_: empty scorer, unused scorer

**Roll-up scorer**:
A session-level scorer that re-derives a step- or trajectory-level concept over the whole
session — `all_trajectories_ended_cleanly` beside `ended_cleanly`. Both express one shared
predicate, invoked at two cardinalities, so the two can never disagree. It exists because an
[[Aggregate]] already publishes the same number but **cannot gate**: only a Score carries a
[[Gate]]. Distinct from an Aggregate — this is a scorer that emits, that one is a summary of
what was emitted.
_Avoid_: aggregate scorer, summary scorer

**ScoreRecord**:
One emitted Score paired with the unit it judges — `{ unit_id, level, score }`. The
harness emits a flat, deterministically-ordered list of these; the report groups them.
_Avoid_: entry, row, result

**ErrorRecord**:
The harness's note that a scorer raised on a unit — scorer name, unit id, and the message.
Distinct from a Score, because a crash is not a verdict. Suppressed by `strict` mode, which
re-raises instead.
_Avoid_: failure, exception score

**Positive polarity**:
The convention that **high is healthy**, at every score kind. A boolean's `value=True` means
the check *passed*; a numeric's `1.0` is perfect health and `0.0` total failure. Every scorer
is named for its healthy state — `no_tool_errors`, `known_tool`, `tool_success_rate` — so a
"rate of bad things" is always renamed to its healthy inverse rather than shipped as-is.
The payoff is that every number in a Report points the same way: a reader, an [[Aggregate]],
and a [[Comparison]] can all read "went down" as "got worse" without consulting per-scorer
metadata.

**Redundant call**:
A `tool_call` that repeats an identical `(tool, args)` call that already **succeeded**
earlier in the same trajectory — the answer was already obtained. Distinct from a Retry.
_Avoid_: duplicate (ambiguous with retry)

**Retry**:
A `tool_call` that repeats an earlier identical call that **errored**. Legitimate, not a
Redundant call — the earlier attempt produced no answer.

**Adapter**:
A front-end that converts one product's run format (e.g. a LangGraph `messages` list) into
a canonical trace, surfaced via `grader run --from <format>`. Adapters are bounded — the
schema, scoring engine, and scorers never know an adapter ran; only the [[Report]] does, via
[[AdapterInfo]]. Every adapter obeys one contract, so a Score means the same thing whichever
adapter produced the trace.
_Avoid_: importer, connector, parser

**AdapterInfo**:
The facts about the adapter that produced a trace — its name, its version, and the [[Drop]]s
it declared — carried in the [[Report]]. The adapter-level twin of `ScorerInfo`: one summary
per run, not a row per occurrence. It is what lets a [[Comparison]] tell "the agent got worse"
from "the adapter changed", with no adapter code loaded.
_Avoid_: provenance, adapter note, metadata

**Drop**:
A class of source information an adapter did not carry into the trace, declared with a count
(e.g. "3 non-text content blocks"). Declaring is the whole point: an adapter may lose
information, but never silently, because a scorer that never sees a field cannot say it was
missing. Always reported; enforced only under `--require-lossless`, on the same reasoning as
[[Coverage]] — grader cannot tell a harmless drop from one that destroyed the evidence.
_Avoid_: loss, omission, discard

**Run**:
One pass of a chosen set of scorers over one parsed trace, producing a stateless report.
Nothing persists between runs.

**Comparison**:
A stateless diff of two or more Reports, keyed by `(scorer, scope)`, reporting per-scorer
Aggregate deltas across runs (`grader diff a.json b.json`). Aggregate-only by design — it
makes no per-unit claims, because units of a non-deterministic agent don't correspond across
runs. Operates purely on Report files the user supplies; stores nothing.
_Avoid_: regression check, comparison run, history

**Report**:
The stateless output of a run — the per-unit ScoreRecords, session and per-trajectory
Aggregates, any ErrorRecords, and the scorers that ran, each named with its [[Level]] and
[[Effect]] rather than by name alone. A Report explains itself: everything needed to read a
verdict — its gate, its scope, whether it was deterministic — is in the file, because
[[Comparison]] consumes report files with no scorer code loaded.
_Avoid_: result, output

**Aggregate**:
A summary of one scorer's Scores within a scope (a trajectory, or the whole session),
shaped by score kind — `pass_rate` for boolean, `mean`/`min`/`max` for numeric, value
`counts` for categorical. Reported, never gating. Carries whether it is **deterministic** —
false once any contributing Score came from a `model` scorer, so a [[Comparison]] can tell a
real regression from a judge changing its mind.
_Avoid_: summary stat, rollup (reserved for [[Roll-up scorer]], which is a scorer, not a
summary)
