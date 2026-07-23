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

## Evaluation

**Scorer**:
A registered callable that inspects one unit at a declared level and emits zero or more
Scores. Reference-free and deterministic in the first cut.
_Avoid_: check, metric, evaluator, judge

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

**Run**:
One pass of a chosen set of scorers over one parsed trace, producing a stateless report.
Nothing persists between runs.
