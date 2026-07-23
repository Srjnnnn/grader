# Scorers are registered callables, not classes

## Status

accepted

## Context and decision

A scorer inspects one unit at a declared level and emits zero or more Scores. We had a
genuine choice between making a scorer a **plain function** registered via a `@scorer(...)`
decorator, or a **class** implementing a `Scorer` base type. We chose the function form: a
scorer is any **registered callable**, formalized as a `Scorer` *protocol* rather than a
mandatory base class. The decorator declares the scorer's `level` (and optional step `kind`)
and registers it under a unique name; a class instance still qualifies via `__call__` for
the rare config-heavy scorer.

## Why

The first-cut scorers are reference-free and deterministic — overwhelmingly one-liners
(`did it error`, `are the args valid`, `is this a duplicate call`). The function form keeps
those trivial to write (the whole #4 scorer set stays lean) and *structurally discourages
hidden state*, which protects the determinism guarantee. Config, when a scorer truly needs
it, rides in via a closure or a callable class instance rather than being invited by a
stateful base class.

## Considered and rejected

- **A `Scorer` base class as the primary shape** — cleaner home for per-scorer config, but
  more boilerplate per trivial scorer and it *invites* instance state, which fights the
  determinism the first cut depends on.

## Consequences

- The scorer library and harness build on this: the harness treats a scorer as an opaque
  callable, and the registry keys on the decorator-supplied name (duplicate = error at
  decoration). Changing to a class-first interface later would touch every scorer.
