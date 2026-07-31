"""LangChain / LangGraph → canonical trace adapter.

The natural integration point for LangGraph is the ``messages`` list your agent carries in
state — exactly what ``create_react_agent(model, tools).invoke(...)`` returns in
``result["messages"]``. This maps that list (in its serialized dict form, so it needs no
LangChain install) into a canonical trace ``dict`` grader can score.

Message mapping
---------------
- ``HumanMessage``  -> ``message`` step (role ``user``)
- ``SystemMessage`` -> ``message`` step (role ``system``)
- ``AIMessage``     -> a ``message`` step for its text (if any) + one ``tool_call`` step per
  entry in ``.tool_calls``
- ``ToolMessage``   -> fills the matching ``tool_call``'s ``output`` (or ``error`` when its
  ``status`` is ``"error"``), keyed by ``tool_call_id``

A ``tool_call`` that no ``ToolMessage`` ever resolves is recorded as an error
(:data:`NO_RESULT_ERROR`) rather than left to score as a clean call — see ADR-0013.

Tool declarations
-----------------
Pass your tools' JSON schemas (OpenAI-function form) so the trace's ``tools`` block is
populated — that's what enables the ``arg_validity`` and ``known_tool`` scorers. From live
LangChain tool objects::

    from langchain_core.utils.function_calling import convert_to_openai_tool
    tool_specs = tools_from_openai([convert_to_openai_tool(t) for t in tools])
"""

from __future__ import annotations

from typing import Any

from grader.report import AdapterInfo, Drop

#: This adapter's ``--from`` name and contract version. Defined here so the registry reads
#: them rather than restating them; the conformance suite asserts the two agree. Bump
#: ``VERSION`` when contract-visible behaviour changes (ADR-0014).
NAME = "langgraph"
VERSION = "1"

#: LangChain message types this adapter maps, and the canonical role each becomes. A type
#: outside this map is declared as a drop rather than guessed at — ``MessageStep.role`` is a
#: closed set, and inventing one would be exactly the inference ADR-0013 forbids.
_ROLES = {"human": "user", "system": "system", "ai": "assistant"}

#: Recorded as a call's ``error`` when the capture holds no result for it at all.
#:
#: ``ToolCallStep.failed`` is ``error is not None``, so a call left with neither ``output``
#: nor ``error`` would score as a clean one — a truncated capture, or an agent killed
#: mid-call, would pass ``no_tool_errors`` and report ``ended_cleanly``. Per ADR-0013 an
#: absent result is an error rather than a pass: an evaluator that calls a crashed run clean
#: is worse than one that overstates a failure. The wording says *unknown* out loud, because
#: that is the honest reading — the canonical schema has no third state to put it in.
NO_RESULT_ERROR = "no result recorded for this call (capture incomplete or truncated)"


def _field(msg: Any, key: str, default: Any = None) -> Any:
    """Read ``key`` from a LangChain message whether it's an object or a serialized dict."""
    if isinstance(msg, dict):
        return msg.get(key, default)
    return getattr(msg, key, default)


#: Content-block types the source marks as the model's own reasoning. Mapped to
#: ``reasoning`` steps because ADR-0013 binds step kind to the *source's* classification —
#: never inferred from the text itself.
_REASONING_BLOCKS = {"thinking", "reasoning"}

#: Message fields LangChain carries that the canonical trace has nowhere to put. Declared as
#: a :class:`Drop` rather than discarded quietly (ADR-0013 tier 2). ``usage`` is token
#: counts — exactly what a future cost scorer would want — so this is a real loss, recorded
#: as one.
_UNCARRIED_FIELDS = ("usage", "usage_metadata", "additional_kwargs", "response_metadata")

#: Drop classes this adapter can declare.
DROP_CONTENT_BLOCK = "non_text_content_block"
DROP_MESSAGE_METADATA = "message_metadata"
DROP_UNKNOWN_MESSAGE = "unknown_message_type"


def _segments(content: Any) -> tuple[list[tuple[str, str]], int]:
    """Split message content into ordered ``(kind, text)`` segments, plus a dropped count.

    ``kind`` is ``"message"`` or ``"reasoning"``. Adjacent segments of the same kind are
    merged, so ordinary multi-block text still yields one step. Any block that is neither
    text nor provider-marked reasoning — an image, a provider-specific block — is counted as
    dropped rather than silently skipped.
    """
    if content is None:
        return [], 0
    if isinstance(content, str):
        return ([("message", content)] if content else []), 0
    if not isinstance(content, list):
        return [("message", str(content))], 0

    segments: list[tuple[str, str]] = []
    dropped = 0
    for block in content:
        if isinstance(block, str):
            kind, text = "message", block
        elif isinstance(block, dict) and block.get("type") == "text":
            kind, text = "message", block.get("text", "")
        elif isinstance(block, dict) and block.get("type") in _REASONING_BLOCKS:
            kind = "reasoning"
            text = block.get(block["type"]) or block.get("text") or ""
        else:
            dropped += 1
            continue
        if segments and segments[-1][0] == kind:
            segments[-1] = (kind, segments[-1][1] + text)
        else:
            segments.append((kind, text))
    return [(k, t) for k, t in segments if t], dropped


