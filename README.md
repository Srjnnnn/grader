# grader

A deterministic-first **evaluator for agentic AI traces** — a small Python library plus a
thin CLI that scores an already-recorded agent run and tells you where it went wrong. Every
verdict it ships today is deterministic and reference-free: no ground-truth labels, no LLM
judge, reproducible byte-for-byte.

`grader` is **evaluator-only**: it ingests traces that were recorded elsewhere and never
runs an agent itself. That invariant lives at the *engine* level — the schema, harness, and
report builder do no I/O and never call a model. A *scorer* is the only place an effect could
enter: today every scorer is pure (deterministic, no I/O), and the interface is deliberately
built to admit model-calling scorers (LLM judges) later without the pure core losing its
guarantees. It scores at three levels —

- **step / tool** — a single agent decision (which tool, which args, did it error),
- **trajectory** — the ordered path of steps taken to pursue one goal,
- **session** — the whole interaction, which may hold one or more trajectories —

and emits a **stateless per-run report** (machine JSON + a readable summary). Nothing
persists between runs.

---

## Install

Requires Python ≥ 3.10. The only runtime dependency is `pydantic`.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .            # installs the `grader` command
pip install -e ".[dev]"     # …plus pytest, for running the test suite
```

Every command below can also be run without installing the console script, via
`python -m grader …`.

---

## Quickstart

Score a trace with every built-in scorer and print a summary:

```bash
grader run examples/support_agent_session.json
```

```
Session sess-support — 12 scorer(s), 77 score(s), 0 error(s)

Session aggregates:
  all_trajectories_ended_cleanly: 0/1 passed (0%)
  all_tools_known: 0/1 passed (0%)
  tool_success_rate: mean 0.43 (min 0.43, max 0.43, n=1)
  ended_cleanly: 2/4 passed (50%)
  terminal_step_kind: message=4, tool_call=1
  no_redundant_calls: 3/4 passed (75%)
  bounded_retries: 3/4 passed (75%)
  no_tool_errors: 6/14 passed (43%)
  no_duplicate_calls: 13/14 passed (93%)
  arg_validity: 10/13 passed (77%)
  known_tool: 13/14 passed (93%)
  no_looping: 1/2 passed (50%)

Trajectory traj-lookup:
  ended_cleanly: 1/1 passed (100%)
  …
```

That trace ships with the repo: one support session whose five trajectories isolate one
failure mode each, so every built-in scorer fires. [`examples/`](examples/) reads it
scorer by scorer.

Emit the machine-readable report instead, or write it to a file, or run a subset of
scorers:

```bash
grader run trace.json --json              # JSON report to stdout (for piping)
grader run trace.json -o report.json      # write JSON to a file (summary still printed)
grader run trace.json --scorer no_tool_errors --scorer arg_validity
```

Score a **real agent run** directly by converting it on the way in with `--from`:

```bash
grader run capture.json --from langgraph  # a captured LangGraph run → scored
```

`--from canonical` (the default) expects a trace already in the schema; other values run an
import adapter (`grader.adapters`) first. See [`examples/`](examples/) for a worked trace that
exercises every built-in scorer (one failure mode per trajectory), custom scorers run
alongside the built-ins, and capturing a LangGraph run end to end.

Every adapter obeys one **contract** ([`docs/adapters.md`](docs/adapters.md)), so a score
means the same thing whichever adapter produced the trace — an adapter never invents tool
declarations, never interprets a tool's payload to decide it failed, and never assigns its
own unit ids. The report names the adapter and its version, and lists anything the adapter
could not carry across:

```
Dropped by adapter langgraph:
  non_text_content_block: 1
