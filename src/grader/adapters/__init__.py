"""Import adapters — map a product's run format into grader's canonical trace schema.

Adapters are a deliberately bounded part of the core (see ``docs/adr/0006``): the trace
schema, scoring engine, and scorers stay framework-agnostic, and each adapter is a
self-contained front-end surfaced through ``grader run --from <format>``. The default
``--from canonical`` uses no adapter.

Every adapter obeys one contract, documented in ``docs/adapters.md`` and enforced by
``tests/test_adapter_conformance.py``, so that **a Score means the same thing whichever
adapter produced the trace** (``docs/adr/0013``).

Each adapter exposes ``to_trace(capture: dict) -> tuple[dict, AdapterInfo]``, returning a
canonical trace dict and the provenance the Report carries (``docs/adr/0014``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from grader.adapters import langgraph
from grader.report import AdapterInfo


@dataclass(frozen=True)
class AdapterSpec:
    """One registered adapter: its ``--from`` name, its version, and its converter.

    ``version`` is bumped by hand when contract-visible behaviour changes. That is what lets
    a Comparison tell an adapter upgrade from an agent regression (ADR-0014), so a forgotten
    bump costs a real signal. It is deliberately not derived from the package version, which
    has read ``0.0.1`` since the first commit and would emit a constant.
    """

    name: str
    version: str
    to_trace: Callable[[dict], tuple[dict, AdapterInfo]]


#: Registry of ``--from`` source formats → their adapter. The conformance suite is
#: parametrized over this map, so registering an adapter enrols it in the contract tests.
ADAPTERS: dict[str, AdapterSpec] = {
    langgraph.NAME: AdapterSpec(
        name=langgraph.NAME,
        version=langgraph.VERSION,
        to_trace=langgraph.to_trace,
    ),
}
