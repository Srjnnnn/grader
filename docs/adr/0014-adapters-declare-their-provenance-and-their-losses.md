# Adapters declare their provenance and their losses

## Status

accepted — widens the seam ADR-0006 kept thin, and narrows (does not reverse) its
"nothing downstream knows it ran" invariant.

## Context and decision

ADR-0013's tier-2 rule says an adapter carries source information or **declares it dropped**.
A declaration needs somewhere to live, and the obvious homes each break something: putting it
in `session.metadata` lets a scorer read adapter provenance; putting it only in prose makes it
unfalsifiable. We chose to widen the seam.

- **`to_trace` returns the trace plus an `AdapterInfo`** — `{name, version, drops: [{class,
  count}]}`. It is **per-run**, not a static per-adapter declaration, so it reports what *this*
  capture actually lost.
- **`AdapterInfo` lands in the `Report`**, beside `ScorerInfo`. The trace stays clean.
- **`ADAPTERS` maps a name to an `AdapterSpec`** carrying `name`, `version`, and the
  converter, rather than to a bare callable.
- **Drops are always reported and gate only under `--require-lossless`, reusing exit `2`** —
  ADR-0012's shape, verbatim.
- **`AdapterInfo` must be deterministic** — no timestamps, no set iteration order.

**ADR-0006's invariant survives in a narrower form.** It said "the scoring engine, trace
schema, and scorers stay framework-agnostic — nothing downstream knows an adapter ran." The
schema, the engine and the scorers still do not: `run()` takes a `Session`, and `AdapterInfo`
never enters the trace. What changed is that the **`Report` now knows**. The precise
invariant is: *the schema, engine and scorers never know an adapter ran; the Report does.*

## Why

**Per-run rather than per-adapter, because a static declaration tells the docs reader and not
the report reader.** "May drop non-text content blocks" does not tell you whether *this* run
lost anything. The run that matters is the one in front of you.

**In the Report rather than the trace, because `session.metadata` would soften a real
guarantee into a convention.** A scorer *could* read adapter provenance from the trace, and
once one does, the framework-agnostic core is gone. Keeping it out of the trace means the
guarantee is structural rather than a matter of nobody looking.

**Carrying `version`, because it is what makes adapter change detectable.** The adapter
contract ticket assumed `diff` "has no way to detect the mismatch" between adapters. With
`AdapterInfo` in the Report that stops being true: a `Comparison` can see run A came through
`langgraph` v1 and run B through v2, and say *not comparable* instead of reporting an adapter
upgrade as an agent regression. Deriving the version from the package version was rejected on
the facts — `pyproject.toml` has read `0.0.1` across every commit, so it would emit a constant
and carry no signal.

**Gating opt-in, on ADR-0012's argument transferred whole.** grader cannot tell "this drop was
harmless" from "this drop destroyed the evidence" — that depends on what the user is
evaluating, which only the user knows. Content-block flattening is normal, not pathological,
so gating by default would fail healthy runs. Reusing `2` rather than adding a fifth rung: a
capture that lost evidence you required is the same question as a check you required that
never ran — the run did not produce the evaluation you asked for. The flag pairs with
`--require-coverage`: one asserts every check you asked for ran, the other that nothing was
thrown away before the checks ran.

**Named `AdapterInfo` because it is `ScorerInfo`'s twin** — one summary of per-adapter facts
about a run, where `ScoreRecord` and `ErrorRecord` are per-occurrence rows. A reader who knows
one knows the other.

## Considered and rejected

- **Per-adapter, machine-readable declaration**, conformance-tested by feeding fixtures of
  each droppable class — leaves ADR-0006's seam and the trace untouched, and cannot say what
  this run lost.
- **Per-run in `session.metadata`** — zero seam change, at the cost of adapter provenance
  sitting where a scorer can reach it.
- **Prose in `docs/adapters.md` only** — nothing breaks, nothing is testable.
- **The adapter classifies drops by severity**, and only material drops gate — more precise,
  and it invents a severity vocabulary before adapter #2 exists to constrain it, and moves the
  judgement to the adapter author, who does not know the user's eval.
- **Gate on any drop by default** — the shape ADR-0012 already rejected for coverage.
- **Report drops with no flag at all** (YAGNI: no scorer reads a dropped field today) —
  defensible, and it forgoes the `--require-coverage` pairing for a flag that costs almost
  nothing once `AdapterInfo` exists.
- **Naming it `Provenance`** — reads well and over-promises lineage we do not track;
  `AdapterRecord` — wrong family, since Records are per-occurrence rows.
- **Adapters as classes implementing a Protocol** — most extensible, and over-built for two
  functions and no plugin mechanism.

## Consequences

- The report JSON gains a top-level `AdapterInfo`, absent under `--from canonical` — so
  "was this trace adapted at all" becomes answerable from the file.
- `ADAPTERS` changes shape, and `to_trace`'s signature changes, so both are breaking for any
  code that used them directly. `--from` values themselves are unaffected.
- **`version` is bumped by hand** when contract-visible behaviour changes, which is the kind
  of thing that gets forgotten. A content-derived hash was rejected as opaque in a report and
  churn-prone on refactors; the conformance suite's scenario expectations are the natural
  place to notice a bump is due.
- `Comparison` gains a genuine "not comparable" signal it could not previously derive.
