"""Import adapters — map a product's run format into grader's canonical trace schema.

Adapters are a deliberately bounded part of the core (see ``docs/adr/0006``): the scoring
engine, schema, and scorers stay framework-agnostic, and each adapter is a self-contained
front-end surfaced through ``grader run --from <format>``. The default ``--from canonical``
uses no adapter.

Each adapter exposes ``to_trace(capture: dict) -> dict``, returning a canonical trace dict.
"""

from __future__ import annotations

from grader.adapters import langgraph

#: Registry of ``--from`` source formats → their ``to_trace`` converter.
ADAPTERS = {
    "langgraph": langgraph.to_trace,
}
