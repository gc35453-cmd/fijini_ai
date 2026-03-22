#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib import error, parse, request

SYNC_ODDS_COUNTER_KEYS = ("requested", "processed", "inserted", "updated", "skipped", "errors")
PICK_COUNTER_KEYS = (
    "snapshot_date_used",
    "candidates_seen",
    "skipped_incomplete",
    "picked_rows_inserted",
    "skipped_existing",
)
SYNC_RESULTS_COUNTER_KEYS = (
    "requested",
    "targeted",
    "updated",
    "api_calls",
    "skipped_ft",
    "rate_limited",
    "missing_fixture_ids",
    "not_returned_fixture_ids",
    "dry_run",
)
SETTLE_COUNTER_KEYS = ("settled_count",)


@dataclass
class HttpResult:
    ok: bool
    status_code: Optional[int]
    payload: Optional[Any]
    text: str
    error_message: Optional[str]


@dataclass
class StepResult:
    index: int
    name: str
    status: str
    summary: str


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run daily papertrade pipeline steps in a safe order.")
    parser.add_argument(
        "--snapshot-date",
        required=True,
        help="Snapshot date in YYYY-MM-DD format (must match UTC today).",
    )
    parser.add_argument("--base-url", default="http://localhost:8000", help="API base URL.")
    parser.add_argument(
        "--token",
        default=os.getenv("PAPERTRADE_TOKEN"),
        help="Bearer token for authenticated endpoints. Falls back to PAPERTRADE_TOKEN env var.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Avoid side-effectful steps where possible and skip sync-results/settle commit step.",
    )
    args = parser.parse_args()

    args.snapshot_date = _validate_snapshot_date(args.snapshot_date)
    args.base_url = str(args.base_url).rstrip("/")
    return args


def _validate_snapshot_date(value: str, *, now_utc: Optional[datetime] = None) -> str:
    normalized = str(value or "").strip()
    try:
        parsed = datetime.strptime(normalized, "%Y-%m-%d").date()
    except ValueError as exc:
        raise SystemExit(f"Invalid --snapshot-date: {value!r}. Expected YYYY-MM-DD.") from exc

    current_utc = now_utc if now_utc is not None else datetime.now(timezone.utc)
    today_utc = current_utc.date().isoformat()
    parsed_iso = parsed.isoformat()
    if parsed_iso != today_utc:
        raise SystemExit(
            f"Invalid --snapshot-date: {parsed_iso!r}. For operational runs it must match UTC today {today_utc}."
        )
    return parsed_iso


def _build_headers(token: Optional[str], has_json_body: bool) -> Dict[str, str]:
    headers: Dict[str, str] = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if has_json_body:
        headers["Content-Type"] = "application/json"
    return headers


def _http_json(
    *,
    method: str,
    base_url: str,
    path: str,
    token: Optional[str],
    json_body: Optional[Dict[str, Any]] = None,
    timeout_seconds: float = 30.0,
) -> HttpResult:
    url = f"{base_url}{path}"
    has_json_body = json_body is not None
    body_bytes = json.dumps(json_body).encode("utf-8") if has_json_body else None
    req = request.Request(
        url=url,
        method=method.upper(),
        data=body_bytes,
        headers=_build_headers(token=token, has_json_body=has_json_body),
    )

    raw_text = ""
    status_code: Optional[int] = None
    try:
        with request.urlopen(req, timeout=timeout_seconds) as resp:
            status_code = int(resp.getcode())
            raw_text = resp.read().decode("utf-8", errors="replace")
    except error.HTTPError as exc:
        status_code = int(exc.code)
        raw_text = exc.read().decode("utf-8", errors="replace")
    except error.URLError as exc:
        return HttpResult(
            ok=False,
            status_code=None,
            payload=None,
            text="",
            error_message=f"connection_error={exc.reason}",
        )
    except Exception as exc:  # pragma: no cover - defensive
        return HttpResult(
            ok=False,
            status_code=None,
            payload=None,
            text="",
            error_message=f"request_failed={exc}",
        )

    payload: Optional[Any] = None
    if raw_text:
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError:
            payload = None

    ok = status_code is not None and 200 <= status_code < 300
    error_message: Optional[str] = None
    if not ok:
        if isinstance(payload, dict) and payload.get("detail") is not None:
            error_message = f"detail={payload.get('detail')}"
        elif raw_text.strip():
            error_message = f"body={raw_text.strip()}"
        else:
            error_message = f"http_status={status_code}"

    return HttpResult(
        ok=bool(ok),
        status_code=status_code,
        payload=payload,
        text=raw_text,
        error_message=error_message,
    )


