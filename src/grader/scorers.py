"""Built-in scorers — the discoverable catalog the CLI enumerates.

Importing this module registers its scorers into the catalog (see
:func:`grader.scoring.registered_scorers`). The first cut ships the tool/step-level
reference-free set — ``no_tool_errors``, ``no_duplicate_calls``, ``arg_validity``,
``known_tool`` — all boolean with positive polarity (``value=True`` = healthy). The
trajectory- and session-level sets grow here in later tickets.
"""

from __future__ import annotations

from typing import Any

from grader.scoring import Score, scorer


def _type_ok(json_type: str, value: Any) -> bool:
    """Whether ``value``'s JSON type matches ``json_type`` (bool is not a number)."""
    if json_type == "string":
        return isinstance(value, str)
    if json_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if json_type == "boolean":
        return isinstance(value, bool)
    if json_type == "object":
        return isinstance(value, dict)
    if json_type == "array":
        return isinstance(value, list)
    return True


def _tool_specs(ctx) -> dict:
    """Map declared tool name → ToolSpec for the session under evaluation."""
    return {t.name: t for t in ctx.session.tools}


@scorer(level="step", kind="tool_call")
def no_tool_errors(step, ctx) -> Score:
    """Pass when a tool call succeeded, fail when it reported an error."""
    return Score(
        name="no_tool_errors",
        value=not step.failed,
        kind="boolean",
        rationale=step.error if step.failed else None,
    )


@scorer(level="step", kind="tool_call")
def no_duplicate_calls(step, ctx) -> Score:
    """Fail when this call redundantly repeats an earlier *successful* identical call.

    "Redundant" means the same ``(tool, args)`` already succeeded earlier in this
    trajectory — the answer was already obtained. Repeating a call that *errored* is a
    legitimate retry and passes.
    """
    earlier = ctx.trajectory.steps[: ctx.index]
    redundant = any(
        prior.kind == "tool_call"
        and prior.error is None
        and prior.tool == step.tool
        and prior.args == step.args
        for prior in earlier
    )
    return Score(
        name="no_duplicate_calls",
        value=not redundant,
        kind="boolean",
        rationale="repeats an earlier successful call" if redundant else None,
    )


@scorer(level="step", kind="tool_call")
def arg_validity(step, ctx):
    """Validate a call's args against its declared tool spec.

    Abstains (returns ``None``) when nothing is declared or the tool is undeclared — there
    is no spec to check against, and ``known_tool`` owns the "unknown tool" verdict. When a
    spec exists, fails on the first of: a missing required param, an undeclared param, or a
    declared-type mismatch.
    """
    specs = _tool_specs(ctx)
    if not specs or step.tool not in specs:
        return None
    params = {p.name: p for p in specs[step.tool].params}

    violation: str | None = None
    for name, param in params.items():
        if param.required and name not in step.args:
            violation = f"missing required param {name!r}"
            break
    if violation is None:
        for name in step.args:
            if name not in params:
                violation = f"undeclared param {name!r}"
                break
    if violation is None:
        for name, value in step.args.items():
            ptype = params[name].type
            if ptype is not None and not _type_ok(ptype, value):
                violation = f"param {name!r} expected {ptype}"
                break

    return Score(
        name="arg_validity",
        value=violation is None,
        kind="boolean",
        rationale=violation,
    )


@scorer(level="step", kind="tool_call")
def known_tool(step, ctx):
    """Pass when the called tool was declared available; fail when it wasn't.

    Abstains when the session declares no tools at all — there is no declared set to judge
    the call against.
    """
    specs = _tool_specs(ctx)
    if not specs:
        return None
    declared = step.tool in specs
    return Score(
        name="known_tool",
        value=declared,
        kind="boolean",
        rationale=None if declared else f"tool {step.tool!r} is not declared",
    )


#: The canonical built-in scorer set — the CLI's default when none are named. Distinct from
#: the global registry (which also holds anything else that decorated ``@scorer``).
BUILTINS = [no_tool_errors, no_duplicate_calls, arg_validity, known_tool]
