"""Built-in scorers — the discoverable catalog the CLI enumerates.

Importing this module registers its scorers into the catalog (see
:func:`grader.scoring.registered_scorers`). The first cut ships one trivial example; the
tool/step- and trajectory-level scorer sets grow here in later tickets.
"""

from __future__ import annotations

from grader.scoring import Score, scorer


@scorer(level="step", kind="tool_call")
def no_tool_errors(step, ctx) -> Score:
    """Pass when a tool call succeeded, fail when it reported an error."""
    return Score(
        name="no_tool_errors",
        value=not step.failed,
        kind="boolean",
        rationale=step.error if step.failed else None,
    )
