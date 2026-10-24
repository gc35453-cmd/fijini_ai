from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import smtplib
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib import error, request

from backend import database
from backend.services.sqlite_path import normalize_sqlite_path

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AlertThresholds:
    stale_after_minutes: int
    failed_runs_streak: int
    min_matches_for_operating_day: int
    dedup_window_minutes: int


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "true" if default else "false")
    return str(raw).strip().lower() == "true"


def _env_int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = os.getenv(name, str(default))
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return max(minimum, int(default))
    return max(minimum, value)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_z() -> str:
    return _utc_now().replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso_datetime(value: object) -> Optional[datetime]:
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _db_path() -> str:
    raw = os.getenv("DATABASE_PATH", database.DATABASE_PATH)
    return normalize_sqlite_path(raw)


def _connect_db() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_pipeline_alert_events_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pipeline_alert_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fingerprint TEXT NOT NULL,
            alerts_json TEXT NOT NULL,
            channels_json TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            sent_at_utc TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_pipeline_alert_events_fingerprint_time
        ON pipeline_alert_events (fingerprint, sent_at_utc DESC)
        """
    )
    conn.commit()


def alerts_enabled() -> bool:
    return _env_flag("PIPELINE_ALERTS_ENABLED", default=False)


def load_thresholds() -> AlertThresholds:
    return AlertThresholds(
        stale_after_minutes=_env_int(
            "PIPELINE_ALERT_STALE_AFTER_MINUTES",
            180,
            minimum=1,
        ),
        failed_runs_streak=_env_int(
            "PIPELINE_ALERT_FAILED_RUNS_STREAK",
            1,
            minimum=1,
        ),
        min_matches_for_operating_day=_env_int(
            "PIPELINE_ALERT_MIN_MATCHES_FOR_OPERATING_DAY",
            1,
            minimum=0,
        ),
        dedup_window_minutes=_env_int(
            "PIPELINE_ALERT_DEDUP_WINDOW_MINUTES",
            60,
            minimum=1,
        ),
    )


def evaluate_operational_alerts(
    observability: Dict[str, Any],
    *,
    thresholds: AlertThresholds,
) -> Dict[str, Any]:
    alerts: List[str] = []
    failed_runs_streak = int(observability.get("failed_runs_streak", 0) or 0)
    matches_for_day = int(observability.get("matches_for_operating_day", 0) or 0)
    stale_info = observability.get("stale_fixtures_results") or {}
    is_stale = bool(stale_info.get("is_stale", False))

    if failed_runs_streak >= int(thresholds.failed_runs_streak):
        alerts.append("failed_runs_streak_threshold")
    if is_stale:
        alerts.append("stale_fixtures_results")
    if matches_for_day < int(thresholds.min_matches_for_operating_day):
        alerts.append("matches_below_threshold")

    return {
        "should_alert": len(alerts) > 0,
        "alerts": alerts,
        "failed_runs_streak": failed_runs_streak,
        "matches_for_operating_day": matches_for_day,
        "is_stale": is_stale,
    }


def _build_fingerprint(
    *,
    alerts: List[str],
    operating_day_utc: str,
    latest_run_id: Optional[int],
    stale_updated_at_utc: Optional[str],
) -> str:
    material = json.dumps(
        {
            "alerts": sorted(str(item) for item in alerts),
            "operating_day_utc": str(operating_day_utc),
            "latest_run_id": int(latest_run_id) if latest_run_id is not None else None,
            "stale_updated_at_utc": str(stale_updated_at_utc) if stale_updated_at_utc else None,
        },
        sort_keys=True,
        ensure_ascii=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _is_deduped(
    conn: sqlite3.Connection,
    *,
    fingerprint: str,
    dedup_window_minutes: int,
) -> bool:
    row = conn.execute(
        """
        SELECT sent_at_utc
        FROM pipeline_alert_events
        WHERE fingerprint = ?
        ORDER BY sent_at_utc DESC
        LIMIT 1
        """,
        (str(fingerprint),),
    ).fetchone()
    if row is None:
        return False
    sent_dt = _parse_iso_datetime(row["sent_at_utc"])
    if sent_dt is None:
        return False
    return (_utc_now() - sent_dt) < timedelta(minutes=max(1, int(dedup_window_minutes)))


def _record_alert_event(
    conn: sqlite3.Connection,
    *,
    fingerprint: str,
    alerts: List[str],
    channels: List[str],
    payload: Dict[str, Any],
) -> None:
    conn.execute(
        """
        INSERT INTO pipeline_alert_events (
            fingerprint,
            alerts_json,
            channels_json,
            payload_json,
            sent_at_utc
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            str(fingerprint),
            json.dumps(list(alerts), ensure_ascii=True, separators=(",", ":")),
            json.dumps(list(channels), ensure_ascii=True, separators=(",", ":")),
            json.dumps(payload, ensure_ascii=True, separators=(",", ":")),
            _utc_now_z(),
        ),
    )
    conn.commit()


