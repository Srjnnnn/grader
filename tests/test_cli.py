"""End-to-end tests for the grader CLI (ticket #5)."""

import json
from pathlib import Path

from grader.cli import main
from grader.scoring import Score, scorer

FIXTURES = Path(__file__).parent / "fixtures"


@scorer(level="step", kind="tool_call")
def cli_boom(step, ctx):
    raise RuntimeError("boom")


@scorer(level="session")
def cli_low_numeric(session, ctx):
    """A numeric Verdict below its gate — the case `kind == "boolean"` could never catch."""
    return Score(name="cli_low_numeric", value=0.5, kind="numeric", fails_below=0.8)


@scorer(level="session", effect="model")
def cli_judge_fails(session, ctx):
    """A judge returning an unfavourable, unreproducible verdict."""
    return Score(name="cli_judge_fails", value=False, kind="boolean")


@scorer(level="session")
def cli_false_measurement(session, ctx):
    """A boolean that opted out of gating — reported, but never a build failure."""
    return Score(
        name="cli_false_measurement", value=False, kind="boolean", fails_below=None
    )


# --- Slice 5: CLI happy path (summary, exit codes, --json, -o, --scorer) ---


def test_run_prints_summary_and_exits_zero_on_a_clean_trace(capsys) -> None:
    code = main(["run", str(FIXTURES / "multi_trajectory.json")])
    out = capsys.readouterr().out
    assert code == 0  # every verdict passes
    assert "Session sess-multi" in out


def test_run_exits_one_when_a_verdict_fails(capsys) -> None:
    # restaurant_booking's book_table errors -> no_tool_errors is False
    code = main(["run", str(FIXTURES / "restaurant_booking.json")])
    assert code == 1


def test_json_flag_emits_a_machine_report(capsys) -> None:
    code = main(["run", str(FIXTURES / "restaurant_booking.json"), "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["session_id"] == "sess-restaurant"
    assert "aggregates" in data
    assert code == 1


def test_output_file_is_written(tmp_path, capsys) -> None:
    out_path = tmp_path / "report.json"
    main(["run", str(FIXTURES / "restaurant_booking.json"), "-o", str(out_path)])
    data = json.loads(out_path.read_text())
    assert data["session_id"] == "sess-restaurant"


def test_scorer_selection_limits_the_run(capsys) -> None:
    code = main(
        [
            "run",
            str(FIXTURES / "restaurant_booking.json"),
            "--scorer",
            "known_tool",
            "--json",
        ]
    )
    data = json.loads(capsys.readouterr().out)
    assert [s["name"] for s in data["scorers"]] == ["known_tool"]
    assert data["scores"] == []  # known_tool abstains (no tools declared)
    assert code == 0


# --- Slice 6: exit code 2 (could not score cleanly) ---


def test_invalid_trace_exits_two(tmp_path, capsys) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text('{"trajectories": [{"steps": [{"kind": "teleport"}]}]}')
    assert main(["run", str(bad)]) == 2


def test_missing_file_exits_two(capsys) -> None:
    assert main(["run", str(FIXTURES / "does_not_exist.json")]) == 2


def test_unknown_scorer_exits_two(capsys) -> None:
    code = main(
        ["run", str(FIXTURES / "restaurant_booking.json"), "--scorer", "nope"]
    )
    assert code == 2


def test_scorer_crash_exits_two(capsys) -> None:
    code = main(
        ["run", str(FIXTURES / "restaurant_booking.json"), "--scorer", "cli_boom"]
    )
    assert code == 2  # isolated ErrorRecords ⇒ could-not-score-cleanly


# --- Ticket #14: the exit code follows each Score's gate, not its kind (ADR-0009) ---


def test_a_numeric_below_its_gate_fails_the_build(capsys) -> None:
    """The whole point of gating numerics: a bad number can now stop CI."""
    code = main(
        ["run", str(FIXTURES / "multi_trajectory.json"), "--scorer", "cli_low_numeric"]
    )
    assert code == 1


def test_a_false_measurement_does_not_fail_the_build(capsys) -> None:
    """Opting out is real: a `False` that carries no gate is reported, not enforced."""
    code = main(
        [
            "run",
            str(FIXTURES / "multi_trajectory.json"),
            "--scorer",
            "cli_false_measurement",
        ]
    )
    assert code == 0


# --- Ticket #14: exit 3 separates a judge's opinion from a reproducible defect (ADR-0011) ---


def test_a_failing_model_verdict_exits_three(capsys) -> None:
    """Not 1: rerunning could give a different answer, so it must not look like a defect."""
    code = main(
        ["run", str(FIXTURES / "multi_trajectory.json"), "--scorer", "cli_judge_fails"]
    )
    assert code == 3


def test_a_failing_pure_verdict_outranks_a_failing_judge(capsys) -> None:
    """Precedence 2 > 1 > 3: report the reproducible problem, which is the actionable one."""
    code = main(
        [
            "run",
            str(FIXTURES / "restaurant_booking.json"),
            "--scorer",
            "no_tool_errors",
            "--scorer",
            "cli_judge_fails",
        ]
    )
    assert code == 1


def test_a_crash_outranks_a_failing_judge(capsys) -> None:
    code = main(
        [
            "run",
            str(FIXTURES / "restaurant_booking.json"),
            "--scorer",
            "cli_boom",
            "--scorer",
            "cli_judge_fails",
        ]
    )
    assert code == 2


# --- Ticket #15: coverage is reported always, enforced only on request ---


def test_require_coverage_turns_a_silent_scorer_into_a_failure(capsys) -> None:
    """Opt-in: "I asked for this check, and it never ran" is a grader/trace problem (2)."""
    code = main(
        [
            "run",
            str(FIXTURES / "restaurant_booking.json"),
            "--scorer",
            "known_tool",  # abstains: the fixture declares no tools
            "--require-coverage",
        ]
    )
    assert code == 2


def test_coverage_is_reported_without_being_enforced(capsys) -> None:
    """Default behaviour is unchanged — the same run still exits 0, but now says why."""
    code = main(
        [
            "run",
            str(FIXTURES / "restaurant_booking.json"),
            "--scorer",
            "known_tool",
            "--json",
        ]
    )
    (info,) = json.loads(capsys.readouterr().out)["scorers"]
    assert (info["eligible"], info["judged"]) == (2, 0)
    assert code == 0
