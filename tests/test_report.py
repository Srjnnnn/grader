"""Tests for the per-run report (ticket #5)."""

from pathlib import Path

from grader.report import (
    BooleanAggregate,
    CategoricalAggregate,
    NumericAggregate,
    Report,
    build_report,
    format_summary,
)
from grader.scorers import no_tool_errors
from grader.scoring import Score, run, scorer
from grader.trace import load_session

FIXTURES = Path(__file__).parent / "fixtures"


@scorer(level="step", kind="tool_call")
def arg_count(step, ctx):
    return Score(name="arg_count", value=float(len(step.args)), kind="numeric")


@scorer(level="step", kind="tool_call")
def tool_label(step, ctx):
    return Score(name="tool_label", value=step.tool, kind="categorical")


# --- Slice 1: per-unit scores + a session-scope boolean aggregate ---


def test_report_carries_scores_and_a_session_boolean_aggregate() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    records = run(session, [no_tool_errors])
    report = build_report(session, records, [no_tool_errors])

    assert report.session_id == "sess-restaurant"
    assert [s.name for s in report.scorers] == ["no_tool_errors"]
    assert len(report.scores) == 2  # two tool calls
    assert report.errors == []

    agg = report.aggregates.session["no_tool_errors"]
    assert isinstance(agg, BooleanAggregate)
    assert (agg.passed, agg.total, agg.pass_rate) == (1, 2, 0.5)


# --- Slice 2: per-trajectory aggregates ---


def test_report_aggregates_per_trajectory() -> None:
    session = load_session(FIXTURES / "multi_trajectory.json")
    records = run(session, [no_tool_errors])
    report = build_report(session, records, [no_tool_errors])

    trajs = report.aggregates.trajectories
    assert set(trajs) == {"traj-list", "traj-joke"}
    # traj-list has one successful tool call; traj-joke has no tool calls at all
    assert trajs["traj-list"]["no_tool_errors"].pass_rate == 1.0
    assert trajs["traj-joke"] == {}


# --- Slice 3: numeric and categorical aggregate branches ---


def test_numeric_and_categorical_aggregates() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    scorers = [arg_count, tool_label]
    report = build_report(session, run(session, scorers), scorers)

    num = report.aggregates.session["arg_count"]
    assert isinstance(num, NumericAggregate)
    # search has 2 args, book has 3
    assert (num.count, num.mean, num.min, num.max) == (2, 2.5, 2.0, 3.0)

    cat = report.aggregates.session["tool_label"]
    assert isinstance(cat, CategoricalAggregate)
    assert cat.counts == {"search_restaurants": 1, "book_table": 1}


# --- Slice 4: JSON round-trip + printed summary ---


def test_report_json_round_trips_with_typed_aggregates() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    report = build_report(session, run(session, [no_tool_errors]), [no_tool_errors])
    reparsed = Report.model_validate_json(report.model_dump_json())
    assert reparsed == report
    # the discriminated union survives the JSON round-trip as the right type
    assert isinstance(reparsed.aggregates.session["no_tool_errors"], BooleanAggregate)


def test_summary_mentions_session_and_pass_rate() -> None:
    session = load_session(FIXTURES / "restaurant_booking.json")
    report = build_report(session, run(session, [no_tool_errors]), [no_tool_errors])
    text = format_summary(report)
    assert "sess-restaurant" in text
    assert "no_tool_errors" in text
    assert "1/2" in text


# --- Ticket #14: the report explains itself — scorer identity and determinism (ADR-0011) ---


@scorer(level="session", effect="model")
def report_judge(session, ctx):
    """Stands in for an LLM judge: its verdicts are not reproducible."""
    return Score(name="report_judge", value=True, kind="boolean")


def test_report_names_each_scorer_with_its_level_and_effect() -> None:
    """A report file must be readable without importing the scorers that made it."""
    session = load_session(FIXTURES / "restaurant_booking.json")
    scorers = [no_tool_errors, report_judge]
    report = build_report(session, run(session, scorers), scorers)
    assert [(s.name, s.level, s.effect) for s in report.scorers] == [
        ("no_tool_errors", "step", "pure"),
        ("report_judge", "session", "model"),
    ]


def test_aggregates_from_a_model_scorer_are_marked_non_deterministic() -> None:
    """The guarantee is consumed at the aggregate, so the flag has to travel with it.

    ``grader diff`` compares aggregates, not scorers — an unmarked judge's number would read
    as a real regression when the judge merely changed its mind.
    """
    session = load_session(FIXTURES / "restaurant_booking.json")
    scorers = [no_tool_errors, report_judge]
    report = build_report(session, run(session, scorers), scorers)
    assert report.aggregates.session["no_tool_errors"].deterministic is True
    assert report.aggregates.session["report_judge"].deterministic is False


# --- Ticket #15: coverage — "nothing was checked" is not "everything passed" ---


@scorer(level="step", kind="tool_call")
def always_abstains(step, ctx):
    """Eligible everywhere, silent everywhere — the shape that fakes a green run."""
    return None


def test_scorer_info_reports_how_much_it_actually_judged() -> None:
    """Eligibility comes from the trace; judging comes from the scorer. Both are needed."""
    session = load_session(FIXTURES / "restaurant_booking.json")
    scorers = [no_tool_errors, always_abstains]
    report = build_report(session, run(session, scorers), scorers)
    coverage = {s.name: (s.eligible, s.judged) for s in report.scorers}
    assert coverage["no_tool_errors"] == (2, 2)  # two tool calls, both judged
    assert coverage["always_abstains"] == (2, 0)  # offered the same two, judged neither


def test_summary_names_the_scorers_that_judged_nothing() -> None:
    """A silent scorer must be visible in the summary, or the run reads as fully checked."""
    session = load_session(FIXTURES / "restaurant_booking.json")
    scorers = [no_tool_errors, always_abstains]
    report = build_report(session, run(session, scorers), scorers)
    text = format_summary(report)
    assert "always_abstains" in text
    assert "no_tool_errors" in text
