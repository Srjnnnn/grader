# grader

An **agentic AI evaluation platform** — a Python library (plus a thin CLI) that scores
recorded agent traces against a canonical schema.

## What it is

`grader` is **evaluator-only**: it ingests already-recorded agent traces (it never runs
agents or calls models itself) and scores them at three levels:

- **step / tool** — a single agent decision (which tool, which args, did it error)
- **trajectory** — the ordered path of steps taken to pursue one goal
- **session** — the whole interaction, which may contain one or more trajectories

The first cut ships **deterministic, reference-free** scorers (no ground-truth labels, no
LLM judge required) and emits **stateless per-run reports** (JSON + a printed summary).

## Roadmap (future efforts, out of scope for the first cut)

- LLM-as-judge scorers
- Reference-based scoring + a datasets / ground-truth subsystem
- Run persistence + cross-run / regression comparison
- Import adapters (OpenTelemetry, LangSmith, …)
- Live production monitoring + dashboard

## Planning

This project is charted with `/wayfinder`. The map and its decision/build tickets live in
this repo's GitHub Issues (see the issue labelled `wayfinder:map`).
