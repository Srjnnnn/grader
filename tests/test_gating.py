"""Tests for the gate a Score carries (ticket #14, ADR-0009).

A Score is a **Verdict** when it carries a gate and a **Measurement** when it does not.
The gate is one field, `fails_below`, and the rule is always ``value < threshold`` — a
boolean being the two-point case where ``True`` is 1.0.
"""

import pytest
from pydantic import ValidationError

from grader.scoring import Score


def test_a_boolean_verdict_gates_by_default() -> None:
    """Booleans gate at 1.0 unless they opt out, so a forgotten gate still fails safe."""
    assert Score(name="no_tool_errors", value=False, kind="boolean").fails_below == 1.0


def test_a_boolean_becomes_a_measurement_by_opting_out_explicitly() -> None:
    """An explicit ``None`` is a decision, not an omission, and must survive the default."""
    score = Score(
        name="is_multi_trajectory", value=False, kind="boolean", fails_below=None
    )
    assert score.fails_below is None


def test_a_numeric_is_a_measurement_unless_given_a_gate() -> None:
    """Numerics have no self-evident failing value, so no threshold is invented for them."""
    assert Score(name="tool_success_rate", value=0.5, kind="numeric").fails_below is None


def test_a_categorical_cannot_carry_a_gate() -> None:
    """A category has no position on the health line, so gating one is meaningless.

    Rejected at construction rather than ignored: a scorer author who writes a gate on a
    categorical has misunderstood something, and silently dropping it would hide that.
    """
    with pytest.raises(ValidationError):
        Score(
            name="terminal_step_kind",
            value="message",
            kind="categorical",
            fails_below=0.5,
        )
