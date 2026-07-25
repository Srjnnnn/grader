"""Tests for the built-in session-level scorer set (ticket #14).

These are **roll-up scorers** (ADR-0010): each re-derives a step- or trajectory-level concept
over the whole session, sharing one pure predicate with its lower-level sibling so the two can
never disagree. They exist because an Aggregate reports the same number but cannot gate.

Each is exercised through ``run`` — the harness picks the unit and level — never by calling
the scorer function directly.
"""

from grader.scorers import (
    BUILTINS,
    all_tools_known,
    all_trajectories_ended_cleanly,
    ended_cleanly,
    tool_success_rate,
)
from grader.scoring import run
from grader.trace import parse_session

TOOL_OK = {"kind": "tool_call", "tool": "search", "args": {"q": "x"}, "output": {"ok": 1}}
TOOL_ERR = {"kind": "tool_call", "tool": "search", "args": {"q": "x"}, "error": "boom"}
TOOL_UNDECLARED = {"kind": "tool_call", "tool": "teleport", "args": {}}
REASONING = {"kind": "reasoning", "content": "thinking"}
FINAL_MSG = {"kind": "message", "role": "assistant", "content": "here you go"}

TOOLS = [{"name": "search", "params": [{"name": "q"}]}]


def _session(*trajectories: list[dict], tools: list[dict] | None = None):
    """A session whose trajectories are the given step lists — keeps the tests terse."""
    return parse_session(
        {
            "trajectories": [{"steps": steps} for steps in trajectories],
            "tools": tools or [],
        }
    )


# --- all_trajectories_ended_cleanly: every path's final tool call succeeded ---


def test_passes_when_every_trajectory_ended_cleanly() -> None:
    session = _session([TOOL_ERR, TOOL_OK], [TOOL_OK])  # each recovers or succeeds
    (record,) = run(session, [all_trajectories_ended_cleanly])
    assert record.unit_id == "session"
    assert record.level == "session"
    assert record.score.value is True


def test_fails_and_names_the_trajectory_that_ended_on_an_error() -> None:
    """One bad path fails the session — and the verdict says which, or it's not actionable."""
    session = _session([TOOL_OK], [TOOL_OK, TOOL_ERR])
    (record,) = run(session, [all_trajectories_ended_cleanly])
    assert record.score.value is False
    assert "traj-1" in record.score.rationale


def test_abstains_when_no_trajectory_made_a_tool_call() -> None:
    """No calls means the question is unanswered, not answered "healthy" (ADR-0010)."""
    session = _session([REASONING, FINAL_MSG], [FINAL_MSG])
    assert run(session, [all_trajectories_ended_cleanly]) == []


def test_judges_the_trajectories_it_can_and_agrees_with_its_sibling() -> None:
    """The roll-up ignores abstaining paths, and never contradicts ``ended_cleanly``.

    Asserted as whole records so both the values and the tree ordering are pinned: the
    session verdict comes first, ``traj-2`` abstains at both levels.
    """
    session = _session([TOOL_OK], [TOOL_OK, TOOL_ERR], [REASONING])
    records = run(session, [ended_cleanly, all_trajectories_ended_cleanly])
    assert [(r.unit_id, r.score.value) for r in records] == [
        ("session", False),
        ("traj-0", True),
        ("traj-1", False),
    ]


# --- all_tools_known: no call anywhere in the session invented a tool ---


def test_all_tools_known_fails_and_names_the_undeclared_tool() -> None:
    """A hallucinated tool anywhere is a hard stop, not a percentage."""
    session = _session([TOOL_OK], [TOOL_UNDECLARED], tools=TOOLS)
    (record,) = run(session, [all_tools_known])
    assert record.unit_id == "session"
    assert record.score.value is False
    assert "teleport" in record.score.rationale


def test_all_tools_known_passes_when_every_call_was_declared() -> None:
    session = _session([TOOL_OK], [TOOL_OK, TOOL_ERR], tools=TOOLS)
    (record,) = run(session, [all_tools_known])
    assert record.score.value is True  # an errored call is still a *declared* call


def test_all_tools_known_abstains_when_the_session_declares_no_tools() -> None:
    """With nothing declared there is no set to judge calls against."""
    session = _session([TOOL_OK, TOOL_UNDECLARED])
    assert run(session, [all_tools_known]) == []


def test_all_tools_known_abstains_when_no_call_was_made() -> None:
    """The vacuous-truth guard: "all calls were known" is unanswered when there were none.

    Emitting ``True`` here would be a Verdict passing without having checked anything —
    exactly the green-build-that-verified-nothing this set refuses to produce (ADR-0010).
    """
    session = _session([REASONING, FINAL_MSG], tools=TOOLS)
    assert run(session, [all_tools_known]) == []


# --- tool_success_rate: session-wide call health, as a gated numeric ---


def test_tool_success_rate_is_the_fraction_of_calls_that_succeeded() -> None:
    """Three of four calls succeed — a worked example, not a recomputed one."""
    session = _session([TOOL_OK, TOOL_ERR], [TOOL_OK, TOOL_OK])
    (record,) = run(session, [tool_success_rate])
    assert record.score.value == 0.75
    assert record.score.kind == "numeric"
    assert record.score.failed is True  # gated at 1.0: any error stops the build


def test_tool_success_rate_is_a_passing_verdict_when_nothing_errored() -> None:
    session = _session([TOOL_OK], [TOOL_OK])
    (record,) = run(session, [tool_success_rate])
    assert record.score.value == 1.0
    assert record.score.failed is False


def test_tool_success_rate_abstains_when_no_call_was_made() -> None:
    """0/0 is undefined, and reporting it as 0.0 would invent a total failure."""
    session = _session([REASONING, FINAL_MSG])
    assert run(session, [tool_success_rate]) == []


# --- the set ships by default: these are gates, so they must run without being asked for ---


def test_the_session_set_ships_in_the_builtins() -> None:
    names = {s.scorer_name for s in BUILTINS}
    assert {
        "all_trajectories_ended_cleanly",
        "all_tools_known",
        "tool_success_rate",
    } <= names
