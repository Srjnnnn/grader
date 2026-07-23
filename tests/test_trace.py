"""Tests for the canonical trace schema."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from grader.trace import (
    MessageStep,
    ParamSpec,
    ReasoningStep,
    Session,
    ToolCallStep,
    ToolSpec,
    load_session,
    parse_session,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize(
    "name", ["restaurant_booking", "duplicate_calls", "multi_trajectory"]
)
def test_fixtures_load(name: str) -> None:
    session = load_session(FIXTURES / f"{name}.json")
    assert isinstance(session, Session)
    assert session.trajectories, "every fixture has at least one trajectory"


def test_discriminated_union_picks_the_right_step_type() -> None:
    session = load_session(FIXTURES / "duplicate_calls.json")
    steps = session.trajectories[0].steps
    assert isinstance(steps[0], ReasoningStep)
    assert isinstance(steps[1], ToolCallStep)
    assert isinstance(steps[3], MessageStep)


def test_tool_error_is_captured() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    book = session.trajectories[0].steps[2]
    assert isinstance(book, ToolCallStep)
    assert book.failed
    assert book.error == "no availability at requested time"
    assert book.output is None


def test_successful_tool_call_has_no_error() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    search = session.trajectories[0].steps[0]
    assert isinstance(search, ToolCallStep)
    assert not search.failed
    assert search.output == {"results": ["Osteria", "Katz Orange"]}


def test_ids_are_autoassigned_positionally_when_omitted() -> None:
    # duplicate_calls.json omits every id.
    session = load_session(FIXTURES / "duplicate_calls.json")
    assert session.id == "session"
    traj = session.trajectories[0]
    assert traj.id == "traj-0"
    assert [s.id for s in traj.steps] == [
        "step-0.0",
        "step-0.1",
        "step-0.2",
        "step-0.3",
    ]


def test_authored_ids_are_preserved() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    assert session.id == "sess-restaurant"
    assert session.trajectories[0].id == "traj-book"
    assert session.trajectories[0].steps[0].id == "step-search"


def test_multiple_trajectories_supported() -> None:
    session = load_session(FIXTURES / "multi_trajectory.json")
    assert [t.id for t in session.trajectories] == ["traj-list", "traj-joke"]


def test_duplicate_identical_tool_calls_are_representable() -> None:
    session = load_session(FIXTURES / "duplicate_calls.json")
    calls = [
        s for s in session.trajectories[0].steps if isinstance(s, ToolCallStep)
    ]
    assert len(calls) == 2
    assert calls[0].tool == calls[1].tool
    assert calls[0].args == calls[1].args


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_session(
            {
                "trajectories": [
                    {"steps": [{"kind": "reasoning", "content": "x", "bogus": 1}]}
                ]
            }
        )


def test_unknown_step_kind_is_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_session(
            {"trajectories": [{"steps": [{"kind": "teleport", "content": "x"}]}]}
        )


def test_empty_session_is_valid() -> None:
    session = parse_session({})
    assert session.id == "session"
    assert session.trajectories == []


def test_session_can_declare_tools() -> None:
    session = parse_session(
        {
            "tools": [
                {
                    "name": "get_weather",
                    "params": [
                        {"name": "city", "type": "string", "required": True},
                        {"name": "units", "type": "string", "required": False},
                    ],
                }
            ],
            "trajectories": [],
        }
    )
    assert len(session.tools) == 1
    tool = session.tools[0]
    assert isinstance(tool, ToolSpec)
    assert tool.name == "get_weather"
    assert all(isinstance(p, ParamSpec) for p in tool.params)
    assert [p.name for p in tool.params] == ["city", "units"]
    assert tool.params[0].type == "string"
    assert tool.params[0].required is True
    assert tool.params[1].required is False


def test_tools_default_to_empty_and_param_required_defaults_true() -> None:
    session = parse_session({"tools": [{"name": "t", "params": [{"name": "x"}]}]})
    assert parse_session({}).tools == []
    param = session.tools[0].params[0]
    assert param.required is True
    assert param.type is None
