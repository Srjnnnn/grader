# Examples

Four things you can run against `grader` without writing a trace first: a worked canonical
trace that exercises **every built-in scorer**, a companion trace that shows what
*abstention* looks like, a script that mixes **custom scorers** in with the built-ins, and an
end-to-end **LangGraph** capture.

| File | What it is |
|------|-----------|
| `support_agent_session.json` | A canonical trace — one support session, five trajectories, one failure mode each. Every built-in scorer fires, most in both directions. |
| `no_tools_session.json` | The same agent captured *without* tool declarations — nothing fails, three scorers judge nothing. The case for `--require-coverage`. |
| `custom_scorers.py` | Three scorers of your own (verdict / measurement / abstaining), run alongside `BUILTINS` through the library API. |
| `sample_langgraph_run.json` | A realistic captured `result["messages"]` + tool schemas, for `--from langgraph`. |

Everything below assumes `pip install -e .` from the repo root; `grader …` and
`python -m grader …` are interchangeable.

---

## 1. The worked trace — every scorer, one file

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
  …
```

Exit code `1` — the agent misbehaved, and the trace scored cleanly (see [Exit
codes](#exit-codes)).

### One trajectory per failure mode

The session is deliberately built so each trajectory isolates one thing. Read them against
`traj-lookup`, which is the same agent doing everything right.

| Trajectory | What it does | What fires |
|------------|--------------|-----------|
| `traj-lookup` | Looks the order up once and answers. | Nothing — the baseline. Every scorer passes. |
| `traj-refund` | Repeats a successful call, then breaks its tool schemas three different ways, then invents a tool. | `no_duplicate_calls`, `no_redundant_calls`, `arg_validity` ×3, `known_tool`, `all_tools_known` |
| `traj-invoice` | Calls `fetch_invoice` three times; every attempt 503s. | `bounded_retries`, `ended_cleanly`, `no_tool_errors` ×3 |
| `traj-warranty` | Runs the block `search_kb → get_order` twice in a row, all four calls erroring. | `no_looping`, `ended_cleanly`, `no_tool_errors` ×4 |
| `traj-chitchat` | Answers from memory; makes no tool call at all. | Nothing — every tool- and path-level scorer **abstains**. |

Each interesting step carries a `metadata.case` note saying which scorer it is there for, so
the trace explains itself when you open it.

### The distinctions the trace is built to show

- **A duplicate is not a retry.** `traj-refund` repeats a call that *succeeded* → that's
  redundancy, and `no_duplicate_calls` fails. `traj-invoice` repeats a call that *errored* →
  that's a retry, `no_duplicate_calls` passes on all three, and `bounded_retries` is the
  scorer that owns "you've retried too long".
- **A loop is not either of those.** `traj-warranty` never repeats a *successful* call and
  never reaches 3 attempts of anything, so only `no_looping` fires — the three repeat checks
  divide the space and don't double-report.
- **A broken schema is not a broken call.** `step-refund-bad-type` sends `amount` as
  `"42.00"` and the tool coerces it and *succeeds*. `no_tool_errors` passes; `arg_validity`
  is the only thing that catches it:

  ```jsonc
  {
    "unit_id": "step-refund-bad-type",
    "scorer_name": "arg_validity",
    "score": { "value": false, "kind": "boolean", "fails_below": 1.0,
               "rationale": "param 'amount' expected number" }
  }
  ```

- **An invented tool has no spec.** `escalate_to_human` was never declared, so `known_tool`
  fails and `arg_validity` **abstains** rather than inventing a violation — which is why
  `arg_validity` shows 13 judged of 14 eligible.
- **A measurement is not a verdict.** `terminal_step_kind` reports `message=4, tool_call=1`
  and can never fail a build. It says `traj-invoice` trailed off mid-tool-call; whether that
  is a bug is your call, not grader's.
- **Ending cleanly is not the same as behaving.** `traj-refund` breaks four rules yet
  `ended_cleanly` passes — its last call succeeded. Path-terminal health and per-call health
  are different questions.

### Usages, on this file

```bash
# Just the two path-repetition checks
grader run examples/support_agent_session.json --scorer bounded_retries --scorer no_looping

