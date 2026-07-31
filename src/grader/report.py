"""The per-run report — grader's stateless output.

:func:`build_report` turns a flat list of records (from :func:`grader.scoring.run`) into a
:class:`Report`: the per-unit ScoreRecords plus aggregates rolled up per scorer at two
scopes — each trajectory, and the whole session. See ``docs/adr/0004`` for the model.

Aggregates are shaped by score kind (a discriminated union on ``kind``): booleans summarize
to a pass rate, numerics to mean/min/max, categoricals to value counts.
"""

from __future__ import annotations

from collections import Counter
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

from grader.scoring import (
    Effect,
    ErrorRecord,
    Level,
    Score,
    ScoreRecord,
    eligibility,
)
from grader.trace import Session


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _AggregateBase(_Base):
    """Common to every aggregate shape.

    ``deterministic`` is false once any contributing Score came from a ``model`` scorer, so
    the reproducibility of a number travels with the number (ADR-0011). A Comparison reads
    aggregates without loading scorer code, and must not report a judge's change of mind as
    a regression.
    """

    deterministic: bool = True


class BooleanAggregate(_AggregateBase):
    kind: Literal["boolean"] = "boolean"
    passed: int
    total: int
    pass_rate: float


class NumericAggregate(_AggregateBase):
    kind: Literal["numeric"] = "numeric"
    count: int
    mean: float
    min: float
    max: float


class CategoricalAggregate(_AggregateBase):
    kind: Literal["categorical"] = "categorical"
    counts: dict[str, int]


Aggregate = Annotated[
    Union[BooleanAggregate, NumericAggregate, CategoricalAggregate],
    Field(discriminator="kind"),
]


class Aggregates(_Base):
    """Per-scorer roll-ups at each scope."""

    session: dict[str, Aggregate] = Field(default_factory=dict)
    trajectories: dict[str, dict[str, Aggregate]] = Field(default_factory=dict)


class ScorerInfo(_Base):
    """One scorer that ran, as the report records it.

    Carries level and effect so a report file explains itself: ``grader diff`` reads report
    JSON with no scorer code loaded (ADR-0008), and must be able to tell a reproducible
    verdict from a judge's opinion without importing anything.
    """

    name: str
    level: Level
    effect: Effect
    eligible: int = 0
    judged: int = 0

    @property
    def silent(self) -> bool:
        """Whether the scorer was offered units and judged none of them.

        A silent scorer is why "no failures" and "nothing checked" look identical in a
        report: abstention is recorded as nothing, so without this the two are
        indistinguishable and a green run can mean the trace was never examined.
        """
        return self.eligible > 0 and self.judged == 0


class Drop(_Base):
    """A class of source information an adapter did not carry into the trace.

    Declared with a count, because "3 non-text content blocks" and "1" are different
    signals. An adapter may lose information but never silently: a scorer that never sees a
    field cannot report that it was missing (ADR-0013).
    """

    cls: str
    count: int


class AdapterInfo(_Base):
    """The adapter that produced this trace, as the report records it.

    ``ScorerInfo``'s twin — one summary of per-adapter facts about a run, where ScoreRecord
    and ErrorRecord are per-occurrence rows. It lives here rather than in the trace so the
    schema, engine and scorers still never know an adapter ran; only the Report does
    (ADR-0014, narrowing ADR-0006).

    ``version`` is what lets a Comparison tell an adapter upgrade from an agent regression
    without loading adapter code. Contents must be deterministic — no timestamps, no set
    iteration order — or a run over ``pure`` scorers stops being byte-identical.
    """

    name: str
    version: str
    drops: list[Drop] = Field(default_factory=list)

    @property
    def lossy(self) -> bool:
        """Whether the adapter declared dropping anything on this run."""
        return bool(self.drops)


class Report(_Base):
    """The stateless output of one run."""

    session_id: str
    scorers: list[ScorerInfo]
    scores: list[ScoreRecord]
    aggregates: Aggregates
    errors: list[ErrorRecord]
    #: Absent under ``--from canonical`` — so "was this trace adapted at all" is answerable
    #: from the file alone.
    adapter: AdapterInfo | None = None


def _aggregate(records: list[ScoreRecord], effects: dict[str, Effect]) -> Aggregate:
    """Roll up a group of same-named Scores into a kind-appropriate Aggregate."""
    scores = [r.score for r in records]
    deterministic = all(effects.get(r.scorer_name, "pure") == "pure" for r in records)
    kind = scores[0].kind
    if kind == "boolean":
        total = len(scores)
        passed = sum(1 for s in scores if s.value is True)
        return BooleanAggregate(
            passed=passed,
            total=total,
            pass_rate=passed / total,
            deterministic=deterministic,
        )
    if kind == "numeric":
        values = [float(s.value) for s in scores]
        return NumericAggregate(
            count=len(values),
            mean=sum(values) / len(values),
            min=min(values),
            max=max(values),
            deterministic=deterministic,
        )
    return CategoricalAggregate(
        counts=dict(Counter(str(s.value) for s in scores)),
        deterministic=deterministic,
    )


