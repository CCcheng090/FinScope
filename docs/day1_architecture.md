# FinScope Day 1 Architecture

## Goal

Deliver a runnable project skeleton with stable contracts between data ingestion,
signal detection, multi-agent analysis, and the Streamlit UI. Day 1 does not call
paid APIs or make investment recommendations.

## Product boundary

- Research assistance only; no live trading or personalized buy/sell instruction.
- Initial universe: a user-managed watchlist of 10-30 A-share symbols.
- Market and financial calculations are deterministic Python code.
- LLM agents interpret events, challenge claims, audit evidence, and write briefs.
- Every material claim must reference a `SourceReference.source_id`.
- Cached demo data must keep the application usable without network access.

## Module ownership

| Module | Responsibility |
| --- | --- |
| `finscope.data` | Providers, cache adapters, demo fixtures |
| `finscope.signals` | Deterministic event detection |
| `finscope.agents` | Individual analysis nodes and prompts |
| `finscope.graph` | Workflow state and orchestration |
| `app` | Streamlit presentation layer |
| `tests` | Contract, component, and smoke tests |

## Shared contracts

The public boundary is defined in `src/finscope/models.py`:

- `SourceReference`: provenance for market data, announcements, or news.
- `StockEvent`: a deterministic trigger passed into the analysis workflow.
- `AgentAssessment`: one structured agent opinion with evidence and uncertainty.
- `ResearchBrief`: the audited user-facing result.

Changes to these models require an integration review because all modules depend
on them.

## Day 1 completion criteria

1. The package imports successfully on Python 3.11+.
2. A cached demo event can flow through the placeholder workflow.
3. The Streamlit app can render the resulting research card.
4. Tests validate model contracts and the offline smoke path.
5. Environment secrets remain outside the repository.

