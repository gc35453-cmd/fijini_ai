#!/usr/bin/env python3
"""Append one healthcheck sample to a CSV file.

Designed for cron/systemd timers to build operational availability history.
"""

from __future__ import annotations

import argparse
import csv
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional
from urllib import error, request


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect one /health sample into CSV.")
    parser.add_argument("--url", default="http://localhost:8000/health", help="Health endpoint URL.")
    parser.add_argument(
        "--output",
        default="docs/audit_artifacts/health_checks.csv",
        help="CSV output path.",
    )
    parser.add_argument("--timeout-seconds", type=float, default=5.0, help="HTTP timeout in seconds.")
    return parser.parse_args()


def _safe_int(value: Any) -> Optional[int]:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _probe(url: str, timeout_seconds: float) -> Dict[str, Any]:
    started = time.perf_counter()
    status_code: Optional[int] = None
    body = ""
    error_msg = ""

    try:
        with request.urlopen(url, timeout=float(timeout_seconds)) as response:
            status_code = int(response.getcode())
            body = response.read().decode("utf-8", errors="replace")[:500]
    except error.HTTPError as exc:
        status_code = int(exc.code)
        body = exc.read().decode("utf-8", errors="replace")[:500]
        error_msg = f"http_error:{exc.code}"
    except error.URLError as exc:
        error_msg = f"url_error:{exc.reason}"
    except Exception as exc:  # pragma: no cover - defensive
        error_msg = f"request_failed:{exc}"

    latency_ms = (time.perf_counter() - started) * 1000.0
    ok = bool(status_code is not None and 200 <= status_code < 300)

    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "endpoint": url,
        "http_status": status_code if status_code is not None else "",
        "ok": "1" if ok else "0",
        "latency_ms": f"{latency_ms:.2f}",
        "error": error_msg,
        "body_preview": body.replace("\n", " ").strip(),
    }


def _append_csv(path: Path, row: Dict[str, Any]) -> None:
    fieldnames = [
        "timestamp_utc",
        "endpoint",
        "http_status",
        "ok",
        "latency_ms",
        "error",
        "body_preview",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    file_exists = path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


def main() -> int:
    args = _parse_args()
    row = _probe(url=str(args.url), timeout_seconds=float(args.timeout_seconds))
    _append_csv(Path(args.output), row)

    status_code = _safe_int(row.get("http_status"))
    status_label = "ok" if str(row.get("ok")) == "1" else "fail"
    print(
        "health_sample "
        f"status={status_label} "
        f"http_status={status_code if status_code is not None else 'none'} "
        f"latency_ms={row.get('latency_ms')} "
        f"output={args.output}"
    )
    return 0 if status_label == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
