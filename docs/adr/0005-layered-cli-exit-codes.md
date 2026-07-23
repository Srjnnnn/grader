# The CLI uses layered exit codes: 0 clean, 1 failed verdict, 2 could not score

## Status

accepted

## Context and decision

`grader run` needs an exit code that is useful in CI. We chose a **layered** scheme rather
than a flat pass/fail or an operational-only code:

- **`0`** — the run completed and **every** boolean verdict passed.
- **`1`** — the run completed but **at least one boolean Score is `False`** (the evaluated
  agent has issues).
- **`2`** — grader **could not score cleanly**: the trace was invalid/unparseable, or a
  scorer raised (an `ErrorRecord` is present).

## Why

The two failure modes are different questions. A `2` means "fix your grader or your trace";
a `1` means "look at your agent." A flat scheme (anything non-zero = `1`) conflates them, so
a scorer bug would look like an agent defect. An operational-only code (verdicts never gate)
would make the tool useless as a CI gate — which the ticket explicitly wanted.

## Considered and rejected

- **Operational-only** — `0` unless grader itself failed; verdicts never affect the code.
  Predictable but not a gate.
- **Flat verdict-sensitive** — `0` if all passed, `1` for everything else. A gate, but hides
  the grader-broke-vs-agent-misbehaved distinction.
- **Per-scorer severity** (only "hard-fail" scorers trip the code) — deliberately deferred.
  It needs its own `severity` / `--fail-on` decision; the first cut gates on **every** failed
  verdict.

## Consequences

- Integrators depend on the specific codes; changing them later breaks CI wiring, so they
  are a public contract.
- Because every `False` gates `1`, a run with any imperfection is non-zero by default; a
  future `--fail-on`/severity flag can relax this without changing the default meaning.