def _counter_summary(payload: Any, keys: Iterable[str]) -> str:
    if not isinstance(payload, dict):
        return ""
    parts: List[str] = []
    for key in keys:
        if key not in payload:
            continue
        value = payload.get(key)
        if isinstance(value, list):
            parts.append(f"{key}={len(value)}")
            continue
        parts.append(f"{key}={value}")
    return " ".join(parts)


def _extract_fixture_ids_from_pending_payload(payload: Any) -> List[int]:
    if not isinstance(payload, dict):
        return []
    fixtures = payload.get("fixtures")
    if not isinstance(fixtures, list):
        return []
    ids: List[int] = []
    seen: set[int] = set()
    for item in fixtures:
        if not isinstance(item, dict):
            continue
        raw = item.get("fixture_id")
        try:
            fixture_id = int(raw)
        except (TypeError, ValueError):
            continue
        if fixture_id <= 0 or fixture_id in seen:
            continue
        seen.add(fixture_id)
        ids.append(fixture_id)
    return ids


def _fetch_openapi_paths(base_url: str, token: Optional[str]) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    resp = _http_json(method="GET", base_url=base_url, path="/openapi.json", token=token, json_body=None)
    if resp.ok and isinstance(resp.payload, dict) and isinstance(resp.payload.get("paths"), dict):
        return resp.payload["paths"], None
    if resp.error_message:
        return None, resp.error_message
    return None, "openapi_unavailable"


def _endpoint_has_post(paths: Optional[Dict[str, Any]], route_path: str) -> Optional[bool]:
    if paths is None:
        return None
    route = paths.get(route_path)
    if not isinstance(route, dict):
        return False
    return "post" in route


def _run_compute_signals_for_league(snapshot_date: str, league_id: int) -> Tuple[bool, str]:
    script_path = Path(__file__).resolve().parent / "compute_prematch_value_signals.py"
    if not script_path.exists():
        return False, "compute_script_missing"

    repo_root = script_path.parent.parent
    cmd = [sys.executable, str(script_path), "--snapshot-date", snapshot_date, "--league-id", str(league_id)]
    env = os.environ.copy()
    current_pythonpath = str(env.get("PYTHONPATH", "")).strip()
    env["PYTHONPATH"] = str(repo_root) if not current_pythonpath else f"{repo_root}:{current_pythonpath}"

    proc = subprocess.run(
        cmd,
        cwd=str(repo_root),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )

    stdout_lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    stderr_lines = [line.strip() for line in proc.stderr.splitlines() if line.strip()]
    summary_line = next((line for line in reversed(stdout_lines) if line.startswith("summary ")), "")

    if proc.returncode == 0:
        if summary_line:
            return True, f"rc=0 {summary_line}"
        return True, "rc=0"

    last_err = stderr_lines[-1] if stderr_lines else "compute_failed"
    if summary_line:
        return False, f"rc={proc.returncode} {summary_line} error={last_err}"
    return False, f"rc={proc.returncode} error={last_err}"


def _run_compute_signals(snapshot_date: str) -> Tuple[bool, str]:
    from backend.config import get_pipeline_league_ids
    league_ids = get_pipeline_league_ids()
    summaries: List[str] = []
    any_failed = False
    for lid in league_ids:
        ok, summary = _run_compute_signals_for_league(snapshot_date, lid)
        summaries.append(f"league={lid} {summary}")
        if not ok:
            any_failed = True
    combined = "; ".join(summaries)
    return (not any_failed), combined


def _format_step(step: StepResult) -> str:
    return f"[{step.status}] step={step.index} {step.name} {step.summary}".rstrip()