# Machine JSON to stdout, for piping
grader run examples/support_agent_session.json --json | jq '.scores[] | select(.score.value == false)'

# JSON to a file; the summary is still printed to stdout
grader run examples/support_agent_session.json -o report.json

# Every failing verdict, with its unit and its reason
grader run examples/support_agent_session.json --json \
  | jq -r '.scores[] | select(.score.fails_below != null)
           | select(.score.value == false or ((.score.value|type) == "number" and .score.value < .score.fails_below))
           | "\(.unit_id)\t\(.score.name)\t\(.score.rationale)"'
```

That last one is the whole session as a defect list — 21 lines, abridged here:

```
sess-support                all_tools_known        undeclared: escalate_to_human
sess-support                tool_success_rate      8 of 14 calls errored
traj-refund                 no_redundant_calls     re-asked: get_order
step-refund-get-again       no_duplicate_calls     repeats an earlier successful call
step-refund-missing-arg     arg_validity           missing required param 'amount'
step-refund-bad-type        arg_validity           param 'amount' expected number
step-refund-extra-arg       arg_validity           undeclared param 'cc'
step-refund-invented-tool   known_tool             tool 'escalate_to_human' is not declared
traj-invoice                bounded_retries        retried without success: fetch_invoice
traj-warranty               no_looping             repeated block: search_kb -> get_order
traj-warranty               ended_cleanly          final call to 'get_order' errored: timeout
```

Note what's **not** in that list: `terminal_step_kind` reported `tool_call` for
`traj-invoice` but carries no gate, so it never shows up as a failure.

### Exit codes

```bash
grader run examples/support_agent_session.json; echo $?   # 1 — verdicts failed
grader run examples/no_tools_session.json;      echo $?   # 0 — nothing failed
grader run examples/missing.json;               echo $?   # 2 — couldn't score it
```

`1` means *look at your agent*; `2` means *look at your trace or your grader*. In CI that
distinction is the point — a broken trace should never read as a passing run:

```bash
grader run examples/support_agent_session.json -o report.json
case $? in
  0) echo "clean" ;;
  1) echo "agent regressed"; exit 1 ;;
  2) echo "could not score — fix the trace"; exit 2 ;;
  3) echo "a judge disagreed (not reproducible)" ;;
esac
```

---

## 2. Abstention, and the coverage flag

`no_tools_session.json` is the same lookup, captured without the session's `tools` block —
the single most common way a real capture loses its checks.

```bash
grader run examples/no_tools_session.json; echo $?
```

```
Session sess-undeclared — 12 scorer(s), 8 score(s), 0 error(s)
…
Not evaluated:
  arg_validity: judged 0 of 1 eligible unit(s)
  known_tool: judged 0 of 1 eligible unit(s)
  no_looping: judged 0 of 1 eligible unit(s)
  all_tools_known: judged 0 of 1 eligible unit(s)
```

Exit `0`. Nothing failed — but the call passes a garbage `nonsense: 7` argument to an
undeclared tool, and **no scorer looked**. Abstention is recorded as nothing, so a report
where nothing was checked looks exactly like a clean one; coverage is what tells them apart,
and it's reported always and enforced only on request:

```bash
grader run examples/no_tools_session.json --require-coverage; echo $?   # 2
```

Fix the capture (declare the tools, as `support_agent_session.json` does) and the same flag
passes. `--require-lossless` is the adapter-side twin: exit `2` if the conversion threw
anything away.

---

## 3. Your own scorers, alongside the built-ins

```bash
python examples/custom_scorers.py examples/support_agent_session.json
```

The script defines three scorers, one per shape the interface allows:

| Scorer | Level | Shape |
|--------|-------|-------|
| `no_email_in_args` | step, narrowed to `tool_call` | Boolean **verdict** — booleans gate at 1.0 by default, so `False` fails. Catches the `cc: ops@example.com` arg in `traj-refund`. |
| `tool_calls_made` | trajectory | Numeric **measurement** — no gate, so it is reported and never enforced. |
| `answered_the_customer` | trajectory | Boolean that **abstains** when the path has no assistant message — `traj-invoice` gets no verdict rather than a failure. |

It also shows the library API the CLI wraps, and gating on something no built-in
expresses — a per-trajectory call budget read straight off the report:

```python
session = load_session(path)
scorers = [*BUILTINS, *CUSTOM]
records = run(session, scorers, strict=True)   # strict: a scorer bug raises instead of hiding
report  = build_report(session, records, scorers)

