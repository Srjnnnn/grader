# Evaluating a real LangGraph agent with grader

`grader` never runs your agent — it scores a **recording**. So testing it against a real
LangGraph product is two steps: **capture** a run, then **convert** it to the canonical
schema and score it. This folder is a worked example of that bridge.

> ⚠️ This is example code, not part of the `grader` library. Import adapters are out of the
> first cut's scope; copy `langgraph_adapter.py` into your own project and adapt as needed.

## Files

| File | What it is |
|------|-----------|
| `langgraph_adapter.py` | `to_session(messages, tools=…)` — maps a LangGraph `messages` list to a canonical trace dict; `tools_from_openai(...)` — maps tool JSON-schemas to `ToolSpec`s. |
| `sample_langgraph_run.json` | A realistic captured `result["messages"]` + tool schemas (a redundant call, a tool error, a retry, and an undeclared tool). |
| `run_langgraph_demo.py` | Converts the sample and prints grader's summary. |

## Try the demo

```bash
python examples/run_langgraph_demo.py
```

```
Session langgraph-weather — 4 scorer(s), 19 score(s), 0 error(s)

Session aggregates:
  no_tool_errors: 4/5 passed (80%)      # the 'Berln' typo call errored
  no_duplicate_calls: 4/5 passed (80%)  # Paris was fetched twice
  arg_validity: 4/4 passed (100%)       # abstains on the undeclared tool
  known_tool: 4/5 passed (80%)          # search_web was never declared
```

## Evaluate your own agent

The adapter reads the exact `messages` list a `create_react_agent` returns — either the live
message objects (they're duck-typed) or their `.model_dump()` dicts.

```python
from langgraph.prebuilt import create_react_agent
from langchain_core.utils.function_calling import convert_to_openai_tool

from langgraph_adapter import to_session, tools_from_openai
from grader.trace import parse_session
from grader.scoring import run
from grader.scorers import BUILTINS
from grader.report import build_report, format_summary

agent = create_react_agent(model, tools)
result = agent.invoke({"messages": [("user", "What's the weather in Paris and Berlin?")]})

trace = to_session(
    result["messages"],                                    # live objects work directly
    tools=tools_from_openai([convert_to_openai_tool(t) for t in tools]),
    session_id="run-1",
)

session = parse_session(trace)
report = build_report(session, run(session, BUILTINS), BUILTINS)
print(format_summary(report))
```

Prefer the CLI? Write the trace to disk and run `grader`:

```python
import json
json.dump(trace, open("trace.json", "w"), indent=2)
```

```bash
grader run trace.json                 # summary + layered exit code (0/1/2)
grader run trace.json --json -o report.json
```

## Notes & limits

- **Declare your tools.** Passing `tools=` is what activates `arg_validity` and
  `known_tool`; without it, those two abstain and you only get `no_tool_errors` /
  `no_duplicate_calls`. `tools_from_openai` uses a **flat** type/required check (not full
  JSON Schema), matching grader's `ParamSpec`.
- **One trajectory per run.** The adapter maps a whole `messages` list to a single
  trajectory. If your graph pursues several distinct sub-goals, split the messages and build
  a trajectory per goal (a Session accepts many).
- **Reasoning steps.** Text-only content becomes `message` steps; the adapter doesn't emit
  `reasoning` steps by default. If you capture the model's thinking blocks, add them as
  `{"kind": "reasoning", "content": …}` steps.
- **Multi-turn.** Tool results attach to their call by `tool_call_id`; a result with no
  matching call is preserved as a `tool`-role message so nothing is silently dropped.