def _build_alert_payload(
    *,
    observability: Dict[str, Any],
    evaluation: Dict[str, Any],
    thresholds: AlertThresholds,
) -> Dict[str, Any]:
    latest_run = observability.get("latest_run") or {}
    stale_info = observability.get("stale_fixtures_results") or {}
    return {
        "timestamp_utc": _utc_now_z(),
        "operating_day_utc": str(observability.get("operating_day_utc", "")),
        "alerts": list(evaluation.get("alerts", [])),
        "latest_run": {
            "id": latest_run.get("id"),
            "status": latest_run.get("status"),
            "finished_at_utc": latest_run.get("finished_at_utc"),
            "error_message": latest_run.get("error_message"),
        },
        "failed_runs_streak": int(evaluation.get("failed_runs_streak", 0)),
        "matches_for_operating_day": int(evaluation.get("matches_for_operating_day", 0)),
        "stale_fixtures_results": {
            "is_stale": bool(evaluation.get("is_stale", False)),
            "last_updated_at_utc": stale_info.get("last_updated_at_utc"),
            "threshold_minutes": int(thresholds.stale_after_minutes),
        },
        "thresholds": {
            "failed_runs_streak": int(thresholds.failed_runs_streak),
            "min_matches_for_operating_day": int(thresholds.min_matches_for_operating_day),
            "stale_after_minutes": int(thresholds.stale_after_minutes),
            "dedup_window_minutes": int(thresholds.dedup_window_minutes),
        },
    }


def _post_json(url: str, payload: Dict[str, Any]) -> None:
    body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    req = request.Request(
        url=str(url),
        method="POST",
        data=body,
        headers={"Content-Type": "application/json"},
    )
    with request.urlopen(req, timeout=10) as resp:
        status_code = int(getattr(resp, "status", 200))
    if status_code >= 400:
        raise RuntimeError(f"Webhook HTTP status {status_code}")


def _send_webhook_alert(payload: Dict[str, Any]) -> bool:
    webhook_url = str(os.getenv("PIPELINE_ALERT_WEBHOOK_URL", "")).strip()
    if not webhook_url:
        return False
    _post_json(webhook_url, payload)
    return True


def _send_slack_alert(payload: Dict[str, Any]) -> bool:
    slack_webhook = str(os.getenv("PIPELINE_ALERT_SLACK_WEBHOOK_URL", "")).strip()
    if not slack_webhook:
        return False

    latest_run = payload.get("latest_run") or {}
    text = (
        "[Avenor Pipeline Alert] "
        f"operating_day_utc={payload.get('operating_day_utc')} "
        f"alerts={','.join(payload.get('alerts', []))} "
        f"run_id={latest_run.get('id')} "
        f"run_status={latest_run.get('status')}"
    )
    _post_json(
        slack_webhook,
        {
            "text": text,
            "payload": payload,
        },
    )
    return True


