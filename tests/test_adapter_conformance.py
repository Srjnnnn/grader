"""The adapter contract, enforced (``docs/adapters.md``, ADR-0013 / ADR-0014).

Parametrized over the ``ADAPTERS`` registry, so **registering an adapter enrols it** — you
cannot add adapter #2 without it being held to these rules.

The scenarios are named here and each adapter supplies its own format's rendering of each,
under ``tests/conformance/<adapter>/<scenario>.json``. That is the point: a golden
per-adapter fixture only tests an adapter against its own past self, so two conformant
adapters could still disagree with each other — the exact failure the contract exists to
prevent. Asserting on the *canonical* result holds every adapter to one semantics.

Not covered: multi-trajectory captures. What makes a trajectory boundary is undecided (see
the boundary ticket), so there is no rule to conform to yet.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from grader.adapters import ADAPTERS, AdapterSpec
from grader.scorers import BUILTINS
from grader.scoring import ScoreRecord, run
from grader.trace import Session, ToolCallStep, parse_session

CONFORMANCE = Path(__file__).parent / "conformance"

#: The contract scenarios every adapter must render and satisfy.
SCENARIOS = [
    "unmatched_result",
    "call_with_no_result",
    "thinking_block",
    "no_tool_declarations",
    "duplicate_call",
]

_ADAPTERS = sorted(ADAPTERS)


def _capture_path(adapter: str, scenario: str) -> Path:
    return CONFORMANCE / adapter / f"{scenario}.json"


def _convert(adapter: str, scenario: str) -> tuple[Session, object]:
    spec: AdapterSpec = ADAPTERS[adapter]
    capture = json.loads(_capture_path(adapter, scenario).read_text())
    trace, info = spec.to_trace(capture)
    return parse_session(trace), info


def _calls(session: Session) -> list[ToolCallStep]:
    return [
        s
        for t in session.trajectories
        for s in t.steps
        if isinstance(s, ToolCallStep)
    ]


def _score_names(session: Session) -> set[str]:
    return {
        r.score.name for r in run(session, BUILTINS) if isinstance(r, ScoreRecord)
    }


# --- every adapter renders every scenario ---


@pytest.mark.parametrize("adapter", _ADAPTERS)
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_adapter_supplies_the_scenario(adapter: str, scenario: str) -> None:
    """A missing capture is a conformance failure, not a skipped test."""
    assert _capture_path(adapter, scenario).exists(), (
        f"{adapter} has no capture for the {scenario!r} scenario — "
        f"add {_capture_path(adapter, scenario)}"
    )


# --- rules that hold on every capture, whatever the scenario ---


@pytest.mark.parametrize("adapter", _ADAPTERS)
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_the_adapter_does_not_assign_unit_ids(adapter: str, scenario: str) -> None:
    """grader assigns ids positionally, which is what makes them unique (ADR-0013).

    A provider id belongs in ``metadata.source_id``. Session id is exempt: it is identity the
    capture supplies, not a unit id the adapter invented.
    """
    session, _ = _convert(adapter, scenario)
    for ti, traj in enumerate(session.trajectories):
        assert traj.id == f"traj-{ti}"
        for si, step in enumerate(traj.steps):
            assert step.id == f"step-{ti}.{si}"


@pytest.mark.parametrize("adapter", _ADAPTERS)
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_adapter_info_agrees_with_the_registry(adapter: str, scenario: str) -> None:
    """Catches the name/version drifting between the module and its registration."""
    _, info = _convert(adapter, scenario)
    assert info.name == ADAPTERS[adapter].name == adapter
    assert info.version == ADAPTERS[adapter].version


@pytest.mark.parametrize("adapter", _ADAPTERS)
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_conversion_is_deterministic(adapter: str, scenario: str) -> None:
    """AdapterInfo travels in the Report, so a pure run must stay byte-identical."""
    spec = ADAPTERS[adapter]
    capture = json.loads(_capture_path(adapter, scenario).read_text())
    first, first_info = spec.to_trace(capture)
    second, second_info = spec.to_trace(capture)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first_info == second_info


# --- the scenarios themselves ---


@pytest.mark.parametrize("adapter", _ADAPTERS)
def test_an_unmatched_result_is_kept_not_dropped(adapter: str) -> None:
    """A result with no call is not an invocation, so it becomes a message. Nothing is lost."""
    session, _ = _convert(adapter, "unmatched_result")
    steps = session.trajectories[0].steps
    assert not _calls(session), "an orphan result must not become a tool_call"
    assert any(s.kind == "message" and "nobody asked for" in s.content for s in steps)


@pytest.mark.parametrize("adapter", _ADAPTERS)
def test_a_call_with_no_result_is_an_error(adapter: str) -> None:
    """The failure direction that matters: a crashed run must not read as a clean one."""
    session, _ = _convert(adapter, "call_with_no_result")
    call = _calls(session)[0]
    assert call.failed, "a call the capture never resolved must not score as a pass"
    assert "no_tool_errors" in _score_names(session)


@pytest.mark.parametrize("adapter", _ADAPTERS)
def test_marked_reasoning_becomes_a_reasoning_step(adapter: str) -> None:
    """Kind follows the source's own classification, never the text (ADR-0013)."""
    session, _ = _convert(adapter, "thinking_block")
    steps = session.trajectories[0].steps
    kinds = [s.kind for s in steps]
    assert "reasoning" in kinds, "provider-marked thinking must not be flattened away"
    assert kinds.index("reasoning") < kinds.index("message"), "block order is preserved"


@pytest.mark.parametrize("adapter", _ADAPTERS)
def test_tool_declarations_are_never_inferred(adapter: str) -> None:
    """Inferring the available set from observed calls makes `known_tool` always-true.

    That is worse than an abstention: it would not even surface as silent in coverage — it
    would read as a healthy, well-covered run.
    """
    session, _ = _convert(adapter, "no_tool_declarations")
    assert _calls(session), "the scenario must actually call a tool"
    assert session.tools == [], "the available set must not be derived from the calls made"
    emitted = _score_names(session)
    assert "known_tool" not in emitted and "arg_validity" not in emitted


@pytest.mark.parametrize("adapter", _ADAPTERS)
def test_a_repeated_call_survives_as_two_calls(adapter: str) -> None:
    """De-duplicating in the adapter would delete the evidence `no_duplicate_calls` reads."""
    session, _ = _convert(adapter, "duplicate_call")
    calls = _calls(session)
    assert len(calls) == 2
    assert calls[0].tool == calls[1].tool and calls[0].args == calls[1].args
    values = [
        r.score.value
        for r in run(session, BUILTINS)
        if isinstance(r, ScoreRecord) and r.score.name == "no_duplicate_calls"
    ]
    assert values == [True, False], "the second call is the redundant one"
