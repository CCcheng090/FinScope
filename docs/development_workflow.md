# Development Workflow

## Integration rules

1. Public domain models live in `src/finscope/models.py`; changes require review
   across data, workflow, and UI modules.
2. Each feature starts with an offline fixture and a deterministic test before an
   external API adapter is added.
3. Market calculations never rely on an LLM. Agent outputs may interpret a
   calculation but may not replace or silently alter it.
4. Every user-facing factual claim carries one or more source identifiers.
5. The application starts without Tushare or LLM credentials and clearly labels
   demo mode.

## Branch and agent ownership

Agents work in non-overlapping module directories. Shared dependency or model
changes are integrated by the coordinating developer after module tests pass.
No agent may expand the MVP without an explicit scope decision.

## Definition of done

A change is complete when:

- its public input and output are typed;
- automated tests cover the normal offline path and at least one failure path;
- errors are surfaced to the caller instead of being silently ignored;
- secrets and generated local data remain outside version control;
- the full test suite and application import check pass.

## Security baseline

- Store Tushare and LLM credentials only in `.env` or deployment secrets.
- Never include credentials in logs, prompts, fixtures, screenshots, or reports.
- Treat downloaded announcements and news as untrusted input.
- Validate model output against Pydantic contracts before it reaches the UI.
- Keep the disclaimer visible on research output and do not expose trade actions.

