"""Built-in scorers — the discoverable catalog the CLI enumerates.

Importing this module registers its scorers into the catalog (see
:func:`grader.scoring.registered_scorers`). The first cut ships the tool/step-level
reference-free set — ``no_tool_errors``, ``no_duplicate_calls``, ``arg_validity``,
``known_tool`` — all boolean with positive polarity (``value=True`` = healthy). The
trajectory- and session-level sets grow here in later tickets.
"""

from __future__ import annotations

import json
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


def _is_redundant(trajectory, index: int) -> bool:
    """Whether the call at ``index`` repeats an earlier *successful* identical call.

    The shared predicate behind both ``no_duplicate_calls`` and its trajectory-level roll-up
    (ADR-0010). Repeating a call that *errored* is a legitimate Retry, not a Redundant call —
    the earlier attempt produced no answer.
    """
    step = trajectory.steps[index]
    return any(
        prior.kind == "tool_call"
        and prior.error is None
        and prior.tool == step.tool
        and prior.args == step.args
        for prior in trajectory.steps[:index]
    )


@scorer(level="step", kind="tool_call")
def no_duplicate_calls(step, ctx) -> Score:
    """Fail when this call redundantly repeats an earlier *successful* identical call.

    "Redundant" means the same ``(tool, args)`` already succeeded earlier in this
    trajectory — the answer was already obtained. Repeating a call that *errored* is a
    legitimate retry and passes.
    """
    redundant = _is_redundant(ctx.trajectory, ctx.index)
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


def _tool_calls(session):
    """Every ``tool_call`` step in the session, in tree order."""
    return [s for t in session.trajectories for s in t.steps if s.kind == "tool_call"]


def _is_known(step, specs) -> bool:
    """Whether a call names a declared tool.

    The shared predicate behind both ``known_tool`` and its session-level roll-up
    (ADR-0010).
    """
    return step.tool in specs


@scorer(level="step", kind="tool_call")
def known_tool(step, ctx):
    """Pass when the called tool was declared available; fail when it wasn't.

    Abstains when the session declares no tools at all — there is no declared set to judge
    the call against.
    """
    specs = _tool_specs(ctx)
    if not specs:
        return None
    declared = _is_known(step, specs)
    return Score(
        name="known_tool",
        value=declared,
        kind="boolean",
        rationale=None if declared else f"tool {step.tool!r} is not declared",
    )


# --- Trajectory-level set (ticket #12): path-quality checks over the ordered steps ---


def _final_tool_call(trajectory):
    """The trajectory's last ``tool_call`` step, or ``None`` if it made none."""
    calls = [s for s in trajectory.steps if s.kind == "tool_call"]
    return calls[-1] if calls else None


def _ended_cleanly(trajectory) -> bool | None:
    """Whether the trajectory's final tool call succeeded; ``None`` if it made none.

    The shared predicate behind both ``ended_cleanly`` and its session-level roll-up
    (ADR-0010). The judgement lives here once, so the two scorers cannot drift apart.
    """
    last = _final_tool_call(trajectory)
    return None if last is None else not last.failed


@scorer(level="trajectory")
def ended_cleanly(trajectory, ctx):
    """Pass when the trajectory's *last* ``tool_call`` step did not error.

    A path-terminal signal the step-level set can't express — it judges the final action's
    outcome, not each call in isolation. Abstains (returns ``None``) when the trajectory made
    no tool calls at all: there is no final action to judge.
    """
    clean = _ended_cleanly(trajectory)
    if clean is None:
        return None
    last = _final_tool_call(trajectory)
    return Score(
        name="ended_cleanly",
        value=clean,
        kind="boolean",
        rationale=None if clean else f"final call to {last.tool!r} errored: {last.error}",
    )


#: The shortest block whose immediate repetition counts as a loop. A block of one is a
#: repeated single call, which ``no_redundant_calls`` and ``bounded_retries`` already own.
MIN_CYCLE = 2


