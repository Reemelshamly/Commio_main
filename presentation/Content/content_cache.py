"""Small helpers for bounded, session-local analysis caches."""

from __future__ import annotations

import hashlib
import json
from collections.abc import MutableMapping
from typing import Any


def cache_fingerprint(value: Any) -> str:
    serialized = json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def store_recent(
    cache: MutableMapping[str, Any],
    key: str,
    value: Any,
    max_entries: int = 3,
) -> None:
    if max_entries < 1:
        raise ValueError("max_entries must be at least one.")
    if key in cache:
        del cache[key]
    cache[key] = value
    while len(cache) > max_entries:
        del cache[next(iter(cache))]
