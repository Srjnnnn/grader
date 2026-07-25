# Effect surfaces in the Report, and a failed `model` verdict exits 3

## Status

accepted — extends ADR-0005 (exit codes) and ADR-0007 (the effect boundary)

## Context and decision

ADR-0007 established that scorers carry an **effect** — `pure` (deterministic, no I/O) or
`model` (may call a model) — and `CONTEXT.md` has described it since. It was never
implemented: `scorer(*, level, kind, name)` had no `effect` parameter, so the repo documented
a guarantee its code did not make. We implemented it in full rather than as the no-op marker
ADR-0007 anticipated, because the parts that make the tag *useful* are the parts that change
shapes other things depend on, and deciding them later would mean breaking those shapes twice.

Three decisions:

**1. `@scorer` takes `effect: Literal["pure", "model"] = "pure"`,** stored on the function
alongside `level` and `kind`. Effect is a property of the scorer, not of an individual
verdict.

**2. The Report names each scorer with its level and effect** — `scorers` becomes a list of
records (`{name, level, effect}`) rather than a list of bare strings. **And the Aggregate
carries `deterministic`**, false once any contributing Score came from a `model` scorer.

**3. `grader run` gains exit code `3` — "a non-deterministic verdict failed".** Precedence is
`2 > 1 > 3`:

- `0` clean
- `1` a **`pure`** verdict failed — a reproducible defect in the evaluated agent
- `2` grader could not score cleanly — bad trace, or a scorer raised
- `3` **only** `model` verdicts failed — a judge's opinion, not reproducible

## Why

**Effect on the scorer record, not on every Score,** because it is static per scorer, unlike a
gate, which ADR-0009 deliberately allows to vary per emission. `grader diff` keys on
`(scorer, scope)` (ADR-0008), so scorer-level metadata is exactly the grain it consumes.

**The Aggregate needs its own flag** because that is where the guarantee is actually consumed.
Knowing scorer `X` is `model` does not protect the reader of a `NumericAggregate` built from
its verdicts — nothing in that aggregate's shape says it is unreproducible, and a diff is
aggregate-only. Requiring every consumer to re-derive determinism by joining scorer names is
asking each of them to get it right; the one that matters most, `diff`, is the one where
getting it wrong silently reports a phantom regression. Putting the flag on the aggregate
makes the property travel with the number.

**A third exit code, rather than letting judges gate as `1`.** A `model` verdict returning
`False` fails a build non-reproducibly: same trace, same command, different exit code on a
rerun. Folding that into `1` would make `grader run`'s exit code stop being a function of the
trace, leaving ADR-0007's determinism guarantee true of the *report* but false of the thing CI
actually reads. ADR-0005 chose layered codes precisely because "the two failure modes are
different questions"; "a judge thinks your agent misbehaved, but this verdict is not
reproducible" is genuinely a third question. Teams opt in with
`[ $code -eq 1 ] || [ $code -eq 3 ]`, or ignore `3` while a judge is still earning trust.

## Considered and rejected

- **The no-op marker only** — add `effect=` to `@scorer` and stop, exactly as ADR-0007
  described. Five lines, makes the glossary honest, and its value is behavioural: no scorer
  gets written without someone considering its effect. Rejected because the report shape is
  the expensive half, and landing it later means a second break of a contract `diff` reads.
- **Defer entirely to its own ticket.** Cleanest scope, but leaves `CONTEXT.md` and the map
  describing code that does not exist for another cycle.
- **Keep `scorers: list[str]`, add a parallel `effects: dict[str, str]`.** Additive and
  non-breaking, but two structures keyed by scorer name that can fall out of sync.
- **Stamp effect on every ScoreRecord.** Maximum granularity, self-labelling rows; rejected as
  repeating one static fact on every row of the report.
- **`model` verdicts gate as `1`.** Simplest, zero code. Rejected for the flaky-gate reason
  above — and note that deciding nothing *is* this option, since `_exit_code` does not consult
  effect.
- **`model` verdicts never gate.** Keeps the exit code perfectly deterministic, at the cost of
  pre-emptively neutering the judges this whole seam exists to admit.

## Consequences

- Exit code `3` is a public contract for a scorer species that does not exist yet. If judges
  land differently than expected, `3` is already in someone's CI script.
- The report JSON changes shape twice in one ticket (`Score.fails_below` from ADR-0009, and
  `scorers` + `Aggregate.deterministic` here). Both are contract breaks (ADR-0004), taken
  together while there are no external consumers.
- `deterministic` must be computed where aggregates are built, which means `build_report`
  needs the scorers' effects — it can no longer be derived from records alone.
- **`ScoreRecord` gained `scorer_name`, which this decision did not anticipate.** Aggregates
  group by *score name*, but effect is a property of the *scorer*, and a scorer may emit
  several differently-named Scores — so score name cannot attribute a verdict to its author.
  Without the field, `deterministic` would have had to be guessed by name-matching, silently
  wrong for any multi-verdict scorer. `ErrorRecord` has carried `scorer_name` since ADR-0002;
  this removes an asymmetry rather than inventing one, but it is a third change to the record
  stream in one ticket and worth naming as such.
- Every built-in today is `pure`, so `deterministic` is `true` everywhere and `3` is
  unreachable until the first judge ships. The machinery is inert but exercised by tests.
