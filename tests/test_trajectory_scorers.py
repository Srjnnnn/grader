"""Tests for the built-in trajectory-level scorer set (ticket #12).

These are the path-quality checks that need the whole ordered sequence of steps in view —
things the step/tool-level set (#4) structurally cannot see. All are ``pure`` (deterministic,
no I/O), boolean, positive-polarity (``value=True`` = healthy).
"""

from grader.scorers import (
    BUILTINS,
    bounded_retries,
    ended_cleanly,
    no_looping,
    no_redundant_calls,
    terminal_step_kind,
)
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


# --- Ticket #12 debt: the path checks that never shipped ---

# --- no_redundant_calls: the whole-path view of no_duplicate_calls ---


def test_no_redundant_calls_fails_when_the_path_repeats_a_successful_call() -> None:
    session = _traj(TOOL_OK, REASONING, TOOL_OK)  # same (tool, args), already answered
    (record,) = run(session, [no_redundant_calls])
    assert record.score.value is False
    assert record.score.rationale is not None


# --- no_looping: the path oscillates through a repeated block of calls ---

TOOL_A = {"kind": "tool_call", "tool": "search", "args": {"q": "a"}, "output": 1}
TOOL_B = {"kind": "tool_call", "tool": "lookup", "args": {"id": 1}, "output": 2}
TOOL_C = {"kind": "tool_call", "tool": "fetch", "args": {"url": "u"}, "output": 3}


def test_no_looping_fails_on_an_immediately_repeated_block() -> None:
    """A->B->A->B is the canonical agent loop: the same plan, run twice, going nowhere."""
    session = _traj(TOOL_A, TOOL_B, TOOL_A, TOOL_B)
    (record,) = run(session, [no_looping])
    assert record.score.value is False
    assert record.score.rationale is not None


def test_no_looping_tolerates_revisiting_a_tool_later() -> None:
    """Non-adjacent recurrence is how plenty of correct paths look — it is not a loop."""
    session = _traj(TOOL_A, TOOL_B, TOOL_C, TOOL_A)
    (record,) = run(session, [no_looping])
    assert record.score.value is True


def test_no_looping_ignores_a_single_repeated_call() -> None:
    """A->A is a redundant call or a retry; those checks own it, so this one stays quiet."""
    session = _traj(TOOL_A, TOOL_A, TOOL_B, TOOL_C)
    (record,) = run(session, [no_looping])
    assert record.score.value is True


def test_no_looping_abstains_on_a_path_too_short_to_loop() -> None:
    session = _traj(TOOL_A, TOOL_B, TOOL_A)
    assert run(session, [no_looping]) == []


# --- bounded_retries: the same failing call hammered without ever succeeding ---


def test_bounded_retries_fails_on_a_retry_storm() -> None:
    """Three failed attempts at the identical call is an agent stuck, not persevering."""
    session = _traj(TOOL_ERR, TOOL_ERR, TOOL_ERR)
    (record,) = run(session, [bounded_retries])
    assert record.score.value is False
    assert "search" in record.score.rationale


def test_bounded_retries_allows_a_reasonable_retry() -> None:
    """One retry after a failure is ordinary, correct agent behaviour."""
    session = _traj(TOOL_ERR, TOOL_ERR)
    (record,) = run(session, [bounded_retries])
    assert record.score.value is True


def test_bounded_retries_forgives_a_call_that_eventually_succeeded() -> None:
    """Persistence that worked is not a storm — the point is retrying *without* an answer."""
    session = _traj(TOOL_ERR, TOOL_ERR, TOOL_OK)
    (record,) = run(session, [bounded_retries])
    assert record.score.value is True


def test_bounded_retries_abstains_when_no_tool_call_was_made() -> None:
    assert run(_traj(REASONING, FINAL_MSG), [bounded_retries]) == []


def test_the_path_checks_ship_in_the_builtins() -> None:
    names = {s.scorer_name for s in BUILTINS}
    assert {"no_redundant_calls", "no_looping", "bounded_retries"} <= names
