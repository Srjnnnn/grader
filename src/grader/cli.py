"""The grader command-line interface — a thin wrapper over run + build_report.

`grader run <trace.json>` loads a trace, runs the selected scorers (all built-ins by
default), and reports. It prints a readable summary by default, the JSON report with
``--json``, and writes the JSON to a file with ``-o``. Exit codes are layered (see
``docs/adr/0005`` and ``docs/adr/0011``): ``0`` clean, ``1`` a ``pure`` verdict failed,
``2`` the trace could not be scored, ``3`` only a ``model`` verdict failed. ``--require-coverage``
additionally makes a scorer that judged nothing a ``2`` (``docs/adr/0012``), and
``--require-lossless`` does the same for an adapter that declared a drop (``docs/adr/0014``).

Importing this module registers the built-in scorers so the catalog is populated.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from grader.adapters import ADAPTERS
from grader.report import Report, build_report, format_summary
from grader.scorers import BUILTINS  # importing also registers the built-in scorers
from grader.scoring import registered_scorers, run
from grader.trace import load_session, parse_session


def _select_scorers(names: list[str]):
    """Resolve scorer names against the catalog; empty ⇒ the built-in set."""
    if not names:
        return list(BUILTINS)
    catalog = registered_scorers()
    chosen = []
    for name in names:
        if name not in catalog:
            raise KeyError(f"unknown scorer {name!r}")
        chosen.append(catalog[name])
    return chosen


def _exit_code(
    report: Report, *, require_coverage: bool = False, require_lossless: bool = False
) -> int:
    """0 clean, 1 a `pure` verdict failed, 2 a scorer crashed, 3 only a judge failed.

    Gating follows each Score's own gate rather than its kind (ADR-0009), so a numeric
    Verdict can fail a build and a boolean Measurement cannot.

    Precedence is ``2 > 1 > 3`` (ADR-0011). A failed ``model`` verdict is held apart from a
    failed ``pure`` one because it is not reproducible — folding it into ``1`` would make the
    exit code stop being a function of the trace.
    """
    if report.errors:
        return 2
    if require_coverage and any(s.silent for s in report.scorers):
        # A check you asked for that never ran is a grader/trace problem, not a clean pass —
        # the same family as code 2, so it reuses it rather than adding a code.
        return 2
    if require_lossless and report.adapter is not None and report.adapter.lossy:
        # Evidence thrown away before the checks ran is the same family again (ADR-0014):
        # the run did not produce the evaluation you asked for.
        return 2
    effects = {s.name: s.effect for s in report.scorers}
    failed = [r for r in report.scores if r.score.failed]
    if any(effects.get(r.scorer_name) == "pure" for r in failed):
        return 1
    return 3 if failed else 0


def _load_trace(path: str, source: str):
    """Load a trace, and the AdapterInfo of the adapter that produced it (``None`` if none).

    A canonical trace has no adapter, which is what makes "was this adapted at all"
    answerable from the report file.
    """
    if source == "canonical":
        return load_session(path), None
    capture = json.loads(Path(path).read_text(encoding="utf-8"))
    trace, adapter = ADAPTERS[source].to_trace(capture)
    return parse_session(trace), adapter


def _run(args) -> int:
    try:
        session, adapter = _load_trace(args.trace, args.source)
        scorers = _select_scorers(args.scorer)
    except Exception as exc:  # invalid trace, missing file, bad capture, or unknown scorer
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = build_report(session, run(session, scorers), scorers, adapter)
    payload = report.model_dump_json(indent=2)

    if args.output:
        Path(args.output).write_text(payload + "\n", encoding="utf-8")
    print(payload if args.json else format_summary(report))
    return _exit_code(
        report,
        require_coverage=args.require_coverage,
        require_lossless=args.require_lossless,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="grader")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="score a trace file")
    run_p.add_argument("trace", help="path to a trace JSON file")
    run_p.add_argument(
        "--from",
        dest="source",
        default="canonical",
        choices=["canonical", *ADAPTERS],
        help="input format; a non-canonical value converts a framework capture first",
    )
    run_p.add_argument(
        "--scorer",
        action="append",
        default=[],
        metavar="NAME",
        help="scorer to run (repeatable); default is all built-ins",
    )
    run_p.add_argument(
        "--json",
        action="store_true",
        help="emit the JSON report to stdout instead of the summary",
    )
    run_p.add_argument(
        "-o", "--output", metavar="PATH", help="write the JSON report to a file"
    )
    run_p.add_argument(
        "--require-coverage",
        action="store_true",
        help="exit 2 if any selected scorer judged nothing it was offered",
    )
    run_p.add_argument(
        "--require-lossless",
        action="store_true",
        help="exit 2 if the adapter declared dropping any source information",
    )
    run_p.set_defaults(func=_run)

    args = parser.parse_args(argv)
    return args.func(args)
