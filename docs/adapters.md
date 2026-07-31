# The adapter contract

An **adapter** converts one product's run format into a canonical trace, surfaced as
`grader run --from <format>`. This document is the contract every adapter obeys, and why.

The rules are enforced by the conformance suite (`tests/test_adapter_conformance.py`),
parametrized over the `ADAPTERS` registry — registering an adapter enrols it automatically.
This document exists for the *reasoning*, which a test cannot express.

## What the contract is for

**A Score must mean the same thing regardless of which adapter produced the trace.**

`no_tool_errors` claims "the agent made no failing tool calls". If one adapter records a
timeout as an error and another drops the unmatched result, the same agent behaviour yields
different verdicts — and grader is sold on provable verdicts. That is the failure this
contract prevents.

It is *not* primarily about `grader diff`. A CI diff compares two runs through the same
adapter, so adapter disagreement cancels out there. Portability is the wider requirement;
comparability falls out of it.

See ADR-0013 for the full argument.

## Tier 1 — the binding rules

These cover every trace field a scorer reads. Derived from the built-in scorer set, not
invented.

### Ids

**Adapters never set `id`.** grader assigns ids positionally after parse. A provider's own id
goes to `metadata.source_id`.

Ids need **session-wide uniqueness** — `build_report` maps `step.id → trajectory.id` to
attribute scores, and coverage counts distinct `unit_id`s. Positional assignment gives
uniqueness by construction; provider ids do not. A `tool_call_id` reused across two
trajectories would silently overwrite the attribution map and under-count coverage.

Ids do *not* need cross-run stability: ADR-0008 rules per-unit cross-run comparison out of
scope, so nothing spends it.

```python
# wrong — provider id as the unit id
{"kind": "tool_call", "id": call_id, "tool": name, "args": args}

# right — grader assigns the id; the source id is preserved losslessly
{"kind": "tool_call", "tool": name, "args": args,
 "metadata": {"source_id": call_id}}
```

### Errors

**`error` means the source runtime reported that the invocation returned no usable result.**

- **Adapters never inspect payload contents.** A call returning `{"error": "not found"}` with
  a success status is a *success* as far as the adapter is concerned. Payload shapes are
  per-tool, not per-framework; an adapter guessing at them is unbounded work and the likeliest
  place for two adapters to disagree. Judge business-level errors with a scorer over `output`.
- **A call with no recorded result is an error, not a pass.** `ToolCallStep.failed` is
  `error is not None`, so a call that never came back would otherwise score as a passing
  `no_tool_errors`, and a trajectory ending on one would report `ended_cleanly: True`. An
  evaluator that calls a crashed run clean is worse than one that overstates a failure.

**Known limitation:** this reports an *unknown* outcome as *errored*. Deliberate — see
ADR-0013. An explicit `incomplete` state is a possible follow-up.

### Step kind

**Kind follows the source's own classification. Never infer it from content text.**

| Source | Kind |
| --- | --- |
| A tool invocation | `tool_call` |
| Content the source marks as thinking/reasoning | `reasoning` |
| Everything else | `message` |

A tool *result* is not an invocation. An unmatched result — one with no corresponding call —
becomes a `message`; nothing is discarded, so it is not a drop.

This is not cosmetic: `terminal_step_kind` reports `kind` as its value, so kind assignment
moves a Score.

### Tool declarations

**`session.tools` may only come from the source's statement of what was *available*. Never
derive it from the calls observed.**

`known_tool` asks "did the agent call a tool that was actually available?" If the available
set is inferred from what was called, the answer is `True` by construction, forever — an
unfalsifiable verdict that always passes, and one that would not even surface as silent in
coverage. It would read as a healthy, well-covered run. The same argument voids
`arg_validity`: params inferred from observed args always validate.

When declarations are absent, leave `tools` empty. `known_tool`, `arg_validity` and
`all_tools_known` abstain, and coverage makes that legible.

## Tier 2 — no silent loss

