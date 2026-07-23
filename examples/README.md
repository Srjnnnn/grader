# Evaluating a real LangGraph agent with grader

`grader` never runs your agent — it scores a **recording**. Testing it against a real
LangGraph product is two steps: **capture** a run, then score it. The LangGraph adapter is
built in, so the second step is a single command.

## Files

| File | What it is |
|------|-----------|
| `sample_langgraph_run.json` | A realistic captured `result["messages"]` + tool schemas (a redundant call, a tool error, a retry, and an undeclared tool). |

The adapter itself lives in the library at **`grader.adapters.langgraph`** and is surfaced
through `grader run --from langgraph`.

## Try it

```bash
grader run examples/sample_langgraph_run.json --from langgraph
```

```
Session langgraph-weather — 4 scorer(s), 19 score(s), 0 error(s)

Session aggregates:
  no_tool_errors: 4/5 passed (80%)      # the 'Berln' typo call errored
  no_duplicate_calls: 4/5 passed (80%)  # Paris was fetched twice
  arg_validity: 4/4 passed (100%)       # abstains on the undeclared tool
  known_tool: 4/5 passed (80%)          # search_web was never declared
```

`--json` and `-o` and `--scorer` all work exactly as for a canonical trace:

```bash
grader run examples/sample_langgraph_run.json --from langgraph --json -o report.json
```

### Capture format

`--from langgraph` expects a JSON file shaped like:

```jsonc
{
  "messages": [ /* result["messages"], serialized */ ],
  "tools":    [ /* your tool JSON-schemas, OpenAI-function form (optional) */ ],
  "session_id": "run-1",   // optional metadata
  "input": "…",            // optional
  "goal": "…"              // optional
}
```

## Evaluate your own agent

Dump the messages and tool schemas your agent produced, then score:

```python
import json
from langgraph.prebuilt import create_react_agent
from langchain_core.utils.function_calling import convert_to_openai_tool

agent = create_react_agent(model, tools)
result = agent.invoke({"messages": [("user", "What's the weather in Paris and Berlin?")]})

capture = {
    "messages": [m.model_dump() for m in result["messages"]],
    "tools": [convert_to_openai_tool(t) for t in tools],
    "session_id": "run-1",
}
json.dump(capture, open("capture.json", "w"), indent=2)
```

```bash
grader run capture.json --from langgraph        # summary + layered exit code (0/1/2)
```

Prefer the library API? The adapter is importable directly:

```python
from grader.adapters.langgraph import to_trace
from grader.trace import parse_session
from grader.scoring import run
from grader.scorers import BUILTINS
from grader.report import build_report, format_summary

session = parse_session(to_trace(capture))
print(format_summary(build_report(session, run(session, BUILTINS), BUILTINS)))
```

## Notes & limits

- **Declare your tools.** Including `tools` is what activates `arg_validity` and
  `known_tool`; without them those two abstain and you only get `no_tool_errors` /
  `no_duplicate_calls`. The converter uses a **flat** type/required check (not full JSON
  Schema), matching grader's `ParamSpec`.
- **One trajectory per run.** The adapter maps a whole `messages` list to a single
  trajectory. If your graph pursues several distinct sub-goals, split the messages and build
  a trajectory per goal.
- **Reasoning steps.** Text content becomes `message` steps; the adapter doesn't emit
  `reasoning` steps by default. If you capture the model's thinking blocks, add them as
  `{"kind": "reasoning", "content": …}` steps.
- **Multi-turn.** Tool results attach to their call by `tool_call_id`; a result with no
  matching call is preserved as a `tool`-role message so nothing is silently dropped.
