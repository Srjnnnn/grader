# The report aggregates per scorer, at session and per-trajectory scope

## Status

accepted

## Context and decision

The harness emits a flat `list[ScoreRecord]` (ADR-0002); the report has to turn that into
something a person or CI can read. The map left "cross-level aggregation rules" unspecified.
We decided the report carries **both** the per-unit detail (the ScoreRecords, dumped as-is)
**and** aggregates, where an **Aggregate rolls up one scorer's Scores within a scope** — each
**trajectory** and the **whole session**. The aggregate's shape is keyed by score kind: a
`BooleanAggregate` (`passed`/`total`/`pass_rate`), a `NumericAggregate`
(`mean`/`min`/`max`/`count`), or a `CategoricalAggregate` (`counts`), modelled as a
discriminated union on `kind` (mirroring how `Step` is done in the trace schema).

Because a flat `ScoreRecord` does not name its parent trajectory, the builder takes the
session too — `build_report(session, records)` — and walks the tree to attribute each step
to its trajectory. This keeps `ScoreRecord` unchanged.

## Why

Per-trajectory aggregates localize a problem that a session-wide number blurs ("trajectory
`traj-book`: `no_tool_errors` 1/2" vs a vague "3/5"). Keeping the per-unit detail alongside
the aggregates means the JSON is both drill-down-able and summarizable without a second run.
A kind-keyed discriminated union gives each score kind a precisely-typed summary instead of
a loose dict, and the same aggregation function serves both scopes.

## Consequences

- Report consumers (the CLI summary, and any later tooling) depend on this JSON shape; the
  session/trajectory split and the per-kind aggregate fields are the stable contract.
- The full per-unit `scores` list is kept even for large traces in the first cut; a
  `--summary-only` mode is a later extension if reports get big.
- Trajectory- and session-level scorers (future tickets) slot into the numeric/categorical
  aggregate branches without changing this model.
