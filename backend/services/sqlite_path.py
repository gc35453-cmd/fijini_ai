from __future__ import annotations

import os


def normalize_sqlite_path(path: str) -> str:
    if str(path).strip() == ":memory:":
        return ":memory:"
    return os.path.realpath(os.path.abspath(str(path)))