`MessageStep.content` and `.role`, `ReasoningStep.content`, `tool_call.output`,
`session.input`, `trajectory.goal` and all `metadata` are read by no scorer today. Rather than
invent untestable mapping rules for them, one binding meta-rule applies:

**An adapter carries source information, or declares it dropped.**

A scorer that never sees a field cannot report that it was missing, so undeclared loss is
invisible by construction. This rule stays correct whichever scorer arrives later — and
LLM-judge scorers, which are on the roadmap, read exactly these fields.

Declare drops in the `AdapterInfo` your `to_trace` returns:

```python
AdapterInfo(
    name="langgraph",
    version="1",
    drops=[Drop(cls="non_text_content_block", count=3)],
)
```

Drops are **always reported**; they gate only under `--require-lossless`, which exits `2`.
grader cannot tell a harmless drop from one that destroyed the evidence — that depends on what
you are evaluating. The flag pairs with `--require-coverage`: one asserts every check you
asked for ran, the other that nothing was thrown away before the checks ran.

`AdapterInfo` must be **deterministic** — no timestamps, no set iteration order — or a run
over `pure` scorers stops being byte-identical and the pure core's guarantee dies at the front
door.

See ADR-0014.

## Writing an adapter

```python
@dataclass(frozen=True)
class AdapterSpec:
    name: str
    version: str
    to_trace: Callable[[dict], tuple[dict, AdapterInfo]]
```

Register it in `ADAPTERS`; the conformance suite picks it up from there. Bump `version` when
contract-visible behaviour changes — that is what lets a `Comparison` tell an adapter upgrade
from an agent regression, so a forgotten bump costs a real signal.

## The conformance suite

The suite names the scenarios; **each adapter supplies its own format's rendering of each
one** under `tests/conformance/<adapter>/<scenario>.json`, and the suite asserts the canonical
result matches the rule. A missing capture is a conformance failure, not a skipped test.

This is deliberate. A golden per-adapter fixture tests an adapter against its own past self,
so two conformant adapters can still disagree with each other — the exact failure the contract
exists to prevent. Scenarios test them against the same semantics.

| Scenario | Asserts |
| --- | --- |
| Unmatched tool result | becomes a `message`, nothing discarded |
| Tool call with no result | becomes an `error`, not a pass |
| Provider-marked thinking content | becomes a `reasoning` step |
| Capture with no tool declarations | `tools` stays empty; nothing inferred |
| Duplicate identical call | both calls present, in order |

A realistic end-to-end capture (`examples/sample_langgraph_run.json`) is kept alongside as a
smoke test.

**Not yet covered:** multi-trajectory captures. What makes a trajectory boundary is undecided,
and an adapter hitting that today will invent an answer. The gap is known, not overlooked.

## Conformance status

**LangGraph (`version: 1`) conforms.** It was retrofitted as the first conformant adapter;
each item below was a defect the contract surfaced.

- An unmatched `tool_call` scored as a clean call. Any call the capture never resolved is now
  `NO_RESULT_ERROR`. Tested on key *presence*, so a tool that returned nothing
  (`output == ""`) is still a success, and calls the source gave no id are caught too.
- `_text()` dropped every non-text content block silently and no `reasoning` step was ever
  emitted. Provider-marked `thinking`/`reasoning` blocks now become `reasoning` steps;
  anything else is declared as `non_text_content_block`.
- `usage`, `usage_metadata`, `additional_kwargs` and `response_metadata` were dropped
  undeclared. They are still not carried — the schema has nowhere to put them — but are now
  declared as `message_metadata`. Empty containers don't count, since serialized LangChain
  messages carry them empty and reporting those would be noise.
- Provider `tool_call_id`s were used as `id`, mixing id schemes within one trace. They now go
  to `metadata.source_id`.
- A message type outside `human`/`system`/`ai`/`tool` was skipped silently. It is declared as
  `unknown_message_type` rather than guessed at — `MessageStep.role` is a closed set, and
  inventing a role would be the inference the contract forbids.