```

Drops are always reported and never fail a run on their own, on the same reasoning as
coverage below — grader can't tell a harmless drop from one that threw away the evidence.
When you need the guarantee, ask for it:

```bash
grader run capture.json --from langgraph --require-lossless   # exit 2 if anything was dropped
```

### Exit codes

The exit code is layered so CI can tell "the agent misbehaved" apart from "grader
couldn't score this":

| Code | Meaning |
|------|---------|
| `0`  | Clean run — every verdict passed. |
| `1`  | Ran fine, but at least one **`pure`** verdict **failed** (look at your agent). |
| `2`  | Could **not score cleanly** — invalid/missing trace, or a scorer crashed (fix your grader/trace). |
| `3`  | Only **`model`** verdicts failed — a judge's opinion, which a rerun could reverse. |

Precedence is `2 > 1 > 3`. `3` exists so a non-reproducible verdict never masquerades as a
reproducible defect; gate on it explicitly when you're ready to trust a judge:

```bash
grader run trace.json; code=$?
[ $code -eq 1 ] || [ $code -eq 3 ] && echo "quality gate failed"
```

A single run gives you **absolute** gates ("zero tool errors", "pass-rate must be 100%").
Catching a *regression* — "this PR made the agent worse than before" — means comparing two
runs, which is a stateless diff of their reports (`grader diff`, on the roadmap), not
something one run's exit code can tell you.

---

## The trace format

A trace is a JSON tree: **`Session` ⊇ `Trajectory` ⊇ `Step`**, one-to-many at each
boundary. A session usually holds exactly one trajectory. Steps are a discriminated union
on `kind` — `tool_call`, `message`, or `reasoning`.

IDs are optional when hand-authoring; any you omit are assigned positionally (`traj-0`,
`step-0.2`) so every unit is addressable. Unknown fields are rejected, so a malformed trace
fails loudly at the boundary.

```json
{
  "id": "sess-restaurant",
  "input": "Book me a table for two tonight in Berlin",
  "tools": [
    {
      "name": "book_table",
      "params": [
        { "name": "restaurant", "type": "string", "required": true },
        { "name": "party_size", "type": "number", "required": true }
      ]
    }
  ],
  "trajectories": [
    {
      "id": "traj-book",
      "goal": "Book a restaurant table",
      "steps": [
        {
          "kind": "reasoning",
          "content": "I'll try to book Osteria."
        },
        {
          "kind": "tool_call",
          "tool": "book_table",
          "args": { "restaurant": "Osteria", "party_size": 2, "time": "20:00" },
          "output": null,
          "error": "no availability at requested time"
        },
        {
          "kind": "message",
          "role": "assistant",
          "content": "Sorry, Osteria is fully booked tonight."
        }
      ]
    }
  ]
}
```

### Declaring tools

The optional `tools` block on a `Session` makes the trace **self-describing**, which is
what keeps tool checks reference-free (nothing external is supplied at scoring time). Each
tool declares its parameters with an optional JSON `type`
(`string` / `number` / `boolean` / `object` / `array`) and a `required` flag (default
`true`). A trace that declares **no** tools is still valid — the tool-schema scorers simply
stay silent on it (see below).

---

## Built-in scorers

Every scorer is **positive-polarity**: high is healthy. `value=true` means the check
*passed*, and a numeric `1.0` is perfect health — so a "rate of bad things" is always named
as its healthy inverse (`tool_success_rate`, never `tool_error_rate`). The payoff is that
every number in a report points the same way.

**Step/tool level** — one verdict per `tool_call` step:

| Scorer | `true` when… | Abstains when… |
|--------|--------------|----------------|
| `no_tool_errors` | the call reported no `error` | — |
| `no_duplicate_calls` | the call does **not** redundantly repeat an earlier **successful** identical `(tool, args)` call in the same trajectory (a retry *after an error* is fine) | — |
| `arg_validity` | the args satisfy the tool's declared spec — no missing required param, no undeclared param, no type mismatch (`true` booleans do **not** satisfy `number`) | no tools declared, or the tool isn't declared |
| `known_tool` | the called tool is in the session's declared tool set | no tools declared |

**Trajectory level** — one verdict per path, seeing the ordered sequence:

| Scorer | Emits | Abstains when… |
|--------|-------|----------------|
| `ended_cleanly` | `true` when the path's **last** `tool_call` did not error | the trajectory made no tool calls |
| `no_redundant_calls` | `true` when no call re-asked a question an earlier **successful** call already answered | the trajectory made no tool calls |
| `no_looping` | `true` when the path does not run the same **block of ≥2 calls** twice in a row (A→B→A→B) | fewer than 4 tool calls — too short to contain an adjacent repeat |
| `bounded_retries` | `true` when no `(tool, args)` was attempted **3+** times while never succeeding | the trajectory made no tool calls |
| `terminal_step_kind` | the `kind` of the final step, as a **measurement** — whether trailing off in a `tool_call` rather than concluding with a `message` is a problem depends on the agent, so it states the shape and lets you judge | the trajectory is empty |

The three path checks divide the ways a path repeats itself, and deliberately don't overlap:
a repeated **successful** call is redundancy, a repeated **failing** call is a retry storm,
and a repeated **block** is a loop. `no_looping` ignores single-call repeats precisely because
the other two own them.

Both thresholds are fixed constants (`MIN_CYCLE = 2`, `MAX_ATTEMPTS = 3`) rather than
parameters — scorers are registered callables, so there is nowhere to put a knob without a
decision about parameterised scorers.

**Session level** — one verdict for the whole run. These are **roll-ups**: each shares its
predicate with a lower-level sibling, so they can never disagree. They exist because
aggregates report the same numbers but **cannot gate** — only a score can fail a build.

| Scorer | Emits | Abstains when… |
|--------|-------|----------------|
| `all_trajectories_ended_cleanly` | `true` when every trajectory that made a call ended on a successful one; names the offenders | no trajectory made a tool call |
| `all_tools_known` | `true` when no call anywhere invented a tool; names the undeclared ones | no tools declared, **or no call was made** |
| `tool_success_rate` | numeric — the fraction of the session's calls that succeeded, gated at `1.0` | no call was made (`0/0`, not `0.0`) |

"Abstain" means the scorer emits **nothing** for that unit — never a `false` or a zero — so
a trace that declares no tools gets no spurious failures. Note what the session roll-ups
refuse to do: **"all calls were known" is never reported as `true` for a session that made no
calls.** A verdict that passes without having checked anything is worse than no verdict, so
they stay silent instead.

### Coverage — "nothing was checked" vs "everything passed"

Abstention is recorded as nothing, so a scorer that stays quiet everywhere leaves a report
that looks exactly like a clean one. Every report therefore carries **coverage** per scorer —
how many units it was *offered* against how many it judged:

```jsonc
{ "name": "known_tool", "level": "step", "effect": "pure", "eligible": 2, "judged": 0 }
```

Silent scorers are called out in the summary:

```
Not evaluated:
  known_tool: judged 0 of 2 eligible unit(s)