print(format_summary(report))
over = [r for r in report.scores if r.score.name == "tool_calls_made" and r.score.value > 3]
```

```
Over the 3-call budget:
  traj-refund: 6 tool calls
  traj-warranty: 4 tool calls
```

The CLI can run a custom scorer by name too, as long as the module that registers it has
been imported — `grader run` itself only imports `grader.scorers`:

```bash
PYTHONPATH=examples python -c "
import custom_scorers, grader.cli, sys
sys.exit(grader.cli.main(['run', 'examples/support_agent_session.json',
                          '--scorer', 'no_email_in_args']))"
```

---

## 4. Evaluating a real LangGraph agent

`grader` never runs your agent — it scores a **recording**. Testing it against a real
LangGraph product is two steps: **capture** a run, then score it. The LangGraph adapter is
built in, so the second step is a single command.

`sample_langgraph_run.json` is a realistic captured `result["messages"]` + tool schemas (a
redundant call, a tool error, a retry, and an undeclared tool). The adapter itself lives in
the library at **`grader.adapters.langgraph`** and is surfaced through
`grader run --from langgraph`.

```bash
grader run examples/sample_langgraph_run.json --from langgraph
```

```
Session langgraph-weather — 12 scorer(s), 27 score(s), 0 error(s)

Session aggregates:
  all_trajectories_ended_cleanly: 1/1 passed (100%)
  all_tools_known: 0/1 passed (0%)      # search_web was never declared
  tool_success_rate: mean 0.80 (min 0.80, max 0.80, n=1)
  ended_cleanly: 1/1 passed (100%)
  terminal_step_kind: message=1
  no_redundant_calls: 0/1 passed (0%)   # Paris was fetched twice
  no_looping: 1/1 passed (100%)
  bounded_retries: 1/1 passed (100%)
  no_tool_errors: 4/5 passed (80%)      # the 'Berln' typo call errored
  no_duplicate_calls: 4/5 passed (80%)
  arg_validity: 4/4 passed (100%)       # abstains on the undeclared tool
  known_tool: 4/5 passed (80%)

Trajectory traj-0:
  …
```

The whole `messages` list becomes one trajectory (`traj-0` — the adapter assigns ids
positionally), which is why the session and trajectory aggregates agree line for line here
and diverge in `support_agent_session.json`.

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

### Evaluate your own agent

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

### Notes & limits

- **Declare your tools.** Including `tools` is what activates `arg_validity` and
  `known_tool`; without them those two abstain and you only get `no_tool_errors` /
  `no_duplicate_calls` (see §2). The converter uses a **flat** type/required check (not full
  JSON Schema), matching grader's `ParamSpec`.
- **One trajectory per run.** The adapter maps a whole `messages` list to a single
  trajectory. If your graph pursues several distinct sub-goals, split the messages and build
  a trajectory per goal — `support_agent_session.json` shows what a multi-trajectory session
  looks like.
- **Reasoning steps.** Text content becomes `message` steps; the adapter doesn't emit
  `reasoning` steps by default. If you capture the model's thinking blocks, add them as
  `{"kind": "reasoning", "content": …}` steps.
- **Multi-turn.** Tool results attach to their call by `tool_call_id`; a result with no
  matching call is preserved as a `tool`-role message so nothing is silently dropped.

---

## Writing your own trace

`support_agent_session.json` doubles as a schema reference: session → trajectories → steps,
a `tools` block with typed `params`, and all three step kinds (`tool_call`, `message`,
`reasoning`). IDs are optional — the ones there are named only so the report is readable;
omit them and you get `traj-0`, `step-0.2`. Unknown fields are **rejected**, so notes have to
live in a `metadata` object (which is what the `case` annotations use) rather than as
free-floating keys.
