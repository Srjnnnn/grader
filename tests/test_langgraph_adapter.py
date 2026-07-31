"""Tests for the LangGraph import adapter and ``grader run --from langgraph``."""

import json
from pathlib import Path

from grader.adapters.langgraph import (
    NO_RESULT_ERROR,
    to_session,
    to_trace,
    tools_from_openai,
)
from grader.cli import main
from grader.scorers import BUILTINS
from grader.scoring import run
from grader.trace import ToolCallStep, parse_session

EXAMPLES = Path(__file__).parent.parent / "examples"
FIXTURES = Path(__file__).parent / "fixtures"
CAPTURE = EXAMPLES / "sample_langgraph_run.json"


def _capture() -> dict:
    return json.loads(CAPTURE.read_text())


# --- the adapter mapping ---


def test_messages_map_to_steps_and_results_attach_to_calls() -> None:
    session = parse_session(to_session(_capture()["messages"]))
    steps = session.trajectories[0].steps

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


def test_to_trace_scores_end_to_end() -> None:
    session = parse_session(to_trace(_capture()))
    by_name: dict[str, list] = {}
    for r in run(session, BUILTINS):
        by_name.setdefault(r.score.name, []).append(r.score.value)

    # 5 tool calls: call_2 is a redundant repeat, call_3 errored, call_5 is undeclared.
    assert by_name["no_tool_errors"].count(False) == 1  # call_3
    assert by_name["no_duplicate_calls"].count(False) == 1  # call_2
    assert by_name["known_tool"].count(False) == 1  # call_5 (search_web)
    # arg_validity abstains on the undeclared tool, judging only the 4 get_weather calls
    assert len(by_name["arg_validity"]) == 4
    assert all(by_name["arg_validity"])


# --- calls whose result never arrived (ADR-0013) ---


def _ai_call(*, call_id: str | None = "call_x") -> dict:
    """An ``AIMessage`` making one ``get_weather`` call, optionally without a provider id."""
    call: dict = {"name": "get_weather", "args": {"city": "Paris"}}
    if call_id is not None:
        call["id"] = call_id
    return {"type": "ai", "content": "", "tool_calls": [call]}


def _only_call(messages: list) -> ToolCallStep:
    session = parse_session(to_session(messages))
    return next(s for s in session.trajectories[0].steps if isinstance(s, ToolCallStep))


def test_a_call_with_no_result_is_an_error_not_a_pass() -> None:
    """A call the capture never resolved is a failure, not a silent success."""
    call = _only_call([{"type": "human", "content": "weather?"}, _ai_call()])
    assert call.failed
    assert call.error == NO_RESULT_ERROR
    assert call.output is None


def test_a_call_with_no_result_fails_the_tool_scorers() -> None:
    """The bug this closes: an unresolved call used to score as a clean one."""
    session = parse_session(to_session([{"type": "human", "content": "?"}, _ai_call()]))
    scores = {r.score.name: r.score.value for r in run(session, BUILTINS)}

    assert scores["no_tool_errors"] is False
    assert scores["ended_cleanly"] is False
    assert scores["all_trajectories_ended_cleanly"] is False
    assert scores["tool_success_rate"] == 0.0


def test_a_call_with_no_provider_id_is_still_caught() -> None:
    """A call with no id can never be matched to a result, so it is never resolved."""
    assert _only_call([_ai_call(call_id=None)]).error == NO_RESULT_ERROR


def test_an_empty_result_is_a_success_not_a_missing_one() -> None:
    """A tool that returned nothing still returned — only an absent result is an error."""
    call = _only_call(
        [
            _ai_call(call_id="call_v"),
            {"type": "tool", "tool_call_id": "call_v", "content": ""},
        ]
    )
    assert not call.failed
    assert call.output == ""


# --- the `grader run --from langgraph` subcommand ---


def test_run_from_langgraph_prints_summary(capsys) -> None:
    code = main(["run", str(CAPTURE), "--from", "langgraph"])
    out = capsys.readouterr().out
    assert code == 1  # the sample has failing verdicts
    assert "no_tool_errors: 4/5" in out


def test_run_from_langgraph_emits_json(capsys) -> None:
    code = main(["run", str(CAPTURE), "--from", "langgraph", "--json"])
    data = json.loads(capsys.readouterr().out)
    # the whole built-in set runs by default, each entry naming its level and effect
    assert [s["name"] for s in data["scorers"]] == [s.scorer_name for s in BUILTINS]
    assert {s["effect"] for s in data["scorers"]} == {"pure"}
    assert code == 1


def test_from_langgraph_on_a_non_capture_exits_two(capsys) -> None:
    # a canonical trace has no "messages" key -> conversion fails -> exit 2
    code = main(
        ["run", str(FIXTURES / "restaurant_booking.json"), "--from", "langgraph"]
    )
    assert code == 2
