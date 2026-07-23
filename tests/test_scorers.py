"""Tests for the built-in tool/step-level scorer set (ticket #4)."""

from pathlib import Path

from grader.scorers import arg_validity, known_tool, no_duplicate_calls
from grader.scoring import run
from grader.trace import parse_session
from grader.trace import load_session

FIXTURES = Path(__file__).parent / "fixtures"


# --- Slice 2: no_duplicate_calls (redundant-request, retries are fine) ---


def test_redundant_repeat_of_a_successful_call_fails() -> None:
    # duplicate_calls.json: two identical *successful* get_weather calls.
    session = load_session(FIXTURES / "duplicate_calls.json")
    records = run(session, [no_duplicate_calls])
    by_unit = {r.unit_id: r.score.value for r in records}
    assert by_unit == {"step-0.1": True, "step-0.2": False}


def test_retry_after_error_is_not_a_duplicate() -> None:
    session = parse_session(
        {
            "trajectories": [
                {
                    "steps": [
                        {
                            "kind": "tool_call",
                            "tool": "search",
                            "args": {"q": "x"},
                            "error": "boom",
                        },
                        {
                            "kind": "tool_call",
                            "tool": "search",
                            "args": {"q": "x"},
                            "output": {"ok": True},
                        },
                    ]
                }
            ]
        }
    )
    records = run(session, [no_duplicate_calls])
    # the earlier identical call errored, so the repeat is a legitimate retry
    assert [r.score.value for r in records] == [True, True]


# --- Slice 3: arg_validity against declared tool specs ---


def test_arg_validity_verdicts_over_declared_tools() -> None:
    session = load_session(FIXTURES / "tool_schema_calls.json")
    records = run(session, [arg_validity])
    by_unit = {r.unit_id: r.score.value for r in records}
    assert by_unit == {
        "valid": True,
        "missing_required": False,
        "undeclared_param": False,
        "type_mismatch": False,
        "bool_not_number": False,  # bool must not satisfy "number"
    }
    # the undeclared tool has no spec — arg_validity abstains (no record)
    assert "unknown_tool" not in by_unit


def test_arg_validity_abstains_when_no_tools_declared() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")  # declares no tools
    assert run(session, [arg_validity]) == []


# --- Slice 4: known_tool ---


def test_known_tool_flags_only_the_undeclared_tool() -> None:
    session = load_session(FIXTURES / "tool_schema_calls.json")
    records = run(session, [known_tool])
    by_unit = {r.unit_id: r.score.value for r in records}
    assert by_unit["unknown_tool"] is False
    declared = {k: v for k, v in by_unit.items() if k != "unknown_tool"}
    assert declared and all(v is True for v in declared.values())


def test_known_tool_abstains_when_no_tools_declared() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    assert run(session, [known_tool]) == []