def main() -> int:
    args = _parse_args()

    print(
        f"daily_pipeline snapshot_date={args.snapshot_date} base_url={args.base_url} "
        f"dry_run={args.dry_run} token={'set' if bool(args.token) else 'unset'}"
    )

    openapi_paths, openapi_reason = _fetch_openapi_paths(base_url=args.base_url, token=args.token)
    if openapi_paths is None:
        print(f"[INFO] openapi_check failed reason={openapi_reason}")

    results: List[StepResult] = []
    errors = 0

    # 1) POST /papertrade/sync-odds
    step_name = "POST /papertrade/sync-odds"
    if args.dry_run:
        results.append(
            StepResult(
                index=1,
                name=step_name,
                status="SKIP",
                summary="reason=dry_run_no_external_odds_sync",
            )
        )
    else:
        endpoint_present = _endpoint_has_post(openapi_paths, "/papertrade/sync-odds")
        if endpoint_present is False:
            results.append(
                StepResult(
                    index=1,
                    name=step_name,
                    status="SKIP",
                    summary="reason=endpoint_not_in_openapi",
                )
            )
        else:
            pending_path = f"/papertrade/pending?snapshot_date={parse.quote(args.snapshot_date)}&limit=200"
            pending_resp = _http_json(
                method="GET",
                base_url=args.base_url,
                path=pending_path,
                token=args.token,
                json_body=None,
            )
            fixture_ids = _extract_fixture_ids_from_pending_payload(pending_resp.payload)
            if not pending_resp.ok:
                reason = pending_resp.error_message or "fixture_id_discovery_failed"
                if pending_resp.status_code is not None:
                    reason = f"http={pending_resp.status_code} {reason}"
                results.append(
                    StepResult(
                        index=1,
                        name=step_name,
                        status="SKIP",
                        summary=f"reason=no_fixture_ids_available ({reason})",
                    )
                )
            elif not fixture_ids:
                results.append(
                    StepResult(
                        index=1,
                        name=step_name,
                        status="SKIP",
                        summary="reason=no_fixture_ids_in_pending_for_snapshot",
                    )
                )
            else:
                # Sync execution bookmaker (1xBet=11) and reference bookmaker (Pinnacle=4).
                # Pinnacle provides the independent baseline for edge calculation;
                # without it, edge collapses to ev_market (single signal).
                # Canonical source: backend/papertrade_scope.py — keep in sync.
                _SYNC_BOOKMAKER_IDS = (11, 4)
                for bk_id in _SYNC_BOOKMAKER_IDS:
                    bk_step_name = f"POST /papertrade/sync-odds (bookmaker_id={bk_id})"
                    sync_odds_resp = _http_json(
                        method="POST",
                        base_url=args.base_url,
                        path="/papertrade/sync-odds",
                        token=args.token,
                        json_body={"fixture_ids": fixture_ids, "bookmaker_id": bk_id},
                    )
                    if sync_odds_resp.status_code == 404:
                        results.append(
                            StepResult(
                                index=1,
                                name=bk_step_name,
                                status="SKIP",
                                summary="http=404 reason=endpoint_not_found",
                            )
                        )
                    elif sync_odds_resp.ok:
                        summary = _counter_summary(sync_odds_resp.payload, SYNC_ODDS_COUNTER_KEYS)
                        results.append(
                            StepResult(
                                index=1,
                                name=bk_step_name,
                                status="OK",
                                summary=f"http={sync_odds_resp.status_code} fixture_ids={len(fixture_ids)} {summary}".strip(),
                            )
                        )
                    else:
                        # Pinnacle sync failure is non-fatal: the signal script
                        # falls back to self-ref when Pinnacle data is absent.
                        is_ref_bookmaker = bk_id != 11
                        if is_ref_bookmaker:
                            detail = sync_odds_resp.error_message or "request_failed"
                            print(
                                f"⚠ PINNACLE_DEGRADED: Reference bookmaker sync failed "
                                f"(bk_id={bk_id}, http={sync_odds_resp.status_code}). "
                                f"Edge calculations will use self-referential devig.",
                                file=sys.stderr,
                            )
                            results.append(
                                StepResult(
                                    index=1,
                                    name=bk_step_name,
                                    status="WARN",
                                    summary=f"http={sync_odds_resp.status_code} {detail} (non-fatal: ref bookmaker degraded)",
                                )
                            )
                        else:
                            errors += 1
                            detail = sync_odds_resp.error_message or "request_failed"
                            results.append(
                                StepResult(
                                    index=1,
                                    name=bk_step_name,
                                    status="ERR",
                                    summary=f"http={sync_odds_resp.status_code} {detail}",
                                )
                            )

    # 2) compute signals step
    step_name = "compute signals"
    if args.dry_run:
        results.append(
            StepResult(
                index=2,
                name=step_name,
                status="SKIP",
                summary="reason=dry_run_no_local_compute",
            )
        )
    else:
        ok_compute, compute_summary = _run_compute_signals(snapshot_date=args.snapshot_date)
        if ok_compute:
            results.append(
                StepResult(
                    index=2,
                    name=step_name,
                    status="OK",
                    summary=compute_summary,
                )
            )
        elif compute_summary == "compute_script_missing":
            results.append(
                StepResult(
                    index=2,
                    name=step_name,
                    status="SKIP",
                    summary=f"reason={compute_summary}",
                )
            )
        else:
            errors += 1
            results.append(
                StepResult(
                    index=2,
                    name=step_name,
                    status="ERR",
                    summary=compute_summary,
                )
            )

    # 3) POST /papertrade/pick
    step_name = "POST /papertrade/pick"
    if args.dry_run:
        results.append(
            StepResult(
                index=3,
                name=step_name,
                status="SKIP",
                summary="reason=dry_run_no_pick_insert",
            )
        )
    else:
        pick_resp = _http_json(
            method="POST",
            base_url=args.base_url,
            path="/papertrade/pick",
            token=args.token,
            json_body={"snapshot_date": args.snapshot_date},
        )
        if pick_resp.ok:
            summary = _counter_summary(pick_resp.payload, PICK_COUNTER_KEYS)
            results.append(
                StepResult(
                    index=3,
                    name=step_name,
                    status="OK",
                    summary=f"http={pick_resp.status_code} {summary}".strip(),
                )
            )
        else:
            errors += 1
            detail = pick_resp.error_message or "request_failed"
            results.append(
                StepResult(
                    index=3,
                    name=step_name,
                    status="ERR",
                    summary=f"http={pick_resp.status_code} {detail}",
                )
            )

    # 4) POST /papertrade/sync-results?dry_run=true (always)
    step_name = "POST /papertrade/sync-results?dry_run=true"
    sync_dry_resp = _http_json(
        method="POST",
        base_url=args.base_url,
        path="/papertrade/sync-results?dry_run=true",
        token=args.token,
        json_body={},
    )
    if sync_dry_resp.status_code == 404:
        results.append(
            StepResult(
                index=4,
                name=step_name,
                status="SKIP",
                summary="http=404 reason=endpoint_not_found",
            )
        )
    elif sync_dry_resp.ok:
        summary = _counter_summary(sync_dry_resp.payload, SYNC_RESULTS_COUNTER_KEYS)
        results.append(
            StepResult(
                index=4,
                name=step_name,
                status="OK",
                summary=f"http={sync_dry_resp.status_code} {summary}".strip(),
            )
        )
    else:
        errors += 1
        detail = sync_dry_resp.error_message or "request_failed"
        results.append(
            StepResult(
                index=4,
                name=step_name,
                status="ERR",
                summary=f"http={sync_dry_resp.status_code} {detail}",
            )
        )

    # 5) If not --dry-run: POST /papertrade/sync-results then POST /papertrade/settle
    step_name = "POST /papertrade/sync-results -> POST /papertrade/settle"
    if args.dry_run:
        results.append(
            StepResult(
                index=5,
                name=step_name,
                status="SKIP",
                summary="reason=dry_run_skip_commit_and_settle",
            )
        )
    else:
        sync_commit_resp = _http_json(
            method="POST",
            base_url=args.base_url,
            path="/papertrade/sync-results",
            token=args.token,
            json_body={},
        )
        settle_resp = _http_json(
            method="POST",
            base_url=args.base_url,
            path="/papertrade/settle",
            token=args.token,
            json_body=None,
        )

        sync_summary = _counter_summary(sync_commit_resp.payload, SYNC_RESULTS_COUNTER_KEYS)
        settle_summary = _counter_summary(settle_resp.payload, SETTLE_COUNTER_KEYS)
        summary_parts = [
            f"sync_http={sync_commit_resp.status_code}",
            sync_summary,
            f"settle_http={settle_resp.status_code}",
            settle_summary,
        ]
        detail_parts: List[str] = []
        if not sync_commit_resp.ok:
            detail_parts.append(f"sync_error={sync_commit_resp.error_message or 'request_failed'}")
        if not settle_resp.ok:
            detail_parts.append(f"settle_error={settle_resp.error_message or 'request_failed'}")

        if sync_commit_resp.ok and settle_resp.ok:
            results.append(
                StepResult(
                    index=5,
                    name=step_name,
                    status="OK",
                    summary=" ".join(part for part in summary_parts if part).strip(),
                )
            )
        else:
            errors += 1
            full_summary = " ".join(part for part in summary_parts + detail_parts if part).strip()
            results.append(
                StepResult(
                    index=5,
                    name=step_name,
                    status="ERR",
                    summary=full_summary,
                )
            )

    for result in results:
        print(_format_step(result))

    ok_count = sum(1 for item in results if item.status == "OK")
    skip_count = sum(1 for item in results if item.status == "SKIP")
    err_count = sum(1 for item in results if item.status == "ERR")
    print(f"summary ok={ok_count} skip={skip_count} err={err_count}")
    return 1 if errors > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
