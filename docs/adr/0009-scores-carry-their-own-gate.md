# A Score carries its own gate, and every gate points the same way

## Status

accepted

## Context and decision

Until now, whether a Score could fail a build was implicit in its `kind`: `_exit_code` gated
on `kind == "boolean" and value is False`, and numerics and categoricals could never fail CI
no matter how bad the number was. That worked by accident rather than by design, and it left
`terminal_step_kind` — a categorical that deliberately reports a fact rather than a
judgement — sitting outside the glossary's definition of a Score as "a verdict".

We made the distinction explicit. A **Score carries its own gate**, as a single optional
field on the Score itself:

```python
fails_below: float | None = None
```

Three decisions are packed into that one line:

- **The gate lives on the Score, not on the scorer.** Not `@scorer(fails_below=0.8)`.
- **The rule is always `value < threshold`.** One comparator, one direction, no operators.
  This requires **[[Positive polarity]] extended to numerics**: `1.0` is always healthy, so a
  "rate of bad things" is renamed to its healthy inverse (`tool_error_rate` →
  `tool_success_rate`) rather than shipped with a reversed comparison.
- **A boolean is the two-point case of the same rule** — `True` is 1.0, `False` is 0.0, so
  `fails_below=1.0` means exactly today's "`False` fails". Booleans **default** to `1.0`;
  numerics and categoricals default to `None`.

A Score with a gate is a **Verdict**; a Score without one is a **Measurement**. A categorical
has no position on a number line, so it is structurally incapable of gating and needs no
opt-out flag.

## Why

**On the Score, because report files must explain themselves.** `grader diff` is a pure
function of report files (ADR-0008), run with no scorer code loaded. If the threshold lived
in a decorator, a `0.75` in `report.json` would be uninterpretable without importing the
scorer that produced it — and two people diffing the same two files with different versions
of `grader` installed would disagree about what regressed. The whole design leans on reports
being self-contained; a gate that lives only in Python punches a hole in that. It also keeps
the harness dumb: `_invoke` still only calls and wraps, never rewrites Scores. And because a
scorer may return a *list* of Scores (ADR-0002), a per-Score gate is the only grain that can
give two verdicts from one scorer two different thresholds.

**One direction, because Aggregates and Comparisons read numbers they cannot interrogate.**
A diff is aggregate-only; it sees a delta, not a scorer. If direction were per-scorer, every
consumer would have to look up each scorer's polarity before deciding whether `-0.2` was good
news. Making `1.0` universally healthy buys a property worth more than the flexibility: every
number in a grader report points the same way. The price is a permanent naming discipline —
scorers must be named for their healthy state, forever, including future judge-backed ones.

**Booleans default to gating, because the two failure modes are not symmetric.** A
Measurement that accidentally fails a build is loud and gets fixed the same afternoon. A
Verdict that silently never gates hides real agent regressions indefinitely, because nobody
investigates a green build. Defaulting booleans to `1.0` preserves ADR-0005's contract
exactly — every `False` still gates — and costs one `model_validator` that distinguishes
"omitted" from "explicitly `None`" via `model_fields_set`.

## Considered and rejected

- **Leave it implicit; fix only the glossary** (name boolean = gating, numeric/categorical =
  reported). Zero code, and it describes an invariant the code already enforced. Rejected
  because it makes numeric Scores permanently second-class: `tool_success_rate = 0.05` could
  never fail a build, and there would be no mechanism short of `--fail-on` to change that.
- **A `gating: bool` field alongside `fails_below`.** Reads more naturally, but creates four
  kind×field combinations of which two are nonsense the type system would happily accept: a
  `gating=True` numeric with no threshold, and a `fails_below` on a boolean. The unified
  threshold makes invalid states unrepresentable.
- **A full predicate per scorer** — `gate=("lt", 0.8)`, or a lambda. Handles both directions
  so `tool_error_rate` could keep its name. Rejected with the naming discipline above: it
  moves the cost from four renames now to every consumer forever.
- **Gateable Aggregates instead of gated Scores** — put the threshold on the roll-up, which is
  where CI wants a top-line number anyway. Rejected because a pass-rate threshold is consumer
  *policy*, not something a scorer can declare, and it splits gating across two types.
- **`--fail-on` / per-scorer severity.** Still deferred, as in ADR-0005. This ADR decides
  where a gate *lives*, not how a consumer overrides one.

## Consequences

- `Score` gains a field, so the report JSON changes shape. It is a public contract
  (ADR-0004); this is a deliberate break, taken while there are no external consumers.
- Every boolean built-in now states `fails_below=1.0`. It is cryptic on first read and needs
  a docstring line explaining that booleans are the two-point case.
- Nothing prevents a scorer emitting `fails_below=0.8` on one unit and `0.5` on the next. The
  per-Score grain makes that expressible; consistency is convention, not type-enforced.
- The first gated numeric, `tool_success_rate`, ships at `fails_below=1.0` — the only
  non-arbitrary threshold available, since any looser value is a policy guess with no way for
  a consumer to override it until `--fail-on` exists.
