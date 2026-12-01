#!/usr/bin/env python3
"""Orphan-note re-route (SPEC MLK1 D2, M ruling 2026-07-21).

Pre-MLK1, a widget note typed with no action selected ("orphan note") was
captured as a `commitment_to_discuss` list item. The list is retired — the
live workspace showed those captures were context-free fragments,
undecidable later (UX review finding 11). The re-route: when the note's
source item resolves to a person or thread, hold the note THERE (a `note`
event on that person/thread); when nothing resolves, DECLINE honestly and
write nothing — a fragment saved nowhere beats a junk drawer.

Dispatch wiring: the widget carrier still emits the legacy wire id
`add to my list` with a `context` value (one shape for old and new
widgets); apply-choices routes every context-bearing tuple of that shape
through `reroute_orphan_note` below. A context-LESS `add to my list`
tuple is a stale-widget explicit click and keeps its original fossil
`commitment_to_discuss` write (never re-routed — MLK1 D1: an
already-rendered button must keep its meaning).

IDEMPOTENCY ON IDENTITY (DOGFIX1, 2026-07-27 — the same shape OI3FIX gave
`balance.record_actioned` the day before). An apply-choices payload can be
dispatched more than once: the live report was 15 rows, four of them
orphan notes, and a re-run of the note step wrote all four a second time
with the helper cheerfully returning `noted` both passes. The append was
unconditional, so re-dispatch was a second write rather than a no-op.
The key is the note's IDENTITY — `(target_kind, target_id,
source_event_seq, text)` — not a clock and not "has this person any note".
That gives the three behaviours a time window cannot:

  * the same note re-dispatched is a NO-OP permanently, no decay;
  * a genuinely different note on the same person still writes — the user
    typing a second thought about Sam is not a duplicate;
  * the same text against a DIFFERENT source row still writes, because it
    is a different note about a different thing.

The scan is scoped to `data.via == "orphan_note_capture"` — this helper's
own writes. `note` is a pre-registry legacy type with several other
writers (session-backfill, session-sweep, intel-intake); deduping against
theirs would let an unrelated note silently swallow a real capture.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from entities_io import entities_collection, unwrap_entities  # noqa: E402
from event_gate import append_event  # noqa: E402

# The honest decline, verbatim (SPEC MLK1 D2). Surfaced in the apply ack;
# nothing is written for the item.
DECLINE_LINE = ("I need a person or project to pin that to — say more "
                "and I'll hold it properly")

# data fields a source event may carry a person linkage in, in trust order.
_PERSON_ID_FIELDS = ("person_id", "counterparty_id", "owner_id")
_PERSON_NAME_FIELDS = ("person", "person_name", "name")
_THREAD_ID_FIELDS = ("thread_id", "project_id")


def _load_json(path: Path) -> Optional[dict]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _load_events(events_path: Path) -> list:
    events = []
    try:
        from events_io import open_merged as _open_merged  # cr1#1061: every computer's log
        with _open_merged(events_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue  # defensive: malformed lines never block a read
                if isinstance(ev, dict):
                    events.append(ev)
    except OSError:
        pass
    return events


def _resolve_target(source_ev: Optional[dict], entities: dict) -> tuple:
    """(kind, entity_id) the note pins to, or (None, None).

    Resolution order — first hit against a REAL entity record wins:
      1. a person id the source event's data carries;
      2. a stored person NAME matching a canonical_name exactly
         (case-insensitive — deterministic, never fuzzy);
      3. the event envelope's primary_thread_id, then data thread fields.
    """
    if not isinstance(source_ev, dict):
        return None, None
    data = source_ev.get("data") if isinstance(source_ev.get("data"), dict) else {}

    people = entities_collection(entities, "people")
    person_ids = {p.get("id") for p in people if isinstance(p, dict)}
    by_name = {
        str(p.get("canonical_name") or "").strip().lower(): p.get("id")
        for p in people
        if isinstance(p, dict) and p.get("canonical_name") and p.get("id")
    }
    for field in _PERSON_ID_FIELDS:
        pid = data.get(field)
        if pid and pid in person_ids:
            return "person", pid
    for field in _PERSON_NAME_FIELDS:
        name = str(data.get(field) or "").strip().lower()
        if name and name in by_name:
            return "person", by_name[name]

    threads = entities_collection(entities, "threads")
    thread_ids = {t.get("id") for t in threads if isinstance(t, dict)}
    candidates = [source_ev.get("primary_thread_id")]
    candidates += [data.get(f) for f in _THREAD_ID_FIELDS]
    for tid in candidates:
        if tid and tid in thread_ids:
            return "thread", tid
    return None, None


def _find_existing_note(events, kind, target_id, source_event_seq, text):
    """The already-written note matching this one's IDENTITY, or None.

    Identity = (target_kind, target_id, source_event_seq, text). Scoped to
    this helper's own writes (`data.via == "orphan_note_capture"`) so a
    legacy `note` from session-sweep or intel-intake can never swallow a
    real capture. Text compares on the same `.strip()`ed form the writer
    stores, so whitespace the user happened to type does not mint a
    "different" note; nothing else is normalized — a genuinely reworded
    note is a new note.
    """
    for ev in events:
        if ev.get("type") != "note":
            continue
        data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if data.get("via") != "orphan_note_capture":
            continue
        if str(data.get("summary") or "").strip() != text:
            continue
        # A missing seq on disk is a real key value (the arg is optional), so
        # compare with .get() rather than treating absence as a wildcard.
        if data.get("source_event_seq") != source_event_seq:
            continue
        if kind == "person":
            if data.get("person_id") == target_id:
                return ev
        elif ev.get("primary_thread_id") == target_id:
            return ev
    return None


# APPLYAUDIT1 part 2 — THE RESULT KEY IS `status`, WITH `outcome` AS A
# DEPRECATED ALIAS FOR ONE RELEASE.
#
# WHY THE KEY CHANGED. This helper answers `add to my list`, and it was the one
# writer on the whole apply-choices rail returning `outcome` instead of
# `status`. `apply_audit.derive_outcome` reads `status`, found nothing, and
# took the never-optimistic default: every one of the defect register's 22
# `add to my list` dispatches audited "error" — the successful captures
# included — and page_snapshot then kept re-offering rows whose note was
# already on disk. The mismatch was a CONTRACT bug, so it is fixed in the
# helper rather than adapted at the call site (fence-tests-the-helper: a
# call-site adapter fixes one caller and leaves the next to rediscover this).
#
# WHY THE ALIAS SURVIVES ONE RELEASE. The census of `outcome` readers found no
# production Python — only this module's own suites and the apply-choices
# prose, all updated in the same change. The window the alias covers is the
# plugin UPDATE: an in-flight session holds the OLD SKILL.md text (which reads
# `result["outcome"]`) in context while the NEW module is already on disk. Both
# keys carry the same word, so that session stays correct. DELETE `outcome` in
# the release after this one — a deliberate act, not a drift.
#
# The three words are written as literals in each return below rather than
# through a shared result-builder ON PURPOSE: the FS-18 census reads
# `{"status": "<literal>"}` out of the source, and routing them through a
# helper would hide this module's whole vocabulary from the fence that exists
# to find it.


def _commitment_not_open(ws: Path, source_ev: Optional[dict]) -> bool:
    """cr1#1463 PR 2: True when the note's source row is a commitment the
    open view does not show (closed, or left off the view), judged on the
    same projector `commitment_state.add_commitment_note` refuses on. Any
    other row is False. A failed read is True: unsure is not open, so the
    note is declined rather than pinned where nothing shows it."""
    if not isinstance(source_ev, dict) or source_ev.get("type") != "commitment":
        return False
    try:
        from cru_match import _commitment_id, load_open_commitments

        cid = _commitment_id(source_ev)
        events_path = ws / "_hq" / "data" / "events.jsonl"
        return not any(_commitment_id(r) == cid for r in load_open_commitments(events_path))
    except Exception:  # noqa: BLE001 - unsure is not open
        return True


def _closed_line(source_ev: dict) -> str:
    """The note writer's closed line, naming the item by its capture's words."""
    from commitment_state import NOTE_CLOSED_LINE

    data = source_ev.get("data") if isinstance(source_ev.get("data"), dict) else {}
    words = " ".join(str(data.get("title") or data.get("summary") or "").split())[:120]
    return NOTE_CLOSED_LINE.format(title=words or "That commitment")


def resolve_note_target(source_ev: Optional[dict], entities: dict) -> tuple:
    """Public name for `_resolve_target` (cr1#552): the discuss-list retirement
    pins each open item with the same person-then-thread rule a re-routed
    orphan note uses, so the two never disagree about where a note lands."""
    return _resolve_target(source_ev, entities)


def reroute_orphan_note(
    workspace_root,
    context_text: str,
    source_event_seq: Optional[int] = None,
    *,
    source_skill: str = "apply-choices",
) -> dict:
    """Route an orphan note to its resolved person/thread, or decline.

    Three outcomes, all honest — each carries `status` (the key of record)
    and the deprecated `outcome` alias with the same value, spelled as a
    literal in each return for the census reason in the module comment above:
      {"status": "noted", "target_kind": ..., "target_id": ...} — appended
        ONE `note` event via the gated writer.
      {"status": "already_noted", "target_kind": ..., "target_id": ...,
       "seq": <the existing note's seq>} — this exact note is already on
        disk (same target, same source row, same text). NOTHING written.
        The caller must ack this as a no-op, never as a fresh capture.
      {"status": "declined", "line": DECLINE_LINE} — nothing resolved,
        NOTHING written.
      {"status": "declined", "why": "not_open", "line": <closed line>} — the
        source row is a commitment the open view does not show (cr1#1463
        PR 2); NOTHING written.

    The three words are classified in `apply_audit` as OK / no-op / refusal
    respectively, so the Apply receipt now says what actually happened.

    Never writes a `commitment_to_discuss` — the list is retired (MLK1).
    """
    ws = Path(workspace_root)
    text = str(context_text or "").strip()
    if not text:
        return {"status": "declined", "outcome": "declined",
                "line": DECLINE_LINE}

    entities_raw = _load_json(ws / "_hq" / "data" / "entities.json")
    entities = unwrap_entities(entities_raw) if isinstance(entities_raw, dict) else {}

    events = _load_events(ws / "_hq" / "data" / "events.jsonl")
    source_ev = None
    if source_event_seq is not None:
        for ev in events:
            if ev.get("seq") == source_event_seq:
                source_ev = ev
                break

    kind, target_id = _resolve_target(source_ev, entities)
    if kind is None:
        return {"status": "declined", "outcome": "declined",
                "line": DECLINE_LINE}

    # Idempotency: THIS note already landed. Identity only — nothing here
    # reads a clock, so the answer cannot change with when the call happens.
    # Resolution runs FIRST so the key uses the resolved target rather than
    # the raw source event: a re-dispatch must match on where the note
    # actually went.
    existing = _find_existing_note(events, kind, target_id, source_event_seq, text)
    if existing is not None:
        return {"status": "already_noted", "outcome": "already_noted",
                "target_kind": kind, "target_id": target_id,
                "seq": existing.get("seq"), "summary": text}

    # cr1#1463 PR 2 (acceptance line 4): a note aimed at a commitment the open
    # view does not show is declined before any write, with the note writer's
    # own closed line. It would land on the owner's record with no batch,
    # where nothing can take it back. After the identity check on purpose: a
    # re-dispatch of a note that landed while the item was open still answers
    # `already_noted`, which is the truth.
    if _commitment_not_open(ws, source_ev):
        return {"status": "declined", "outcome": "declined", "why": "not_open",
                "line": _closed_line(source_ev)}

    note_ev = {
        "type": "note",
        "source_skill": source_skill,
        "data": {
            "summary": text,
            "via": "orphan_note_capture",
        },
    }
    if source_event_seq is not None:
        note_ev["data"]["source_event_seq"] = source_event_seq
    if kind == "person":
        note_ev["data"]["person_id"] = target_id
    else:
        note_ev["primary_thread_id"] = target_id
    append_event(ws / "_hq" / "data" / "events.jsonl", note_ev,
                 holder="orphan_note")
    return {"status": "noted", "outcome": "noted",
            "target_kind": kind, "target_id": target_id}


__all__ = ["DECLINE_LINE", "reroute_orphan_note", "resolve_note_target"]
