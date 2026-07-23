"""End-to-end demo: convert a captured LangGraph run and score it with grader.

Run it from the repo root::

    python examples/run_langgraph_demo.py

It loads a sample ``result["messages"]`` capture, converts it to the canonical schema with
the adapter, writes ``examples/langgraph_trace.json``, and prints grader's summary. Point it
at your own capture by swapping the JSON file.
"""

import json
import sys
from pathlib import Path

# Make the adapter and the installed `grader` package importable when run directly.
sys.path.insert(0, str(Path(__file__).parent))

from langgraph_adapter import to_session, tools_from_openai  # noqa: E402

from grader.report import build_report, format_summary  # noqa: E402
from grader.scorers import BUILTINS  # noqa: E402
from grader.scoring import run  # noqa: E402
from grader.trace import parse_session  # noqa: E402

HERE = Path(__file__).parent


def main() -> int:
    capture = json.loads((HERE / "sample_langgraph_run.json").read_text())

    trace = to_session(
        capture["messages"],
        tools=tools_from_openai(capture["tools"]),
        session_id="langgraph-weather",
        input="What's the weather in Paris and Berlin?",
        goal="Report the weather for two cities",
    )

    out = HERE / "langgraph_trace.json"
    out.write_text(json.dumps(trace, indent=2) + "\n")
    print(f"wrote canonical trace -> {out.relative_to(Path.cwd()) if out.is_relative_to(Path.cwd()) else out}\n")

    session = parse_session(trace)
    report = build_report(session, run(session, BUILTINS), BUILTINS)
    print(format_summary(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
