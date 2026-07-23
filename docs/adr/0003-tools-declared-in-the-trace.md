# Tool declarations live in the trace, not as external reference data

## Status

accepted

## Context and decision

Reference-free tool checks — is this arg set valid for the tool, was an unknown tool
called — need to know each tool's parameters. The canonical trace carried no such
information: a `ToolCallStep` had only `tool`, `args`, `output`, `error`. We extended the
schema so a **`Session` declares the tools that were available** (`Session.tools`), each a
**`ToolSpec`** (name + a list of **`ParamSpec`**: name, optional JSON `type`, `required`
flag). The arg-validity and unknown-tool scorers then read those declarations off the trace
— no external input, no change to the harness or scorer-context signatures.

## Why

The platform is evaluator-only over its **own self-describing canonical schema**. The
recording already knows which tools were on offer, so the trace should carry them; that
keeps tool checks *deterministic and reference-free* (a trace scores identically anywhere,
with nothing supplied at run time). The alternative — passing a tool registry into `run()`
— would make tool schemas genuine external reference data and grow the harness signature a
tools channel, coupling every scorer invocation to run-time config.

## Considered and rejected

- **Harness-supplied tool registry** (`run(session, scorers, tools=...)`) — keeps the schema
  frozen, but turns tool schemas into per-run reference input and complicates the interface.
- **Full JSON Schema per tool** — expressive but pulls in a `jsonschema` dependency (or a
  partial reimplementation) for power (nested constraints, formats, `oneOf`) irrelevant to
  reference-free arg checking. We chose a lightweight `ParamSpec` (required + optional flat
  type) instead.

## Consequences

- The schema change touches ticket #2's `trace.py` and the fixtures, and future import
  adapters (OTel/LangSmith) must populate `tools` to enable these checks.
- Traces that declare **no** tools are valid; `known_tool` and `arg_validity` simply
  **abstain** on them (nothing to check against), so existing traces gain no spurious
  verdicts.
- `arg_validity` uses a flat type check; note that Python's `bool` is a subclass of `int`,
  so `"number"` typing must reject booleans explicitly.
