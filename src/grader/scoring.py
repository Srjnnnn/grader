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

from pydantic import BaseModel, ConfigDict, Field, model_validator

from grader.trace import Session

Level = Literal["session", "trajectory", "step"]
ScoreKind = Literal["numeric", "boolean", "categorical"]
Effect = Literal["pure", "model"]


class Score(BaseModel):
    """A single judgement a scorer emits about a unit.

    A Score carrying a gate (``fails_below``) is a **Verdict** and can fail a build; one
    without is a **Measurement** and is only reported. The gate always reads ``value <
    threshold`` — see ADR-0009 — which works uniformly because health points one way:
    1.0 is perfect, 0.0 is total failure.

    A boolean is the two-point case of that rule (``True`` is 1.0, ``False`` is 0.0), so it
    **defaults to gating at 1.0** — i.e. ``False`` fails. Numerics and categoricals default
    to no gate; a categorical has no position on the line and so can never gate at all.
    Booleans default to gating because the two mistakes are not symmetric: a Measurement
    that accidentally fails a build is loud, while a Verdict that silently never gates hides
    regressions behind a green run.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    value: Any
    kind: ScoreKind
    fails_below: float | None = None
    rationale: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def failed(self) -> bool:
        """Whether this Score is a Verdict that fell below its gate.

        A Measurement never fails. A boolean coerces to the two-point case, so a gate of
        1.0 makes ``False`` fail and ``True`` pass.
        """
        if self.fails_below is None:
            return False
        return float(self.value) < self.fails_below

    @model_validator(mode="after")
    def _default_gate(self) -> "Score":
        """Give booleans the default gate, distinguishing "omitted" from explicit ``None``."""
        if self.kind == "categorical" and self.fails_below is not None:
            raise ValueError("a categorical Score cannot carry a gate")
        if self.kind == "boolean" and "fails_below" not in self.model_fields_set:
            self.fails_below = 1.0
        return self


class ScoringContext(BaseModel):
    """The read-only surroundings handed to a scorer alongside its unit."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session: Session
    trajectory: Any | None = None
    index: int | None = None


class ScoreRecord(BaseModel):
    """One emitted Score paired with the unit it judges, and the scorer that judged it.

    ``scorer_name`` is what lets the report attribute a Score back to its scorer — the Score's
    own ``name`` cannot, because one scorer may emit several differently-named Scores. It
    mirrors :class:`ErrorRecord`, which has always carried the same field.
    """

    model_config = ConfigDict(extra="forbid")

    unit_id: str
    level: Level
    scorer_name: str
    score: Score


class ErrorRecord(BaseModel):
    """The harness's note that a scorer raised on a unit — not a verdict."""

    model_config = ConfigDict(extra="forbid")

    unit_id: str
    level: Level
    scorer_name: str
    error: str


_registry: dict[str, Any] = {}


def scorer(
    *,
    level: Level,
    kind: str | None = None,
    name: str | None = None,
    effect: Effect = "pure",
):
    """Mark a callable as a scorer at ``level`` and register it in the catalog.

    The scorer's registry name (``name`` or the function name) is its identity; registering
    two different scorers under one name raises here, at decoration time, rather than
    silently shadowing.

    ``effect`` declares whether the scorer may reach outside the process: ``pure`` (the
    default) is deterministic and does no I/O, ``model`` may call a model. Purity is the
    default so that admitting non-determinism is always deliberate — a run over ``pure``
    scorers alone is a pure function with byte-identical output (ADR-0007).
    """

    def decorate(fn):
        scorer_name = name or fn.__name__
        if scorer_name in _registry:
            raise ValueError(f"scorer {scorer_name!r} is already registered")
        fn.level = level
        fn.kind = kind
        fn.scorer_name = scorer_name
        fn.effect = effect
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
            if applies_to(sc, unit, level):
                records += _invoke(sc, unit, unit_id, level, ctx, strict=strict)
    return records


def applies_to(sc, unit, level: Level) -> bool:
    """Whether ``sc`` is offered ``unit`` — its level matches, and its step kind if it has one."""
    if sc.level != level:
        return False
    return not (level == "step" and sc.kind is not None and unit.kind != sc.kind)


def eligibility(session: Session, scorers) -> dict[str, int]:
    """How many units each scorer was *offered*, whether or not it judged them.

    The denominator of coverage. It cannot be recovered from the record stream — a scorer
    that abstained everywhere leaves no trace there — so it is counted from the tree, using
    the same :func:`applies_to` filter the harness runs on.
    """
    counts = {sc.scorer_name: 0 for sc in scorers}
    for unit, _, level, _ in _walk(session):
        for sc in scorers:
            if applies_to(sc, unit, level):
                counts[sc.scorer_name] += 1
    return counts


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
        ScoreRecord(
            unit_id=unit_id, level=level, scorer_name=sc.scorer_name, score=score
        )
        for score in scores
    ]
