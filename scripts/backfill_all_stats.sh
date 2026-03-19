#!/bin/bash
# Backfill fixture statistics for all leagues.
# Usage: set -a && source .env && set +a && bash scripts/backfill_all_stats.sh [max_per_league]
#
# With Pro plan (7500 req/day), run with max ~2500 per league per day.

set -euo pipefail

MAX_PER_LEAGUE="${1:-2500}"
LEAGUES="78 39 140 135 88"

for LID in $LEAGUES; do
    echo "=== League $LID (max $MAX_PER_LEAGUE calls) ==="
    .venv/bin/python -m scripts.ingest_fixture_statistics \
        --backfill \
        --league-id "$LID" \
        --max-api-calls "$MAX_PER_LEAGUE"
    echo ""
done

echo "=== Done ==="