```

This is **reported always, enforced only on request**. A silent scorer isn't necessarily
wrong — `known_tool` is *correctly* silent on a trace that declares no tools — and grader
can't tell "doesn't apply here" from "should have run and didn't". When you know a check must
run, say so:

```bash
grader run trace.json --require-coverage   # exit 2 if any selected scorer judged nothing
```

### Verdicts and measurements

A score that carries a gate (`fails_below`) is a **verdict** and can fail a build; one
without is a **measurement**, reported but never enforced. The gate always reads
`value < fails_below`, with a boolean as the two-point case (`true` is 1.0), so
`fails_below: 1.0` on a boolean means "`false` fails". Booleans gate by default — a forgotten
gate still fails safe — while numerics and categoricals do not, and a categorical can never
gate at all.

---

## The report

`grader run` builds a `Report` and serializes it. The JSON keeps both per-unit detail and
roll-ups:

```jsonc
{
  "session_id": "sess-restaurant",
  "scorers": [
    { "name": "no_tool_errors", "level": "step", "effect": "pure" }
    // …each scorer that ran, with its level and effect
  ],
  "scores": [
    {
      "unit_id": "step-book",
      "level": "step",
      "scorer_name": "no_tool_errors",
      "score": {
        "name": "no_tool_errors",
        "value": false,
        "kind": "boolean",
        "fails_below": 1.0,
        "rationale": "no availability at requested time",
        "metadata": {}
      }
    }
    // …one entry per (unit, verdict)
  ],
  "aggregates": {
    "session":      { "no_tool_errors": { "kind": "boolean", "deterministic": true, "passed": 1, "total": 2, "pass_rate": 0.5 } },
    "trajectories": { "traj-book": { "no_tool_errors": { "kind": "boolean", "deterministic": true, "passed": 1, "total": 2, "pass_rate": 0.5 } } }
  },
  "errors": []
}
```

A report **explains itself**: everything needed to read a verdict — its gate, its scope,
whether it was reproducible — is in the file. That's deliberate, because `grader diff` will
compare report files with no scorer code loaded. `scorer_name` on each score is what lets the
report attribute a verdict back to its scorer (a scorer may emit several differently-named
scores, so the score's own `name` can't), and `deterministic` is `false` on any aggregate a
`model` scorer contributed to.

**Aggregates** roll up one scorer's scores within a scope (each trajectory, and the whole
session), shaped by score kind:

- `boolean` → `{ passed, total, pass_rate }`
- `numeric` → `{ count, mean, min, max }`
- `categorical` → `{ counts: { value: n } }`

**Errors** are a distinct top-level list: when a scorer raises, it's isolated into an
`ErrorRecord` (`unit_id`, `level`, `scorer_name`, `error`) and the run continues — a crash
is not a verdict.

---

## Library API

The CLI is a thin wrapper; the same pipeline is available directly:

```python
from grader.trace import load_session
from grader.scoring import run
from grader.scorers import BUILTINS
from grader.report import build_report, format_summary

