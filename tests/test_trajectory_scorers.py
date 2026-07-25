"""Tests for the built-in trajectory-level scorer set (ticket #12).

These are the path-quality checks that need the whole ordered sequence of steps in view —
things the step/tool-level set (#4) structurally cannot see. All are ``pure`` (deterministic,
no I/O), boolean, positive-polarity (``value=True`` = healthy).
"""

from grader.scorers import ended_cleanly, terminal_step_kind
from grader.scoring import run
from grader.trace import parse_session


def _traj(*steps: dict) -> "object":
    """A single-trajectory session wrapping ``steps`` — keeps the tests terse."""
    return parse_session({"trajectories": [{"steps": list(steps)}]})


TOOL_OK = {"kind": "tool_call", "tool": "search", "args": {"q": "x"}, "output": {"ok": 1}}
TOOL_ERR = {"kind": "tool_call", "tool": "search", "args": {"q": "x"}, "error": "boom"}
REASONING = {"kind": "reasoning", "content": "thinking"}
FINAL_MSG = {"kind": "message", "role": "assistant", "content": "here you go"}


# --- ended_cleanly: the last tool_call in the path did not error ---


def test_ended_cleanly_passes_when_last_tool_call_succeeded() -> None:
    session = _traj(TOOL_ERR, TOOL_OK)  # a failure, then a success
    records = run(session, [ended_cleanly])
    assert [(r.unit_id, r.level, r.score.value) for r in records] == [
        ("traj-0", "trajectory", True)
    ]


def test_ended_cleanly_fails_when_last_tool_call_errored() -> None:
    session = _traj(TOOL_OK, TOOL_ERR)  # a success, then a failure
    (record,) = run(session, [ended_cleanly])
    assert record.score.value is False
    assert record.score.rationale is not None  # names the failing call


def test_ended_cleanly_ignores_trailing_non_tool_steps() -> None:
    # A trailing message/reasoning does not change the last *tool_call*'s verdict.
    session = _traj(TOOL_OK, FINAL_MSG)
    (record,) = run(session, [ended_cleanly])
    assert record.score.value is True


def test_ended_cleanly_abstains_with_no_tool_calls() -> None:
    session = _traj(REASONING, FINAL_MSG)
    assert run(session, [ended_cleanly]) == []


# --- terminal_step_kind: a categorical fact about how the path ended, not a verdict ---


def test_terminal_step_kind_reports_message_when_path_ends_in_a_message() -> None:
    session = _traj(TOOL_OK, FINAL_MSG)
    (record,) = run(session, [terminal_step_kind])
    assert (record.unit_id, record.level) == ("traj-0", "trajectory")
    assert record.score.kind == "categorical"
    assert record.score.value == "message"


def test_terminal_step_kind_reports_tool_call_when_path_trails_off_mid_action() -> None:
    session = _traj(REASONING, TOOL_OK)  # ends on a tool_call
    (record,) = run(session, [terminal_step_kind])
    assert record.score.value == "tool_call"


def test_terminal_step_kind_reports_reasoning() -> None:
    session = _traj(TOOL_OK, REASONING)  # ends mid-thought
    (record,) = run(session, [terminal_step_kind])
    assert record.score.value == "reasoning"


def test_terminal_step_kind_abstains_on_empty_trajectory() -> None:
    session = _traj()
    assert run(session, [terminal_step_kind]) == []