def _parse_csv_env(name: str) -> List[str]:
    raw = os.getenv(name, "")
    if not raw:
        return []
    return [item.strip() for item in str(raw).split(",") if item.strip()]


def _default_alert_file_path() -> str:
    return os.getenv("PIPELINE_ALERT_FILE_PATH", "data/logs/alerts.log").strip() or "data/logs/alerts.log"


def _send_file_alert(payload: Dict[str, Any]) -> bool:
    """Always-on JSONL sink so every alert leaves a trace independent of external channels."""
    file_path = _default_alert_file_path()
    try:
        dir_path = os.path.dirname(os.path.abspath(file_path))
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)
        line = json.dumps(
            {"logged_at_utc": _utc_now_z(), "payload": payload},
            ensure_ascii=True,
            separators=(",", ":"),
        )
        with open(file_path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return True
    except OSError as exc:
        logger.warning("Failed writing alert to file %s: %s", file_path, exc)
        return False


def _send_email_alert(payload: Dict[str, Any]) -> bool:
    smtp_host = str(os.getenv("PIPELINE_ALERT_SMTP_HOST", "")).strip()
    smtp_port = _env_int("PIPELINE_ALERT_SMTP_PORT", 587, minimum=1)
    smtp_user = str(os.getenv("PIPELINE_ALERT_SMTP_USER", "")).strip()
    smtp_password = str(os.getenv("PIPELINE_ALERT_SMTP_PASSWORD", "")).strip()
    smtp_from = str(os.getenv("PIPELINE_ALERT_SMTP_FROM", "")).strip()
    smtp_to = _parse_csv_env("PIPELINE_ALERT_SMTP_TO")
    use_starttls = _env_flag("PIPELINE_ALERT_SMTP_USE_STARTTLS", default=True)

    if not smtp_host or not smtp_from or not smtp_to:
        return False

    latest_run = payload.get("latest_run") or {}
    msg = EmailMessage()
    msg["Subject"] = (
        "[Avenor] Pipeline alert "
        f"({','.join(payload.get('alerts', []))}) "
        f"- {payload.get('operating_day_utc')}"
    )
    msg["From"] = smtp_from
    msg["To"] = ", ".join(smtp_to)
    msg.set_content(
        json.dumps(
            {
                "alerts": payload.get("alerts", []),
                "operating_day_utc": payload.get("operating_day_utc"),
                "failed_runs_streak": payload.get("failed_runs_streak"),
                "matches_for_operating_day": payload.get("matches_for_operating_day"),
                "latest_run": latest_run,
            },
            ensure_ascii=True,
            indent=2,
            sort_keys=True,
        )
    )

    with smtplib.SMTP(host=smtp_host, port=smtp_port, timeout=10) as smtp:
        if use_starttls:
            smtp.starttls()
        if smtp_user:
            smtp.login(smtp_user, smtp_password)
        smtp.send_message(msg)
    return True


# ---------------------------------------------------------------------------
# Calibration drift monitoring.
# ---------------------------------------------------------------------------

ALERT_TYPE_CALIBRATION_DRIFT = "calibration_drift"

DEFAULT_CALIBRATION_ECE_THRESHOLD = 0.10
DEFAULT_CALIBRATION_BRIER_THRESHOLD = 0.30
DEFAULT_CALIBRATION_MIN_SAMPLES = 30
DEFAULT_CALIBRATION_LOOKBACK_DAYS = 30


def compute_calibration_metrics(
    predictions: Sequence[Tuple[float, int]],
) -> Dict[str, Any]:
    """Compute Brier score, log-loss, and ECE from (predicted_prob, actual_outcome) pairs.

    Returns dict with keys: brier_score, log_loss, ece, n_samples, buckets.
    """
    n = len(predictions)
    if n == 0:
        return {"brier_score": None, "log_loss": None, "ece": None, "n_samples": 0, "buckets": []}

    eps = 1e-15
    brier_sum = 0.0
    logloss_sum = 0.0
    buckets: Dict[str, Dict[str, float]] = {}

    for p_pred, outcome in predictions:
        p_c = max(eps, min(1.0 - eps, float(p_pred)))
        o = int(outcome)
        brier_sum += (p_c - o) ** 2
        logloss_sum += -(o * math.log(p_c) + (1 - o) * math.log(1 - p_c))

        bucket_key = f"{math.floor(p_c * 10) / 10:.1f}"
        bd = buckets.setdefault(bucket_key, {"sum_p": 0.0, "sum_o": 0.0, "n": 0.0})
        bd["sum_p"] += p_c
        bd["sum_o"] += float(o)
        bd["n"] += 1.0

    brier = brier_sum / n
    ll = logloss_sum / n

    ece_sum = 0.0
    bucket_out = []
    for bk in sorted(buckets.keys()):
        bd = buckets[bk]
        n_b = int(bd["n"])
        mp = bd["sum_p"] / n_b
        mo = bd["sum_o"] / n_b
        err = abs(mp - mo)
        ece_sum += n_b * err
        bucket_out.append({
            "bucket": bk,
            "n": n_b,
            "mean_predicted": round(mp, 4),
            "observed_rate": round(mo, 4),
            "error": round(err, 4),
        })
    ece = ece_sum / n

    return {
        "brier_score": round(brier, 6),
        "log_loss": round(ll, 6),
        "ece": round(ece, 6),
        "n_samples": n,
        "buckets": bucket_out,
    }


def check_calibration_drift(
    conn: sqlite3.Connection,
    *,
    lookback_days: int = DEFAULT_CALIBRATION_LOOKBACK_DAYS,
    ece_threshold: float = DEFAULT_CALIBRATION_ECE_THRESHOLD,
    brier_threshold: float = DEFAULT_CALIBRATION_BRIER_THRESHOLD,
    min_samples: int = DEFAULT_CALIBRATION_MIN_SAMPLES,
    league_id: Optional[int] = None,
) -> Optional[Dict[str, Any]]:
    """Check calibration metrics on recent settled predictions.

    When ``league_id`` is provided, filters predictions to that league only.
    Returns alert payload if any market exceeds thresholds, None otherwise.
    """
    cutoff_date = (_utc_now() - timedelta(days=max(1, int(lookback_days)))).date().isoformat()

    prev_factory = conn.row_factory
    try:
        conn.row_factory = sqlite3.Row
        query = """
            SELECT market_id, fair_odds, outcome
            FROM prematch_value_signals
            WHERE outcome IS NOT NULL
              AND snapshot_date >= ?
              AND fair_odds IS NOT NULL
        """
        params: list = [cutoff_date]
        if league_id is not None:
            query += " AND league_id = ?"
            params.append(league_id)
        query += " ORDER BY market_id"
        rows = conn.execute(query, params).fetchall()
    except sqlite3.OperationalError:
        return None
    finally:
        conn.row_factory = prev_factory

    if not rows:
        return None

    # Group by market_id.
    by_market: Dict[int, List[Tuple[float, int]]] = {}
    for row in rows:
        try:
            market_id = int(row["market_id"])
            fair_odds = float(row["fair_odds"])
            outcome = int(row["outcome"])
        except (TypeError, ValueError):
            continue
        if fair_odds <= 0:
            continue
        model_prob = 1.0 / fair_odds
        by_market.setdefault(market_id, []).append((model_prob, outcome))

    if not by_market:
        return None

    drift_detected = False
    details: Dict[str, Dict[str, Any]] = {}
    messages: List[str] = []
    league_suffix = f" (league={league_id})" if league_id is not None else ""

    for market_id in sorted(by_market.keys()):
        preds = by_market[market_id]
        if len(preds) < min_samples:
            continue

        metrics = compute_calibration_metrics(preds)
        market_key = f"market_{market_id}"
        details[market_key] = {
            "ece": metrics["ece"],
            "brier": metrics["brier_score"],
            "log_loss": metrics["log_loss"],
            "n_samples": metrics["n_samples"],
        }

        if metrics["ece"] is not None and metrics["ece"] > ece_threshold:
            drift_detected = True
            messages.append(
                f"Market {market_id}{league_suffix}: ECE={metrics['ece']:.4f} (threshold={ece_threshold})"
            )
        if metrics["brier_score"] is not None and metrics["brier_score"] > brier_threshold:
            drift_detected = True
            messages.append(
                f"Market {market_id}{league_suffix}: Brier={metrics['brier_score']:.4f} (threshold={brier_threshold})"
            )

    if not drift_detected:
        return None

    return {
        "alert_type": ALERT_TYPE_CALIBRATION_DRIFT,
        "severity": "warning",
        "message": "Calibration drift detected: " + "; ".join(messages),
        "details": details,
        "league_id": league_id,
        "recommendation": f"Consider retraining B3 models with recent data{league_suffix}",
        "thresholds": {
            "ece": ece_threshold,
            "brier": brier_threshold,
            "min_samples": min_samples,
            "lookback_days": lookback_days,
        },
    }


def dispatch_operational_alert(observability: Dict[str, Any]) -> Dict[str, Any]:
    if not alerts_enabled():
        return {"enabled": False, "sent": False, "reason": "alerts_disabled"}

    thresholds = load_thresholds()
    evaluation = evaluate_operational_alerts(
        observability,
        thresholds=thresholds,
    )
    if not evaluation["should_alert"]:
        return {
            "enabled": True,
            "sent": False,
            "reason": "no_alerts_triggered",
            "alerts": [],
        }

    latest_run = observability.get("latest_run") or {}
    stale_info = observability.get("stale_fixtures_results") or {}
    fingerprint = _build_fingerprint(
        alerts=list(evaluation["alerts"]),
        operating_day_utc=str(observability.get("operating_day_utc", "")),
        latest_run_id=(
            int(latest_run.get("id"))
            if latest_run.get("id") is not None
            else None
        ),
        stale_updated_at_utc=(
            str(stale_info.get("last_updated_at_utc"))
            if stale_info.get("last_updated_at_utc") is not None
            else None
        ),
    )

    with _connect_db() as conn:
        ensure_pipeline_alert_events_schema(conn)
        if _is_deduped(
            conn,
            fingerprint=fingerprint,
            dedup_window_minutes=int(thresholds.dedup_window_minutes),
        ):
            return {
                "enabled": True,
                "sent": False,
                "reason": "dedup_window_active",
                "alerts": list(evaluation["alerts"]),
                "fingerprint": fingerprint,
            }

        payload = _build_alert_payload(
            observability=observability,
            evaluation=evaluation,
            thresholds=thresholds,
        )

        sent_channels: List[str] = []
        errors: List[str] = []

        for channel_name, sender in (
            ("file", _send_file_alert),
            ("webhook", _send_webhook_alert),
            ("slack", _send_slack_alert),
            ("email", _send_email_alert),
        ):
            try:
                if sender(payload):
                    sent_channels.append(channel_name)
            except (RuntimeError, smtplib.SMTPException, OSError, error.URLError) as exc:
                logger.exception("Failed sending pipeline alert via %s", channel_name)
                errors.append(f"{channel_name}:{exc}")

        # Always record so every triggered alert leaves an auditable trace,
        # even when no external channel accepted it.
        _record_alert_event(
            conn,
            fingerprint=fingerprint,
            alerts=list(evaluation["alerts"]),
            channels=sent_channels,
            payload=payload,
        )

        if not sent_channels:
            return {
                "enabled": True,
                "sent": False,
                "reason": "no_channels_sent",
                "alerts": list(evaluation["alerts"]),
                "errors": errors,
                "fingerprint": fingerprint,
            }

    return {
        "enabled": True,
        "sent": True,
        "alerts": list(evaluation["alerts"]),
        "channels": sent_channels,
        "errors": errors,
        "fingerprint": fingerprint,
    }