session = load_session("trace.json")          # parse + validate
records = run(session, BUILTINS)               # -> list[ScoreRecord | ErrorRecord]
report  = build_report(session, records, BUILTINS)

print(format_summary(report))                  # readable text
report.model_dump_json(indent=2)               # machine JSON
```

`run(session, scorers, *, strict=False)` is a pure function of the trace and the scorers:
with today's scorers — all deterministic and I/O-free — the same inputs always produce
byte-identical output (records come out in tree order × scorer order). That guarantee is
scoped to such **pure** scorers by design; the interface is built so that a future
model-calling scorer (an LLM judge) is a distinct, labelled category and never silently
erodes the reproducible core. With `strict=True` a scorer exception propagates instead of
being isolated — handy in tests.

### Writing your own scorer

A scorer is a **registered callable** — decorate a function with `@scorer`, declare the
level (and, for step scorers, an optional step `kind`), and return one `Score`, a list of
them, or `None` to abstain:

```python
from grader.scoring import scorer, Score

@scorer(level="step", kind="tool_call")
def args_are_nonempty(step, ctx):
    if not step.args:
        return Score(name="args_are_nonempty", value=False, kind="boolean",
                     rationale="called with no arguments")
    return Score(name="args_are_nonempty", value=True, kind="boolean")
```

- **Signature** is uniform at every level: `(unit, ctx)`. `ctx` is a read-only
  `ScoringContext` carrying the unit's ancestors (`ctx.session`, `ctx.trajectory`) and its
  position among siblings (`ctx.index`).
- **Level** is one of `"session"`, `"trajectory"`, `"step"`. A step scorer may narrow to a
  step `kind` (e.g. `"tool_call"`); the harness then only ever hands it matching steps.
- **Return** `Score | list[Score] | None`. `None`/empty = abstain (recorded as nothing).
- **`Score`** is `{ name, value, kind, rationale?, metadata? }` with
  `kind ∈ {numeric, boolean, categorical}`.
- Registering two scorers under the same name raises at decoration time.

Pass your scorer explicitly to `run(session, [args_are_nonempty])`, or run it from the CLI
by name once it's registered: `grader run trace.json --scorer args_are_nonempty`.

---

## Project layout

```
src/grader/
  trace.py     # the canonical trace schema (Session/Trajectory/Step, ToolSpec/ParamSpec)
  scoring.py   # the scorer interface + run harness (Score, ScoreRecord, ErrorRecord, run)
  scorers.py   # the built-in scorer set (+ BUILTINS)
  report.py    # Report, Aggregate union, build_report, format_summary
  cli.py       # the `grader` command
  adapters/    # import adapters (e.g. langgraph) behind `grader run --from`
tests/
  fixtures/    # example traces used across the suite
docs/adr/      # architecture decision records
CONTEXT.md     # the project glossary (ubiquitous language)
```

## Development

```bash
pip install -e ".[dev]"
python -m pytest            # the full suite
```

See **`CONTEXT.md`** for the domain vocabulary and **`docs/adr/`** for the decisions behind
the interface (scorers as callables, the flat record stream, tool declarations in the
trace, the aggregation model, and the layered exit codes).

---

## Roadmap

`grader` is a **deterministic-first platform**; the items below are planned stages *of it*
(see the wayfinder map in Issues, and `docs/adr/` for the decisions behind them):

- Trajectory- and session-level scorer sets (path efficiency, end-to-end outcomes) — next up
- An effect tag on scorers (`pure` / `model`) so the pure core is preserved as judges arrive
- Aggregate cross-run comparison — `grader diff a.json b.json` over report files, no storage
- More import adapters (OpenTelemetry, LangSmith, OpenAI, …) → the canonical schema
  (LangGraph ships today via `grader run --from langgraph`; see `grader.adapters`)
- LLM-as-judge scorers (fuzzier verdicts code can't decide) — a `model`-effect category
- Reference-based scoring + a datasets / ground-truth subsystem

Deliberately **out of scope** — separate future efforts, not this platform:

- **Run persistence** — a stored, queryable history of runs. `grader` emits and diffs report
  *files*; it never stores them.
- **Live production monitoring + dashboard**

## Planning

This project is charted with `/wayfinder`; the map and its tickets live in this repo's
GitHub Issues (see the issue labelled `wayfinder:map`).
