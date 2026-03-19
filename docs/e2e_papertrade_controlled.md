# Controlled Papertrade E2E (DB Copy)

This flow runs a reproducible papertrade E2E sequence against a **copy** of the DB:

`pending -> sync-results (dry_run + real) -> settle -> summary`

It never mutates your real DB file.

## Run

From repo root:

```bash
export SNAPSHOT_DATE="$(sqlite3 database/avenor.db 'select max(snapshot_date) from prematch_value_signals;')"

DB_SRC=database/avenor.db \
DB_COPY=/tmp/avenor_e2e.db \
PORT=8001 \
EMAIL=dev@local.com \
PASS=devpass123 \
scripts/e2e_papertrade_controlled.sh
```

## Notes

- The script copies `DB_SRC` to `DB_COPY`, starts uvicorn on `PORT`, and uses `DATABASE_PATH=DB_COPY`.
- It starts a local mock API-Football server so `/papertrade/sync-results` runs in "real" mode deterministically.
- It authenticates, seeds one controlled pending bet (`market_id=5`, `selection='Over 2.5'`), forces fixture status to `NS`, then validates:
  - dry-run targets the chosen fixture
  - real sync updates fixture data (`api_calls >= 1`, `updated >= 1`)
  - settle resolves exactly one bet
  - summary shows `wins == 1` and pending decreased by 1
- It prints final SQL evidence for `fixtures_results` and `paper_bets` rows.

## Expected Success Markers

- `"[e2e] SUCCESS"`
- pretty-printed JSON for:
  - `/papertrade/pending`
  - `/papertrade/sync-results?dry_run=true`
  - `/papertrade/sync-results`
  - `/papertrade/settle`
  - `/papertrade/summary`
  - final SQL evidence
