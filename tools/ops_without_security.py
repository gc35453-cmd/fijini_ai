#!/usr/bin/env python3
"""Fail if protected OpenAPI operations are missing bearer auth.

This is a lightweight guardrail for the docs snapshot at `docs/openapi.json`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


DEFAULT_PROTECTED_PREFIXES = ("/analisis", "/apuestas", "/ml", "/partidos-admin")
DEFAULT_PROTECTED_PATHS = ("/partidos/analizar", "/system/db/tables", "/usuarios/me")
DEFAULT_SECURITY_SCHEME = "OAuth2PasswordBearer"


def _iter_operations(spec: Dict[str, Any]) -> Iterable[Tuple[str, str, Dict[str, Any]]]:
    paths = spec.get("paths", {})
    if not isinstance(paths, dict):
        return
    for path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        for method, op in methods.items():
            if not isinstance(op, dict):
                continue
            yield path, method.lower(), op


def _requires_security(path: str) -> bool:
    return path in DEFAULT_PROTECTED_PATHS or path.startswith(DEFAULT_PROTECTED_PREFIXES)


def _has_scheme(op: Dict[str, Any], scheme_name: str) -> bool:
    security = op.get("security")
    if not isinstance(security, list):
        return False
    for entry in security:
        if isinstance(entry, dict) and scheme_name in entry:
            return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="List protected OpenAPI operations missing bearer security.",
    )
    parser.add_argument(
        "--input",
        default="docs/openapi.json",
        help="Path to OpenAPI JSON file.",
    )
    parser.add_argument(
        "--scheme",
        default=DEFAULT_SECURITY_SCHEME,
        help="Security scheme name to require in operation.security.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    spec = json.loads(input_path.read_text(encoding="utf-8"))

    missing: List[str] = []
    for path, method, op in _iter_operations(spec):
        if not _requires_security(path):
            continue
        if not _has_scheme(op, args.scheme):
            missing.append(f"{method.upper()} {path}")

    if missing:
        print("Protected operations missing security:")
        for entry in missing:
            print(f"- {entry}")
        return 1

    print("OK: no protected operations without security.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
