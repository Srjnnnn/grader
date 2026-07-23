# The harness emits a flat list of ScoreRecords, not a score-annotated tree

## Status

accepted

## Context and decision

The trace is a tree — `Session ⊇ Trajectory ⊇ Step`. When the run harness scores it, the
results could either hang off the tree (each unit annotated with its Scores) or be collected
into a **flat, ordered list of ScoreRecords** (`{ unit_id, level, score }`). We chose the
flat list. Ordering is deterministic: **tree order** (session → each trajectory → each step)
as the outer key, **scorer registration order** as the inner key, so the same trace and
scorers produce byte-identical output.

## Why

The flat list is the lowest-commitment grain. The report (#5) can group it any direction —
by unit, by scorer, by level, "worst failures first" — as a pure transform, without the
harness having pre-chosen one grouping. It keeps the harness a pure
`Session + scorers → list[ScoreRecord]` function, and it is trivially serializable.

## Considered and rejected

- **Score-annotated tree** — reads naturally and mirrors the hierarchy, but bakes one
  grouping into the harness output; any cross-cutting report view has to flatten it back
  out.
- **Nested by scorer** (`{scorer_name: [scores]}`) — convenient for "how did scorer X do
  everywhere," awkward for per-unit views. Same one-grouping problem, other axis.

## Consequences

- The report and CLI consume this list directly; changing the harness output grain later
  would ripple into both. Error records from failed scorers are a distinct kind of entry in
  the same stream (see the strict/isolate error policy), not Scores.
