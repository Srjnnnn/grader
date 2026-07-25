"""The canonical trace schema — grader's sole input contract.

A trace is a nested tree: ``Session`` ⊇ ``Trajectory`` ⊇ ``Step`` (one-to-many at each
boundary). A session may hold multiple trajectories; the common case is exactly one.

Steps are a discriminated union on ``kind`` so the set of step kinds can grow without
touching the container types. The first cut carries three kinds: ``tool_call``,
``message``, and ``reasoning``.

IDs are optional when hand-authoring; any that are omitted get assigned positionally
(``traj-0``, ``step-0.2``) after parse, so every unit has a stable identity for scorers
and duplicate-detection without forcing verbose fixtures. They are typed ``str`` rather than
``str | None`` because that assignment makes them total: after validation every unit *has* an
id, and the type should say so rather than pushing a null check onto every reader. An omitted
id arrives as ``""`` and is filled in below.

Unknown fields are rejected (``extra="forbid"``) so a malformed trace fails loudly at the
boundary rather than silently dropping data.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ToolCallStep(_Base):
    """A single tool invocation and its result.

    ``error`` non-null means the call failed; ``output`` holds the success payload.
    """

    kind: Literal["tool_call"] = "tool_call"
    id: str = ""
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    output: Any | None = None
    error: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def failed(self) -> bool:
        return self.error is not None


class MessageStep(_Base):
    """A natural-language message emitted during the run."""

    kind: Literal["message"] = "message"
    id: str = ""
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class ReasoningStep(_Base):
    """An internal reasoning / thinking step."""

    kind: Literal["reasoning"] = "reasoning"
    id: str = ""
    content: str
    metadata: dict[str, Any] = Field(default_factory=dict)


Step = Annotated[
    Union[ToolCallStep, MessageStep, ReasoningStep],
    Field(discriminator="kind"),
]


class ParamSpec(_Base):
    """One declared parameter of a tool — a lightweight contract, not full JSON Schema."""

    name: str
    type: Literal["string", "number", "boolean", "object", "array"] | None = None
    required: bool = True


class ToolSpec(_Base):
    """A tool the session declared as available, with its parameter specs."""

    name: str
    params: list[ParamSpec] = Field(default_factory=list)


class Trajectory(_Base):
    """The ordered path of steps taken to pursue one goal."""

    id: str = ""
    goal: str | None = None
    steps: list[Step] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Session(_Base):
    """A whole interaction, holding one or more trajectories."""

    id: str = ""
    input: str | None = None
    tools: list[ToolSpec] = Field(default_factory=list)
    trajectories: list[Trajectory] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _assign_ids(self) -> "Session":
        """Fill any omitted IDs positionally so every unit is addressable."""
        if not self.id:
            self.id = "session"
        for ti, traj in enumerate(self.trajectories):
            if not traj.id:
                traj.id = f"traj-{ti}"
            for si, step in enumerate(traj.steps):
                if not step.id:
                    step.id = f"step-{ti}.{si}"
        return self


def parse_session(data: dict[str, Any]) -> Session:
    """Validate an in-memory dict into a :class:`Session`."""
    return Session.model_validate(data)


def load_session(path: str | Path) -> Session:
    """Load and validate a trace from a JSON file on disk."""
    text = Path(path).read_text(encoding="utf-8")
    return Session.model_validate(json.loads(text))
