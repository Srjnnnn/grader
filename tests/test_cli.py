"""End-to-end tests for the grader CLI (ticket #5)."""

import json
from pathlib import Path

from grader.cli import main
from grader.scoring import scorer

FIXTURES = Path(__file__).parent / "fixtures"


@scorer(level="step", kind="tool_call")
def cli_boom(step, ctx):
    raise RuntimeError("boom")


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
    assert data["scorers"] == ["known_tool"]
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
