# Is there a tracing standard worth adapting to?

Research for [#19](https://github.com/Srjnnnn/grader/issues/19). Answers a question about the
world, not about this repo: is there a convergence point many frameworks already export to, so
one adapter covers many producers, or is `N` frameworks → `N` adapters the honest cost?

## Summary

**There is a declared convergence point and it is not usable yet.** OpenTelemetry's GenAI
semantic conventions are where the industry says it is going — Google, Microsoft, Pydantic and
AWS all emit them — but as of August 2026 every `gen_ai.*` attribute is at `Development`
stability, the conventions were evicted from the main semantic-conventions repo two months ago
into a repo that has **cut zero releases**, and the three attributes grader most needs
(`gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`, `gen_ai.tool.definitions`) are all
**Opt-In** — meaning conformant instrumentation does not emit them unless the person capturing
the trace turned them on. A default OTel capture hands grader a tool name and nothing else.

Three findings matter more than the stability verdict:

1. **Tool declarations are not a universal gap.** OTel, OpenInference, OpenLLMetry and the
   OpenAI API each carry a real declaration channel with parameter schemas. The LangGraph
   adapter's need for out-of-band schemas is a LangGraph-shaped problem, not the state of the
   world. `known_tool` and `arg_validity` are salvageable.
2. **grader's "no result recorded is an error" rule does not port.** It was written against a
   format where a missing result really means missing. On OTel, absence is the *default*, and
   porting the rule unchanged would report `tool_success_rate: 0.0` for a healthy run.
3. **OTel's error guidance actively conflicts with `no_tool_errors`.** Recording Errors says
   handled errors SHOULD NOT be recorded on spans — and an agent framework feeding a tool
   failure back to the model has, by that definition, handled it. That is the exact
   two-adapters-disagree failure ADR-0013 exists to prevent, and it is unfixable inside an
   adapter forbidden from inspecting payloads.

Recommendation: **adapter #2 targets OpenInference**, not OTel GenAI. Reasoning in
[RECOMMENDATION](#recommendation).

---

## 1. State of the OpenTelemetry GenAI semantic conventions

**Moving, hard.** The canonical page now says only that the conventions
[have moved](https://opentelemetry.io/docs/specs/semconv/gen-ai/) to
[`open-telemetry/semantic-conventions-genai`](https://github.com/open-telemetry/semantic-conventions-genai).

Stability: every `gen_ai.*` attribute in the
[attribute registry](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/registry/attributes/gen-ai.md)
carries the `Development` badge — `gen_ai.tool.name`, `gen_ai.tool.definitions`,
`gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`, `gen_ai.agent.*`,
`gen_ai.conversation.id`, `gen_ai.operation.name`, `gen_ai.workflow.name`. The
[agent spans doc](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-agent-spans.md)
and the [spans doc](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-spans.md)
are both `Development` at the document level. The only `Stable` attribute anywhere near the
tool-execution span is `error.type`, which is inherited from core semconv, not GenAI.

The new repo was created 2026-05-05, last pushed 2026-07-31, carries 177 open issues, and has
**no releases at all**. Its
[README](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/README.md)
lists Schema URL as `TODO`. There is no published stability guarantee; the transition plan
states only that it "will be updated to include stable version before the GenAI conventions are
marked as stable."

### Breakage history

Five disruptive waves in twelve months, from the main repo's own release notes:

| Release | Date | GenAI change |
| --- | --- | --- |
| [v1.37.0](https://github.com/open-telemetry/semantic-conventions/releases/tag/v1.37.0) | 2025-08-25 | **Breaking.** `gen_ai.system` → `gen_ai.provider.name`; `gen_ai` prefix dropped from `gen_ai.openai.*`. Chat history revamped: per-message events (`gen_ai.user.message`, `gen_ai.choice`, …) deprecated in favour of `gen_ai.input.messages` / `gen_ai.output.messages` / `gen_ai.system_instructions` attributes. |
| [v1.38.0](https://github.com/open-telemetry/semantic-conventions/releases/tag/v1.38.0) | 2025-10-29 | `gen_ai.tool.definitions` added to `invoke_agent`; `gen_ai.tool.call.arguments` and `gen_ai.tool.call.result` added to `execute_tool`. **The attributes grader needs are nine months old.** |
| [v1.40.0](https://github.com/open-telemetry/semantic-conventions/releases/tag/v1.40.0) | 2026-02-19 | Tool-call capture reworked to support server-side tools. |
| [v1.41.0](https://github.com/open-telemetry/semantic-conventions/releases/tag/v1.41.0) | 2026-04-28 | JSON schema added for `gen_ai.tool.definitions`. `invoke_agent` split into separate client and internal spans, dropping `gen_ai.response.id` / `.model` / `.finish_reasons` from it. |
| [v1.42.0](https://github.com/open-telemetry/semantic-conventions/releases/tag/v1.42.0) | 2026-06-12 | All `gen_ai.*` attributes, metrics, events and spans **deprecated** in the main repo and moved to the dedicated GenAI repo. |

### The version-negotiation problem

This is the part that most damages the "one adapter covers many producers" thesis.
Instrumentations gate the convention version behind `OTEL_SEMCONV_STABILITY_OPT_IN`, and
`gen_ai_latest_experimental` opts *in* to the current conventions. **The default is to keep
emitting the old version** (v1.36.0 or prior). Confirmed independently by
[Google's ADK instrumentation docs](https://docs.cloud.google.com/stackdriver/docs/instrumentation/ai-agent-adk),
which instruct users to set the variable to get current conventions, and by
[strands-agents/sdk-python#877](https://github.com/strands-agents/sdk-python/issues/877), where
the accepted resolution was explicitly "maintain backward compatibility by default — continue
emitting v1.36.0 conventions" plus an env-var opt-in.

The split runs *inside* individual products, not just between them: Microsoft Agent Framework's
observability page shows a Python example trace carrying `"gen_ai.system": "openai"` while its
Go section documents `gen_ai.provider.name` — the pre- and post-v1.37.0 names for the same
concept, on one page, updated 2026-07-10.

So an OTel adapter must handle at least two attribute vocabularies (`gen_ai.system` vs
`gen_ai.provider.name`, message events vs message attributes), cannot tell which it is getting
except by sniffing which attribute names are present, and gets the *older* one by default. That
sniffing is inference — the thing ADR-0013 forbids — applied to the trace's own vocabulary.

**Verdict: not settled enough to build against.** Nothing in the GenAI namespace is even at
release-candidate. Compare CI/CD, VCS and process conventions, which v1.43.0 promoted to
`release_candidate` — the graduation path exists and GenAI is nowhere on it.

---

## 2. Who actually emits them

**First-party (framework ships it):**

| Framework | Status | Currency |
| --- | --- | --- |
| **Pydantic AI** | Follows OTel GenAI natively. But carries [its own `InstrumentationSettings.version`](https://pydantic.dev/docs/ai/api/models/instrumented/) with values 2–5, default **5**; versions 2, 3 and 4 are deprecated and warn. Targets semconv v1.37.0. | Current. Note version 5's change is *error semantics* — `CallDeferred` / `ApprovalRequired` no longer set span status ERROR, "treating them as control flow rather than errors". |
| **Google ADK** | Built-in OTel support since **1.17.0**, per [Google Cloud's ADK instrumentation docs](https://docs.cloud.google.com/stackdriver/docs/instrumentation/ai-agent-adk). | Current, but requires `OTEL_SEMCONV_STABILITY_OPT_IN=gen_ai_latest_experimental` for current conventions. |
| **Microsoft Agent Framework** | "Agent Framework emits traces, logs, and metrics according to the [OpenTelemetry GenAI Semantic Conventions](https://learn.microsoft.com/en-us/agent-framework/user-guide/agents/agent-observability)." Emits `invoke_agent`, `chat` and `execute_tool` spans. | **Two problems, both visible on that page.** `ENABLE_SENSITIVE_DATA` **defaults to `false`**, and `execute_tool` "will contain the function arguments and result as attributes, *if `enable_sensitive_data` is set to `True`*". Separately, its Python example trace emits `"gen_ai.system": "openai"` — deprecated since v1.37.0 — while the Go section of the *same page* documents `gen_ai.provider.name`. One framework, two attribute vocabularies. |
| **Strands Agents** | Emits **v1.36.0** — i.e. pre-rename. [#877](https://github.com/strands-agents/sdk-python/issues/877) closed with old-by-default plus opt-in. | Lagging by design. |

**OTel-maintained instrumentation packages** (not first-party) live in
[`opentelemetry-python-genai`](https://github.com/open-telemetry/opentelemetry-python-genai),
created 2026-05-12. First releases landed **2026-07-09 at `1.0b0`** — three weeks old and beta:
`opentelemetry-instrumentation-genai-openai`, `-genai-openai-agents`, `-genai-langchain`,
`-genai-anthropic`, `opentelemetry-util-genai`, `opentelemetry-instrumentation-google-genai`
(`1.0b1`, 2026-07-13). The older
[`opentelemetry-python-contrib/instrumentation-genai`](https://github.com/open-telemetry/opentelemetry-python-contrib/tree/main/instrumentation-genai)
tree carries a notice that these packages "are moving to the opentelemetry-python-genai
repository," with only security patches applied to what remains. **Both the spec and its
reference implementations are mid-migration simultaneously.**

**Third-party only:** CrewAI, LlamaIndex, and most others have no first-party OTel GenAI
emission — coverage comes from OpenInference or community packages. Notably **LangGraph, the
framework grader already adapts, is in this bucket**: its OTel path is the OTel-maintained
`opentelemetry-instrumentation-genai-langchain` at `1.0b0`, not anything LangChain ships.

---

## 3. Competing efforts

**OpenInference (Arize).** Its own conventions, in
[`Arize-ai/openinference/spec`](https://github.com/Arize-ai/openinference/blob/main/spec/semantic_conventions.md).
Distinguishing feature: `openinference.span.kind` is **required for all spans**, with values
`LLM | EMBEDDING | CHAIN | RETRIEVER | RERANKER | TOOL | AGENT | GUARDRAIL | EVALUATOR |
PROMPT`. Tool declarations ride on `llm.tools.<index>.tool.json_schema`. Very active — the
repo pushed 2026-07-31 and cuts instrumentor releases near-daily (`agno`, `strands-agents`,
`vertexai`, `crewai` among them).

**OpenLLMetry (Traceloop).** Positions itself as
["an extension of the standard OpenTelemetry Semantic Conventions"](https://www.traceloop.com/docs/openllmetry/contributing/semantic-conventions),
mixing `gen_ai.*` with its own `llm.*` and `traceloop.*` namespaces. Tool declarations go in
`llm.request.functions`. Releases 0.62.1 (2026-06-28), repo pushed 2026-07-13.

**Converging or diverging?** Converging in stated intent, diverging in fact. Arize's own docs
say ["Over time the two conventions are expected to converge as the GenAI spec stabilizes"](https://arize.com/docs/ax/concepts/otel-openinference/semantic-conventions)
— conditional on a stabilization that has not happened. In the same page Arize states
OpenInference "currently offers greater stability guarantees, richer fidelity, and more
extensive auto-instrumentor coverage."

**Does supporting one imply the others? No.** The evidence is the translation machinery that
exists because they do not interoperate: Arize ships
`convertGenAISpanAttributesToOpenInferenceSpanAttributes` and normalizes `gen_ai.*` spans into
OpenInference **server-side on ingestion**, preserving originals and letting explicit
OpenInference attributes win. Phoenix
[requires span processors to translate](https://arize.com/docs/phoenix/tracing/concepts-tracing/translating-conventions)
foreign conventions into OpenInference. The direction is asymmetric and worth noting: OTel
GenAI → OpenInference has a maintained converter; the reverse does not.

Concretely, **three incompatible ways to say "here are the available tools"**:
`gen_ai.tool.definitions` (OTel), `llm.tools.<i>.tool.json_schema` (OpenInference),
`llm.request.functions` (OpenLLMetry).

---

## 4. Can a span tree carry what grader needs?

### 4a. Tool call / result pairing — structurally yes, practically empty by default

The [`execute_tool` span](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/docs/gen-ai/gen-ai-spans.md)
carries the call *and* its result on **one span** — a better structural match for
`ToolCallStep` than LangGraph, where the adapter has to join `AIMessage.tool_calls` to a later
`ToolMessage` by `tool_call_id`. Span name SHOULD be `{gen_ai.tool.name}`, span kind
`INTERNAL`:

| Attribute | Requirement level | Stability |
| --- | --- | --- |
| `gen_ai.tool.name` | **Required** | Development |
| `gen_ai.tool.type` | **Required** | Development |
| `error.type` | Conditionally Required — if the operation ended in an error | **Stable** |
| `gen_ai.tool.call.id` | Conditionally Required — when available | Development |
| `gen_ai.tool.call.arguments` | **Opt-In** | Development |
| `gen_ai.tool.call.result` | **Opt-In** | Development |

The requirement levels are the whole story. Per
[attribute-requirement-level.md](https://github.com/open-telemetry/semantic-conventions/blob/main/docs/general/attribute-requirement-level.md),
Opt-In means instrumentations "SHOULD populate the attribute if and only if the user configures
the instrumentation to do so" — consumers "cannot rely on these attributes appearing." The
[signal-level doc](https://github.com/open-telemetry/semantic-conventions/blob/main/docs/general/signal-requirement-level.md)
is blunter: systems without configuration support "must refrain from emitting Opt-In signals
entirely." Both `arguments` and `result` are footnoted as possibly sensitive, gated on user
opt-in.

**This is confirmed in the field, not just implied by the requirement level.** Microsoft Agent
Framework — a first-party emitter that claims semconv conformance — documents
`ENABLE_SENSITIVE_DATA` as defaulting to `false`, and states plainly that the `execute_tool`
span "will contain the function arguments and result as attributes, **if
`enable_sensitive_data` is set to `True`**"
([Agent Framework observability](https://learn.microsoft.com/en-us/agent-framework/user-guide/agents/agent-observability)).
The out-of-the-box behaviour of a shipping, conformant emitter is to omit exactly the two
attributes grader needs most.

**So a default-configured OTel capture gives grader `tool` and nothing else.** That is not
merely a lossy trace — it is an actively dangerous one. Four scorers key on the
`(tool, args)` signature: `no_duplicate_calls`, `no_redundant_calls`, `no_looping` and
`bounded_retries`. `ToolCallStep.args` defaults to `{}`, so an adapter that maps a missing
`gen_ai.tool.call.arguments` onto the default collapses every call to the same tool into an
identical signature. Three genuine, differently-argued `search` calls become a redundant-call
failure and a loop. **grader would emit confident false verdicts**, which is strictly worse
than the abstention the contract is built to prefer. The canonical schema has no way to say
"args not recorded" — there is no third state, exactly as with `error`.

### 4b. Tool declarations — carried, and this is the good news

`gen_ai.tool.definitions` is "the list of tool definitions available to the GenAI agent or
model", specified on the `invoke_agent` span and the inference-client attribute group. Since
v1.41.0 it has a formal
[JSON schema](https://github.com/open-telemetry/semantic-conventions-genai/blob/main/model/gen-ai/gen-ai-tool-definitions.json):
an array of `FunctionToolDefinition` (`type: "function"` and `name` required; `description` and
`parameters` optional, `parameters` MUST conform to JSON Schema draft-07) or
`GenericToolDefinition` (`type`, `name`). Instrumentations MUST follow the schema.

This maps onto `ToolSpec` / `ParamSpec` essentially without loss, and **grader can already
parse it** — `tools_from_openai` in the LangGraph adapter reads exactly this shape
(`parameters.properties` + `parameters.required`), because it is the OpenAI function-schema
shape.

Two caveats. It is `Opt-In`. And even when enabled, the spec says instrumentations should "NOT
populate non-required properties by default" — so `parameters` may be absent while `name` is
present, which lands grader in the state where `known_tool` scores and `arg_validity` abstains.
That is a coherent, honest state, and coverage reporting makes it legible.

**The gap is not universal — this is the single most useful finding for the roadmap.** Every
format surveyed except LangSmith carries declarations:

| Format | Declaration channel | Parameter schemas? |
| --- | --- | --- |
| OTel GenAI | `gen_ai.tool.definitions` | Yes — JSON Schema draft-07, but "not by default" |
| OpenInference | `llm.tools.<i>.tool.json_schema` | Yes — full schema as a JSON string |
| OpenLLMetry | `llm.request.functions` | Yes (function definitions) |
| OpenAI Responses | `tools` request parameter | Yes — `parameters` JSON Schema |
| LangSmith | none specified | — |

`known_tool` and `arg_validity` are not doomed to abstain forever. They abstain on LangGraph
because a `messages` list genuinely has no declaration channel.

### 4c. Trajectory boundaries — real material for [#18](https://github.com/Srjnnnn/grader/issues/18)

The agent-spans doc defines four operations that bear directly on the boundary question:

- **`invoke_agent`** — `CLIENT` for remote agent services (OpenAI Assistants, Bedrock Agents),
  `INTERNAL` for in-process frameworks (LangChain, CrewAI are named). Attributes
  `gen_ai.agent.name` / `.id` (Conditionally Required, when available).
- **`invoke_workflow`** — `INTERNAL`, for coordinated multi-agent processes, carrying
  `gen_ai.workflow.name`. Guidance: report it "only when frameworks reliably distinguish
  workflows from individual agents." CrewAI's `crew` is cited as such a case.
- **`plan`** — the decompose-before-execute phase. Structurally notable: LLM calls generating
  the plan are *child* spans; the resulting tool/task spans are *siblings*.
- **`create_agent`** — lifecycle, not execution.

Plus `gen_ai.conversation.id` (Conditionally Required, when available) — "unique identifier for
a conversation (session, thread)", with an explicit instruction to populate it **only when
identifiers are readily available and to avoid synthetic fallbacks**.

Three things #18 should take from this:

1. **The conventions place conversation *above* agent invocation.** A `gen_ai.conversation.id`
   spans multiple `invoke_agent` spans. That is a clean, externally-validated mapping onto
   `Session ⊇ Trajectory`: Session = conversation, Trajectory = one `invoke_agent` subtree.
   It corresponds to #18's "one actor" reading, and OTel's `invoke_workflow` gives the "one
   control-flow run" reading a separate name rather than conflating them.
2. **"Avoid synthetic fallbacks" is the same instinct as ADR-0013's no-inference rule**, arrived
   at independently. Worth citing in the #18 ADR: when the source cannot say, say nothing.
3. **A span tree will hand grader genuinely concurrent trajectories.** Sibling spans overlap in
   wall-clock time; that is normal, not pathological. #18 asks whether ordering-by-start-time
   suffices — a span source forces the question rather than deferring it, and
   `all_trajectories_ended_cleanly` has no obvious meaning across concurrent actors.

OpenInference offers a parallel set: the `AGENT` span kind ("spans that encompass calls to LLMs
and Tools") plus `graph.node.id` / `graph.node.parent_id` / `graph.node.name` for explicit
execution-graph structure.

---

## 5. Errors

**The signal exists and is Stable.** The `execute_tool` span's status "SHOULD follow the
[Recording Errors](https://github.com/open-telemetry/semantic-conventions/blob/v1.43.0/docs/general/recording-errors.md)
document", and `error.type` is Conditionally Required if the operation ended in an error, with
low-cardinality values (`timeout`, `ValueError`, `500`, `_OTHER`). Status code "MUST be left
unset if the instrumented operation has ended without any errors."

Because grader reads the *`execute_tool` span's own* status, the "distinguishable from a span
that failed for other reasons" question is mostly fine. A timeout or a network failure of the
tool invocation **is** a failed tool call as far as `no_tool_errors` is concerned. Recording
Errors does not specify how parent spans reflect child failures, but an adapter reading only
`execute_tool` spans never has to care.

**The dangerous direction is the other one.** Recording Errors states:

> Errors that were retried or handled (allowing an operation to complete gracefully) SHOULD NOT
> be recorded on spans or metrics.

An agent framework that catches a tool exception and feeds it back to the model as a tool-error
message has, by that definition, *handled* it — the operation completed gracefully and the
agent carried on. A conformant instrumentation therefore SHOULD NOT set the span status to
Error. But grader's LangGraph adapter records precisely that case as `error` (a `ToolMessage`
with `status == "error"`). **Same agent behaviour, opposite verdict, both adapters
conformant.** This is the exact portability failure ADR-0013 was written to prevent, and no
adapter can repair it without inspecting the payload — which the contract forbids.

That this is a live ambiguity rather than a theoretical one is confirmed by Pydantic AI, which
changed its mind about it *within its own instrumentation versions*: version 5 stopped setting
span status ERROR for `CallDeferred` / `ApprovalRequired`, reclassifying them as control flow.

**No-result is not distinguishable, and grader's rule does not port.** `gen_ai.tool.call.result`
is Opt-In, so its absence is the *default state*, carrying zero information. ADR-0013's rule —
a call with no recorded result is an error, not a pass — was correct against LangGraph, where a
missing `ToolMessage` genuinely means missing. Applied to OTel it would mark **every** tool call
in a default capture as errored and report `tool_success_rate: 0.0` for a flawless run. An OTel
adapter must rely solely on span status / `error.type`, and accept that "the tool returned
nothing at all" is invisible. That is a real capability grader has today and would lose.

---

## 6. LangSmith and OpenAI logs

### LangSmith — the best structural fit, and proprietary

The [run (span) data format](https://docs.langchain.com/langsmith/run-data-format) is the
closest match to grader's canonical schema of anything surveyed. One run node carries:

- `run_type` — `chain | llm | embedding | prompt | tool | retriever | parser`. A declared kind,
  no inference needed, and `tool` maps straight to `ToolCallStep`.
- `inputs` and `outputs` — objects, on the same node.
- **`error`** — "Error message if the run encountered an error", a *distinct top-level field*,
  separate from `outputs`.
- `status` — `error | success | pending`. **`pending` is a genuine third state** — precisely the
  `incomplete` outcome ADR-0013 considered and deferred.
- `id`, `parent_run_id`, `trace_id`, `dotted_order`, `session_id`, `extra`, `tags`.

So LangSmith gives grader args + output + error on one node, with an explicit error channel and
an explicit incomplete state. It also acts as a de-facto convergence point in practice: it
[ingests OTLP](https://docs.langchain.com/langsmith/trace-with-opentelemetry) and maps
`gen_ai.*`, OpenInference, TraceLoop and Logfire attributes into its run format.

Against it: single-vendor and proprietary; producing traces requires a LangSmith account; and
**no specified tool-declaration field** — so `known_tool` / `arg_validity` would abstain exactly
as they do on LangGraph today. It adds a producer, not a capability. One lag signal, from a
single doc page and so weakly held: its documented mapping references `gen_ai.system`, an
attribute deprecated since semconv v1.37.0.

### OpenAI logs — disqualified

The [function-calling guide](https://developers.openai.com/api/docs/guides/function-calling)
shows `function_call` (`call_id`, `name`, `arguments`) and `function_call_output` (`call_id`,
`output`) as **separate items joined by `call_id`**. The split is fine — the join is explicit
and API-enforced (mismatched ids are rejected), which is more reliable than heuristic pairing.
Tool declarations are strong: the `tools` request parameter carries `type`, `name`,
`description`, `parameters` (JSON Schema), and `tools_from_openai` already parses that shape.

But there is **no error channel at all.** The guide says the output "should typically be a
string, where the format is up to you (JSON, error codes, plain text, etc.)" and that
applications should "return a string that indicates success or failure." There is no status, no
error field on `function_call_output`.

Deciding whether a tool failed therefore requires reading the payload — flatly forbidden by
ADR-0013. That removes the basis for `no_tool_errors`, `tool_success_rate`, `ended_cleanly`,
`all_trajectories_ended_cleanly`, and `bounded_retries` (which needs failure to tell a retry
from a redundant call). **Five of twelve built-in scorers cannot function.** OpenAI logs are not
a candidate for adapter #2 on contract grounds, independent of any convergence argument.

---

## What this means for grader

Against the three ADR-0013 constraints:

**No inferred tool declarations.** Satisfiable, and better than assumed. Four of five formats
carry a declaration channel with parameter schemas (§4b). The rule costs grader nothing except
on LangSmith and on `messages`-list formats. The LangGraph adapter's out-of-band `tools`
argument should be understood as working around a LangGraph deficiency, not as the permanent
condition — which means the tool scorers are worth keeping and worth pointing adapter #2 at.

**No payload inspection.** This is the constraint that decides the ranking. OpenAI logs fail it
outright — no transport-level error signal exists (§6). OTel passes structurally but the
"handled errors SHOULD NOT be recorded" guidance means the signal is systematically
*under-reported* for exactly the agentic case grader scores (§5), so a conformant OTel adapter
and the conformant LangGraph adapter would disagree about the same run. LangSmith and
OpenInference pass cleanly — a distinct `error` field plus `status` in the first case, span
status plus `exception.*` in the second.

**No adapter-assigned ids.** No conflict anywhere. Every format supplies a source id —
`gen_ai.tool.call.id`, the span id, LangSmith's run `id`, OpenAI's `call_id` — all of which
belong in `metadata.source_id` under the existing rule. Worth noting that span ids are unique
within a trace by construction, so the reused-`tool_call_id` hazard ADR-0013 cites is less acute
for span sources; the rule still costs nothing and should stand unchanged.

**A constraint the contract does not yet cover.** Opt-In attributes make *absence
uninformative*, and grader's schema cannot represent that. `ToolCallStep.args` defaults to `{}`,
conflating "called with no arguments" with "arguments not captured" — and four scorers key on
`(tool, args)` (§4a). `output`/`error` conflate "returned nothing" with "result not captured"
(§5). ADR-0013's "no result is an error" rule assumes absence means absence; on any opt-in
format it means "content capture was off." **Before any span-format adapter lands, this needs
either a contract amendment or the `incomplete` third state ADR-0013 deferred.** The cheap
interim move is a mandatory `Drop` class — an adapter that finds `execute_tool` spans without
`gen_ai.tool.call.arguments` must declare it, and `--require-lossless` then catches the capture
that would have produced garbage. That is a smaller change than a schema state and reuses
machinery ADR-0014 already built.

**For [#18](https://github.com/Srjnnnn/grader/issues/18).** The conventions supply an
independently-derived hierarchy (conversation ⊃ agent invocation ⊃ tool execution) that maps
onto Session ⊇ Trajectory ⊇ Step, name separate concepts for "one actor" (`invoke_agent`) and
"one control-flow run" (`invoke_workflow`), and reach the same conclusion as ADR-0013 about not
synthesising identifiers. They also force the concurrency question rather than allowing it to be
deferred (§4c).

---

## RECOMMENDATION

**Adapter #2 targets OpenInference. Not OpenTelemetry GenAI — not yet.**

There is no usable convergence point today. OTel GenAI is the declared destination and will
probably win eventually, but building against it now means building against a spec with zero
releases, no schema URL, `Development` stability on every attribute, five breaking waves in
twelve months, a relocation two months old, reference implementations at `1.0b0` that are
themselves mid-migration between repos — and, decisively, **a default emission mode that is
both the superseded vocabulary and stripped of the three attributes grader needs**. grader would
not be adapting to a standard; it would be chasing one, which is the maintenance burden #19 was
opened to avoid.

OpenInference wins on four specific grounds, in descending order of weight:

1. **Content is opt-out, not opt-in.** Every `OPENINFERENCE_HIDE_*` flag
   [defaults to `False`](https://github.com/Arize-ai/openinference/blob/main/spec/configuration.md)
   — inputs, outputs, and `llm.tools` are all captured by default. This is the inverse of OTel's
   Opt-In gating and it is the difference between an adapter that works on traces people
   actually have and one that works on traces they would have to be told to re-record. Given
   §4a, it is also the difference between real verdicts and confident false ones.
2. **Step kind is declared, never inferred.** `openinference.span.kind` is *required on every
   span*, with `TOOL`, `AGENT`, `LLM`, `CHAIN` among its values. ADR-0013 binds step kind to the
   source's own classification; OpenInference is the only surveyed format that makes that
   classification mandatory rather than derived from span names or operation attributes.
3. **It is the format OTel translates *into*.** Arize maintains
   `convertGenAISpanAttributesToOpenInferenceSpanAttributes` and normalizes `gen_ai.*` spans
   server-side on ingestion, preserving originals and letting explicit OpenInference attributes
   win. The converter runs in that direction only. An OpenInference adapter is therefore
   positioned to pick up OTel producers later; an OTel adapter is not positioned to pick up
   OpenInference ones.
4. **It is one adapter across many frameworks, and it is alive.** Near-daily instrumentor
   releases (2026-07-31), covering CrewAI, Strands, Agno, VertexAI and more — including several
   genuinely multi-agent frameworks, which is what will finally exercise the multi-trajectory
   path #18 is blocking.

Costs, stated plainly. OpenInference splits tool calls from their results at the *message*
level: the call sits in span `N`'s `llm.output_messages.<i>.message.tool_calls.<j>.tool_call.*`
and the result arrives as a role-`tool` input message on span `N+1`, joined by
`message.tool_call_id`. That is messier than a LangGraph `messages` list, not cleaner.
**The adapter should read `TOOL`-kind spans instead** — `tool.name`, `tool.parameters`,
`input.value` / `output.value`, `tool.id`, plus span status and `exception.*` — which puts the
call, its arguments, its result and its error on one node, matching `ToolCallStep` directly.
Declarations still come from `llm.tools.<i>.tool.json_schema` on the sibling LLM span. Two
further costs: OpenInference is single-vendor-led (Arize) even though the spec is open; and it
has no formal requirement-level system, so "what is guaranteed present" is less crisply
answerable than with OTel — the mandatory `openinference.span.kind` is the exception.

**Ordering after that:** OTel GenAI third, once it ships a release and a schema URL. LangSmith
fourth — excellent structural fit and a real `pending` state worth stealing for the `incomplete`
design, but proprietary and it adds no capability grader lacks. OpenAI logs **not at all**, on
contract grounds: no transport-level error signal means five scorers cannot function without
payload inspection (§6).

**Prerequisites, both real blockers:**

- The absence-is-uninformative problem (§4a) must be resolved before *any* span-format adapter
  ships, or grader will emit false `no_duplicate_calls` / `no_looping` failures. Minimum viable
  fix: a mandatory `Drop` class for uncaptured arguments, gated by `--require-lossless`.
- [#18](https://github.com/Srjnnnn/grader/issues/18) must land first. A span tree has explicit
  agent boundaries and genuine concurrency; an OpenInference adapter written before the ruling
  will invent one, which is the failure mode #18 names.

**What would change this answer.** Flip to OTel GenAI when three things are true together: the
GenAI repo cuts a release with a real schema URL; `gen_ai.tool.call.arguments` /
`.result` / `gen_ai.tool.definitions` move from `Opt-In` to `Recommended` (or the ecosystem
converges on setting the opt-in by default); and the handled-error question in §5 gets a ruling
that says an agent-visible tool failure is recorded. The single strongest leading indicator is
promotion of any `gen_ai.*` span or attribute to `release_candidate` — the same gate CI/CD, VCS
and process conventions passed in v1.43.0. Watch
[semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai)
releases and the stability badges in its attribute registry; nothing else is a reliable signal.

---

## Confidence and gaps

**High confidence** (read directly from spec source or release notes): all stability markers and
requirement levels in §1 and §4; the `execute_tool` attribute table; the
`gen_ai.tool.definitions` JSON schema; the v1.37–v1.42 breakage timeline; the Recording Errors
"handled errors" text; the zero-release / `TODO` schema-URL state of the GenAI repo; the
OpenInference `configuration.md` defaults, `tool_calling.md` structure, and required
`openinference.span.kind`; LangSmith's run fields; OpenAI's `function_call_output` having no
error field.

**Medium confidence** — verified from official docs but not from source or a conformance test:

- Whether first-party emitters populate `gen_ai.tool.definitions` in practice. For **arguments
  and results this is now settled and negative** — Microsoft Agent Framework's own docs say
  they require `ENABLE_SENSITIVE_DATA=true` (§4a), and Google ADK requires
  `OTEL_SEMCONV_STABILITY_OPT_IN` for current conventions. For `gen_ai.tool.definitions` I found
  no emitter that documents whether it populates the attribute at all. **I did not capture a
  real trace from any framework.** Opt-In attributes are exactly where documented conformance
  and emitted reality diverge, so **capturing one real trace from each candidate before writing
  adapter #2 is worth more than any further desk research.**
- The claim that OpenInference `TOOL` spans reliably carry `input.value` / `output.value`.
  The spec defines both as general span attributes and `configuration.md` implies they are on by
  default, but I found no per-span-kind requirement table — OpenInference has no requirement-level
  machinery at all.
- Arize's converter direction. I confirmed `convertGenAISpanAttributesToOpenInferenceSpanAttributes`
  exists and is referenced from Arize's docs; I did **not** read its source, and it is TypeScript
  (`@arizeai/openinference-genai`) while grader is Python. Ground 3 of the recommendation is the
  weakest of the four and should not be leaned on alone.

**Could not verify:**

- The OpenAI Responses object's own field list — `platform.openai.com` returned HTTP 403. That
  the `tools` parameter carries declarations is confirmed from the function-calling guide; that
  the *retrieved* Response object echoes `tools` back is **unverified**, and it matters for
  whether OpenAI logs alone can populate `session.tools`. Moot given the recommendation.
- Whether LangSmith has any specified tool-declaration field. `ls_invocation_params` is
  documented as "arbitrary configuration for tracking", not a declaration channel. Absence of
  evidence rather than evidence of absence — the run-data-format page simply does not address
  tool calls or schemas.
- Exactly how the OTel-maintained `opentelemetry-instrumentation-genai-langchain` renders
  LangGraph tool calls. The `1.0b0` README 404'd at the path tried. This is the most directly
  actionable gap: it would let grader compare an OTel rendering against its existing LangGraph
  adapter on the same run and settle the §5 handled-error question empirically.

**Likely to change within months:** the GenAI repo cutting its first release and schema URL;
`gen_ai.*` attributes moving off `Development`; the completion of the
`opentelemetry-python-contrib` → `opentelemetry-python-genai` migration; and the ecosystem
default flipping from v1.36.0 to `gen_ai_latest_experimental`. Any of these should trigger a
re-read of §1. The instrumentation packages went from nonexistent to `1.0b0` in eight weeks —
this file has a short half-life, and §1 and §2 are the sections that will rot first.
