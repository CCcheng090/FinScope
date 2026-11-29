# FinScope Day 2: Market Data Integration

## Delivered

- `TushareProvider` implements the same read-only provider contract as the demo
  provider and maps `stock_basic` and `daily` responses into validated records.
- The provider creates its client with `tushare.pro_api(token=...)`; it never
  calls `set_token()`, which would create a separate credential file outside the
  project configuration.
- SQLite now stores securities, daily bars, provenance sources, and safe sync
  outcomes. Writes are idempotent.
- `SyncService` persists only stable failure codes, never raw provider errors.
- The application uses cached data when it can produce a research brief; it
  otherwise preserves the offline demo path.
- Settings expose data mode, market-data time, last sync time, cache count, and
  software version as separate values.

## Credential handling

- The local `.env` file is excluded by `.gitignore`.
- Token availability is represented only as a Boolean in application code.
- No test fixture, log, UI message, or document contains the credential value.

## Permission validation

On 2026-07-22 the configured Tushare account successfully completed a real
`daily` synchronization for the two enabled watchlist symbols. The run wrote 82
daily bars and 82 provenance records; the latest trading date was 2026-07-21.

FinScope now supplies code and name from the local watchlist, so daily sync does
not require a preliminary `stock_basic` request. The live request is bounded to
60 calendar days to provide enough observations for the 20-day moving average.

## Day 2 acceptance results

- Unit and application tests pass without network access or credentials.
- A real, read-only `daily` sync reaches Tushare and populates SQLite.
- A valid no-signal cache remains in cache mode instead of showing demo events.
- Streamlit starts with no live data and continues to render the offline demo.
