#!/usr/bin/env bash
# Daily SQLite backup with rotation.
# Uses .backup command (safe even while the DB is in use with WAL mode).
# Keeps the last N backups (default 7) and removes older ones.
#
# Usage:
#   ./scripts/backup_db.sh                    # defaults
#   ./scripts/backup_db.sh /path/to/db 14     # custom path + retention

set -euo pipefail

DB_PATH="${1:-/home/gaston/projects/Fijini_ai_web/database/avenor.db}"
RETENTION_DAYS="${2:-7}"
BACKUP_DIR="$(dirname "$DB_PATH")/backups"
TIMESTAMP="$(date +%Y-%m-%d_%H%M%S)"
BACKUP_FILE="${BACKUP_DIR}/avenor_${TIMESTAMP}.db"

# Ensure backup directory exists
mkdir -p "$BACKUP_DIR"

# SQLite .backup is an atomic, consistent snapshot — safe with WAL
if ! sqlite3 "$DB_PATH" ".backup '${BACKUP_FILE}'"; then
    echo "[BACKUP FAILED] $(date -Iseconds) — sqlite3 .backup returned non-zero" >&2
    exit 1
fi

# Compress to save disk (~102MB → ~15-20MB gzipped)
if gzip "$BACKUP_FILE"; then
    BACKUP_FILE="${BACKUP_FILE}.gz"
fi

SIZE=$(du -sh "$BACKUP_FILE" | cut -f1)
echo "[BACKUP OK] $(date -Iseconds) — ${BACKUP_FILE} (${SIZE})"

# Rotate: remove backups older than RETENTION_DAYS
find "$BACKUP_DIR" -name "avenor_*.db*" -mtime +"$RETENTION_DAYS" -delete 2>/dev/null || true

# Report remaining backups
COUNT=$(find "$BACKUP_DIR" -name "avenor_*.db*" | wc -l)
echo "[ROTATION] Keeping ${COUNT} backups (retention=${RETENTION_DAYS} days)"
