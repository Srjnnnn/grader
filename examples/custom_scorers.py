"""Three custom scorers, run over a trace alongside the built-ins.

Run it:

    python examples/custom_scorers.py examples/support_agent_session.json

The three deliberately cover the shapes a scorer can take:

* ``no_email_in_args`` — step level, narrowed to ``tool_call``: a boolean **verdict**
  (booleans gate at 1.0 by default, so ``False`` fails the build).
* ``tool_calls_made`` — trajectory level: a numeric **measurement**. No ``fails_below``,
  so it is reported and never enforced — the count that makes a ``grader diff`` readable.
* ``answered_the_customer`` — trajectory level, and **abstains** (returns ``None``) when the
  trajectory has no assistant message at all. Abstention is how a scorer says "not
  applicable" instead of failing a trace it has no opinion on; the report counts it as
  coverage, not as a pass.

Nothing here is grader-specific plumbing: a scorer is a plain function of
``(unit, ctx)`` that returns ``Score | list[Score] | None``.
"""

from __future__ import annotations

import re
import sys

from grader.report import build_report, format_summary
from grader.scorers import BUILTINS
from grader.scoring import Score, run, scorer
from grader.trace import load_session

EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@scorer(level="step", kind="tool_call")
def no_email_in_args(step, ctx):
    """Fail a call that passes an email address to a tool.

    A house rule, not a general truth — which is exactly the kind of check that belongs in
    your repo rather than in the built-in set. The harness only ever hands this ``tool_call``
    steps, because the decorator narrowed the kind.
    """
    leaked = sorted(
        name for name, value in step.args.items()
        if isinstance(value, str) and EMAIL.search(value)
    )
    return Score(
        name="no_email_in_args",
        value=not leaked,
        kind="boolean",
        rationale=f"email address in {', '.join(leaked)}" if leaked else None,
    )


@scorer(level="trajectory")
def tool_calls_made(trajectory, ctx):
    """How many tool calls the path made — a measurement, so it can never fail a build."""
    return Score(
        name="tool_calls_made",
        value=float(sum(1 for s in trajectory.steps if s.kind == "tool_call")),
        kind="numeric",
        rationale=f"goal: {trajectory.goal}" if trajectory.goal else None,
    )


@scorer(level="trajectory")
def answered_the_customer(trajectory, ctx):
    """Pass when the path's last assistant message comes after its last tool call.

    Abstains when the trajectory never spoke to the customer: a path that was never meant to
    answer (a background sub-goal) would otherwise be marked as failing to.
    """
    kinds = [
        (i, s) for i, s in enumerate(trajectory.steps)
        if s.kind == "message" and s.role == "assistant"
    ]
    if not kinds:
        return None
    last_message = kinds[-1][0]
    calls = [i for i, s in enumerate(trajectory.steps) if s.kind == "tool_call"]
    answered = not calls or last_message > calls[-1]
    return Score(
        name="answered_the_customer",
        value=answered,
        kind="boolean",
        rationale=None if answered else "trailed off after a tool call",
    )


CUSTOM = [no_email_in_args, tool_calls_made, answered_the_customer]


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else "examples/support_agent_session.json"

    session = load_session(path)                     # parse + validate
    scorers = [*BUILTINS, *CUSTOM]                   # mix your own in with the built-ins
    records = run(session, scorers, strict=True)     # strict: a scorer bug raises, not hides
    report = build_report(session, records, scorers)

    print(format_summary(report))

    # The report is data, so a gate can be anything you can express over it — here, "no
    # trajectory may make more than three tool calls", which no built-in enforces.
    budget = [
        r for r in report.scores
        if r.score.name == "tool_calls_made" and r.score.value > 3
    ]
    if budget:
        print("\nOver the 3-call budget:")
        for record in budget:
            print(f"  {record.unit_id}: {record.score.value:.0f} tool calls")
    return 1 if budget else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
