"""Tests for the LangGraph import adapter and ``grader run --from langgraph``."""

import json
from pathlib import Path

from grader.adapters.langgraph import (
    DROP_CONTENT_BLOCK,
    DROP_MESSAGE_METADATA,
    DROP_UNKNOWN_MESSAGE,
    NO_RESULT_ERROR,
    to_session,
    to_trace,
    tools_from_openai,
)
from grader.report import AdapterInfo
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


def _steps(messages: list) -> list:
    trace, _ = to_session(messages)
    return parse_session(trace).trajectories[0].steps


def _by_source_id(steps: list, source_id: str) -> ToolCallStep:
    """Find a call by the provider id the adapter preserved in ``metadata``."""
    return next(
        s
        for s in steps
        if isinstance(s, ToolCallStep) and s.metadata.get("source_id") == source_id
    )


def test_messages_map_to_steps_and_results_attach_to_calls() -> None:
    steps = _steps(_capture()["messages"])

    assert steps[0].kind == "message" and steps[0].role == "user"
    call_1 = _by_source_id(steps, "call_1")
    assert call_1.tool == "get_weather"
    assert call_1.args == {"city": "Paris"}
    assert call_1.output == "Paris: 17C, cloudy"
    # the errored result becomes .error, not .output
    call_3 = _by_source_id(steps, "call_3")
    assert call_3.failed and call_3.error == "unknown city 'Berln'"
    assert call_3.output is None


def test_provider_ids_are_preserved_but_are_not_the_unit_id() -> None:
    """ADR-0013: grader assigns ids, so uniqueness is free; the source id rides in metadata."""
    steps = _steps(_capture()["messages"])
    calls = [s for s in steps if isinstance(s, ToolCallStep)]

    assert [s.id for s in steps] == [f"step-0.{i}" for i in range(len(steps))]
    assert [c.metadata["source_id"] for c in calls] == [
        "call_1",
        "call_2",
        "call_3",
        "call_4",
        "call_5",
    ]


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
    trace, _ = to_trace(_capture())
    session = parse_session(trace)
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
    return next(s for s in _steps(messages) if isinstance(s, ToolCallStep))


def test_a_call_with_no_result_is_an_error_not_a_pass() -> None:
    """A call the capture never resolved is a failure, not a silent success."""
    call = _only_call([{"type": "human", "content": "weather?"}, _ai_call()])
    assert call.failed
    assert call.error == NO_RESULT_ERROR
    assert call.output is None


def test_a_call_with_no_result_fails_the_tool_scorers() -> None:
    """The bug this closes: an unresolved call used to score as a clean one."""
    trace, _ = to_session([{"type": "human", "content": "?"}, _ai_call()])
    session = parse_session(trace)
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


# --- reasoning steps and declared drops (ADR-0013 tier 2, ADR-0014) ---


def _info(messages: list) -> AdapterInfo:
    return to_session(messages)[1]


def _drops(messages: list) -> dict[str, int]:
    return {d.cls: d.count for d in _info(messages).drops}


def test_thinking_blocks_become_reasoning_steps() -> None:
    """Source-marked thinking is a `reasoning` step, in block order beside its text."""
    steps = _steps(
        [
            {
                "type": "ai",
                "content": [
                    {"type": "thinking", "thinking": "Paris first."},
                    {"type": "text", "text": "Let me check."},
                ],
            }
        ]
    )
    assert [(s.kind, s.content) for s in steps] == [
        ("reasoning", "Paris first."),
        ("message", "Let me check."),
    ]


def test_adjacent_text_blocks_still_merge_into_one_message() -> None:
    steps = _steps(
        [
            {
                "type": "ai",
                "content": [
                    {"type": "text", "text": "one "},
                    {"type": "text", "text": "message"},
                ],
            }
        ]
    )
    assert [(s.kind, s.content) for s in steps] == [("message", "one message")]


def test_a_dropped_content_block_is_declared_not_skipped() -> None:
    """An image block cannot be carried — so it is counted, not silently ignored."""
    messages = [
        {
            "type": "human",
            "content": [
                {"type": "text", "text": "what is this?"},
                {"type": "image_url", "image_url": {"url": "http://x/y.png"}},
            ],
        }
    ]
    assert _drops(messages) == {DROP_CONTENT_BLOCK: 1}


def test_uncarried_message_fields_are_declared() -> None:
    """`usage` is token counts the schema has nowhere to put — a real loss, recorded."""
    messages = [{"type": "ai", "content": "hi", "usage_metadata": {"total_tokens": 42}}]
    assert _drops(messages) == {DROP_MESSAGE_METADATA: 1}


def test_an_unmappable_message_type_is_declared() -> None:
    """No honest role to invent for it, so it is declared rather than guessed at."""
    assert _drops([{"type": "chat", "content": "?"}]) == {DROP_UNKNOWN_MESSAGE: 1}


def test_empty_metadata_containers_are_not_a_drop() -> None:
    """Serialized LangChain messages carry these empty; reporting them would be noise."""
    messages = [{"type": "ai", "content": "hi", "additional_kwargs": {}}]
    assert _drops(messages) == {}


def test_a_clean_capture_declares_no_drops() -> None:
    info = _info(_capture()["messages"])
    assert info.name == "langgraph" and info.version == "1"
    assert info.drops == [] and not info.lossy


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


def test_report_carries_the_adapter_that_produced_the_trace(capsys) -> None:
    main(["run", str(CAPTURE), "--from", "langgraph", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["adapter"] == {"name": "langgraph", "version": "1", "drops": []}


def test_a_canonical_trace_has_no_adapter(capsys) -> None:
    """Absent rather than empty, so "was this adapted at all" is answerable from the file."""
    main(["run", str(FIXTURES / "restaurant_booking.json"), "--json"])
    assert json.loads(capsys.readouterr().out)["adapter"] is None


def _lossy_capture(tmp_path: Path) -> Path:
    capture = _capture()
    capture["messages"].append(
        {"type": "ai", "content": [{"type": "image_url", "image_url": {"url": "x"}}]}
    )
    path = tmp_path / "lossy.json"
    path.write_text(json.dumps(capture))
    return path


def test_drops_are_reported_but_do_not_gate_by_default(tmp_path, capsys) -> None:
    code = main(["run", str(_lossy_capture(tmp_path)), "--from", "langgraph"])
    out = capsys.readouterr().out
    assert "Dropped by adapter langgraph:" in out
    assert f"  {DROP_CONTENT_BLOCK}: 1" in out
    assert code == 1  # the sample's own failing verdicts, not the drop


def test_require_lossless_turns_a_drop_into_exit_two(tmp_path, capsys) -> None:
    code = main(
        ["run", str(_lossy_capture(tmp_path)), "--from", "langgraph", "--require-lossless"]
    )
    capsys.readouterr()
    assert code == 2


def test_require_lossless_is_quiet_on_a_clean_capture(capsys) -> None:
    code = main(["run", str(CAPTURE), "--from", "langgraph", "--require-lossless"])
    capsys.readouterr()
    assert code == 1  # unchanged: nothing was dropped


def test_from_langgraph_on_a_non_capture_exits_two(capsys) -> None:
    # a canonical trace has no "messages" key -> conversion fails -> exit 2
    code = main(
        ["run", str(FIXTURES / "restaurant_booking.json"), "--from", "langgraph"]
    )
    assert code == 2