def _call_signatures(trajectory) -> list[tuple]:
    """Each tool call in the path as a comparable ``(tool, args)`` signature."""
    return [
        (s.tool, json.dumps(s.args, sort_keys=True))
        for s in trajectory.steps
        if s.kind == "tool_call"
    ]


def _repeated_block(signatures: list[tuple]) -> list[tuple] | None:
    """The first block of ≥ ``MIN_CYCLE`` calls that is immediately repeated, if any.

    Deliberately narrow, because a reference-free loop check has no idea what the agent was
    trying to do: only an *adjacent* repeat counts. Coming back to a tool later is revisiting,
    which is often how a correct path looks; running the same block of calls twice in a row is
    an agent going round in circles regardless of the goal.
    """
    for size in range(MIN_CYCLE, len(signatures) // 2 + 1):
        for start in range(len(signatures) - 2 * size + 1):
            block = signatures[start : start + size]
            if block == signatures[start + size : start + 2 * size]:
                return block
    return None


#: How many failed attempts at the identical call constitute a storm. Fixed rather than a
#: parameter: scorers are registered callables (ADR-0001), so there is nowhere to put a knob
#: without a decision about parameterised scorers. Three is the first count that cannot be
#: read as ordinary perseverance — one retry is normal, two is unlucky.
MAX_ATTEMPTS = 3


@scorer(level="trajectory")
def bounded_retries(trajectory, ctx):
    """Pass when no call was attempted ``MAX_ATTEMPTS`` times while never succeeding.

    Retrying an errored call is legitimate (see Retry in ``CONTEXT.md``) — this judges the
    point at which it stops being legitimate. A signature that eventually succeeded is never
    a storm, however many attempts it took: the retries bought an answer. Abstains when the
    trajectory made no tool calls.
    """
    calls = [s for s in trajectory.steps if s.kind == "tool_call"]
    if not calls:
        return None

    attempts: dict[tuple, int] = {}
    succeeded: set[tuple] = set()
    for call in calls:
        signature = (call.tool, json.dumps(call.args, sort_keys=True))
        attempts[signature] = attempts.get(signature, 0) + 1
        if not call.failed:
            succeeded.add(signature)

    storms = sorted(
        signature[0]
        for signature, count in attempts.items()
        if count >= MAX_ATTEMPTS and signature not in succeeded
    )
    return Score(
        name="bounded_retries",
        value=not storms,
        kind="boolean",
        rationale=(
            f"retried without success: {', '.join(storms)}" if storms else None
        ),
    )


@scorer(level="trajectory")
def no_looping(trajectory, ctx):
    """Pass when the path does not run the same block of calls twice in a row.

    Abstains below ``2 * MIN_CYCLE`` tool calls: a path that short cannot contain an adjacent
    repeat, so there is nothing to judge rather than nothing wrong.
    """
    signatures = _call_signatures(trajectory)
    if len(signatures) < 2 * MIN_CYCLE:
        return None
    block = _repeated_block(signatures)
    return Score(
        name="no_looping",
        value=block is None,
        kind="boolean",
        rationale=(
            None
            if block is None
            else f"repeated block: {' -> '.join(tool for tool, _ in block)}"
        ),
    )


@scorer(level="trajectory")
def no_redundant_calls(trajectory, ctx):
    """Pass when no call in the path re-asked a question an earlier call already answered.

    The trajectory-level roll-up of :func:`no_duplicate_calls`, sharing its predicate. Judges
    the path as a whole rather than each call in isolation. Abstains when the trajectory made
    no tool calls.
    """
    indexes = [i for i, s in enumerate(trajectory.steps) if s.kind == "tool_call"]
    if not indexes:
        return None
    repeats = sorted(
        {trajectory.steps[i].tool for i in indexes if _is_redundant(trajectory, i)}
    )
    return Score(
        name="no_redundant_calls",
        value=not repeats,
        kind="boolean",
        rationale=f"re-asked: {', '.join(repeats)}" if repeats else None,
    )


# --- Session-level roll-ups (ticket #14): gateable whole-session verdicts (ADR-0010) ---


@scorer(level="session")
def all_trajectories_ended_cleanly(session, ctx):
    """Pass when every trajectory that made a tool call ended on a successful one.

    The session-level roll-up of :func:`ended_cleanly`, sharing its predicate. Exists so CI
    has one thing to gate on instead of N per-trajectory verdicts.
    """
    verdicts = {t.id: _ended_cleanly(t) for t in session.trajectories}
    judged = [v for v in verdicts.values() if v is not None]
    if not judged:
        return None
    dirty = [tid for tid, clean in verdicts.items() if clean is False]
    return Score(
        name="all_trajectories_ended_cleanly",
        value=not dirty,
        kind="boolean",
        rationale=f"ended on an error: {', '.join(dirty)}" if dirty else None,
    )


@scorer(level="session")
def all_tools_known(session, ctx):
    """Pass when every tool call in the session named a declared tool.

    The session-level roll-up of :func:`known_tool`, sharing its predicate. Abstains when the
    session declares no tools, and — per ADR-0010 — also when it made no calls at all: "every
    call used a known tool" is unanswered for a session that never called anything, not
    healthy.
    """
    specs = _tool_specs(ctx)
    calls = _tool_calls(session)
    if not specs or not calls:
        return None
    invented = sorted({c.tool for c in calls if not _is_known(c, specs)})
    return Score(
        name="all_tools_known",
        value=not invented,
        kind="boolean",
        rationale=f"undeclared: {', '.join(invented)}" if invented else None,
    )


@scorer(level="session")
def tool_success_rate(session, ctx):
    """The fraction of the session's tool calls that did not error — 1.0 is healthy.

    The session-level roll-up of :func:`no_tool_errors`, sharing its judgement (a call's own
    ``failed``). Gated at 1.0, the only non-arbitrary threshold: anything looser is a policy
    guess, and there is no way for a consumer to override one until ``--fail-on`` exists
    (ADR-0009). It still earns its place beside the boolean — under ``grader diff`` a move
    from 0.6 to 0.9 is visible progress, where a pass rate only says failures remain.

    Abstains when the session made no tool calls: the rate is 0/0, not 0.0.
    """
    calls = _tool_calls(session)
    if not calls:
        return None
    failures = [c for c in calls if c.failed]
    return Score(
        name="tool_success_rate",
        value=(len(calls) - len(failures)) / len(calls),
        kind="numeric",
        fails_below=1.0,
        rationale=f"{len(failures)} of {len(calls)} calls errored" if failures else None,
    )


@scorer(level="trajectory")
def terminal_step_kind(trajectory, ctx):
    """Report the ``kind`` of the trajectory's final step as a categorical fact.

    Deliberately *not* a pass/fail: whether trailing off in a ``tool_call`` or ``reasoning``
    (rather than concluding with a ``message``) is a problem depends on the agent and the
    capture, so this states the terminal shape and lets the report/consumer judge. Abstains
    on an empty trajectory — there is no terminal step.
    """
    if not trajectory.steps:
        return None
    return Score(
        name="terminal_step_kind",
        value=trajectory.steps[-1].kind,
        kind="categorical",
    )


#: The canonical built-in scorer set — the CLI's default when none are named. Distinct from
#: the global registry (which also holds anything else that decorated ``@scorer``).
BUILTINS = [
    no_tool_errors,
    no_duplicate_calls,
    arg_validity,
    known_tool,
    ended_cleanly,
    terminal_step_kind,
    no_redundant_calls,
    no_looping,
    bounded_retries,
    all_trajectories_ended_cleanly,
    all_tools_known,
    tool_success_rate,
]
