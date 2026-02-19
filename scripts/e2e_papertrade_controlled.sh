#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

DB_SRC="${DB_SRC:-database/fijini.db}"
DB_COPY="${DB_COPY:-/tmp/fijini_e2e.db}"
PORT="${PORT:-8001}"
SNAPSHOT_DATE="${SNAPSHOT_DATE:-2026-02-18}"
EMAIL="${EMAIL:-dev@local.com}"
PASS="${PASS:-devpass123}"
MOCK_PORT="${MOCK_PORT:-$((PORT + 1000))}"

resolve_path() {
  local path="$1"
  if [[ "$path" = /* ]]; then
    printf "%s" "$path"
  else
    printf "%s/%s" "$ROOT_DIR" "$path"
  fi
}

DB_SRC_PATH="$(resolve_path "$DB_SRC")"
DB_COPY_PATH="$(resolve_path "$DB_COPY")"
BASE_URL="http://127.0.0.1:${PORT}"
MOCK_BASE_URL="http://127.0.0.1:${MOCK_PORT}"

APP_LOG="$(mktemp /tmp/e2e_papertrade_app.XXXX.log)"
MOCK_LOG="$(mktemp /tmp/e2e_papertrade_mock.XXXX.log)"
HEALTH_JSON="$(mktemp /tmp/e2e_papertrade_health.XXXX.json)"
OPENAPI_JSON="$(mktemp /tmp/e2e_papertrade_openapi.XXXX.json)"
LOGIN_JSON="$(mktemp /tmp/e2e_papertrade_login.XXXX.json)"
REGISTER_JSON="$(mktemp /tmp/e2e_papertrade_register.XXXX.json)"
SELECTED_JSON="$(mktemp /tmp/e2e_papertrade_selected.XXXX.json)"
INSERT_JSON="$(mktemp /tmp/e2e_papertrade_insert.XXXX.json)"
PENDING_JSON="$(mktemp /tmp/e2e_papertrade_pending.XXXX.json)"
DRYRUN_JSON="$(mktemp /tmp/e2e_papertrade_dryrun.XXXX.json)"
SYNC_JSON="$(mktemp /tmp/e2e_papertrade_sync.XXXX.json)"
SETTLE_JSON="$(mktemp /tmp/e2e_papertrade_settle.XXXX.json)"
SUMMARY_JSON="$(mktemp /tmp/e2e_papertrade_summary.XXXX.json)"

APP_PID=""
MOCK_PID=""

cleanup() {
  set +e
  if [[ -n "${APP_PID}" ]] && kill -0 "${APP_PID}" 2>/dev/null; then
    kill "${APP_PID}" 2>/dev/null || true
    wait "${APP_PID}" 2>/dev/null || true
  fi
  if [[ -n "${MOCK_PID}" ]] && kill -0 "${MOCK_PID}" 2>/dev/null; then
    kill "${MOCK_PID}" 2>/dev/null || true
    wait "${MOCK_PID}" 2>/dev/null || true
  fi
  rm -f \
    "${HEALTH_JSON}" "${OPENAPI_JSON}" "${LOGIN_JSON}" "${REGISTER_JSON}" \
    "${SELECTED_JSON}" "${INSERT_JSON}" "${PENDING_JSON}" "${DRYRUN_JSON}" \
    "${SYNC_JSON}" "${SETTLE_JSON}" "${SUMMARY_JSON}"
}
trap cleanup EXIT

echo "[e2e] repo_root=${ROOT_DIR}"
echo "[e2e] db_src=${DB_SRC_PATH}"
echo "[e2e] db_copy=${DB_COPY_PATH}"
echo "[e2e] port=${PORT} mock_port=${MOCK_PORT} snapshot_date=${SNAPSHOT_DATE}"

if [[ ! -f "${DB_SRC_PATH}" ]]; then
  echo "[e2e][error] DB_SRC does not exist: ${DB_SRC_PATH}" >&2
  exit 1
fi

mkdir -p "$(dirname "${DB_COPY_PATH}")"
cp -f "${DB_SRC_PATH}" "${DB_COPY_PATH}"
echo "[e2e] copied DB to ${DB_COPY_PATH}"

python - "${MOCK_PORT}" >"${MOCK_LOG}" 2>&1 <<'PY' &
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

port = int(sys.argv[1])


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.rstrip("/") != "/fixtures":
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"detail":"not found"}')
            return

        qs = parse_qs(parsed.query)
        ids_raw = ""
        if "ids" in qs and qs["ids"]:
            ids_raw = str(qs["ids"][0]).strip()
        fixture_ids = []
        for token in ids_raw.split("-"):
            token = token.strip()
            if not token:
                continue
            try:
                fixture_ids.append(int(token))
            except ValueError:
                continue

        response = []
        for fixture_id in fixture_ids:
            response.append(
                {
                    "fixture": {
                        "id": fixture_id,
                        "status": {"short": "FT"},
                        "date": "2026-02-18T19:30:00Z",
                    },
                    "goals": {"home": 2, "away": 1},
                }
            )

        body = json.dumps({"response": response}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("x-ratelimit-requests-remaining", "900")
        self.send_header("x-ratelimit-minute-remaining", "90")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        return


server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
server.serve_forever()
PY
MOCK_PID="$!"

for _ in $(seq 1 30); do
  if curl -fsS "${MOCK_BASE_URL}/fixtures?ids=1" >/dev/null 2>&1; then
    break
  fi
  sleep 0.2
done
if ! curl -fsS "${MOCK_BASE_URL}/fixtures?ids=1" >/dev/null 2>&1; then
  echo "[e2e][error] mock API server failed to start. log=${MOCK_LOG}" >&2
  tail -n 50 "${MOCK_LOG}" >&2 || true
  exit 1
fi
echo "[e2e] mock API started at ${MOCK_BASE_URL} (pid=${MOCK_PID})"

(
  cd "${ROOT_DIR}"
  if command -v uvicorn >/dev/null 2>&1; then
    DATABASE_PATH="${DB_COPY_PATH}" \
    DATABASE_URL="sqlite:///${DB_COPY_PATH}" \
    SECRET_KEY="e2e-local-secret" \
    API_FOOTBALL_KEY="local-e2e-key" \
    API_FOOTBALL_BASE="${MOCK_BASE_URL}" \
    uvicorn backend.main:app --host 127.0.0.1 --port "${PORT}"
  elif [[ -x "${ROOT_DIR}/.venv/bin/uvicorn" ]]; then
    DATABASE_PATH="${DB_COPY_PATH}" \
    DATABASE_URL="sqlite:///${DB_COPY_PATH}" \
    SECRET_KEY="e2e-local-secret" \
    API_FOOTBALL_KEY="local-e2e-key" \
    API_FOOTBALL_BASE="${MOCK_BASE_URL}" \
    "${ROOT_DIR}/.venv/bin/uvicorn" backend.main:app --host 127.0.0.1 --port "${PORT}"
  else
    DATABASE_PATH="${DB_COPY_PATH}" \
    DATABASE_URL="sqlite:///${DB_COPY_PATH}" \
    SECRET_KEY="e2e-local-secret" \
    API_FOOTBALL_KEY="local-e2e-key" \
    API_FOOTBALL_BASE="${MOCK_BASE_URL}" \
    python -m uvicorn backend.main:app --host 127.0.0.1 --port "${PORT}"
  fi
) >"${APP_LOG}" 2>&1 &
APP_PID="$!"
echo "[e2e] uvicorn started pid=${APP_PID} log=${APP_LOG}"

for _ in $(seq 1 90); do
  if curl -fsS "${BASE_URL}/health" >"${HEALTH_JSON}" 2>/dev/null; then
    break
  fi
  sleep 0.5
done
if ! curl -fsS "${BASE_URL}/health" >"${HEALTH_JSON}" 2>/dev/null; then
  echo "[e2e][error] /health never became ready. log tail:" >&2
  tail -n 80 "${APP_LOG}" >&2 || true
  exit 1
fi

echo "[e2e] /health"
python -m json.tool "${HEALTH_JSON}"

curl -fsS "${BASE_URL}/openapi.json" >"${OPENAPI_JSON}"
echo "[e2e] /papertrade paths in openapi:"
python - "${OPENAPI_JSON}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    spec = json.load(fh)

paths = sorted(path for path in (spec.get("paths") or {}) if path.startswith("/papertrade"))
for path in paths:
    print(path)

required = {
    "/papertrade/pending",
    "/papertrade/sync-results",
    "/papertrade/settle",
    "/papertrade/summary",
}
missing = sorted(required.difference(paths))
if missing:
    raise SystemExit(f"Missing required papertrade paths in OpenAPI: {missing}")
PY

login_code="$(
  curl -sS -o "${LOGIN_JSON}" -w "%{http_code}" \
    -X POST "${BASE_URL}/usuarios/login" \
    -H "Content-Type: application/x-www-form-urlencoded" \
    --data-urlencode "username=${EMAIL}" \
    --data-urlencode "password=${PASS}"
)"

if [[ "${login_code}" != "200" ]]; then
  echo "[e2e] login failed with status=${login_code}; attempting registration for ${EMAIL}"
  register_code="$(
    curl -sS -o "${REGISTER_JSON}" -w "%{http_code}" \
      -X POST "${BASE_URL}/usuarios/registro" \
      -H "Content-Type: application/json" \
      -d "{\"email\":\"${EMAIL}\",\"password\":\"${PASS}\"}"
  )"
  echo "[e2e] registration status=${register_code}"

  login_code="$(
    curl -sS -o "${LOGIN_JSON}" -w "%{http_code}" \
      -X POST "${BASE_URL}/usuarios/login" \
      -H "Content-Type: application/x-www-form-urlencoded" \
      --data-urlencode "username=${EMAIL}" \
      --data-urlencode "password=${PASS}"
  )"
fi

if [[ "${login_code}" != "200" ]]; then
  echo "[e2e][error] login failed for ${EMAIL}. status=${login_code}" >&2
  echo "[e2e][error] login body:" >&2
  cat "${LOGIN_JSON}" >&2 || true
  exit 1
fi

TOKEN="$(python - "${LOGIN_JSON}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    payload = json.load(fh)
token = str(payload.get("access_token") or "").strip()
if not token:
    raise SystemExit("empty access_token in login response")
print(token)
PY
)"
AUTH_HEADER="Authorization: Bearer ${TOKEN}"
echo "[e2e] authenticated as ${EMAIL}"

python - "${DB_COPY_PATH}" "${SNAPSHOT_DATE}" >"${SELECTED_JSON}" <<'PY'
import json
import sqlite3
import sys

db_path = sys.argv[1]
snapshot_date = sys.argv[2]

conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

if conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='fixtures_results'").fetchone()[0] == 0:
    raise SystemExit("fixtures_results table is missing")
if conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='paper_bets'").fetchone()[0] == 0:
    raise SystemExit("paper_bets table is missing")

# Keep the run deterministic in the DB copy:
# - clear previous rows for the snapshot
# - neutralize unrelated pending rows so settle_count is controlled
deleted_snapshot_rows = conn.execute(
    "DELETE FROM paper_bets WHERE snapshot_date = ?",
    (snapshot_date,),
).rowcount
neutralized_pending_rows = conn.execute(
    """
    UPDATE paper_bets
    SET
      result = COALESCE(result, 0),
      roi = COALESCE(roi, -1.0),
      settled_at_utc = COALESCE(settled_at_utc, '2026-02-18T00:00:00Z')
    WHERE result IS NULL
    """,
).rowcount
cleared_api_cache = 0
if conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='api_cache'").fetchone()[0] > 0:
    cleared_api_cache = conn.execute(
        "DELETE FROM api_cache WHERE provider = ? AND path = 'fixtures'",
        ("api_football",),
    ).rowcount

candidates = conn.execute(
    """
    SELECT
      fixture_id,
      status,
      kickoff_utc,
      goals_home,
      goals_away,
      (goals_home + goals_away) AS goals_total
    FROM fixtures_results
    WHERE UPPER(COALESCE(status, '')) = 'FT'
      AND goals_home IS NOT NULL
      AND goals_away IS NOT NULL
      AND (goals_home + goals_away) >= 3
    ORDER BY kickoff_utc DESC, fixture_id DESC
    """,
).fetchall()
if not candidates:
    raise SystemExit("No fixture found with status=FT and goals_home+goals_away>=3")

selected = None
for row in candidates:
    exists = conn.execute(
        "SELECT 1 FROM paper_bets WHERE snapshot_date = ? AND fixture_id = ? LIMIT 1",
        (snapshot_date, int(row["fixture_id"])),
    ).fetchone()
    if exists is None:
        selected = row
        break
if selected is None:
    selected = candidates[0]

deleted_fixture_snapshot_rows = conn.execute(
    "DELETE FROM paper_bets WHERE snapshot_date = ? AND fixture_id = ?",
    (snapshot_date, int(selected["fixture_id"])),
).rowcount

conn.commit()
print(
    json.dumps(
        {
            "fixture_id": int(selected["fixture_id"]),
            "status": str(selected["status"]),
            "kickoff_utc": selected["kickoff_utc"],
            "goals_home": int(selected["goals_home"]),
            "goals_away": int(selected["goals_away"]),
            "goals_total": int(selected["goals_total"]),
            "deleted_snapshot_rows": int(deleted_snapshot_rows),
            "neutralized_pending_rows": int(neutralized_pending_rows),
            "deleted_fixture_snapshot_rows": int(deleted_fixture_snapshot_rows),
            "cleared_api_cache_rows": int(cleared_api_cache),
        },
        indent=2,
    )
)
PY

echo "[e2e] selected fixture"
cat "${SELECTED_JSON}" | python -m json.tool

FIXTURE_ID="$(python - "${SELECTED_JSON}" <<'PY'
import json
import sys
with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)
print(int(data["fixture_id"]))
PY
)"

python - "${DB_COPY_PATH}" "${SNAPSHOT_DATE}" "${FIXTURE_ID}" >"${INSERT_JSON}" <<'PY'
import json
import sqlite3
import sys

db_path = sys.argv[1]
snapshot_date = sys.argv[2]
fixture_id = int(sys.argv[3])

conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

base_payload = {
    "snapshot_date": snapshot_date,
    "fixture_id": fixture_id,
    "market_id": 5,
    "market_name": "Goals Over/Under",
    "selection": "Over 2.5",
    "bookmaker_exec_id": 11,
    "bookmaker_exec_name": "1xBet",
    "odd_exec": 2.0,
    "picked_at_utc": "2026-02-18T00:00:00Z",
    "status_at_pick": "NS",
    "result": None,
    "note": "e2e controlled seed",
}

default_sql = """
INSERT INTO paper_bets (
  snapshot_date,
  fixture_id,
  market_id,
  market_name,
  selection,
  bookmaker_exec_id,
  bookmaker_exec_name,
  odd_exec,
  picked_at_utc,
  result,
  status_at_pick,
  note
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""

insert_mode = "default"
error_hint = None
try:
    conn.execute(
        default_sql,
        (
            base_payload["snapshot_date"],
            base_payload["fixture_id"],
            base_payload["market_id"],
            base_payload["market_name"],
            base_payload["selection"],
            base_payload["bookmaker_exec_id"],
            base_payload["bookmaker_exec_name"],
            base_payload["odd_exec"],
            base_payload["picked_at_utc"],
            base_payload["result"],
            base_payload["status_at_pick"],
            base_payload["note"],
        ),
    )
except (sqlite3.OperationalError, sqlite3.IntegrityError) as exc:
    insert_mode = "adaptive_after_failure"
    error_hint = str(exc)
    cols = conn.execute("PRAGMA table_info(paper_bets)").fetchall()
    payload = dict(base_payload)

    def infer_value(col_name: str, col_type: str):
        name = col_name.lower()
        type_upper = col_type.upper()
        if name == "snapshot_date":
            return snapshot_date
        if name == "fixture_id":
            return fixture_id
        if name == "market_id":
            return 5
        if name == "market_name":
            return "Goals Over/Under"
        if name == "selection":
            return "Over 2.5"
        if name == "bookmaker_exec_id":
            return 11
        if name == "bookmaker_exec_name":
            return "1xBet"
        if name == "odd_exec":
            return 2.0
        if name == "picked_at_utc":
            return "2026-02-18T00:00:00Z"
        if name == "status_at_pick":
            return "NS"
        if name == "result":
            return 0
        if name.endswith("_at_utc"):
            return "2026-02-18T00:00:00Z"
        if "INT" in type_upper:
            return 0
        if any(token in type_upper for token in ("REAL", "FLOA", "DOUB", "NUM", "DEC")):
            return 0.0
        return "e2e"

    for col in cols:
        col_name = str(col[1])
        col_type = str(col[2] or "")
        col_notnull = int(col[3] or 0) == 1
        col_default = col[4]
        col_pk = int(col[5] or 0) == 1
        if col_pk and col_name == "id":
            continue
        if col_name in payload:
            continue
        if col_notnull and col_default is None:
            payload[col_name] = infer_value(col_name, col_type)

    insert_columns = []
    insert_values = []
    for col in cols:
        col_name = str(col[1])
        col_pk = int(col[5] or 0) == 1
        if col_pk and col_name == "id":
            continue
        if col_name in payload:
            insert_columns.append(col_name)
            insert_values.append(payload[col_name])

    placeholders = ", ".join("?" for _ in insert_columns)
    columns_sql = ", ".join(insert_columns)
    conn.execute(
        f"INSERT INTO paper_bets ({columns_sql}) VALUES ({placeholders})",
        insert_values,
    )

conn.commit()
row = conn.execute(
    """
    SELECT
      snapshot_date,
      fixture_id,
      market_id,
      selection,
      result
    FROM paper_bets
    WHERE snapshot_date = ? AND fixture_id = ? AND market_id = 5 AND selection = 'Over 2.5'
    """,
    (snapshot_date, fixture_id),
).fetchone()
if row is None:
    raise SystemExit("Expected inserted pending paper_bet row was not found")

print(
    json.dumps(
        {
            "insert_mode": insert_mode,
            "error_hint": error_hint,
            "inserted_row": {
                "snapshot_date": row["snapshot_date"],
                "fixture_id": int(row["fixture_id"]),
                "market_id": int(row["market_id"]),
                "selection": str(row["selection"]),
                "result": row["result"],
            },
        },
        indent=2,
    )
)
PY

echo "[e2e] inserted pending paper_bet"
cat "${INSERT_JSON}" | python -m json.tool

python - "${DB_COPY_PATH}" "${FIXTURE_ID}" <<'PY'
import json
import sqlite3
import sys

db_path = sys.argv[1]
fixture_id = int(sys.argv[2])

conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

columns = {str(row[1]) for row in conn.execute("PRAGMA table_info(fixtures_results)").fetchall()}
set_clauses = [
    "status = 'NS'",
    "goals_home = NULL",
    "goals_away = NULL",
]
if "goals_total" in columns:
    set_clauses.append("goals_total = NULL")

cur = conn.execute(
    f"""
    UPDATE fixtures_results
    SET {", ".join(set_clauses)}
    WHERE fixture_id = ?
    """,
    (fixture_id,),
)
row = conn.execute(
    """
    SELECT fixture_id, status, goals_home, goals_away
    FROM fixtures_results
    WHERE fixture_id = ?
    """,
    (fixture_id,),
).fetchone()

if int(cur.rowcount or 0) != 1:
    raise SystemExit(
        f"Expected status/goals update rowcount=1; got {cur.rowcount!r} for fixture_id={fixture_id}; "
        f"row_state={dict(row) if row is not None else None}"
    )
if row is None:
    raise SystemExit(f"Expected fixture row after update for fixture_id={fixture_id}; row_state=None")
if str(row["status"]).strip().upper() != "NS" or row["goals_home"] is not None or row["goals_away"] is not None:
    raise SystemExit(
        "Expected forced non-final state after update "
        f"for fixture_id={fixture_id}; row_state={dict(row)}"
    )

conn.commit()
print(
    json.dumps(
        {
            "forced_fixture_state": {
                "fixture_id": int(row["fixture_id"]),
                "status": row["status"],
                "goals_home": row["goals_home"],
                "goals_away": row["goals_away"],
            }
        },
        indent=2,
    )
)
PY
echo "[e2e] forced fixtures_results.status=NS and nulled goals for fixture_id=${FIXTURE_ID}"

api_call() {
  local method="$1"
  local path="$2"
  local out_file="$3"
  local body="${4:-}"

  local code
  if [[ -n "${body}" ]]; then
    code="$(
      curl -sS -o "${out_file}" -w "%{http_code}" \
        -X "${method}" "${BASE_URL}${path}" \
        -H "${AUTH_HEADER}" \
        -H "Content-Type: application/json" \
        -d "${body}"
    )"
  else
    code="$(
      curl -sS -o "${out_file}" -w "%{http_code}" \
        -X "${method}" "${BASE_URL}${path}" \
        -H "${AUTH_HEADER}"
    )"
  fi

  if [[ "${code}" -lt 200 || "${code}" -ge 300 ]]; then
    echo "[e2e][error] ${method} ${path} failed with HTTP ${code}" >&2
    cat "${out_file}" >&2 || true
    exit 1
  fi
}

api_call "GET" "/papertrade/pending?snapshot_date=${SNAPSHOT_DATE}" "${PENDING_JSON}"
echo "[e2e] GET /papertrade/pending?snapshot_date=${SNAPSHOT_DATE}"
python -m json.tool "${PENDING_JSON}"

PENDING_BEFORE="$(python - "${PENDING_JSON}" <<'PY'
import json
import sys
with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)
print(int(data.get("pending_count", 0)))
PY
)"

api_call "POST" "/papertrade/sync-results?dry_run=true" "${DRYRUN_JSON}" "{\"fixture_ids\":[${FIXTURE_ID}]}"
echo "[e2e] POST /papertrade/sync-results?dry_run=true"
python -m json.tool "${DRYRUN_JSON}"

python - "${DRYRUN_JSON}" "${FIXTURE_ID}" "${DB_COPY_PATH}" <<'PY'
import json
import sqlite3
import sys

payload_path = sys.argv[1]
fixture_id = int(sys.argv[2])
db_path = sys.argv[3]

with open(payload_path, "r", encoding="utf-8") as fh:
    payload = json.load(fh)

targets = [int(item) for item in payload.get("targeted_fixture_ids", [])]
decision = None
for item in payload.get("fixture_decisions", []) or []:
    try:
        if int(item.get("fixture_id")) == fixture_id:
            decision = item
            break
    except (TypeError, ValueError):
        continue

conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row
row = conn.execute(
    """
    SELECT fixture_id, status, goals_home, goals_away
    FROM fixtures_results
    WHERE fixture_id = ?
    """,
    (fixture_id,),
).fetchone()
row_state = dict(row) if row is not None else None

if fixture_id not in targets:
    raise SystemExit(
        f"dry_run targeted_fixture_ids does not contain fixture_id={fixture_id}: {targets}; "
        f"decision={decision}; row_state={row_state}"
    )
if isinstance(decision, dict) and str(decision.get("reason")) == "status_is_final_ft":
    raise SystemExit(
        f"dry_run decision reason is unexpectedly status_is_final_ft for fixture_id={fixture_id}; "
        f"decision={decision}; row_state={row_state}"
    )
PY

api_call "POST" "/papertrade/sync-results" "${SYNC_JSON}" "{\"fixture_ids\":[${FIXTURE_ID}]}"
echo "[e2e] POST /papertrade/sync-results"
python -m json.tool "${SYNC_JSON}"

python - "${SYNC_JSON}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    payload = json.load(fh)

api_calls = int(payload.get("api_calls", 0))
updated = int(payload.get("updated", 0))
if api_calls < 1:
    raise SystemExit(f"sync-results expected api_calls>=1; got {api_calls}")
if updated < 1:
    raise SystemExit(f"sync-results expected updated>=1; got {updated}")
PY

api_call "POST" "/papertrade/settle" "${SETTLE_JSON}"
echo "[e2e] POST /papertrade/settle"
python -m json.tool "${SETTLE_JSON}"

python - "${SETTLE_JSON}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    payload = json.load(fh)

settled_count = int(payload.get("settled_count", -1))
if settled_count != 1:
    raise SystemExit(f"Expected settle settled_count==1; got {settled_count}")
PY

api_call "GET" "/papertrade/summary?snapshot_date=${SNAPSHOT_DATE}" "${SUMMARY_JSON}"
echo "[e2e] GET /papertrade/summary?snapshot_date=${SNAPSHOT_DATE}"
python -m json.tool "${SUMMARY_JSON}"

python - "${SUMMARY_JSON}" "${PENDING_BEFORE}" <<'PY'
import json
import sys

with open(sys.argv[1], "r", encoding="utf-8") as fh:
    payload = json.load(fh)

pending_before = int(sys.argv[2])
wins = int(payload.get("wins", 0))
pending_after = int(payload.get("pending", 0))
if wins != 1:
    raise SystemExit(f"Expected summary wins==1; got {wins}")
if pending_after != (pending_before - 1):
    raise SystemExit(
        f"Expected summary pending to decrease by 1: before={pending_before} after={pending_after}"
    )
PY

echo "[e2e] final SQL evidence"
python - "${DB_COPY_PATH}" "${SNAPSHOT_DATE}" "${FIXTURE_ID}" <<'PY'
import json
import sqlite3
import sys

db_path = sys.argv[1]
snapshot_date = sys.argv[2]
fixture_id = int(sys.argv[3])

conn = sqlite3.connect(db_path)
conn.row_factory = sqlite3.Row

fixture_row = conn.execute(
    """
    SELECT fixture_id, status, goals_home, goals_away, kickoff_utc
    FROM fixtures_results
    WHERE fixture_id = ?
    """,
    (fixture_id,),
).fetchone()

bet_row = conn.execute(
    """
    SELECT
      snapshot_date,
      fixture_id,
      market_id,
      selection,
      result,
      roi,
      settled_at_utc
    FROM paper_bets
    WHERE snapshot_date = ?
      AND fixture_id = ?
    ORDER BY id DESC
    LIMIT 1
    """,
    (snapshot_date, fixture_id),
).fetchone()

evidence = {
    "fixture_row": dict(fixture_row) if fixture_row is not None else None,
    "paper_bet_row": dict(bet_row) if bet_row is not None else None,
}
print(json.dumps(evidence, indent=2))
PY

echo "[e2e] SUCCESS"
echo "[e2e] app_log=${APP_LOG}"
echo "[e2e] mock_log=${MOCK_LOG}"