def _text(content: Any) -> str:
    """Flatten message content to plain text, ignoring block structure.

    Used where a step carries one text field and kind is already decided (a tool result).
    """
    return "".join(text for _, text in _segments(content)[0])


def to_session(
    messages: list[Any],
    tools: list[dict] | None = None,
    *,
    session_id: str | None = None,
    input: str | None = None,
    goal: str | None = None,
) -> tuple[dict, AdapterInfo]:
    """Map a LangGraph ``messages`` list into a canonical trace dict plus its provenance.

    The whole message list becomes one Session with a single Trajectory (one task). Pass
    ``tools`` (already in grader's ``ToolSpec`` form, e.g. via :func:`tools_from_openai`) to
    enable the tool-schema scorers.
    """
    steps: list[dict] = []
    pending: dict[str, dict] = {}  # tool_call_id -> the tool_call step awaiting its result
    dropped = {DROP_CONTENT_BLOCK: 0, DROP_MESSAGE_METADATA: 0, DROP_UNKNOWN_MESSAGE: 0}

    for msg in messages:
        mtype = _field(msg, "type")

        if mtype == "tool":
            call_id = _field(msg, "tool_call_id")
            call_step = pending.get(call_id)
            content = _text(_field(msg, "content"))
            if call_step is None:
                # A result with no matching call — keep it as a message, lose nothing.
                steps.append({"kind": "message", "role": "tool", "content": content})
            elif _field(msg, "status", "success") == "error":
                call_step["error"] = content
            else:
                call_step["output"] = content
            continue

        if mtype not in _ROLES:
            # Nothing to map it onto, and no honest role to invent — declared, not skipped.
            dropped[DROP_UNKNOWN_MESSAGE] += 1
            continue

        if any(_field(msg, field) for field in _UNCARRIED_FIELDS):
            dropped[DROP_MESSAGE_METADATA] += 1

        segments, block_drops = _segments(_field(msg, "content"))
        dropped[DROP_CONTENT_BLOCK] += block_drops
        for kind, text in segments:
            if kind == "reasoning":
                steps.append({"kind": "reasoning", "content": text})
            else:
                steps.append(
                    {"kind": "message", "role": _ROLES[mtype], "content": text}
                )

        if mtype == "ai":
            for call in _field(msg, "tool_calls", []) or []:
                step: dict = {
                    "kind": "tool_call",
                    "tool": _field(call, "name"),
                    "args": _field(call, "args", {}) or {},
                }
                call_id = _field(call, "id")
                if call_id:
                    # The provider id is preserved, but is not the unit id: grader assigns
                    # those positionally, which is what makes them unique (ADR-0013).
                    step["metadata"] = {"source_id": call_id}
                    pending[call_id] = step
                steps.append(step)

    # Any call still carrying neither key received no result anywhere in the capture.
    # Tested on key *presence*, not on a null value: a tool that returned nothing sets
    # ``output`` to ``""``, which is a result. This also catches calls the source gave no
    # id, which never enter ``pending`` and so could never have been matched.
    for step in steps:
        if step["kind"] == "tool_call" and "output" not in step and "error" not in step:
            step["error"] = NO_RESULT_ERROR

    session: dict = {"trajectories": [{"steps": steps}]}
    if session_id is not None:
        session["id"] = session_id
    if input is not None:
        session["input"] = input
    if goal is not None:
        session["trajectories"][0]["goal"] = goal
    if tools:
        session["tools"] = tools

    # Sorted by class so the declaration is deterministic — a run over ``pure`` scorers has
    # to stay byte-identical, and AdapterInfo travels in the Report (ADR-0014).
    info = AdapterInfo(
        name=NAME,
        version=VERSION,
        drops=[
            Drop(cls=cls, count=count)
            for cls, count in sorted(dropped.items())
            if count
        ],
    )
    return session, info


_JSON_TYPE = {
    "string": "string",
    "number": "number",
    "integer": "number",
    "boolean": "boolean",
    "object": "object",
    "array": "array",
}


def tools_from_openai(functions: list[dict]) -> list[dict]:
    """Convert OpenAI-style tool/function schemas into grader ``ToolSpec`` dicts.

    Accepts either the tool wrapper ``{"type":"function","function":{...}}`` or a bare
    function ``{"name":..., "parameters":{...}}`` (JSON Schema for the arguments).
    """
    specs: list[dict] = []
    for fn in functions:
        fn = fn.get("function", fn)
        params_schema = fn.get("parameters", {}) or {}
        properties = params_schema.get("properties", {}) or {}
        required = set(params_schema.get("required", []) or [])
        params = [
            {
                "name": name,
                "type": _JSON_TYPE.get(prop.get("type")),
                "required": name in required,
            }
            for name, prop in properties.items()
        ]
        specs.append({"name": fn["name"], "params": params})
    return specs


def to_trace(capture: dict) -> tuple[dict, AdapterInfo]:
    """Convert a captured LangGraph run into a canonical trace dict and its provenance.

    ``capture`` is ``{"messages": [...], "tools": [...]?}`` plus optional ``session_id`` /
    ``input`` / ``goal`` metadata. This is the entry point the ``grader run --from langgraph``
    CLI uses.
    """
    return to_session(
        capture["messages"],
        tools=tools_from_openai(capture.get("tools", [])),
        session_id=capture.get("session_id"),
        input=capture.get("input"),
        goal=capture.get("goal"),
    )
