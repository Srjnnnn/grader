# Session-level roll-ups recompute from the trace, never from other scorers' Scores

## Status

accepted

## Context and decision

A session-level scorer like `all_trajectories_ended_cleanly` restates something the
trajectory-level `ended_cleanly` already decided. The obvious implementation is to let it
read those Scores. It cannot: `_walk` yields the **session first**, then trajectories, then
steps (ADR-0002 pins that ordering as a byte-identical-output guarantee), so a session scorer
runs before any trajectory or step scorer has produced a single Score — and `ScoringContext`
is frozen and carries no scores at all.

We decided session-level roll-ups **recompute from the trace**, sharing a pure predicate with
their lower-level sibling:

```python
def _ended_cleanly(traj) -> bool | None:   # the predicate, defined once

@scorer(level="trajectory")
def ended_cleanly(traj, ctx): ...          # emits per trajectory
@scorer(level="session")
def all_trajectories_ended_cleanly(session, ctx): ...  # emits once, over all
```

The harness is unchanged. Scorers stay independent of one another.

We also fixed **why a roll-up scorer exists at all**, since `aggregates.session` already
publishes the same number: `_exit_code` reads `report.scores` and never looks at aggregates,
so **an Aggregate cannot gate and a Score can**. A session-level roll-up earns its place only
when you want CI to be able to fail on it. Everything else is already in the report for free.
That rule selects three scorers and rejects a mechanical mirror of the whole catalog.

## Why

**Rejecting score-reading is mostly about one failure mode.** Letting session scorers read
prior Scores means inverting the walk to bottom-up and threading accumulated records into the
context — breaking ADR-0002's ordering contract and introducing an implicit dependency graph
between scorers. But the disqualifying part is subtler: scorers are individually selectable
(`grader run --scorer ...`). Run `all_trajectories_ended_cleanly` on its own and it would see
zero trajectory Scores and emit a vacuous `True` — a green build that checked nothing. A CI
gate whose correctness depends on which *other* scorers you happened to select is not a gate.

**The duplication objection is answered by the shared predicate.** The logic lives in one
plain function invoked at two cardinalities, so the two verdicts cannot drift. What is
duplicated is the `@scorer` wrapper, not the judgement.

**Roll-ups are legitimate even when they restate a trajectory verdict.** For a
single-trajectory session — the common case — `all_trajectories_ended_cleanly` is byte-identical
to `ended_cleanly` at a different unit id. We accepted that deliberately: CI wants one
top-line thing to gate on rather than N per-trajectory ones, and the redundant gating costs
nothing, since exit code 1 is exit code 1 and the report shows both reasons.

## Considered and rejected

- **Bottom-up walk + Scores in `ScoringContext`.** The scorer-composition design. Rejected for
  the vacuous-pass failure above, plus the ADR-0002 ordering break and the ordering-dependent
  scorer graph it creates.
- **No session scorers at all; make Aggregates gateable.** `aggregates.session["ended_cleanly"]`
  already computes the roll-up. Rejected in ADR-0009: gates belong on Scores, and an aggregate
  threshold is consumer policy.
- **The strict test — "a session scorer must be one that would be *wrong* to emit
  per-trajectory."** Under it the session level would be near-empty for single-trajectory
  sessions, earning its keep only on cross-trajectory relations. Intellectually cleaner, and
  rejected in favour of the roll-up view for the CI reason above.
- **A mechanical mirror — every scorer gets a session sibling.** Uniform and predictable, but
  it duplicates numbers already in `aggregates.session`, and a session-level
  `terminal_step_kind` is pure noise beside the aggregate that already counts them.
- **`no_cross_trajectory_repeats`** — genuinely session-shaped, since a Redundant call is
  defined *within* one trajectory. Deferred: it is dead code in the single-trajectory common
  case, and "the same work" across trajectories with different goals needs its own domain
  decision.

## Consequences

- The built-in catalog roughly doubles over time — most concepts get a trajectory scorer and a
  session roll-up — and every scorer author must decide whether to write both.
- Scorer names are globally unique (`scoring.py` raises on duplicate registration), so a
  session roll-up cannot reuse its sibling's name. Hence the `all_*` prefix; it is a
  constraint, not a style choice.
- The first set is three: `all_trajectories_ended_cleanly` and `all_tools_known` (boolean,
  `fails_below=1.0`) and `tool_success_rate` (numeric). All abstain on an empty population.
- `tool_success_rate` gates identically to the step-level `no_tool_errors` today. It earns its
  place under `diff`: 0.6 → 0.9 is a visible improvement where a boolean pass-rate only says
  failures still exist.
- Cost and latency roll-ups remain impossible — the schema carries no timestamps or token
  counts, *and* `numeric[0,1]` cannot express a count or a duration. They need a schema change
  and a Score-kind change; two tickets away, not one.
