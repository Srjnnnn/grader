# Deterministic-first: the engine is pure, scorers carry an effect tag

## Status

accepted — reframes the "evaluator-only, never calls a model" invariant from a permanent
property into an engine-level guarantee, and re-scopes `grader` from a deterministic
analyzer to a deterministic-*first* platform.

## Context and decision

The first cut stated a flat invariant: `grader` "never runs an agent, calls a model, or
invokes a tool itself." At the same time the roadmap listed **LLM-as-judge scorers** as a
future effort. These contradict: an LLM-judge scorer is, by definition, a scorer that calls
a model. The invariant was really describing *the current set of built-in scorers*, not the
architecture — a scorer is a registered callable `(unit, ctx) -> Score`, and nothing stops
that callable from doing I/O.

We resolve the contradiction in favour of the platform reading:

- **`grader` is a deterministic-first evaluation platform.** LLM-judged and reference-based
  scorers are deferred but **in-scope descendants** behind the same scorer interface and
  report — not a separate product.
- **The invariant moves down a level.** The *engine* (the schema, the `run()` harness, the
  report builder) never runs an agent, calls a model, or invokes a tool. An individual
  **scorer** may — that is the only place effects are allowed to enter.
- **Scorers carry an effect tag** at registration: `pure` (deterministic, no I/O — the
  default) or `model` (may call a model / do I/O). The tag is added **now** as a no-op
  marker on today's all-`pure` scorer set, so the seam exists before the first judge ships.
- **The purity guarantee is scoped, not dropped.** `run()` over `pure` scorers stays a pure
  function with byte-identical output — that default is preserved. The report **labels**
  verdicts produced by `model` scorers so consumers can tell provable verdicts from
  model-judged ones. `strict` mode and the exit-code contract keep their crisp meaning for
  the pure core.

## Why

The credibility of the whole design — the pure `run()`, byte-identical output, the
exit-code-2-means-couldn't-score contract, the pydantic-only core — rests on determinism.
Dropping that promise wholesale to admit judges would forfeit `grader`'s single most
valuable property. Making determinism a **per-scorer property the engine tracks and
surfaces** keeps the provable-only default intact for people who want it, while quarantining
the messiness of model calls (non-reproducibility, latency, secrets, rate limits) behind a
clearly-labeled scorer category instead of letting it leak into the core.

## Considered and rejected

- **Deterministic is the permanent identity; LLM-judge is a sibling product.** Cleanest
  purity story, but a needless fork: the schema, levels, harness, and report are exactly
  what a judge wants to reuse. Rejected in favour of one platform with a tagged effect
  boundary.
- **One undifferentiated scorer bag; drop the purity promise.** Simplest interface, but it
  throws away reproducibility and leaves CI unable to trust an exit code.
- **Force judges to be deterministic via response caching.** Reproducibility-by-memoization
  is a good *optional* add-on later, but making the core guarantee depend on cache warmth is
  too weak a foundation to be the primary promise.

## Consequences

- The README's unqualified "the same trace and scorers always produce byte-identical output"
  must be rewritten to scope the guarantee to `pure` scorers.
- The scorer registration API grows an effect field; every current built-in is `pure`.
- The report gains a way to mark which verdicts came from a `model` scorer.
- A future judge map inherits a ready seam: it adds `model` scorers and a client/secrets
  story, without touching the pure core.
