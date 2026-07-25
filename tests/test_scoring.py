"""Tests for the scorer interface and run harness (ticket #3)."""

from pathlib import Path

import pytest

from grader.scorers import no_tool_errors
from grader.scoring import (
    ErrorRecord,
    Score,
    ScoreRecord,
    registered_scorers,
    run,
    scorer,
)
from grader.trace import load_session

FIXTURES = Path(__file__).parent / "fixtures"


# --- module-level test scorers (registered once, passed to run explicitly) ---


@scorer(level="session")
def session_is_nonempty(session, ctx):
    return Score(
        name="session_is_nonempty",
        value=bool(session.trajectories),
        kind="boolean",
    )


@scorer(level="step")
def step_seen(step, ctx):
    return Score(name="step_seen", value=True, kind="boolean")


# `no_tool_errors` is the real built-in from grader.scorers, exercised here.


@scorer(level="step", kind="tool_call")
def boom(step, ctx):
    raise ValueError("kaboom")


@scorer(level="session")
def two_verdicts(session, ctx):
    return [
        Score(name="verdict_a", value=True, kind="boolean"),
        Score(name="verdict_b", value=1, kind="numeric"),
    ]


@scorer(level="step", kind="tool_call")
def only_failures(step, ctx):
    if not step.failed:
        return None  # abstain: nothing to say about a successful call
    return Score(name="only_failures", value=False, kind="boolean")


@scorer(level="step")
def context_probe(step, ctx):
    return Score(
        name="context_probe",
        value=True,
        kind="boolean",
        metadata={
            "session_id": ctx.session.id,
            "trajectory_id": ctx.trajectory.id,
            "index": ctx.index,
        },
    )


# --- Slice 1: a session-level scorer produces one record for the session ---


def test_session_scorer_produces_one_record_for_the_session() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [session_is_nonempty])
    assert len(records) == 1
    (rec,) = records
    assert rec.unit_id == "sess-restaurant"
    assert rec.level == "session"
    assert rec.score.name == "session_is_nonempty"
    assert rec.score.value is True


# --- Slice 2: step-level scorers, and the kind filter ---


def test_step_scorer_fires_once_per_step() -> None:
    session = load_session(FIXTURES / "duplicate_calls.json")  # 4 steps
    records = run(session, [step_seen])
    assert len(records) == 4
    assert all(r.level == "step" for r in records)
    assert [r.unit_id for r in records] == [
        "step-0.0",
        "step-0.1",
        "step-0.2",
        "step-0.3",
    ]


def test_kind_filter_restricts_scorer_to_matching_steps() -> None:
    session = load_session(FIXTURES / "duplicate_calls.json")  # 2 of 4 are tool_calls
    records = run(session, [no_tool_errors])
    assert len(records) == 2
    assert all(r.score.name == "no_tool_errors" for r in records)


def test_no_tool_errors_flags_the_failed_call() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [no_tool_errors])
    by_unit = {r.unit_id: r.score.value for r in records}
    assert by_unit == {"step-search": True, "step-book": False}


# --- Slice 3: ScoringContext carries ancestors and a per-trajectory index ---


def test_scorer_sees_ancestors_and_sibling_index() -> None:
    session = load_session(FIXTURES / "multi_trajectory.json")
    records = run(session, [context_probe])
    seen = [
        (r.score.metadata["trajectory_id"], r.score.metadata["index"])
        for r in records
    ]
    # index resets per trajectory; ancestry points at the owning trajectory
    assert seen == [("traj-list", 0), ("traj-list", 1), ("traj-joke", 0)]
    assert all(r.score.metadata["session_id"] == "sess-multi" for r in records)


# --- Slice 4: return normalization (list yields many, None abstains) ---


def test_list_return_yields_one_record_per_score() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [two_verdicts])
    assert [r.score.name for r in records] == ["verdict_a", "verdict_b"]
    assert all(r.unit_id == "sess-restaurant" for r in records)


def test_abstention_emits_no_record() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [only_failures])
    # two tool calls, one succeeds (abstained), one fails — only the failure records
    assert len(records) == 1
    assert records[0].unit_id == "step-book"
    assert records[0].score.value is False


# --- Slice 5: deterministic ordering (tree order outer, scorer order inner) ---


def test_records_come_out_in_tree_order_then_scorer_order() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [step_seen, no_tool_errors, session_is_nonempty])
    order = [(r.unit_id, r.score.name) for r in records]
    assert order == [
        ("sess-restaurant", "session_is_nonempty"),
        ("step-search", "step_seen"),
        ("step-search", "no_tool_errors"),
        ("step-plan", "step_seen"),
        ("step-book", "step_seen"),
        ("step-book", "no_tool_errors"),
    ]


def test_run_is_byte_identical_across_runs() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    scorers = [step_seen, no_tool_errors, session_is_nonempty]
    first = run(session, scorers)
    second = run(session, scorers)
    assert [r.model_dump() for r in first] == [r.model_dump() for r in second]


# --- Slice 6: error isolation with a strict toggle ---


def test_scorer_error_is_isolated_and_recorded() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [boom, no_tool_errors])
    errors = [r for r in records if isinstance(r, ErrorRecord)]
    scores = [r for r in records if isinstance(r, ScoreRecord)]
    # boom raises on each of the 2 tool calls; the run does not sink
    assert len(errors) == 2
    assert all(e.scorer_name == "boom" for e in errors)
    assert "kaboom" in errors[0].error
    # the well-behaved scorer still produced its records
    assert len(scores) == 2
    assert all(s.score.name == "no_tool_errors" for s in scores)


def test_strict_mode_reraises_the_scorer_exception() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    with pytest.raises(ValueError, match="kaboom"):
        run(session, [boom], strict=True)


# --- Slice 7: the decorator populates the catalog; duplicate names raise ---


def test_decorated_scorer_appears_in_the_catalog() -> None:
    catalog = registered_scorers()
    assert "no_tool_errors" in catalog
    assert catalog["no_tool_errors"].level == "step"
    assert catalog["no_tool_errors"].kind == "tool_call"


def test_catalog_is_a_copy_and_cannot_mutate_the_registry() -> None:
    registered_scorers().clear()
    assert "no_tool_errors" in registered_scorers()


def test_duplicate_scorer_name_raises_at_decoration() -> None:
    with pytest.raises(ValueError, match="already registered"):

        @scorer(level="session", name="no_tool_errors")
        def clashing(session, ctx):
            return None


# --- Ticket #14: scorers declare an effect (ADR-0007, ADR-0011) ---


@scorer(level="session", effect="model")
def judged_session(session, ctx):
    """A scorer that would call a model — the effect seam's reason to exist."""
    return Score(name="judged_session", value=True, kind="boolean")


def test_a_scorer_declares_its_effect() -> None:
    assert judged_session.effect == "model"


def test_a_scorer_is_pure_unless_it_says_otherwise() -> None:
    """Purity is the default, so admitting a judge is always a deliberate act."""
    assert registered_scorers()["no_tool_errors"].effect == "pure"
