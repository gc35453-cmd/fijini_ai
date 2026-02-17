#!/usr/bin/env python3
from __future__ import annotations

import argparse
import os
import sys
from typing import Any, Dict, Iterable, List, Mapping, Sequence

import requests

POSITIVE_DECISIONS = {"recommend", "accept"}


def _parse_fixture_ids(raw_values: Sequence[str]) -> List[int]:
    fixture_ids: List[int] = []
    seen: set[int] = set()
    for raw in raw_values:
        for token in str(raw or "").split(","):
            text = token.strip()
            if not text:
                continue
            fixture_id = int(text)
            if fixture_id <= 0 or fixture_id in seen:
                continue
            seen.add(fixture_id)
            fixture_ids.append(fixture_id)
    return fixture_ids


def _parse_min_prob_values(raw_values: Sequence[str]) -> List[float]:
    out: List[float] = []
    for raw in raw_values:
        for token in str(raw or "").split(","):
            text = token.strip()
            if not text:
                continue
            value = float(text)
            if value < 0.0 or value > 1.0:
                raise ValueError(f"min_prob out of range [0,1]: {text}")
            out.append(value)
    return out


def _expand_min_prob_range(raw: str) -> List[float]:
    parts = [part.strip() for part in str(raw or "").split(":")]
    if len(parts) != 3:
        raise ValueError(f"Invalid --min-prob-range format: {raw}. Expected START:END:STEP")

    start = float(parts[0])
    end = float(parts[1])
    step = float(parts[2])
    if step <= 0:
        raise ValueError(f"min-prob range step must be > 0: {raw}")
    if start > end:
        raise ValueError(f"min-prob range start must be <= end: {raw}")
    if start < 0.0 or end > 1.0:
        raise ValueError(f"min-prob range must be within [0,1]: {raw}")

    out: List[float] = []
    value = start
    epsilon = step / 1000.0
    while value <= end + epsilon:
        bounded = min(1.0, max(0.0, value))
        out.append(float(round(bounded, 6)))
        value += step
    return out


def _resolve_min_probs(
    *,
    explicit_values: Sequence[str],
    range_values: Sequence[str],
) -> List[float]:
    candidates: List[float] = []
    candidates.extend(_parse_min_prob_values(explicit_values))
    for raw in range_values:
        candidates.extend(_expand_min_prob_range(raw))

    if not candidates:
        candidates = [0.40]

    deduped: List[float] = []
    seen: set[float] = set()
    for value in sorted(candidates):
        rounded = float(round(float(value), 6))
        if rounded in seen:
            continue
        seen.add(rounded)
        deduped.append(rounded)
    return deduped


def _is_positive_decision(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in POSITIVE_DECISIONS
    if isinstance(value, bool):
        return bool(value)
    return False


def _sample_reasons(items: Iterable[Mapping[str, Any]], *, limit: int) -> List[str]:
    reasons: List[str] = []
    seen: set[str] = set()
    for item in items:
        reason = str(item.get("reason") or "").strip()
        if not reason or reason in seen:
            continue
        seen.add(reason)
        reasons.append(reason)
        if len(reasons) >= max(1, int(limit)):
            break
    return reasons


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Diagnostic sweep over /papertrade/value-report across fixtures and min_prob values.",
    )
    parser.add_argument("--fixture-id", action="append", required=True, help="Fixture id. Repeatable or comma-separated.")
    parser.add_argument("--bookmaker-id", type=int, default=11)
    parser.add_argument("--min-prob", action="append", default=[], help="Min probability value(s). Repeatable or comma-separated.")
    parser.add_argument(
        "--min-prob-range",
        action="append",
        default=[],
        help="Range as START:END:STEP (inclusive within floating tolerance). Repeatable.",
    )
    parser.add_argument("--token", default=None, help="Bearer token. Falls back to TOKEN env var when omitted.")
    parser.add_argument("--base-url", default=os.getenv("VALUE_REPORT_BASE_URL", "http://localhost:8000"))
    parser.add_argument("--source", default="api_football")
    parser.add_argument("--prefer-is-closing", action="store_true")
    parser.add_argument("--timeout-seconds", type=float, default=20.0)
    parser.add_argument("--sample-reasons", type=int, default=3)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    token = str(args.token or os.getenv("TOKEN") or "").strip()
    if not token:
        print("error: missing token. Provide --token or set TOKEN env var.", file=sys.stderr)
        return 2

    fixture_ids = _parse_fixture_ids(list(args.fixture_id or []))
    if not fixture_ids:
        print("error: at least one valid fixture id is required.", file=sys.stderr)
        return 2

    try:
        min_probs = _resolve_min_probs(
            explicit_values=list(args.min_prob or []),
            range_values=list(args.min_prob_range or []),
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    base_url = str(args.base_url or "").rstrip("/")
    if not base_url:
        print("error: base URL must not be empty.", file=sys.stderr)
        return 2

    endpoint = f"{base_url}/papertrade/value-report"
    headers = {"Authorization": f"Bearer {token}"}
    failures = 0

    for fixture_id in fixture_ids:
        for min_prob in min_probs:
            params: Dict[str, Any] = {
                "fixture_id": int(fixture_id),
                "bookmaker_id": int(args.bookmaker_id),
                "source": str(args.source),
                "prefer_is_closing": bool(args.prefer_is_closing),
                "min_prob": float(min_prob),
            }
            try:
                response = requests.get(
                    endpoint,
                    headers=headers,
                    params=params,
                    timeout=float(args.timeout_seconds),
                )
            except requests.RequestException as exc:
                failures += 1
                print(
                    "sweep_error "
                    f"fixture_id={fixture_id} min_prob={min_prob:.2f} "
                    f"request_exception={exc}",
                    file=sys.stderr,
                )
                continue

            if int(response.status_code) != 200:
                failures += 1
                body = str(response.text or "").replace("\n", " ")
                print(
                    "sweep_error "
                    f"fixture_id={fixture_id} min_prob={min_prob:.2f} "
                    f"http_status={response.status_code} body={body[:500]}",
                    file=sys.stderr,
                )
                continue

            try:
                payload = response.json()
            except ValueError as exc:
                failures += 1
                print(
                    "sweep_error "
                    f"fixture_id={fixture_id} min_prob={min_prob:.2f} "
                    f"invalid_json={exc}",
                    file=sys.stderr,
                )
                continue

            items_raw = payload.get("items")
            items = list(items_raw) if isinstance(items_raw, list) else []
            positive_items: List[Mapping[str, Any]] = []
            negative_items: List[Mapping[str, Any]] = []
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                if _is_positive_decision(item.get("decision")):
                    positive_items.append(item)
                else:
                    negative_items.append(item)

            print(
                "sweep_summary "
                f"fixture_id={fixture_id} "
                f"bookmaker_id={int(args.bookmaker_id)} "
                f"min_prob={min_prob:.2f} "
                f"total_items={len(items)} "
                f"positives={len(positive_items)} "
                f"negatives={len(negative_items)}"
            )

            for reason in _sample_reasons(positive_items, limit=int(args.sample_reasons)):
                print(f"  positive_reason={reason}")
            for reason in _sample_reasons(negative_items, limit=int(args.sample_reasons)):
                print(f"  negative_reason={reason}")

    return 1 if failures > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
