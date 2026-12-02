#!/usr/bin/env python3
"""The Inbox's week of filtered mail (cr1#2218, owner ruling 2026-12-01).

Beside the Inbox filter the Hub says "<AI name> filtered out N emails, last
7 days". The Inbox feed only carries what the latest read set aside, so the
inbox part keeps this small store: one key per filtered thread and the last
time a read set it aside. N is the number of threads set aside in the last
seven days, rolling.

What is kept, per thread: a short hash of its thread id (never the id, a
name, an address or a subject) and an ISO time. Nothing else.

What is never kept: a thread the Inbox feed left out of its Filtered list
(anyone hidden or off limits; mail from a personal account, which is never
read). When the hidden list cannot be read the feed lists nothing and this
store is left as it is, and the count is not shown (`count` answers None for
a held read).

Written by the inbox part only (`cockpit_helpers.inbox_all`), locked and
atomic; a failure never stops the inbox run.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

STORE_REL = Path("_hq") / "data" / "hub-filtered-week.json"
#: Rolling window, in days.
WINDOW_DAYS = 7
#: The most threads kept (a cap, not a count rule): the oldest drop first.
MAX_KEYS = 5000


def store_path(workspace_root) -> Path:
    return Path(str(workspace_root)) / STORE_REL


def _key(thread_id: Any) -> str:
    return hashlib.sha256(str(thread_id).encode("utf-8")).hexdigest()[:20]


def _parse(ts: Any) -> Optional[_dt.datetime]:
    try:
        d = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)


def load(workspace_root) -> Dict[str, str]:
    """READ. `{key: iso}`, or {} for a missing or unreadable store; never raises."""
    try:
        doc = json.loads(store_path(workspace_root).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    seen = doc.get("seen") if isinstance(doc, dict) else None
    if not isinstance(seen, dict):
        return {}
    return {str(k): str(v) for k, v in seen.items() if isinstance(k, str) and isinstance(v, str)}


def merged(seen: Dict[str, str], thread_ids: Iterable[Any], now: _dt.datetime) -> Dict[str, str]:
    """PURE. The store after one read set `thread_ids` aside at `now`, pruned to the window."""
    floor = now - _dt.timedelta(days=WINDOW_DAYS)
    stamp = now.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out = {k: v for k, v in seen.items() if (_parse(v) or floor) > floor}
    for tid in thread_ids:
        if tid:
            out[_key(tid)] = stamp
    if len(out) > MAX_KEYS:
        out = dict(sorted(out.items(), key=lambda kv: kv[1], reverse=True)[:MAX_KEYS])
    return out


def count(seen: Dict[str, str], now: _dt.datetime) -> int:
    """PURE. Threads set aside in the last `WINDOW_DAYS` days."""
    floor = now - _dt.timedelta(days=WINDOW_DAYS)
    return sum(1 for v in seen.values() if (_parse(v) or floor) > floor)


def filtered_threads(filtered: Dict[str, Any]) -> Optional[list]:
    """The thread ids the Inbox feed's Filtered list holds, or None for a held list."""
    if not isinstance(filtered, dict) or filtered.get("held"):
        return None
    out = []
    for g in filtered.get("groups") or []:
        for r in (g.get("rows") or []) if isinstance(g, dict) else []:
            if isinstance(r, dict) and r.get("thread_id"):
                out.append(r["thread_id"])
    return out


def record(workspace_root, filtered: Dict[str, Any], now: _dt.datetime, *, threads=None) -> Optional[int]:
    """A WRITER, the inbox part only. Adds this read's filtered threads, saves the store, and answers the
    week's count; None for a held list (nothing written) or when the store cannot be written. `threads` is
    the read's whole set-aside list (cockpit_helpers.feed_filtered's `_week_threads`, before the rows are
    cut to FILTERED_CAP a group); without it, the rows the feed lists."""
    from atomic_write import acquire_write_lock, atomic_write_json, release_write_lock

    tids = filtered_threads(filtered)
    if tids is None:
        return None
    if isinstance(threads, list):
        tids = [t for t in threads if t]
    seen = merged(load(workspace_root), tids, now)
    path = store_path(workspace_root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock = acquire_write_lock(path, holder="hub-filtered-week")
        try:
            atomic_write_json(path, {"version": 1, "seen": seen})
        finally:
            release_write_lock(lock)
    except Exception:  # noqa: BLE001 - never stops the inbox run
        return None
    return count(seen, now)
