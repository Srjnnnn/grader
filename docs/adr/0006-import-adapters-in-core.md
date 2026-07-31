# Import adapters live in core, surfaced via `grader run --from <format>`

## Status

accepted — reverses the earlier "adapters are out of scope" stance for framework adapters.
Amended by ADR-0014, which widens the `to_trace` seam and narrows the invariant below:
the schema, engine and scorers still never know an adapter ran, but the **Report** does.
Constrained by ADR-0013, which binds what every adapter must decide the same way.

## Context and decision

The first cut treated **import adapters** (foreign run formats → the canonical schema) as
out of scope: the schema was the sole input, adapters lived only as `examples/`, and the
README listed them under future work. That kept the core clean but made scoring a *real*
agent run a two-tool dance (convert with an example script, then `grader run`).

We now **allow import adapters into the core**, bounded deliberately:

- Adapters live in a dedicated **`grader.adapters`** package, one module per source format,
  each exposing `to_trace(capture: dict) -> dict`. They are registered in an `ADAPTERS`
  map.
- They are surfaced only through **`grader run --from <format>`**. The default,
  `--from canonical`, uses no adapter and preserves the original behaviour exactly.
- The scoring engine, trace schema, and scorers stay **framework-agnostic** — an adapter is
  a front-end that produces a canonical `Session`; nothing downstream knows it ran.

The first adapter is **LangGraph** (`--from langgraph`), converting a captured
`result["messages"]` list plus tool schemas.

## Why

The ergonomics win is real: `grader run capture.json --from langgraph` scores a real product
run in one command, which is the whole point of an evaluator people will actually adopt. The
purity cost is contained by the boundary above — adapters are additive, isolated, and opt-in,
so the "own self-describing canonical schema" spine (ADR-0003) is untouched: `canonical`
remains the default and the only format the core scorers ever see.

## Considered and rejected

- **Keep adapters in `examples/` only** — purest, but every user re-implements the
  convert-then-run glue, and the example CLI duplicated grader's own flags/exit codes.
- **A LangGraph-specific subcommand** (`grader langgraph …`) — convenient but doesn't
  generalize; `--from` makes the next adapter (OTel, OpenAI) a one-line registration against
  the same scoring path.

## Consequences

- The README roadmap no longer lists import adapters as wholesale out of scope — LangGraph
  ships; others follow the same `--from` pattern.
- Future adapters may need optional third-party dependencies; the LangGraph one is
  dependency-free (it reads serialized message dicts). Any adapter that needs a heavy dep
  should guard the import so the core install stays lean.
- `--from` values are a public contract (CI wiring depends on them); renaming a format is a
  breaking change.
