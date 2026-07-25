# Cross-run comparison is in-scope, stateless, and aggregate-only

## Status

accepted — pulls cross-run comparison in from "out of scope" while keeping run persistence
out.

## Context and decision

`grader`'s CI value proposition (the layered exit codes) implies regression detection —
"did this PR make the agent worse?" — which a purely stateless, single-run tool cannot do.
We bring **cross-run comparison** in-scope, but bounded so it does not drag in persistence:

- **`grader diff a.json b.json`** (and a `--baseline` flag) is a **pure function of two (or
  N) report files**. No database, no stored run history — the reports are the composable
  unit the user already has.
- **Comparison is aggregate-only.** It compares report **Aggregates** keyed by
  `(scorer, scope)` — session-level and per-stably-named-trajectory — and reports per-scorer
  deltas. It makes **no per-unit regression claims**.
- **Run persistence stays out of scope** (its own future effort): `diff` operates on files
  the user supplies; `grader` never stores or queries a history of runs.

## Why

Individual units are not comparable across runs of a non-deterministic agent. IDs are
positional (`step-0.2`), the agent takes a different path each run (different step count,
order, args), so `step-0.2` in run A and run B are different decisions — a per-unit diff
reports noise as signal. What *is* stable across runs is the aggregate layer, keyed by
scorer name and scope. Aggregate deltas ("`no_tool_errors` pass-rate went 0.9 → 0.7") are
both feasible statelessly and consistent with `grader`'s provable-verdict brand, and they
answer the actual CI question without pretending to a precision the data can't support.

## Considered and rejected

- **Heuristic per-unit alignment** (match by tool+args hash / position) — richer when it
  works, but a fuzzy-matching subsystem whose silent mismatches would put unprovable claims
  in a tool sold on provability.
- **Require a stable semantic key per unit** (a `case_id` from a fixed eval dataset) — the
  *right* shape for per-unit comparison, but it reintroduces the datasets / fixed-eval-set
  machinery. Deferred: this is what `diff` grows into once reference-based/dataset scoring
  lands, not what it launches as.

## Consequences

- `diff` reuses the existing `Report` JSON as its only input contract — no new storage.
- Per-trajectory comparison is only meaningful where trajectory identity is stable (e.g. a
  hand-authored `goal`); positionally-named trajectories compare at session scope.
- The README's CI story must stop implying regression-gating that a single run can't do, and
  point at `diff` for it.
