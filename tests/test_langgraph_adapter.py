"""Tests for the example LangGraph -> canonical-schema adapter."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "examples"))

from langgraph_adapter import to_session, tools_from_openai  # noqa: E402

from grader.scorers import BUILTINS
from grader.scoring import run
from grader.trace import ToolCallStep, parse_session

EXAMPLES = Path(__file__).parent.parent / "examples"


def _capture() -> dict:
    return json.loads((EXAMPLES / "sample_langgraph_run.json").read_text())


def test_messages_map_to_steps_and_results_attach_to_calls() -> None:
    capture = _capture()
    session = parse_session(to_session(capture["messages"]))
    steps = session.trajectories[0].steps

    # first user message, then the tool calls with their results attached
    assert steps[0].kind == "message" and steps[0].role == "user"
    call_1 = next(s for s in steps if isinstance(s, ToolCallStep) and s.id == "call_1")
    assert call_1.tool == "get_weather"
    assert call_1.args == {"city": "Paris"}
    assert call_1.output == "Paris: 17C, cloudy"
    # the errored result becomes .error, not .output
    call_3 = next(s for s in steps if isinstance(s, ToolCallStep) and s.id == "call_3")
    assert call_3.failed and call_3.error == "unknown city 'Berln'"
    assert call_3.output is None


def test_tools_from_openai_produces_paramspecs() -> None:
    tools = tools_from_openai(_capture()["tools"])
    assert tools == [
        {
            "name": "get_weather",
            "params": [
                {"name": "city", "type": "string", "required": True},
                {"name": "units", "type": "string", "required": False},
            ],
        }
    ]


def test_converted_trace_scores_end_to_end() -> None:
    capture = _capture()
    session = parse_session(
        to_session(capture["messages"], tools=tools_from_openai(capture["tools"]))
    )
    records = run(session, BUILTINS)
    by_name = {}
    for r in records:
        by_name.setdefault(r.score.name, []).append(r.score.value)

    # 5 tool calls: call_2 is a redundant repeat, call_3 errored, call_5 is undeclared.
    assert by_name["no_tool_errors"].count(False) == 1  # call_3
    assert by_name["no_duplicate_calls"].count(False) == 1  # call_2
    assert by_name["known_tool"].count(False) == 1  # call_5 (search_web)
    # arg_validity abstains on the undeclared tool, so it only judges the 4 get_weather calls
    assert len(by_name["arg_validity"]) == 4
    assert all(by_name["arg_validity"])
