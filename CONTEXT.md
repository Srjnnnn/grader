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
A single verdict a scorer emits about a unit — `{ name, value, kind, rationale?, metadata? }`
where `kind` is `numeric[0,1] | boolean | categorical`.
_Avoid_: result, rating, grade

**ScoringContext**:
The read-only surroundings handed to a scorer alongside its unit — the unit's ancestors
(trajectory, session) and its position among siblings. Carries no mutable state.
_Avoid_: env, scope

**Abstention**:
A scorer declining to judge a unit it has nothing to say about. Recorded as nothing —
never a zero or a null Score.
_Avoid_: skip, null result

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
The convention that a boolean Score's `value=True` means the check *passed* (the good
outcome). Every built-in scorer is named for its healthy state — `no_tool_errors`,
`no_duplicate_calls`, `known_tool`, `arg_validity`.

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
scoring engine, schema, and scorers never know an adapter ran.
_Avoid_: importer, connector, parser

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
The stateless output of a run — the scorers that ran, the per-unit ScoreRecords, session
and per-trajectory Aggregates, and any ErrorRecords. Built by `build_report(session,
records)`; serialized to JSON and to a printed summary.
_Avoid_: result, output

**Aggregate**:
A roll-up of one scorer's Scores within a scope (a trajectory, or the whole session),
shaped by score kind — `pass_rate` for boolean, `mean`/`min`/`max` for numeric, value
`counts` for categorical.
_Avoid_: summary stat, rollup
