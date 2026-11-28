#!/usr/bin/env python3
"""Canonical writer for `workspace.*` settings in entities.json (FB-plumbing
item 4 — receipt coverage for config writes).

WHY THIS EXISTS
---------------
Skill-level knobs (FRP1) live in `_hq/data/skill_config/<skill>.json` and every
write there emits a `skill_reconfigured` / `skill_first_run_configured` receipt
via `skill_config_writer.save_skill_config`. But a whole other class of settings
lives in the `workspace` block of entities.json — timezone, the Balance evening
window / personal-calendar declarations, and similar surface knobs — and those
were written by orchestrator/SKILL prose that hand-appended a
`workspace_setting_changed` event (or forgot to). A hand-rolled receipt is a
receipt waiting to be skipped: the big test found a Balance config write that
changed the substrate with NO event behind it.

This module is the code-guaranteed path: it persists the keys atomically AND
emits the typed `workspace_setting_changed` receipt in the SAME call, so the two
can never separate. One event PER changed key, in the exact shape the timezone
handler already used (`{key, old_value, new_value, triggered_by}`), so every
existing reader of `workspace_setting_changed` sees the familiar payload.

`workspace_setting_changed` is an EXISTING events-schema enum member — reused, no
schema change (the item-4 rule: check the enum first, reuse if present).

Mirrors `connector_config.py`'s entities-write pattern (version bump, locked
atomic write); the block each key lands in is `connector_config.setting_home`
(cr1#1903). stdlib + the shared writers only.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

RECEIPT_EVENT_TYPE = "workspace_setting_changed"


def _entities_path(workspace_root) -> Path:
    return Path(workspace_root) / "_hq" / "data" / "entities.json"


def _events_path(workspace_root) -> Path:
    return Path(workspace_root) / "_hq" / "data" / "events.jsonl"


# cr1#1925: ONE definition of the refusal, the plain line and the reader that
# decides whether there is a book to write into. They live in
# `connector_config` (cr1#1898) and are imported here, never copied, so the
# two writers cannot drift apart. The names stay importable from this module
# for its callers.
#
# What they mean for a settings write: the record is missing, cannot be
# opened or parsed (a UTF-8 byte-order mark included), is not a dict, or is
# empty, so `_readable_book` answers None and the write refuses with
# `NoWorkspaceToWriteInto` rather than write a fresh record over it. Before
# this, any failure to read answered `{}` and the write went ahead on it,
# replacing the whole record with the settings block alone. The exception
# carries `cr_refusal_reason` and `line`, the shape a door reads. No
# allowlisted writer in the access layer reaches this setter today, so each
# caller reads the plain sentence off the exception (`exc.line`) itself and
# says that instead of a traceback.
from connector_config import (  # noqa: E402
    NO_WORKSPACE_LINE,
    NoWorkspaceToWriteInto,
    _readable_book,
    setting_home,  # cr1#1903: the block a setting lands in
    setting_seen,  # cr1#1903: the value its reader sees
)


def _write_entities(workspace_root, ent: Dict[str, Any], holder: str) -> None:
    try:
        ent["version"] = int(ent.get("version", 0)) + 1
    except Exception:
        ent["version"] = 1
    from atomic_write import atomic_write_json_locked
    atomic_write_json_locked(_entities_path(workspace_root), ent, holder=holder)


def set_workspace_settings(
    workspace_root,
    changes: Dict[str, Any],
    *,
    source_skill: str,
    triggered_by: str = "user_explicit",
) -> Dict[str, Any]:
    """Persist one or more `workspace.<key>` settings AND emit the typed
    `workspace_setting_changed` receipt(s) in one call.

    `changes` maps each `workspace` key to its new value (e.g.
    `{"evening_start": "18:00", "balance_default_cadence_days": 14}`). A key
    whose new value equals the stored value is a no-op — neither written nor
    receipted (an idempotent re-save leaves no phantom change trail).

    Returns::

        {"changed": {<key>: {"old": ..., "new": ...}, ...},
         "unchanged": [<key>, ...],
         "events_emitted": <int>}

    One `workspace_setting_changed` event is appended per CHANGED key, shape
    `{key, old_value, new_value, triggered_by}` — the timezone-handler shape,
    so existing readers are unaffected. The events.jsonl append auto-stamps
    seq + ts inside the writer lock. The receipt and the write are one
    critical path, never independently swallowed.

    Raises `NoWorkspaceToWriteInto` (cr1#1925) when the record is missing,
    unreadable, not a dict or empty: nothing is written, no receipt is
    appended, and the exception carries the plain `line` for the caller to
    say. An empty `changes` returns before the record is read; any other
    call reads it and may refuse."""
    if not isinstance(changes, dict) or not changes:
        return {"changed": {}, "unchanged": [], "events_emitted": 0}

    ent = _readable_book(workspace_root)
    if ent is None:
        raise NoWorkspaceToWriteInto()
    # cr1#1903: each key lands beside the value it replaces, in the block its
    # reader looks in (`connector_config.setting_home`), and "old" is the value
    # that reader saw (`setting_seen`). On a split book (an inner block, the
    # setting at the top level) the write used to go inside, leaving the
    # top-level value stale and reporting "old" as nothing.

    changed: Dict[str, Dict[str, Any]] = {}
    unchanged: list = []
    for key, new_value in changes.items():
        old_value = setting_seen(ent, key)
        if old_value == new_value:
            unchanged.append(key)
            continue
        setting_home(ent, key)[key] = new_value
        changed[key] = {"old": old_value, "new": new_value}

    if not changed:
        return {"changed": {}, "unchanged": unchanged, "events_emitted": 0}

    _write_entities(workspace_root, ent, holder=source_skill)

    from atomic_write import atomic_append_jsonl
    events = [
        {
            # seq + ts auto-stamped inside the events.jsonl writer lock.
            "type": RECEIPT_EVENT_TYPE,
            "source_skill": source_skill,
            "data": {
                "key": key,
                "old_value": delta["old"],
                "new_value": delta["new"],
                "triggered_by": triggered_by,
            },
        }
        for key, delta in changed.items()
    ]
    atomic_append_jsonl(_events_path(workspace_root), events,
                        holder=f"{source_skill}.workspace_setting_changed")

    return {"changed": changed, "unchanged": unchanged,
            "events_emitted": len(events)}


__all__ = ["set_workspace_settings", "RECEIPT_EVENT_TYPE",
           "NoWorkspaceToWriteInto", "NO_WORKSPACE_LINE"]
