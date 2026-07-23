"""The scorer interface and run harness — grader's evaluation engine.

A *scorer* is a registered callable that inspects one *unit* (a session, trajectory, or
step) at its declared *level* and emits zero or more :class:`Score` verdicts. The *harness*
(:func:`run`) walks a parsed :class:`~grader.trace.Session`, invokes each scorer over the
units at its level, and collects a flat, deterministically-ordered list of
:class:`ScoreRecord`.

See ``CONTEXT.md`` for the vocabulary and ``docs/adr/`` for why the interface is shaped this
way (scorers are callables, not classes; the harness emits a flat record list).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from grader.trace import Session

Level = Literal["session", "trajectory", "step"]
ScoreKind = Literal["numeric", "boolean", "categorical"]


class Score(BaseModel):
    """A single verdict a scorer emits about a unit."""

    model_config = ConfigDict(extra="forbid")

    name: str
    value: Any
    kind: ScoreKind
    rationale: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ScoringContext(BaseModel):
    """The read-only surroundings handed to a scorer alongside its unit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session: Session
    trajectory: Any | None = None
    index: int | None = None


class ScoreRecord(BaseModel):
    """One emitted Score paired with the unit it judges."""

    model_config = ConfigDict(extra="forbid")

    unit_id: str
    level: Level
    score: Score


class ErrorRecord(BaseModel):
    """The harness's note that a scorer raised on a unit — not a verdict."""

    model_config = ConfigDict(extra="forbid")

    unit_id: str
    level: Level
    scorer_name: str
    error: str


_registry: dict[str, Any] = {}


def scorer(*, level: Level, kind: str | None = None, name: str | None = None):
    """Mark a callable as a scorer at ``level`` and register it in the catalog.

    The scorer's registry name (``name`` or the function name) is its identity; registering
    two different scorers under one name raises here, at decoration time, rather than
    silently shadowing.
    """

    def decorate(fn):
        scorer_name = name or fn.__name__
        if scorer_name in _registry:
            raise ValueError(f"scorer {scorer_name!r} is already registered")
        fn.level = level
        fn.kind = kind
        fn.scorer_name = scorer_name
        _registry[scorer_name] = fn
        return fn

    return decorate


def registered_scorers() -> dict[str, Any]:
    """A copy of the scorer catalog — the built-in set the CLI enumerates."""
    return dict(_registry)


def run(
    session: Session, scorers, *, strict: bool = False
) -> list[ScoreRecord | ErrorRecord]:
    """Score ``session`` with ``scorers``, returning a flat list of records.

    Records come out in **tree order** (session → each trajectory → each step) as the
    outer key and the caller's **scorer order** as the inner key, so the same trace and
    scorers always yield byte-identical output.

    A scorer that raises is isolated: its exception becomes an :class:`ErrorRecord` in the
    stream and the run continues. With ``strict=True`` the exception is re-raised instead —
    the mode tests and dev runs use to surface scorer bugs.
    """
    records: list[ScoreRecord | ErrorRecord] = []
    for unit, unit_id, level, ctx in _walk(session):
        for sc in scorers:
            if sc.level != level:
                continue
            if level == "step" and sc.kind is not None and unit.kind != sc.kind:
                continue
            records += _invoke(sc, unit, unit_id, level, ctx, strict=strict)
    return records


def _walk(session: Session):
    """Yield ``(unit, unit_id, level, ctx)`` for every unit in tree order."""
    yield session, session.id, "session", ScoringContext(session=session)
    for traj in session.trajectories:
        yield traj, traj.id, "trajectory", ScoringContext(
            session=session, trajectory=traj
        )
        for index, step in enumerate(traj.steps):
            yield step, step.id, "step", ScoringContext(
                session=session, trajectory=traj, index=index
            )


def _invoke(
    sc, unit, unit_id: str, level: Level, ctx, *, strict: bool
) -> list[ScoreRecord | ErrorRecord]:
    """Call one scorer over one unit and normalize its output to records.

    A scorer may return one Score, a list of Scores, or ``None``/empty to abstain
    (recorded as nothing). Everything is flattened to a list of records here. A raising
    scorer becomes an :class:`ErrorRecord` unless ``strict`` is set, in which case it
    propagates.
    """
    try:
        result = sc(unit, ctx)
    except Exception as exc:
        if strict:
            raise
        return [
            ErrorRecord(
                unit_id=unit_id,
                level=level,
                scorer_name=sc.scorer_name,
                error=str(exc),
            )
        ]
    if result is None:
        return []
    scores = result if isinstance(result, list) else [result]
    return [
        ScoreRecord(unit_id=unit_id, level=level, score=score) for score in scores
    ]
