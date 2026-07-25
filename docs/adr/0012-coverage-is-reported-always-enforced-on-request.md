# Coverage rides on ScorerInfo, is always reported, and gates only on request

## Status

accepted — extends ADR-0005 (exit codes) and ADR-0011 (the ScorerInfo record)

## Context and decision

Abstention is recorded as nothing (ADR-0010 chose it over vacuous truth). The cost is that a
Report cannot distinguish **"every verdict passed"** from **"nothing was checked"**: a trace
with no tool calls produces no Scores from the tool-facing scorers, no aggregates, and exit
`0`. A green run that verified nothing looks exactly like a clean one.

We added **coverage** — per scorer, how many units it was *offered* versus how many it
judged. Three decisions:

**1. It rides on `ScorerInfo`,** which ADR-0011 already introduced, gaining `eligible` and
`judged` (and a derived `silent`). No new top-level field.

**2. Eligibility is counted from the trace, not the record stream,** via `eligibility()` in
the harness, sharing the `applies_to()` filter that `run()` itself uses.

**3. It is always reported, and gates only under `--require-coverage`, reusing exit code 2.**
A silent scorer prints under "Not evaluated:" in the summary and appears in the JSON on every
run; nothing about today's exit codes changes unless the flag is passed.

## Why

**On `ScorerInfo`, because coverage is a fact about a scorer in a run** — exactly what that
record already describes. A parallel top-level structure keyed by scorer name would be a
second thing to keep in sync, which is the objection that killed the `effects` dict in
ADR-0011.

**Counted from the tree, because the denominator is unrecoverable from records.** A scorer
that abstained everywhere leaves nothing in the stream — that is the whole problem — so
eligibility has to come from the walk. Extracting `applies_to()` means the count and the run
apply one filter rather than two that can drift, the same shared-predicate discipline as
ADR-0010.

**Opt-in, because a silent scorer is not always wrong.** `known_tool` is *correctly* silent
on a trace that declares no tools; `arg_validity` is correctly silent when nothing is
declared. grader cannot tell "this check does not apply here" from "this check should have
run and didn't" — that depends on what the user expected, which only the user knows. Gating
by default would fail builds on traces that are entirely healthy, and the fix would be to
stop asking for the scorer, which is worse than the disease. Making it a flag puts the
judgement where the knowledge is.

**Reusing `2` rather than adding `4`.** ADR-0005 defines `2` as "grader could not score
cleanly", and a check you explicitly required that never ran is that same question — the run
did not produce the evaluation you asked for. ADR-0011 had just added `3`; a fourth code for
a neighbouring meaning would make the ladder harder to remember without making it more
precise.

## Considered and rejected

- **Gate on silence by default.** Closes the hole with no flag to remember. Rejected: it
  fails healthy traces, and grader has no way to tell an inapplicable check from a missing
  one.
- **A new exit code for "could not evaluate".** More precise, and rejected as splitting hairs
  with `2` one ticket after `3` was added.
- **A separate top-level `coverage` field.** Rejected as a second structure keyed by scorer
  name, for the reason ADR-0011 gave.
- **Coverage as a bare list of silent scorer names.** Simpler, but throws away the
  denominator — "judged 0 of 12" and "judged 0 of 1" are very different signals.
- **Counting eligibility inside `run()` and returning it alongside records.** Would avoid a
  second walk, but changes the harness's return type, which ADR-0002 pins as a flat list.

## Consequences

- `ScorerInfo` gains two fields, so the report JSON changes shape again — the third such
  change in three tickets. It defaults to `0/0`, so a report built without the new counts
  still validates.
- `build_report` walks the trace a second time (once for trajectory attribution, once for
  eligibility). Fine at current trace sizes; a fused walk is available if it ever matters.
- The hole is now *visible* by default but still *open* by default: without the flag, a run
  where every scorer is silent still exits `0`. That is deliberate, and it means CI pipelines
  wanting the guarantee must opt in.
- `judged` counts **units**, not Scores, so a scorer emitting several Scores for one unit
  still counts that unit once. This keeps `judged <= eligible` true by construction.
