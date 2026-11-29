# Days 1–3 Acceptance Audit

## Result

The offline research workflow, deterministic signals, watchlist persistence,
rule persistence, event deduplication, safe Tushare fallback, and real daily
cache path are accepted. The product is **not yet accepted as a real-LLM
multi-agent system**.

## Accepted evidence

- User watchlist and signal-rule configuration persist in SQLite.
- Price anomaly, volume anomaly, and moving-average crossover use deterministic
  source-linked calculations.
- Pausing a watchlist entry or disabling rules removes the related current
  events in an end-to-end integration test.
- Event history uses stable IDs and idempotent upserts.
- Multiple events for one symbol remain separately selectable in detail and
  report views.
- Claims now carry per-claim source IDs and the audit calculates coverage at
  that granularity.
- Tushare integration hides sensitive errors, uses local watchlist names to
  avoid unnecessary `stock_basic` access, and requests a 60-day window.

## Known, explicit boundaries

1. Tushare `daily` live sync was verified on 2026-07-22 with 82 cached bars and
   82 source records for two watchlist symbols.
2. Current multi-agent nodes are deterministic offline roles, not LLM calls or
   a LangGraph runtime. An LLM API key and the Day 4 integration are required
   before claiming real AI-agent analysis.
3. Demo mode is labelled in the UI and no longer writes new demo events into
   the formal signal-history table.
4. Cache mode remains active when valid real data produces no current signal;
   the UI must not replace this normal state with demo events.

## Regression checks

- Full automated suite: `84 passed`.
- Python compile check passes.
- Local Streamlit server must be started in a user terminal and remain running
  while the browser uses `http://localhost:8501`.