def _group_by_name(records: list[ScoreRecord]) -> dict[str, list[ScoreRecord]]:
    """Group score records by their verdict name, preserving first-seen order."""
    groups: dict[str, list[ScoreRecord]] = {}
    for record in records:
        groups.setdefault(record.score.name, []).append(record)
    return groups


def _aggregate_group(
    records: list[ScoreRecord], effects: dict[str, Effect]
) -> dict[str, Aggregate]:
    return {
        name: _aggregate(group, effects)
        for name, group in _group_by_name(records).items()
    }


def _format_aggregate(name: str, agg: Aggregate) -> str:
    """One readable line for a single aggregate."""
    if isinstance(agg, BooleanAggregate):
        pct = round(agg.pass_rate * 100)
        return f"  {name}: {agg.passed}/{agg.total} passed ({pct}%)"
    if isinstance(agg, NumericAggregate):
        return (
            f"  {name}: mean {agg.mean:.2f} "
            f"(min {agg.min:.2f}, max {agg.max:.2f}, n={agg.count})"
        )
    counts = ", ".join(f"{value}={n}" for value, n in agg.counts.items())
    return f"  {name}: {counts}"


def _format_scope(title: str, aggs: dict[str, Aggregate]) -> list[str]:
    if not aggs:
        return [f"{title}: (no verdicts)"]
    return [f"{title}:", *[_format_aggregate(n, a) for n, a in aggs.items()]]


def format_summary(report: Report) -> str:
    """Render a report as a readable, deterministic plain-text summary."""
    lines = [
        f"Session {report.session_id} — "
        f"{len(report.scorers)} scorer(s), "
        f"{len(report.scores)} score(s), "
        f"{len(report.errors)} error(s)",
        "",
        *_format_scope("Session aggregates", report.aggregates.session),
    ]
    for traj_id, aggs in report.aggregates.trajectories.items():
        lines += ["", *_format_scope(f"Trajectory {traj_id}", aggs)]
    if report.adapter is not None and report.adapter.lossy:
        # Beside "Not evaluated" on purpose: both answer "what did this run not see?"
        lines += ["", f"Dropped by adapter {report.adapter.name}:"]
        lines += [f"  {d.cls}: {d.count}" for d in report.adapter.drops]
    silent = [s for s in report.scorers if s.silent]
    if silent:
        lines += ["", "Not evaluated:"]
        lines += [
            f"  {s.name}: judged 0 of {s.eligible} eligible unit(s)" for s in silent
        ]
    if report.errors:
        lines += ["", "Errors:"]
        lines += [
            f"  {e.scorer_name} @ {e.unit_id}: {e.error}" for e in report.errors
        ]
    return "\n".join(lines)


def _trajectory_of(session: Session) -> dict[str, str]:
    """Map each unit id that belongs to a trajectory → that trajectory's id."""
    owner: dict[str, str] = {}
    for traj in session.trajectories:
        owner[traj.id] = traj.id
        for step in traj.steps:
            owner[step.id] = traj.id
    return owner


def build_report(
    session: Session, records, scorers, adapter: AdapterInfo | None = None
) -> Report:
    """Assemble a :class:`Report` from a session, its run records, and the scorers run.

    ``adapter`` is the :class:`AdapterInfo` from the ``--from`` conversion, or ``None`` for a
    canonical trace that no adapter touched.
    """
    scores = [r for r in records if isinstance(r, ScoreRecord)]
    errors = [r for r in records if isinstance(r, ErrorRecord)]

    owner = _trajectory_of(session)
    per_traj: dict[str, list[ScoreRecord]] = {t.id: [] for t in session.trajectories}
    for record in scores:
        traj_id = owner.get(record.unit_id)
        if traj_id is not None:
            per_traj[traj_id].append(record)

    effects = {s.scorer_name: s.effect for s in scorers}
    eligible = eligibility(session, scorers)
    judged = {
        name: len({r.unit_id for r in scores if r.scorer_name == name})
        for name in effects
    }
    aggregates = Aggregates(
        session=_aggregate_group(scores, effects),
        trajectories={
            tid: _aggregate_group(recs, effects) for tid, recs in per_traj.items()
        },
    )
    return Report(
        session_id=session.id,
        scorers=[
            ScorerInfo(
                name=s.scorer_name,
                level=s.level,
                effect=s.effect,
                eligible=eligible[s.scorer_name],
                judged=judged[s.scorer_name],
            )
            for s in scorers
        ],
        scores=scores,
        aggregates=aggregates,
        errors=errors,
        adapter=adapter,
    )
