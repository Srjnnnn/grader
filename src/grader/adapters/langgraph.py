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


def _field(msg: Any, key: str, default: Any = None) -> Any:
    """Read ``key`` from a LangChain message whether it's an object or a serialized dict."""
    if isinstance(msg, dict):
        return msg.get(key, default)
    return getattr(msg, key, default)


def _text(content: Any) -> str:
    """Flatten message content (a string, or a list of content blocks) to plain text."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)
    return str(content)


def to_session(
    messages: list[Any],
    tools: list[dict] | None = None,
    *,
    session_id: str | None = None,
    input: str | None = None,
    goal: str | None = None,
) -> dict:
    """Map a LangGraph ``messages`` list into a canonical trace dict.

    The whole message list becomes one Session with a single Trajectory (one task). Pass
    ``tools`` (already in grader's ``ToolSpec`` form, e.g. via :func:`tools_from_openai`) to
    enable the tool-schema scorers.
    """
    steps: list[dict] = []
    pending: dict[str, dict] = {}  # tool_call_id -> the tool_call step awaiting its result

    for msg in messages:
        mtype = _field(msg, "type")
        content = _text(_field(msg, "content"))

        if mtype == "human":
            steps.append({"kind": "message", "role": "user", "content": content})
        elif mtype == "system":
            steps.append({"kind": "message", "role": "system", "content": content})
        elif mtype == "ai":
            if content:
                steps.append(
                    {"kind": "message", "role": "assistant", "content": content}
                )
            for call in _field(msg, "tool_calls", []) or []:
                step: dict = {
                    "kind": "tool_call",
                    "tool": _field(call, "name"),
                    "args": _field(call, "args", {}) or {},
                }
                call_id = _field(call, "id")
                if call_id:
                    step["id"] = call_id  # keep provider id so the report links back
                    pending[call_id] = step
                steps.append(step)
        elif mtype == "tool":
            call_id = _field(msg, "tool_call_id")
            call_step = pending.get(call_id)
            if call_step is None:
                # A result with no matching call — keep it as a message, lose nothing.
                steps.append({"kind": "message", "role": "tool", "content": content})
            elif _field(msg, "status", "success") == "error":
                call_step["error"] = content
            else:
                call_step["output"] = content

    session: dict = {"trajectories": [{"steps": steps}]}
    if session_id is not None:
        session["id"] = session_id
    if input is not None:
        session["input"] = input
    if goal is not None:
        session["trajectories"][0]["goal"] = goal
    if tools:
        session["tools"] = tools
    return session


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


def to_trace(capture: dict) -> dict:
    """Convert a captured LangGraph run into a canonical trace dict.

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
