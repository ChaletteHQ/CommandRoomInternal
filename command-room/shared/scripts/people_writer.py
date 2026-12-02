#!/usr/bin/env python3
"""
people_writer.py — canonical writer for person records in _hq/data/entities.json
(v3.2 candidate, lands with the cr-past-meetings person-record shape fix).

THE BUG THIS FIXES
==================

Two malformed person records appeared in entities.json on 2026-04-26 and
2026-04-30:

  - person_063 Rio Sample: display_name + current_org_id + first_seen_at +
    first_seen_source + confidence
  - person_064 Dustin Sample: display_name + normalized_name + emails[] +
    role_at_primary_org + inferred_from + last_seen

Both came through cr-past-meetings → apply-choices → people-crm. Both were
hand-rolled JSON by the agent against a prose field list in SKILL.md. The
agent invented different shapes on different fires. There was also no dedup
against existing canonical records — person_064 duplicates person_004.

THIS SCRIPT
===========

  - is the canonical writer for person records
  - validates field names against shared/data-schemas/entities.schema.json
    $defs.person (in-source allowlist; no jsonschema dep)
  - rejects unknown keys with a remediation hint per known wrong key
  - dedups on create by email exact / alias case-insensitive / canonical_name
    normalized
  - atomic-writes via shared/scripts/atomic_write.py (Drive-sync safe)
  - logs person_created / person_updated / person_merged / person_repaired
    events to events.jsonl

USAGE (Python)
--------------

    from people_writer import (
        create_person, update_person, find_existing_person,
        merge_person_into, repair_person, DuplicatePersonError,
    )

    existing = find_existing_person(
        workspace_root,
        name="Dustin Sample",
        email="dustin@example.com",
    )
    if existing:
        update_person(workspace_root, existing["id"],
                      last_interaction="2026-05-08")
    else:
        try:
            record = create_person(
                workspace_root,
                canonical_name="Rio Sample",
                primary_org_id="org_005",
                role="Project Manager",
                aliases=["Rio N"],
                notes="Project manager at Summit Company.",
            )
        except DuplicatePersonError as e:
            # surface "already exists as e.person_id" to the user
            ...

USAGE (CLI for bash callers)
----------------------------

    python people_writer.py --workspace "$WS" find \
        --name "Dustin Sample" --email dustin@example.com

    python people_writer.py --workspace "$WS" create \
        --canonical-name "Rio Sample" \
        --primary-org-id org_005 \
        --role "Project Manager" \
        --notes "Project manager at Summit Company."

    python people_writer.py --workspace "$WS" merge \
        --keep-id person_004 --duplicate-id person_064

    python people_writer.py --workspace "$WS" repair \
        --id person_063 \
        --rename display_name=canonical_name \
        --rename current_org_id=primary_org_id \
        --drop first_seen_at --drop first_seen_source --drop confidence \
        --set first_seen='"2026-04-30"'

Exit codes: 0 ok, 1 not-found (find), 2 duplicate / arg error.
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from pathlib import Path
from typing import Any

# Sibling-import atomic_write.py from the same scripts/ folder.
sys.path.insert(0, str(Path(__file__).parent))
from atomic_write import atomic_write_json, atomic_write_json_locked, atomic_append_jsonl  # noqa: E402
from entities_io import entities_collection  # noqa: E402


def _clock_now(workspace_root=None):
    """CLOCK1 - the corroborated UTC instant this module stamps from.

    Swaps the CLOCK SOURCE only: every window, cutoff, threshold and output
    format around it is unchanged. A machine clock that has not synced used to
    write its own wrong reading straight into the permanent record; this reads
    the same clock, cross-checked against the newest timestamp the workspace
    already holds. Falls back to the raw machine clock if the helper is
    unavailable, so a stamp can never fail for want of corroboration.

    `workspace_root` is threaded in wherever the calling function already
    has one, because a helper that has to GUESS which workspace it is in
    guesses wrong exactly when it matters: a fire's early phases run in
    their own subprocesses, before anything has registered a root.
    """
    try:
        from trusted_now import trusted_now_utc

        return trusted_now_utc(workspace_root)
    except Exception:
        import datetime as _clock_dt

        return _clock_dt.datetime.now(_clock_dt.timezone.utc)


def _enforce_record_scope(workspace_root, *, provenance=None, source_ref=None,
                          account_address=None, holder="people_writer",
                          person_id=None) -> None:
    """The CRM record wall (ACCOUNT_SCOPE §2, review fix 7) — delegate to
    account_scope_gate.enforce_record_scope. Import defensively: a missing
    module must never brick a person write (never-brick posture). `person_id`
    names the record a write lands on, so an import's write to a person the
    owner keeps off limits or personal is refused first (cr1#1577)."""
    try:
        from account_scope_gate import enforce_record_scope, AccountScopeError
    except ImportError:
        return
    try:
        enforce_record_scope(workspace_root, provenance=provenance,
                             source_ref=source_ref,
                             account_address=account_address, holder=holder,
                             person_id=person_id)
    except AccountScopeError:
        raise
    except Exception:
        return


# Canonical person schema fields, mirrored from
# shared/data-schemas/entities.schema.json $defs.person.properties.
# DO NOT add fields here without first updating the schema. The whole point of
# this script is to refuse to write extra keys. Tests assert this stays in
# sync with the schema (see tests/run_people_writer_test.py).
#
# v3.13.0 evolution: added emails[], phones[], nicknames[] (arrays) — the
# de facto schema 75/83 records already used in M's workspace. The singular
# `email` field stays as deprecated/optional for back-compat (writers should
# prefer emails[] going forward; readers should use get_person_emails() to
# merge both). Same pattern for nicknames vs aliases: aliases is canonical for
# search/disambiguation; nicknames is informal display variants. Phones has
# no singular equivalent; the array is canonical.
ALLOWED_PERSON_FIELDS = {
    "id",                  # required, format person_NNN
    "canonical_name",      # required
    "first_seen",          # required, date YYYY-MM-DD
    "aliases",             # array of strings (canonical name-resolution corpus)
    "nicknames",           # array of strings (informal display variants, v3.13.0+)
    "role",                # string
    "primary_org_id",      # string | null
    "affiliation_ids",     # array of org ids
    "org_id",              # DEPRECATED, kept for back-compat reads
    "email",               # string | null (singular, deprecated v3.13.0+ — prefer emails[])
    "emails",              # array of strings (v3.13.0+ canonical email shape)
    "phones",              # array of strings (v3.13.0+)
    "project_ids",         # array of project ids
    "last_interaction",    # date | null
    "last_touched_at",     # ISO datetime | null (v3.13.6+ — intro-broker bumps on intro_made)
    "connections",         # array of {person_id, connection_source, connection_event_seq, connected_ts} (v3.13.6+ — intro-broker-namespaced relationship-graph edges)
    "notes",               # string | null
    "communication_style", # string | null
    "reports_to_id",       # string | null, a person id. A personal layer's `reports_to` folds in here (migrate_persons_v3_13_0, cr1#132).
    "is_user",             # bool, the legacy primary-user flag personal layers write (cr1#132). Read ONLY through primary_user.resolve_primary_user; workspace.user_id is canonical.
    "pronouns",            # string | null, a personal-layer field (cr1#132).
    "status",              # "active" | "archived"
    "needs_enrichment",    # bool — provisional record awaiting the people-crm enrichment pull (v3.16+, deep-audit #21). The ON-ENTITY enrichment flag; REPLACES the forbidden pending_review/inferred_from trigger (which this writer strips). people-crm clears it (sets false) after enriching.
    "cadence_override_days",  # number | absent — Phase 6 Quick Win B. User-taught cadence baseline: the retired Pulse chat's "just busy" reply widened it (LIFECYCLE1 — read forever, never written again) so dormancy math (dormancy.effective_baseline) stops re-flagging a gap the CEO has said is normal for this person. Absent on legacy records (reads as no-override).
    "tie",                 # "work" | "personal" | absent (=> work) — SPEC BAL1 D1 partition line. tie=personal people belong to the Balance surface ONLY: Pulse/relationship-moves/team-intel/dormant-scan all skip them. NOT relationship_type (forbidden, org-level).
    "source_identifiers",  # array of {kind, tool_id | company} | absent. cr1#825: what the person was added on: the source tool's own id for them, or the company the source stated. `identity_reconcile.sighting_against_record` compares the ids, so a later person of the same name is asked about, not filed here.
    "category",            # one of PERSON_CATEGORIES | absent (cr1#110 part 1, train 2 part 3b); written ONLY by set_person_field
    "introduced_by",       # {person_id, name, channel, evidence, confidence, date, set_at} | absent (cr1#110 part 2); set_person_field only
    "handle_with_care",    # string <= 280 | absent; the owner's own line, shown only to the owner (train 2 part 3b); set_person_field only
    "cadence_days",        # number | absent — SPEC BAL1 D1(b). Personal RE-SURFACE interval (date-night / call-Mom cadence), read ONLY by balance.py. Opposite meaning to cadence_override_days (a suppression widener); never fed to dormancy.effective_baseline.
}

REQUIRED_PERSON_FIELDS = {"id", "canonical_name", "first_seen"}

# Forbidden keys the agent has actually emitted in the wild. Listed by name so
# the validator can recommend the correct schema field.
#
# v3.13.0 removed `emails` from this list (now in ALLOWED_PERSON_FIELDS).
# Added entries for the smaller drift fields surfaced in the 2026-05-20 audit:
# first_contact, last_contact, first_name, last_name, company, related_people,
# is_primary_user, created_at, created_by, relationship_type, tier.
FORBIDDEN_PERSON_FIELDS = {
    "display_name":         "canonical_name",
    "name":                 "canonical_name",
    "normalized_name":      "(remove — canonical_name is the source of truth)",
    "current_org_id":       "primary_org_id",
    "org_ids":              "affiliation_ids (array) or primary_org_id (single)",
    "first_seen_at":        "first_seen (date only)",
    "first_contact":        "first_seen (date only)",
    "last_seen":            "last_interaction",
    "last_contact":         "last_interaction",
    "last_interaction_at":  "last_interaction",
    "first_seen_source":    "(remove — track in events.jsonl)",
    "confidence":           "(remove — track in events.jsonl)",
    "inferred_from":        "(remove — track in events.jsonl)",
    "role_at_primary_org":  "role",
    "thread_associations":  "project_ids",
    "pending_review":       "(remove — gate via events.jsonl)",
    "enriched_at":          "(remove — gate via events.jsonl)",
    "enriched_from":        "(remove — gate via events.jsonl)",
    "low_signal":           "(remove — gate via events.jsonl)",
    "first_name":           "(merge into canonical_name)",
    "last_name":            "(merge into canonical_name)",
    "company":              "primary_org_id (resolve org name to org_id first)",
    "related_people":       "reports_to_id (if reporting relationship) or notes",
    "reports_to":           "reports_to_id (a person id; the person schema migration folds it in)",
    "is_primary_user":      "(remove — workspace.user_id in entities.json marks the workspace owner)",
    "created_at":           "(remove — track via person_created event in events.jsonl)",
    "created_by":           "(remove — track via person_created event in events.jsonl)",
    "relationship_type":    "(remove — this is org-level, not person-level)",
    "tier":                 "(remove — this is org-level, not person-level)",
}

PERSON_ID_RE = re.compile(r"^person_(\d{3,})$")


# Forbidden-to-canonical map for legacy data normalization during merges.
# Subset of FORBIDDEN_PERSON_FIELDS — only the keys that have a clean rename
# target. Keys mapped to "(remove ...)" are dropped, not renamed.
#
# v3.13.0: added first_contact → first_seen, last_contact → last_interaction
# (per the 2026-05-20 audit — 7 records used first_contact, 1 used last_contact).
LEGACY_KEY_RENAMES = {
    "display_name":        "canonical_name",
    "name":                "canonical_name",
    "current_org_id":      "primary_org_id",
    "org_ids":             "affiliation_ids",
    "first_seen_at":       "first_seen",
    "first_contact":       "first_seen",
    "last_seen":           "last_interaction",
    "last_contact":        "last_interaction",
    "last_interaction_at": "last_interaction",
    "role_at_primary_org": "role",
    "thread_associations": "project_ids",
}


# ---------- exceptions ----------

class ImmutablePersonIdError(ValueError):
    """Raised when a caller asks `update_person` to change a person's id
    (PERSONID1, cr1#246). The id is the record's identity: every event,
    alias and commitment points at it, so it never changes after creation.
    A `ValueError` subclass, so the schema-refusal clauses callers already
    carry still catch it."""

    def __init__(self, person_id: str, attempted) -> None:
        self.person_id = person_id
        self.attempted = attempted
        super().__init__(
            f"update_person refused to change the id of {person_id!r} "
            f"(to {attempted!r}): a person's id is immutable after creation; "
            "every event, alias and commitment points at it")


class DuplicatePersonError(Exception):
    """Raised when create_person detects an existing record."""

    def __init__(self, person_id: str, canonical_name: str | None):
        self.person_id = person_id
        self.canonical_name = canonical_name
        super().__init__(
            f"duplicate detected: {person_id} (canonical_name={canonical_name!r}). "
            f"Use update_person({person_id}, ...) to extend, or pass skip_dedup=True "
            f"if you really want a separate record."
        )


class MultipleCandidatesError(Exception):
    """Raised by `find_existing_person` when the query (name / alias) matches more
    than one record, OR when the only match comes via a single-token / alias-only
    hit that's too ambiguous to auto-commit (e.g., query="Bo" matches the
    record "Bo Sample" via that record's "Bo" alias — could be the same
    person or could be a different Bo).

    v3.13.7+ — added per Session-22 Bug #19. The earlier loose match silently
    auto-attached a new "Bo (Acme Co)" creation to an existing Bo Sample
    person record. Caught only because the writer was running through a
    diagnostic confirm prompt; in production it would have corrupted the entity
    graph silently.

    Caller contract: catch this error, render a disambiguation widget showing
    `self.candidates` so the user picks "same person — merge" / "different
    person with the same first name — create new" / "skip." See
    `skills/apply-choices/SKILL.md` Step 3a for the canonical handling pattern.

    Attributes:
      candidates: list of person record dicts that matched the query
      query: dict {name, email, aliases} reflecting what was passed in
      reason: plain-English explanation of why disambiguation is required
    """

    def __init__(self, candidates: list[dict], *, query: dict | None = None, reason: str = ""):
        self.candidates = list(candidates)
        self.query = query or {}
        self.reason = reason
        names = ", ".join(
            c.get("canonical_name") or c.get("id", "?") for c in self.candidates
        )
        query_str = ""
        if self.query:
            parts = []
            if self.query.get("name"):
                parts.append(f"name={self.query['name']!r}")
            if self.query.get("email"):
                parts.append(f"email={self.query['email']!r}")
            if self.query.get("aliases"):
                parts.append(f"aliases={self.query['aliases']!r}")
            query_str = " | ".join(parts)
        super().__init__(
            f"find_existing_person: {len(self.candidates)} candidate(s) require "
            f"disambiguation — {names}. {reason} [query: {query_str}]".strip()
        )


# ---------- private helpers ----------

def _today_iso() -> str:
    return _clock_now().astimezone().date().isoformat()


def _now_iso() -> str:
    # FS-03: UTC-aware, not naive local (the F-15 naive-local-clock bug class).
    return _clock_now().replace(microsecond=0).isoformat()


def _normalize_name(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().lower())


def _entities_path(workspace_root: Path) -> Path:
    return Path(workspace_root) / "_hq" / "data" / "entities.json"


def _events_path(workspace_root: Path) -> Path:
    return Path(workspace_root) / "_hq" / "data" / "events.jsonl"


def _load_entities(workspace_root: Path) -> dict:
    from entities_io import read_entities_json
    return read_entities_json(_entities_path(workspace_root))


def _save_entities(workspace_root: Path, data: dict, source_skill: str) -> Any:
    """Persist entities.json via the locked + parse-verified writer (v3.13.0+).

    Routes through atomic_write_json_locked so:
      - concurrent writers can't overwrite each other's changes (cross-process
        sentinel lock at entities.json.lock — see acquire_write_lock)
      - post-write parse failure auto-restores from the newest backup and
        raises (the calling skill should retry or surface to the user)
      - the `holder` field in the lock file names the writing skill so any
        contention surfaces who's writing

    Returns the contact file as it read just before this save (None when it
    could not be read), for `_log_or_unsave`'s put-back (cr1#1552).
    """
    from atomic_write import read_json_or_none
    prior = read_json_or_none(_entities_path(workspace_root))
    data["version"] = int(data.get("version", 0)) + 1
    data["last_updated"] = _now_iso()
    data["last_writer"] = source_skill
    atomic_write_json_locked(
        _entities_path(workspace_root),
        data,
        holder=source_skill,
    )
    return prior


def _log_or_unsave(workspace_root: Path, data: dict, source_skill: str, prior: Any):
    """cr1#1552 - the contact file and its log row land together or not at all
    when the log refuses the row. `atomic_write.unsave_on_refusal` holds the
    rule (shared with the org, thread and engagement writers, cr1#2280)."""
    from atomic_write import unsave_on_refusal
    return unsave_on_refusal(_entities_path(workspace_root), data, prior, source_skill)


def _highest_on_file(people: list[dict]) -> int:
    max_n = 0
    for p in people:
        m = PERSON_ID_RE.match(str(p.get("id", "")) if isinstance(p, dict) else "")
        if m:
            max_n = max(max_n, int(m.group(1)))
    return max_n


def _next_person_id(people: list[dict], mark: int = 0) -> str:
    """S0-P1 (D12.1): the next id is above both the highest id on file and the
    book's high-water mark, so an id merged away is never handed out again."""
    return f"person_{max(int(mark or 0), _highest_on_file(people)) + 1:03d}"


# ---------- S0-P1: the high-water mark (D12.1, decision 158z) ----------
#
# `entities.json` carries `"id_high_water": {"person": <int>}` at its top level,
# written in the same atomic write as the record change, by `create_person` and
# `merge_person_into` only. The stored mark never goes down. With the key absent
# (every book before S0-P1) it is seeded from the highest `person_NNN` on file
# and in ANY log row, read through the owner-scoped reader (every computer's log
# and shard, no account mask, no personal drop). A log that cannot be read
# refuses the write: a seed from the file alone could hand out a merged-away id.

#: The top-level key of the mark.
ID_HIGH_WATER_KEY = "id_high_water"
_ANY_PERSON_ID = re.compile(r"person_(\d{3,9})(?!\d)")


class PersonIdMarkUnreadable(RuntimeError):
    """S0-P1: the book has no id mark yet and its log could not be read, so the
    next id cannot be known to be new. Nothing was written."""

    def __init__(self, cause: str):
        self.cause = cause
        super().__init__(
            "the next person id could not be worked out because the activity log "
            f"could not be read ({cause}); nothing was written")


def _logged_high(workspace_root: Path) -> int:
    """The highest `person_NNN` anywhere in the raw text of any log line (every
    computer's log and shard, malformed lines read whole; decision 158ad),
    raising PersonIdMarkUnreadable when a log file cannot be opened.
    Over-counting only raises the mark, which is safe."""
    try:
        from events_io import highest_number_in_logs
        return highest_number_in_logs(workspace_root, _ANY_PERSON_ID)
    except Exception as exc:  # an unreadable file, never a quiet seed from the book alone
        raise PersonIdMarkUnreadable(type(exc).__name__) from exc


def _stored_mark(data: dict):
    """The stored person mark, or None when absent or malformed."""
    block = data.get(ID_HIGH_WATER_KEY) if isinstance(data, dict) else None
    n = block.get("person") if isinstance(block, dict) else None
    if isinstance(n, bool) or not isinstance(n, int) or n < 0:
        return None
    return n


def _person_mark(workspace_root: Path, data: dict) -> int:
    """The mark to mint against: the stored one, else a seed (absent or
    malformed) from the book and every log row."""
    n = _stored_mark(data)
    if n is not None:
        return n
    people = entities_collection(data, "people")
    return max(_highest_on_file(people), _logged_high(workspace_root))


def _store_mark(data: dict, n: int) -> None:
    """Store the mark in `data` (written by the caller's one save); never lower."""
    cur = _stored_mark(data) or 0
    data[ID_HIGH_WATER_KEY] = {"person": max(cur, int(n))}


def _validate_person(record: dict) -> None:
    extras = set(record) - ALLOWED_PERSON_FIELDS
    if extras:
        msgs = []
        for k in sorted(extras):
            if k in FORBIDDEN_PERSON_FIELDS:
                msgs.append(f"  - {k!r} → use {FORBIDDEN_PERSON_FIELDS[k]!r}")
            else:
                msgs.append(f"  - {k!r} (not in schema)")
        raise ValueError(
            "person record has fields not allowed by the schema. "
            "If you genuinely need a new field, update "
            "shared/data-schemas/entities.schema.json $defs.person AND "
            "ALLOWED_PERSON_FIELDS in people_writer.py first.\n" + "\n".join(msgs)
        )
    missing = REQUIRED_PERSON_FIELDS - set(record)
    if missing:
        raise ValueError(f"person record missing required fields: {sorted(missing)}")
    if not PERSON_ID_RE.match(record["id"]):
        raise ValueError(f"id must match person_NNN, got: {record['id']!r}")
    try:
        datetime.date.fromisoformat(record["first_seen"])
    except (ValueError, TypeError):
        raise ValueError(
            f"first_seen must be ISO date YYYY-MM-DD, got: {record['first_seen']!r}"
        )
    if record.get("last_interaction") is not None:
        try:
            datetime.date.fromisoformat(record["last_interaction"])
        except (ValueError, TypeError):
            raise ValueError(
                f"last_interaction must be ISO date YYYY-MM-DD or null, "
                f"got: {record['last_interaction']!r}"
            )
    if record.get("tie") is not None and record["tie"] not in ("work", "personal"):
        raise ValueError(
            f"tie must be 'work' or 'personal', got: {record['tie']!r}"
        )


def _normalize_legacy_keys(record: dict) -> dict:
    """Return a copy of `record` with legacy keys renamed/cleaned up to match
    the canonical schema. Used by merge_person_into so a legacy-shaped
    duplicate's data isn't silently dropped by the strip-non-schema step.

    v3.13.0 changes:
      - `emails` (plural) is now CANONICAL — no longer downgraded to singular
        `email`. Both fields can co-exist; `email` is deprecated/optional.
      - `nicknames` and `phones` are now CANONICAL arrays — preserved as-is.
      - Added drop-handling for forbidden "(remove)" keys (`inferred_from`,
        `pending_review`, `created_at`, `created_by`, `is_primary_user`,
        `enriched_*`, `low_signal`, `confidence`, etc.). These are dropped
        rather than rename-mapped because the canonical home is events.jsonl,
        not the person record.
      - Added `first_name` + `last_name` → `canonical_name` (combined when
        both present and canonical_name is missing).
      - Added `first_contact` → `first_seen`, `last_contact` → `last_interaction`
        (per LEGACY_KEY_RENAMES).

    Special cases:
      - `first_seen_at` (datetime) → `first_seen` (date only). Truncates time.
    """
    out = dict(record)

    # Combine first_name + last_name → canonical_name when both present and
    # canonical_name absent. Drop the sub-fields after.
    if (
        "canonical_name" not in out
        and ("first_name" in out or "last_name" in out)
    ):
        parts = [str(out.get(k, "")).strip() for k in ("first_name", "last_name")]
        parts = [p for p in parts if p]
        if parts:
            out["canonical_name"] = " ".join(parts)
    out.pop("first_name", None)
    out.pop("last_name", None)

    # Rename legacy keys to their canonical equivalents. Skip if the canonical
    # key is already present (preserve canonical-side data).
    for old, new in LEGACY_KEY_RENAMES.items():
        if old in out:
            value = out.pop(old)
            if old == "first_seen_at" and isinstance(value, str):
                value = value[:10]
            if new not in out:
                out[new] = value

    # Drop forbidden keys whose canonical home is events.jsonl or workspace
    # config, not the person record. Per v3.13.0 — these were causing 76 of
    # 83 records to fail _validate_person before the legacy-key sweep.
    KEYS_TO_DROP = {
        "inferred_from",
        "pending_review",
        "created_at",
        "created_by",
        "is_primary_user",
        "enriched_at",
        "enriched_from",
        "low_signal",
        "confidence",
        "first_seen_source",
        "normalized_name",
        "related_people",
        "relationship_type",  # org-level, not person-level
        "tier",               # org-level, not person-level
        "company",            # should be resolved to primary_org_id by caller
    }
    for k in KEYS_TO_DROP:
        out.pop(k, None)

    return out


def get_person_emails(record: dict) -> list[str]:
    """Return the unified list of email addresses for a person record.

    v3.13.0+: records may carry `emails` (canonical array) and/or `email`
    (deprecated singular). This helper merges both into one list with the
    canonical `emails` array first, then `email` if not already present.
    Empty/whitespace-only values are filtered out.

    Use this in every consumer that needs to read a person's emails.
    Never read `record["email"]` directly — you'll miss data on records
    that only have the canonical `emails` array.
    """
    out: list[str] = []
    emails = record.get("emails") or []
    if isinstance(emails, list):
        for e in emails:
            if isinstance(e, str) and e.strip():
                out.append(e.strip())
    single = record.get("email")
    if isinstance(single, str) and single.strip() and single.strip() not in out:
        out.append(single.strip())
    return out


def get_person_display_names(record: dict) -> list[str]:
    """Return the unified list of names to use for display/disambiguation:
    canonical_name first, then all aliases and nicknames (deduplicated).

    v3.13.0+: `nicknames` is a canonical array of informal display variants
    (distinct from `aliases`, which is the name-resolution corpus). Most
    consumers want both flattened together with canonical_name leading.
    """
    out: list[str] = []
    canon = record.get("canonical_name")
    if isinstance(canon, str) and canon.strip():
        out.append(canon.strip())
    for source in ("aliases", "nicknames"):
        vals = record.get(source) or []
        if isinstance(vals, list):
            for v in vals:
                if isinstance(v, str) and v.strip() and v.strip() not in out:
                    out.append(v.strip())
    return out


def list_same_name_people(
    workspace_root: str | Path,
    name: str,
    *,
    include_archived: bool = False,
    max_candidates: int = 8,
) -> list[dict]:
    """All person records sharing a name token with `name` (F13, v4.8.1).

    The add-person elicit path's pre-check: before rendering the add form for
    a sparse input ("add a new person: Quinn"), the form header must NAME the
    existing same-name people ("You already have Quinn Sample and Quinn
    Stone — one of them?") — never just gesture at collision risk.
    `find_existing_person` can't provide that list: its exact-match tiers miss
    first-name-only overlap with multi-token canonical names ("quinn" !=
    "quinn sample"), and `entity_resolve.resolve_all` early-returns on the
    first exact alias hit, so neither reliably surfaces ALL same-name records.

    Token-level match: a record matches when ANY whitespace token of the query
    equals (case-insensitive) ANY token of its canonical_name, aliases, or
    nicknames. Deterministic, no fuzzy scoring — this feeds a form-header
    line, not an auto-match; create-time dedup stays with
    find_existing_person / create_person exactly as before.

    Returns up to `max_candidates` records, archived excluded unless
    `include_archived=True`; exact full-name matches sort first, then by
    canonical_name.
    """
    query_norm = _normalize_name(name or "")
    query_tokens = set(query_norm.split())
    if not query_tokens:
        return []

    data = _load_entities(Path(workspace_root))
    people = entities_collection(data, "people")

    matches: list[dict] = []
    for p in people:
        if not include_archived and p.get("status") == "archived":
            continue
        surface_tokens: set[str] = set()
        for surface in get_person_display_names(p):
            surface_tokens.update(_normalize_name(surface).split())
        if query_tokens & surface_tokens:
            matches.append(p)

    def sort_key(p: dict) -> tuple[int, str]:
        canon_norm = _normalize_name(p.get("canonical_name", ""))
        exact = 0 if canon_norm == query_norm else 1
        return (exact, canon_norm)

    matches.sort(key=sort_key)
    return matches[:max_candidates]


def _log_event(
    workspace_root: Path,
    event_type: str,
    record: dict,
    source_skill: str,
    before: dict | None = None,
    extra: dict | None = None,
) -> None:
    """Append a canonical-shape event to events.jsonl.

    `extra` merges additional keys into `data` (ATTENDEE1). It exists for the
    undo stamps — `brain_batch_id` / `brain_change_class` — which belong on the
    EVENT and never on the record: `_validate_person` owns the record's schema,
    and a batch id is a property of the gesture that made the record, not of
    the person. Keys already present are never overwritten, so the canonical
    `person_id` / `canonical_name` pair cannot be shadowed by a caller.

    v3.13.6+ — event shape matches events.schema.json: top-level `seq` + `ts`
    + `type` + `source_skill` + `data`. The pre-v3.13.6 shape used `timestamp`
    instead of `ts` and put `person_id` / `canonical_name` / `before` at the
    top level (off-schema). Every person create/update/merge/repair was
    polluting events.jsonl with rows that failed schema validation. Fixed
    by:
      - renaming `timestamp` → `ts`
      - nesting per-event fields under `data` (canonical Event shape)
      - delegating seq assignment to atomic_append_jsonl
    """
    data: dict[str, Any] = {
        "person_id": record.get("id"),
        "canonical_name": record.get("canonical_name"),
    }
    if before is not None:
        data["before"] = before
        # FB-plumbing item 4 — make the person_updated receipt legible: name the
        # fields that actually changed (added, removed, or re-valued) so a
        # reader can see "tie" / "cadence_days" moved without diffing the whole
        # record. Additive; `before` stays for full-history readers. Only
        # meaningful on updates (create/repair pass before implicitly).
        try:
            keys = set(before) | set(record)
            changed = sorted(
                k for k in keys if before.get(k) != record.get(k)
            )
            if changed:
                data["updated_fields"] = changed
        except Exception:
            pass
    for key, value in (extra or {}).items():
        if value is not None and key not in data:
            data[key] = value
    event: dict[str, Any] = {
        # FS-03: OMIT ts — the append gate stamps it UTC-aware.
        "type": event_type,
        "source_skill": source_skill,
        "data": data,
    }
    atomic_append_jsonl(_events_path(workspace_root), [event])


# Fact categories (SPEC HIST1 D3). `role` / `company_news` are
# identity-adjacent — the structured auto tier excludes them (S2); they ride
# the confirm rail even from a structured source. Explicit user statements
# and confirmed proposals may use any category.
FACT_CATEGORIES = frozenset({
    "preference", "contact", "personal", "role", "company_news", "other",
})

# The ONLY categories legal on the `entity_fact_structured` auto tier
# (SPEC HIST1 Part 2, D3/S2). A wrong auto `role`/`company_news` fact would
# poison every composer that reads facts even though it never mutates the
# record — identity-adjacent categories stay confirm, enforced here at the
# writer (code-deep, the R1 set_org_money-sanction discipline) and again in
# brain_proposals for any propose-path caller. org_writer mirrors this set;
# the auto-tier test pins the three copies equal.
AUTO_FACT_CATEGORIES = frozenset({"preference", "contact", "personal"})


def _last_appended_seq(workspace_root: Path) -> int | None:
    """Best-effort seq of the most recently appended event (SPEC HIST1 S4).

    Used to synthesize a non-null `source_ref` for auto-emitted lineage
    events ("update:<source_skill>:<seq>") referencing the person_updated
    event that just landed. next_seq() - 1 is exact in single-writer flows
    (tests, normal skill fires); under concurrent appends it is best-effort
    by design — the D10 contract is "never null", not "provably exact".
    """
    try:
        from next_seq import next_seq
        n = next_seq(_events_path(workspace_root))
        return n - 1 if n > 1 else None
    except Exception:
        return None


def _emit_lineage_events(
    workspace_root: Path,
    before: dict,
    after: dict,
    source_skill: str,
) -> list[dict]:
    """SPEC HIST1 D2 — append person_role_changed / person_org_changed when
    the applied update moved role / primary_org_id.

    Gate (HIST1 risk: lineage double-emit / backfill churn): emit ONLY when
    before != after AND both sides are non-empty. Filling an empty field for
    the first time (backfill/enrichment) is not a move; clearing a field is
    not a move. Callers running migration sets pass suppress_lineage=True to
    update_person and this never runs.

    The change was already confirm-gated upstream (person_update_proposal /
    the people-crm Writer Contract) — no new gate, no new prompt. The head
    field still updates; these events preserve the prior value as history.
    Returns the appended events (empty when nothing moved).
    """
    events: list[dict] = []
    upd_seq = None  # resolved lazily — only when something actually moved

    def _source_ref() -> str:
        nonlocal upd_seq
        if upd_seq is None:
            upd_seq = _last_appended_seq(workspace_root) or 0
        return f"update:{source_skill}:{upd_seq}"

    def _nonempty(v) -> bool:
        return isinstance(v, str) and bool(v.strip())

    name = after.get("canonical_name")

    from_role, to_role = before.get("role"), after.get("role")
    if _nonempty(from_role) and _nonempty(to_role) and from_role != to_role:
        events.append({
            "type": "person_role_changed",
            "source_skill": source_skill,
            "org_ids": [after["primary_org_id"]] if after.get("primary_org_id") else [],
            "data": {
                "person_id": after.get("id"),
                "canonical_name": name,
                "from_role": from_role,
                "to_role": to_role,
                "org_id": after.get("primary_org_id"),
                "source_ref": _source_ref(),
                "summary": f"Role: {from_role} → {to_role}",
            },
        })

    from_org, to_org = before.get("primary_org_id"), after.get("primary_org_id")
    if _nonempty(from_org) and _nonempty(to_org) and from_org != to_org:
        events.append({
            "type": "person_org_changed",
            "source_skill": source_skill,
            "org_ids": [from_org, to_org],
            "data": {
                "person_id": after.get("id"),
                "canonical_name": name,
                "from_org_id": from_org,
                "to_org_id": to_org,
                "from_role": before.get("role"),
                "to_role": after.get("role"),
                "source_ref": _source_ref(),
                "summary": "Moved company",
            },
        })

    if events:
        atomic_append_jsonl(_events_path(workspace_root), events)
    return events


def record_person_fact(
    workspace_root: str | Path,
    person_id: str,
    fact: str,
    source_ref: str,
    *,
    category: str | None = None,
    confidence: str = "high",
    source_skill: str = "people_writer",
    brain_batch_id: str | None = None,
    brain_change_class: str | None = None,
) -> dict:
    """Append a person_fact_observed event (SPEC HIST1 D3) — additive,
    sourced, and NEVER a mutation of the person record (facts are events;
    a history[]/facts[] field on the entity is the forbidden shape, D1).

    Callers: an explicit user statement ("remember Sam prefers Signal" —
    the user is the authority, confidence 'high', no proposal), a confirmed
    brain_proposal, or (Part 2) the structured-connector auto tier — which
    MUST pass `brain_change_class="entity_fact_structured"` +
    `brain_batch_id` so the write is batch-reversible via
    brain_undo.undo_batch (the entity_fact_retracted reverser). Never call
    this from a silent prose-inferred path — those go through the confirm
    rail (D3).

    source_ref is REQUIRED (facts are always sourced — D2/S4). category is
    optional, one of FACT_CATEGORIES when present — EXCEPT on the auto
    class, where it is required and restricted to AUTO_FACT_CATEGORIES
    (S2: identity-adjacent categories stay confirm even from a structured
    source; enforced here, code-deep). Raises KeyError on an unknown
    person_id (callers run ENTITY_RESOLVE first — never call this on an
    unresolved id, Bug #19 discipline). Returns the appended event.
    """
    workspace_root = Path(workspace_root)
    fact = (fact or "").strip()
    if not fact:
        raise ValueError("record_person_fact needs a non-empty fact")
    if not isinstance(source_ref, str) or not source_ref.strip():
        raise ValueError("record_person_fact needs a non-empty source_ref — facts are always sourced")
    if category is not None and category not in FACT_CATEGORIES:
        raise ValueError(
            f"unknown fact category {category!r} — use one of {sorted(FACT_CATEGORIES)}"
        )
    if (brain_batch_id is None) != (brain_change_class is None):
        raise ValueError(
            "brain_batch_id and brain_change_class travel together — an "
            "auto-tier fact write must be batch-reversible (D3/S1)")
    if brain_change_class is not None:
        if brain_change_class != "entity_fact_structured":
            raise ValueError(
                f"unknown brain_change_class {brain_change_class!r} for a "
                "fact write — only entity_fact_structured is registered")
        if category not in AUTO_FACT_CATEGORIES:
            raise ValueError(
                f"category {category!r} is not auto-eligible — the "
                "entity_fact_structured auto tier is limited to "
                f"{sorted(AUTO_FACT_CATEGORIES)} (SPEC HIST1 S2); "
                "role/company_news facts stay confirm even from a "
                "structured source")

    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")

    event: dict[str, Any] = {
        "type": "person_fact_observed",
        "source_skill": source_skill,
        "data": {
            "person_id": person_id,
            "canonical_name": target.get("canonical_name"),
            "fact": fact,
            "category": category,
            "confidence": confidence,
            "source_ref": source_ref.strip(),
            "summary": fact,
        },
    }
    if brain_batch_id is not None:
        # Part 2 auto tier — the stamps brain_undo._changes_for_brain_batch
        # resolves, so ONE undo_batch retracts every fact this batch noted.
        event["data"]["brain_batch_id"] = brain_batch_id
        event["data"]["brain_change_class"] = brain_change_class
    atomic_append_jsonl(_events_path(workspace_root), [event])
    return event


# ---------- public API ----------

def _resolve_shared_address(holders: list, name: str | None) -> dict:
    """TWO OR MORE records hold one address — which one does it resolve to?

    M's ruling, IDENT1 fix round 1 (review F-6). Two people really do share a
    mailbox (a household, a shared work account), and after a split BOTH
    records legitimately carry the address, because they both really use it.
    Before this, Tier 1 returned the FIRST record in list order, silently —
    so after a split every later proof, chase and brief still named the person
    the address was folded under, which is the complaint the split was built
    to answer.

    THE RULE:
      1. If the caller says WHO it is looking at — the given name the invite,
         thread or capture carries — the record answering to that name wins.
         An exact full-name match first, then the given name alone; the
         surname is shared in every shape this exists for, so the given name
         is the whole of the discriminating evidence.
      2. Otherwise the OLDER record wins (`first_seen`, then list order). Not
         a guess: with nothing naming a person, the address is more likely the
         one it always was, and stability beats novelty for a value every
         downstream reader keys on.

    Never raises. An ambiguity error here would turn a shared mailbox into a
    question on every single lookup, which is the opposite of the ruling.
    """
    want = _normalize_name(name or "")
    want_first = want.split()[0] if want else ""

    def key(item):
        idx, p = item
        cn = _normalize_name(p.get("canonical_name", ""))
        exact = bool(want) and cn == want
        given = bool(want_first) and cn.split()[:1] == [want_first]
        archived = str(p.get("status") or "") == "archived"
        seen = str(p.get("first_seen") or "9999-12-31")
        return (not exact, not given, archived, seen, idx)

    return sorted(holders, key=key)[0][1]


def find_existing_person(
    workspace_root: str | Path,
    *,
    name: str | None = None,
    email: str | None = None,
    aliases: list[str] | None = None,
) -> dict | None:
    """Look up an existing person record, with v3.13.7+ stricter disambiguation.

    Three tiers in order:

      Tier 1 — email exact (case-insensitive). Always safe to auto-match
      because email is unique. One holder returns that record, unchanged. When
      SEVERAL records hold one address — a shared mailbox, or a record the
      split rule pulled two people out of — `_resolve_shared_address` decides:
      the record whose given name the caller named, else the older record. It
      never raises, because a shared mailbox must not become a question on
      every lookup (review F-6, ruled 2026-09-08).

      Tier 2 — multi-token canonical_name exact match (query has ≥2 tokens AND
      matches an existing record's `canonical_name` exactly, whitespace-normalized
      lowercase). Safe to auto-match: a full name match is unambiguous. If 2+
      records share the same canonical_name (rare — usually a workspace hygiene
      problem), raises `MultipleCandidatesError` so the caller can disambiguate.

      Tier 3 — alias-only or single-token query hits. ANY match at this tier
      raises `MultipleCandidatesError`, even if only one candidate matches. The
      query is too ambiguous to safely commit a write — query="Bo" hitting
      an existing record's "Bo" alias could be the same person or a different
      person with the same first name. Caller must surface a disambiguation
      widget (apply-choices Step 3a pattern).

    Why Tier 3 raises on a single match (v3.13.7+ Bug #19 fix): pre-v3.13.7 the
    function returned the single record on alias hit, and `create_person` then
    raised `DuplicatePersonError` saying "X already exists." That's wrong when
    the caller's intent was "add a different X with the same first name" —
    silently routed to the existing record. Session-22 test caught the case
    only because the legacy Cowork app was running a diagnostic confirm prompt; in production
    it would have corrupted the entity graph.

    Returns:
      - dict — single safe match (Tier 1 or Tier 2 with one canonical hit)
      - None — no candidates found

    Raises:
      MultipleCandidatesError — when Tier 2 has >1 hit, or when ANY Tier 3 hit
      surfaces (including single-candidate alias matches). Caller must catch
      this and route through a disambiguation widget.
    """
    data = _load_entities(Path(workspace_root))
    people = entities_collection(data, "people")

    # Tier 1 — email exact
    if email:
        target = email.strip().lower()
        holders: list[tuple[int, dict]] = []
        for idx, p in enumerate(people):
            # Check both canonical `emails` array (v3.13.0+) and deprecated
            # singular `email`. A record might carry one, the other, or both.
            for e in get_person_emails(p):
                if e.strip().lower() == target:
                    holders.append((idx, p))
                    break
        if len(holders) == 1:
            return holders[0][1]
        if holders:
            return _resolve_shared_address(holders, name)

    query_strings = [c for c in [name, *(aliases or [])] if c]
    if not query_strings:
        return None

    query_record = {"name": name, "email": email, "aliases": list(aliases or [])}

    # Tier 2 — multi-token exact canonical_name match
    canonical_matches: list[dict] = []
    canonical_seen: set[str] = set()
    for p in people:
        cn = _normalize_name(p.get("canonical_name", ""))
        if not cn:
            continue
        if p.get("id") in canonical_seen:
            continue
        for q in query_strings:
            qn = _normalize_name(q)
            if cn == qn and len(qn.split()) >= 2:
                canonical_matches.append(p)
                canonical_seen.add(p.get("id", ""))
                break

    if len(canonical_matches) == 1:
        return canonical_matches[0]
    if len(canonical_matches) > 1:
        raise MultipleCandidatesError(
            canonical_matches,
            query=query_record,
            reason=(
                "Multiple records share this canonical name — workspace likely has "
                "duplicates that need merging before further writes."
            ),
        )

    # Tier 3 — alias-only or single-token query hits. NEVER auto-match here.
    targets_normed = {_normalize_name(q) for q in query_strings if q}
    alias_candidates: list[dict] = []
    alias_seen: set[str] = set()
    for p in people:
        if p.get("id") in alias_seen:
            continue
        names = [p.get("canonical_name", "")] + list(p.get("aliases", []) or [])
        for n in names:
            if n and _normalize_name(n) in targets_normed:
                alias_candidates.append(p)
                alias_seen.add(p.get("id", ""))
                break

    if not alias_candidates:
        return None

    raise MultipleCandidatesError(
        alias_candidates,
        query=query_record,
        reason=(
            "Match via alias or single-token query — too ambiguous to auto-commit. "
            "Surface a disambiguation widget: is this the same person, or a "
            "different person with the same first name? Bug #19 fix per v3.13.7."
        ),
    )


SINGLE_WORD_NAME_LINE = (
    "Nothing was saved, because a person needs a first and last name here - "
    "say the full name and it will be added.")


class SingleWordNameRefused(ValueError):
    """IDN-01 (PARALLEL-A lane B, 2026-09-24): a NEW person record may not be
    created under a one-word canonical name. One-word stubs (a bare first
    name) are what the resolver used to pick over real contacts; refusing
    them at the writer keeps new ones out. Carries `cr_refusal_reason` and
    `line` so a door caller answers `ok:false` with the one sentence."""

    cr_refusal_reason = "single_word_name"

    def __init__(self, name: str):
        super().__init__(SINGLE_WORD_NAME_LINE)
        self.name = name
        self.line = SINGLE_WORD_NAME_LINE


def refuse_single_word_name(canonical_name: str) -> None:
    """Raise SingleWordNameRefused when `canonical_name` has fewer than two
    whole tokens. Existing records are never touched - only creation."""
    if len((canonical_name or "").strip().split()) < 2:
        raise SingleWordNameRefused(canonical_name)


def create_person(
    workspace_root: str | Path,
    *,
    canonical_name: str,
    primary_org_id: str | None = None,
    email: str | None = None,
    role: str | None = None,
    notes: str | None = None,
    aliases: list[str] | None = None,
    affiliation_ids: list[str] | None = None,
    project_ids: list[str] | None = None,
    first_seen: str | None = None,
    last_interaction: str | None = None,
    needs_enrichment: bool = False,
    source_skill: str = "people_writer",
    skip_dedup: bool = False,
    provenance: dict | None = None,
    source_ref: str | None = None,
    account_address: str | None = None,
    brain_batch_id: str | None = None,
    brain_change_class: str | None = None,
    source_identifiers: list[dict] | None = None,
) -> dict:
    """Create a person record. Returns the new record (with assigned id).

    ATTENDEE1 — `brain_batch_id` / `brain_change_class` stamp the
    `person_created` event so `brain_undo.resolve_batch` can find this creation
    and its registered reverser can archive it. They TRAVEL TOGETHER or raise
    ValueError, the same rule `commitment_state.supersede_commitment` and
    `record_person_fact` enforce, and for the same reason: a batch id with no
    class is a change `undo_batch` will list and then refuse to reverse, which
    is worse than an unstamped write. The stamps land on the EVENT only — never
    on the record.

    Raises ValueError on schema violations. Raises DuplicatePersonError when an
    existing record matches by email / alias / canonical_name unless
    skip_dedup=True.

    Account-scope wall (connector-agnostic-v1, review fix 7): when the CALLER
    derived this record from a connector read, pass the read's provenance
    (`provenance` dict / `source_ref` / `account_address` — the mailbox the
    mail arrived through, NOT the contact's own email). A payload resolving to
    an out-of-scope account raises AccountScopeError BEFORE any entities.json
    write. Manual adds (no provenance kwargs) are unaffected. These kwargs are
    scope inputs only — they are never stored on the person record.
    """
    workspace_root = Path(workspace_root)
    if (brain_batch_id is None) != (brain_change_class is None):
        raise ValueError(
            "brain_batch_id and brain_change_class travel together — a batch "
            "id with no change class is a creation `undo_batch` will list and "
            "then refuse to reverse")
    refuse_single_word_name(canonical_name)
    _enforce_record_scope(workspace_root, provenance=provenance,
                          source_ref=source_ref,
                          account_address=account_address,
                          holder=source_skill)
    if not skip_dedup:
        existing = find_existing_person(
            workspace_root,
            name=canonical_name,
            email=email,
            aliases=aliases,
        )
        if existing:
            raise DuplicatePersonError(existing["id"], existing.get("canonical_name"))

    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    # S0-P1: mint above the mark, and store the new id as the mark in the same write.
    mark = _person_mark(workspace_root, data)

    record: dict[str, Any] = {
        "id": _next_person_id(people, mark),
        "canonical_name": canonical_name.strip(),
        "first_seen": first_seen or _today_iso(),
    }
    if aliases:          record["aliases"] = list(aliases)
    if role:             record["role"] = role
    if primary_org_id:   record["primary_org_id"] = primary_org_id
    if affiliation_ids:  record["affiliation_ids"] = list(affiliation_ids)
    if email:            record["email"] = email
    if project_ids:      record["project_ids"] = list(project_ids)
    if needs_enrichment: record["needs_enrichment"] = True
    if last_interaction: record["last_interaction"] = last_interaction
    if notes:            record["notes"] = notes
    if source_identifiers: record["source_identifiers"] = list(source_identifiers)

    _validate_person(record)

    people.append(record)
    _store_mark(data, int(PERSON_ID_RE.match(record["id"]).group(1)))
    saved_from = _save_entities(workspace_root, data, source_skill)
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        _log_event(workspace_root, "person_created", record, source_skill,
                   extra={"brain_batch_id": brain_batch_id,
                          "brain_change_class": brain_change_class})
    return record


def auto_add_person(
    workspace_root: str | Path,
    *,
    canonical_name: str,
    email: str | None = None,
    email_provenance: dict | str | None = None,
    source_skill: str = "people_writer",
    source_identifiers: list[dict] | None = None,
    **create_kwargs,
) -> dict:
    """FS-11 (M ruling 2026-07-15) — auto-add a person from rich context, with
    two guardrails that make auto-creation safe:

      1. **Same-name dedup gate (runs BEFORE every auto-add).** If any existing
         person shares a name token with `canonical_name`
         (`list_same_name_people`), DO NOT auto-create — return
         `{"status": "needs_confirm", "matches": [...]}` so the surface asks
         "is this the same person?" instead of silently forking a duplicate.

      2. **Observed-provenance email capture (F-08 extended to capture).** An
         email is stored ONLY when it arrived with provenance — an OBSERVED
         source (the message / meeting the person surfaced from). A caller
         passing `email` WITHOUT `email_provenance` gets the person created
         WITHOUT the email and `email_dropped_no_provenance=True` in the result;
         a pattern-guessed / constructed address is NEVER written.

    On success returns `{"status": "added", "record": {...},
    "email_dropped_no_provenance": bool}`. Undo is ARCHIVE, not delete
    (`update_person(..., status="archived")`) — the R1 archive-never-delete
    reverser that `brain_undo` registers for person creation.

    ATTENDEE1 — `brain_batch_id` / `brain_change_class` ride through
    `create_kwargs` to `create_person`, which stamps them on the
    `person_created` event so that reverser can actually be REACHED. Pass both
    or neither; `create_person` raises on one alone. An auto rail that creates
    a record `undo` cannot find is not reversible, and reversibility is the
    predicate that licenses the auto tier at all.

    cr1#825: `source_identifiers` lands on the record: the source tool's id
    or the source's company, `[{"kind", "tool_id" | "company"}]`. This
    function holds no two-source guard, because the owner's own yes comes
    through it; the routes a model judges take `door_auto_add_person`.
    """
    matches = list_same_name_people(workspace_root, canonical_name)
    if matches:
        return {"status": "needs_confirm", "matches": matches, "record": None}

    email_dropped = False
    stored_email = email
    if email and not email_provenance:
        # F-08 at capture time: no observed source → don't store the address.
        stored_email = None
        email_dropped = True

    record = create_person(
        workspace_root,
        canonical_name=canonical_name,
        email=stored_email,
        source_skill=source_skill,
        source_identifiers=source_identifiers,
        # provenance/source_ref for the SCOPE wall are passed through if the
        # caller supplied them via create_kwargs; the email_provenance above is
        # the capture guard, a distinct concern.
        **create_kwargs,
    )
    return {"status": "added", "record": record,
            "email_dropped_no_provenance": email_dropped}


def update_person(
    workspace_root: str | Path,
    person_id: str,
    *,
    source_skill: str = "people_writer",
    provenance: dict | None = None,
    source_ref: str | None = None,
    account_address: str | None = None,
    suppress_lineage: bool = False,
    **fields: Any,
) -> dict:
    """Update fields on an existing person. Returns the updated record. Field
    names are validated against the schema; unknown keys raise ValueError with
    a remediation hint.

    `provenance` / `source_ref` / `account_address` are account-scope inputs
    (see create_person) — pass them when the update is derived from a connector
    read; an out-of-scope account raises AccountScopeError before the write.

    Lineage (SPEC HIST1 D2): when the applied update changed `role` or
    `primary_org_id` with both sides non-empty, a person_role_changed /
    person_org_changed event is appended alongside person_updated — the prior
    value is preserved as history instead of vanishing on overwrite. Bulk
    migrations / re-attribution sets pass `suppress_lineage=True` (a
    migration is not a career move — the backfill-churn gate).
    """
    workspace_root = Path(workspace_root)
    _enforce_record_scope(workspace_root, provenance=provenance,
                          source_ref=source_ref,
                          account_address=account_address,
                          holder=source_skill, person_id=person_id)
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")

    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")

    # PERSONID1 (cr1#246): a person's id is immutable after creation. The raw
    # writer took `id` as an ordinary field and overwrote it, so any caller on
    # a legacy seat or a repair script could silently renumber a person and
    # orphan every event, alias and commitment pointing at the old id; only
    # the door wrapper refused it. The refusal now lives in the writer itself.
    if "id" in fields:
        raise ImmutablePersonIdError(person_id, fields.get("id"))

    extras = set(fields) - ALLOWED_PERSON_FIELDS
    if extras:
        msgs = []
        for k in sorted(extras):
            if k in FORBIDDEN_PERSON_FIELDS:
                msgs.append(f"  - {k!r} → use {FORBIDDEN_PERSON_FIELDS[k]!r}")
            else:
                msgs.append(f"  - {k!r} (not in schema)")
        raise ValueError("update_person rejected unknown fields:\n" + "\n".join(msgs))

    before = dict(target)
    nullable = {"primary_org_id", "email", "last_interaction", "notes",
                "communication_style", "reports_to_id", "org_id"}
    for k, v in fields.items():
        if v is None and k not in nullable:
            target.pop(k, None)
        else:
            target[k] = v

    _validate_person(target)
    saved_from = _save_entities(workspace_root, data, source_skill)
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        _log_event(workspace_root, "person_updated", target, source_skill, before=before)
    if not suppress_lineage:
        _emit_lineage_events(workspace_root, before, target, source_skill)
    return target



# SWITCH2 5.3 (M's ruling 12) — THE PERSON RENAME, IN THE PRODUCT.
#
# There was no writer for this. The only `rename` in this file is
# `LEGACY_KEY_RENAMES`, which renames legacy FIELD keys, so a mis-named
# person record — a real one, carried on the repair list since 2026-09-13 —
# could only be fixed by an operator editing `entities.json` by hand. An act
# a customer can describe in one sentence and the product cannot do is an act
# that happens outside the record, with no receipt and no way back.
#
# THE SHAPE. Same three writes every sibling makes: validate, save through
# the locked writer, append ONE event. The event is gated
# (`event_gate.append_event`, strict enum) and carries a `brain_batch_id`
# plus `brain_change_class`, and the reverser for that class is registered in
# `brain_undo.REVERSERS` in the SAME commit — the step-10 mandate. A class
# that can write and cannot be undone does not ship.
#
# THE OLD NAME IS KEPT, NEVER REPLACED. A rename is not a correction of
# history: mail, meetings and notes on file still carry the old spelling, and
# `find_existing_person`'s alias tier and `identity_reconcile` both read the
# record's `aliases`. So the previous canonical name is APPENDED there (and
# stays out of it when the record already carries it), which is also what
# `get_person_display_names` reads. The rename changes what the product CALLS
# someone; it never makes what they used to be called unfindable.
RENAME_BATCH_PREFIX = "prn_"
RENAME_CHANGE_CLASS = "person_renamed"


class PersonNameCollisionError(ValueError):
    """Raised when a rename would put one name on two people.

    SWITCH2 5.3, fix round 1 (review F-3, coordinator ruling 3). A rename
    onto a name - or onto a spelling - that a DIFFERENT record already
    carries is refused, with one honest sentence and no write.

    IT IS A REFUSAL, NEVER A MERGE. Folding two records into one is
    `merging duplicate people`'s act: it has its own switch, its own
    evidence and its own way back. Accepting the rename here would mint
    exactly the ambiguity `identity_reconcile.apply_alias_collisions` exists
    to take back - two records answering to one name, with the product's own
    writer as the author of the knot.

    A ValueError subclass, so a caller already guarding `rename_person`
    against the empty name keeps catching this too.

    Attributes: `person_id` (the record being renamed), `other_id` (the
    record already holding the name), `name`, `matched_on` ("name" or
    "alias"), and `line` - the one sentence a surface says. The line offers
    nothing: no pick-one, no "say the word and I'll merge them".
    """

    def __init__(self, person_id: str, other_id: str, name: str, *,
                 matched_on: str = "name", on_file: str = ""):
        self.person_id = person_id
        self.other_id = other_id
        self.name = name
        self.matched_on = matched_on
        # The sentence names the spelling as it is ON FILE, not the casing
        # the asker happened to type - what the customer needs to see is the
        # record that is already there.
        self.on_file = on_file or name
        if matched_on == "alias":
            self.line = (f"{self.on_file} is already a spelling on file for "
                         f"someone else, so I left this person's name as it "
                         f"was.")
        else:
            self.line = (f"Someone else on file is already called "
                         f"{self.on_file}, so I left this person's name as "
                         f"it was.")
        super().__init__(
            f"rename refused: {name!r} is already on file for {other_id} "
            f"(matched on {matched_on}); renaming {person_id} onto it would "
            f"leave two records under one name")


class PersonRecordNeedsRepairError(ValueError):
    """Raised when a rename finds a value on the record it cannot read.

    cr1#1430. A rename is judged only on what it writes (the name and its
    spellings), so an older record missing `first_seen` is renamed. What is
    left is a value that is present and wrong, such as a first-seen day that
    is not a date: saving the record would carry it on, so nothing is
    written. A ValueError subclass, so a caller already catching the
    writer's ValueError keeps catching this. `line` is the one sentence a
    surface says: why, and the next step.
    """

    def __init__(self, person_id: str, name: str, reason: str):
        self.person_id = person_id
        self.name = name or person_id
        self.reason = reason
        self.line = (f"{self.name}'s record on file holds a value that does "
                     f"not read right, so the name was left as it was. Say "
                     f"\"report this\" in a chat so the record can be "
                     f"repaired, then rename again.")
        super().__init__(f"rename refused: {person_id} needs a repair "
                         f"first ({reason})")


def _other_record_holding_name(people: list, person_id: str,
                               name: str) -> tuple:
    """The OTHER record already answering to `name`, how it matches, and the
    spelling as it stands on file.

    Returns `(record, "name"|"alias", on_file)`, or `(None, "", "")`. Matching
    is
    case-insensitive and ignores surrounding space, because that is how
    `find_existing_person` matches - a refusal a different capital walks
    around is not a refusal.

    ARCHIVED RECORDS COUNT. `find_existing_person`'s Tier 1 walks every
    record regardless of status, so an archived record holding the name is
    still a second answer to it - the same reasoning `_reverse_person_split`
    gives for clearing the shared address off an archived record.
    """
    want = str(name or "").strip().casefold()
    if not want:
        return None, "", ""
    for p in people:
        if p.get("id") == person_id:
            continue
        cn = str(p.get("canonical_name") or "").strip()
        if cn.casefold() == want:
            return p, "name", cn
        for a in (p.get("aliases") or []):
            spelling = str(a or "").strip()
            if spelling.casefold() == want:
                return p, "alias", spelling
    return None, "", ""


def _apply_rename(
    workspace_root: str | Path,
    person_id: str,
    *,
    canonical_name: str,
    reason: str = "",
    source_skill: str = "people_writer",
    brain_batch_id: str | None = None,
    now_iso: str | None = None,
    stamp_batch: bool = True,
    keep_previous_name: bool = True,
    drop_aliases=(),
    reversal_of: int | float | None = None,
) -> dict:
    """The rename, once. `rename_person` is the public door; the `undo`
    reverser is the other caller, and it comes in with the last three
    arguments flipped.

    `stamp_batch=False` writes the SAME `person_renamed` row WITHOUT
    `brain_batch_id` / `brain_change_class` - fix round 1, review F-1,
    coordinator ruling 1. Those two keys are exactly what makes a row an
    undoable batch: `brain_undo.recent_auto_batches` lists a row only when it
    carries both, and `_changes_for_brain_batch` only reverses rows carrying
    a class. A reversal that stamped them would head a NEW batch, so the
    bare-undo listing would GROW by one after an undo, and a second bare
    `undo` would redo the rename. Every other registered reverser in
    `brain_undo` writes its put-back this way (`_reverse_person_alias_dropped`
    goes through `add_person_alias`, whose `person_updated` row carries
    neither key); this is that same shape, reached through the rename's own
    writer so the two paths cannot drift.

    `keep_previous_name=False` skips appending the name being replaced to
    `aliases`, and `drop_aliases` removes named spellings from the list. The
    reverser passes both, so the put-back subtracts exactly the alias the
    rename added and adds nothing of its own - fix round 1, review F-2.

    `reversal_of` is the seq of the rename row this write PUTS BACK, and it
    is what tells the two apart on the ledger (fix round 2, review N-5).
    Without it a reversal and a rename are the same row shape, and the first
    surface built on this class would narrate every undone rename as two
    renames. It is written into `data`, not onto the event's top-level
    `supersedes_seq`: a supersede says the earlier row is no longer true and
    is folded away by the readers that honour it, while an undo is ADDITIVE
    - the rename really happened, and the put-back is a second fact beside
    it, not a correction of the first. `deal_won_reversed`'s `won_seq` and
    the thread reclassification's `supersedes_seq` are the same
    name-the-seq-you-answer shape; neither is a generic field this could
    reuse, so the key says what it is.
    """
    workspace_root = Path(workspace_root)
    new_name = str(canonical_name or "").strip()
    if not new_name:
        raise ValueError(
            "rename_person needs a canonical_name - a rename to an empty "
            "name would remove the person from every surface that looks "
            "them up by name")
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")

    # F-3 - the name is somebody else's. Refused BEFORE any write, so the
    # record on disk is untouched and the caller has one sentence to say.
    other, matched_on, on_file = _other_record_holding_name(
        people, person_id, new_name)
    if other is not None:
        raise PersonNameCollisionError(person_id, other.get("id") or "?",
                                       new_name, matched_on=matched_on,
                                       on_file=on_file)

    before = dict(target)
    previous_name = str(target.get("canonical_name") or "").strip()
    aliases = list(target.get("aliases") or [])
    drop = tuple(drop_aliases)
    dropped = [a for a in aliases if a in drop]
    if dropped:
        aliases = [a for a in aliases if a not in drop]
    # Nothing to do, so nothing is written - the idempotence every switch and
    # door in this tree has. `drop_aliases` names spellings that may already
    # be gone (a second `undo` of the same rename), so the question is what is
    # actually DROPPABLE, never what the caller asked to drop.
    if previous_name == new_name and not dropped:
        return {"status": "unchanged", "person_id": person_id,
                "canonical_name": new_name, "previous_name": previous_name,
                "aliases_added": [], "aliases_dropped": [],
                "batch_id": None, "record": target}

    added: list[str] = []
    if keep_previous_name and previous_name and previous_name not in aliases:
        aliases.append(previous_name)
        added.append(previous_name)
    target["canonical_name"] = new_name
    if aliases or "aliases" in target:
        target["aliases"] = aliases

    # cr1#1430: a rename writes the name and its spellings and nothing else,
    # so it is judged on those, as an alias write is (cr1#824). An older
    # record (no `first_seen`, a legacy `first_seen_at` / `first_contact`, a
    # retired key) is renamed and every other field is left as it was: no
    # date is backfilled and no key is renamed or dropped. A value that is
    # present and wrong still refuses, before any write, in plain words.
    try:
        _validate_for_alias(target, list(target.get("aliases") or []))
    except ValueError as exc:
        raise PersonRecordNeedsRepairError(person_id, previous_name,
                                           str(exc)) from None
    saved_from = _save_entities(workspace_root, data, source_skill)

    batch_id = None
    event_data = {
        "person_id": person_id,
        "canonical_name": new_name,
        "previous_name": previous_name,
        # What `undo` puts back, byte for byte. The reverser restores
        # BOTH - a rename that added an alias and an undo that left it
        # behind is a reversal that is only mostly true.
        "previous_aliases": list(before.get("aliases") or []),
        "aliases_added": added,
        "aliases_dropped": dropped,
        "reason": str(reason or "").strip()[:200],
    }
    if reversal_of is not None:
        event_data["reversal_of"] = reversal_of
    if stamp_batch:
        batch_id = brain_batch_id or _rename_batch_id(now_iso, workspace_root)
        event_data["brain_batch_id"] = batch_id
        event_data["brain_change_class"] = RENAME_CHANGE_CLASS
    event = {
        "type": RENAME_CHANGE_CLASS,
        "source_skill": source_skill,
        "data": event_data,
    }
    from event_gate import append_event
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        append_event(_events_path(workspace_root), [event], holder=source_skill)
    return {"status": "renamed", "person_id": person_id,
            "canonical_name": new_name, "previous_name": previous_name,
            "aliases_added": added, "aliases_dropped": dropped,
            "batch_id": batch_id, "record": target}


def rename_person(
    workspace_root: str | Path,
    person_id: str,
    *,
    canonical_name: str,
    reason: str = "",
    source_skill: str = "people_writer",
    brain_batch_id: str | None = None,
    now_iso: str | None = None,
) -> dict:
    """Give a person on file a different canonical name. Returns a receipt.

    `canonical_name` is what they are called from now on; the name they were
    called before is appended to `aliases` so every past record still
    resolves to them. `reason` is the customer's own words for why, carried
    on the event and never composed here.

    Returns `{status, person_id, canonical_name, previous_name, aliases_added,
    aliases_dropped, batch_id, record}`. `status` is `"renamed"`, or
    `"unchanged"` when the record already carries that name - in which case
    nothing is written and `batch_id` is None (the idempotence every switch
    and door in this tree has: saying it twice is not two acts).

    Raises `KeyError` when no person has that id, `ValueError` on an empty
    name - a rename to nothing is a delete wearing a rename's clothes - and
    `PersonNameCollisionError` (a ValueError) when the name, or a spelling of
    it, is already on file for somebody ELSE: refused with one sentence and
    no write, because merging two people is `merging duplicate people`'s act
    and not this one's. `PersonRecordNeedsRepairError` (a ValueError) when
    the record holds a value that is present and wrong (cr1#1430); an older
    record merely missing `first_seen` is renamed and otherwise left as is.
    """
    return _apply_rename(workspace_root, person_id,
                         canonical_name=canonical_name, reason=reason,
                         source_skill=source_skill,
                         brain_batch_id=brain_batch_id, now_iso=now_iso,
                         stamp_batch=True, keep_previous_name=True)


def _rename_batch_id(now_iso: str | None = None,
                     workspace_root=None) -> str:
    """The rename's batch id. CLOCK1: the fallback instant comes from
    `_clock_now`, the module's corroborated clock, never from a raw machine
    read — an unsynced box must not stamp its own wrong reading into a batch
    id that a receipt and an `undo` both key on."""
    import secrets
    stamp = None
    if now_iso:
        try:
            s = str(now_iso).replace("Z", "+00:00")
            stamp = datetime.datetime.fromisoformat(s).strftime(
                "%Y%m%dT%H%M%SZ")
        except (ValueError, TypeError):
            stamp = None
    if stamp is None:
        stamp = _clock_now(workspace_root).strftime("%Y%m%dT%H%M%SZ")
    return f"{RENAME_BATCH_PREFIX}{stamp}-{secrets.token_hex(4)}"

def _aliases_path(workspace_root: Path) -> Path:
    return Path(workspace_root) / "_hq" / "data" / "aliases.json"


class AliasIsAnotherPersonsName(ValueError):
    """Raised when an alias is another record's own name (cr1#768).

    An alias is a permanent shortcut: `entity_resolve` reads it first, so one
    saved under somebody else's full name sends that person's mentions to the
    wrong record while `find_existing_person` keeps answering the right one.
    `add_person_alias` raises this unless the caller declares why it may
    write: `restoring=True` or `confirmed=True`.

    A ValueError subclass, so every caller that already treats the adder's
    "already maps elsewhere" refusal as a human decision treats this the same
    way. Attributes: `person_id`, `other_id` (the record called that), `alias`.
    """

    def __init__(self, person_id: str, other_id: str, alias: str):
        self.person_id = person_id
        self.other_id = other_id
        self.alias = alias
        super().__init__(
            f"alias {alias!r} is the name of {other_id}, so it was not saved "
            f"on {person_id}. Surface it for a human decision.")


def another_record_named(workspace_root: str | Path, person_id: str,
                         name: str) -> dict | None:
    """The OTHER record that answers to `name`, or None.

    An own canonical name comes first. None when `person_id` is itself called
    that: two people the owner confirmed as separate can share a name, and
    each of them answering to it is not one taking the other's.

    Then another record's `aliases` (cr1#824), because a rename leaves the old
    name there and not on the map, so the adder's own "already maps elsewhere"
    rule never sees it and a second record could take it. None when
    `person_id` holds that spelling too: a nickname two people already share
    is not news. Archived records count, for the reason
    `_other_record_holding_name` gives.
    """
    want = _normalize_name(name or "")
    if not want:
        return None
    people = entities_collection(_load_entities(Path(workspace_root)), "people")
    others = []
    for p in people:
        if _normalize_name(str(p.get("canonical_name") or "")) != want:
            continue
        if p.get("id") == person_id:
            return None
        others.append(p)
    if others:
        return others[0]
    holders = [p for p in people if want in {
        _normalize_name(str(a)) for a in p.get("aliases") or []}]
    if any(p.get("id") == person_id for p in holders):
        return None
    return holders[0] if holders else None


def _validate_for_alias(record: dict, aliases: list) -> None:
    """`_validate_person` for a write that changes only `aliases`. A record
    older than the schema (no `first_seen`, a key since retired) takes a
    spelling as it did by hand (cr1#824). A value that is present and wrong
    still fails, and so does the same record on any field write through
    `update_person`."""
    if not all(isinstance(a, str) for a in aliases):
        raise ValueError(f"aliases must be strings, got: {aliases!r}")
    checked = {k: v for k, v in record.items() if k in ALLOWED_PERSON_FIELDS}
    checked.setdefault("first_seen", "1970-01-01")
    _validate_person(dict(checked, aliases=aliases))


def _write_record_aliases(workspace_root: Path, person_id: str, aliases: list,
                          source_skill: str) -> None:
    """Save one record's `aliases` and log `person_updated`. Callers ask
    `_validate_for_alias` before their first write. The account wall runs here
    as it does in `update_person`."""
    _enforce_record_scope(workspace_root, holder=source_skill, person_id=person_id)
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")
    before = dict(target)
    target["aliases"] = aliases
    saved_from = _save_entities(workspace_root, data, source_skill)
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        _log_event(workspace_root, "person_updated", target, source_skill, before=before)


def _record_holds(workspace_root: Path, person_id: str, alias_norm: str) -> bool:
    """Does the record on disk carry this spelling in `aliases` right now? The
    failure path's question: `_write_record_aliases` saves and then logs, so an
    exception does not say whether the record changed."""
    people = entities_collection(_load_entities(workspace_root), "people")
    record = next((p for p in people if p.get("id") == person_id), {})
    return any(_normalize_name(str(a)) == alias_norm
               for a in record.get("aliases") or [])


def _people_tier(doc: dict) -> list:
    mappings = doc["mappings"]
    return mappings if isinstance(mappings, list) else mappings["people"]


def add_person_alias(
    workspace_root: str | Path,
    person_id: str,
    alias: str,
    *,
    source_skill: str = "people_writer",
    restoring: bool = False,
    confirmed: bool = False,
) -> dict:
    """THE Same-as writer (v4.6.1 W4b): a raw name spelling is an existing
    person — save it as a permanent resolution improvement so every future
    capture of this spelling resolves to them.

    Two writes, both canonical resolution surfaces (entity_resolve Tier 1a
    reads aliases.json mappings; Tier 1b reads the person record's aliases):
      1. aliases.json — append {"raw": alias, "canonical_id": person_id} to
         mappings.people (canonical dict-of-lists shape; a legacy flat-list
         mappings array is appended to in place — reader-back-compat, never
         a shape rewrite). Locked atomic write.
      2. entities.json — union the spelling into the person record's
         `aliases` array via `_write_record_aliases` (locked, logged as
         person_updated). If this write fails and the record did not change,
         the map row comes back out and the failure raises as it came.

    Idempotent: an alias already mapped to this person returns
    {"status": "exists"} and writes nothing. An alias mapped to a DIFFERENT
    person raises ValueError — a raw spelling must never silently re-point
    (surface it for a human decision instead). KeyError when person_id
    doesn't exist (from update_person's lookup).

    A spelling that is another record's own name raises
    `AliasIsAnotherPersonsName` (cr1#768), unless the caller declares why it
    may write: `restoring=True` for the `undo` put-back of an alias that stood
    on this record, `confirmed=True` for an owner's Same as. A caller that
    forgets gets the error, which is the safe side: a question stays open and
    no identity moves. The record's own name is never a refusal, because two
    people the owner confirmed as separate can share one. A spelling this
    person already holds returns `exists` and writes nothing, unless it is
    another record's own name, which is refused like any other.

    Skill text reaches this through `add_person_aliases` or the door's
    `add_aliases`, never by hand (cr1#824, pinned by G73).

    Every check runs before the first write, so a refusal leaves both surfaces
    as they were.
    """
    alias = (alias or "").strip()
    if not alias:
        raise ValueError("add_person_alias needs a non-empty alias spelling")
    workspace_root = Path(workspace_root)
    alias_norm = _normalize_name(alias)

    # Person record must exist (and we need its current aliases + name).
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")
    # cr1#1577: an import's spelling for a person off limits or personal is
    # refused here, before the map is touched (the record wall asks again).
    _enforce_record_scope(workspace_root, holder=source_skill, person_id=person_id)

    # --- aliases.json mapping ------------------------------------------------
    apath = _aliases_path(workspace_root)
    if apath.exists():
        try:
            aliases_doc = json.loads(apath.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            # Unreadable aliases.json is a workspace-corruption condition —
            # never overwrite it with a fresh doc from here (cleanup's
            # backup-restore owns that). Fail loud instead.
            raise ValueError(
                f"aliases.json at {apath} is unreadable — refusing to "
                "overwrite it; restore it (cleanup keeps backups) and retry"
            )
    else:
        aliases_doc = {"mappings": {"people": [], "projects": [], "orgs": []}}

    mappings = aliases_doc.setdefault("mappings", {})
    if isinstance(mappings, list):
        tier = mappings                      # legacy flat-list shape
    else:
        tier = mappings.setdefault("people", [])

    mapping_written = False
    existing = next(
        (m for m in tier
         if isinstance(m, dict) and isinstance(m.get("raw"), str)
         and _normalize_name(m["raw"]) == alias_norm),
        None,
    )
    known = {_normalize_name(n) for n in get_person_display_names(target)}
    if not (restoring or confirmed):
        other = another_record_named(workspace_root, person_id, alias)
        if other is not None:
            raise AliasIsAnotherPersonsName(person_id, other.get("id"), alias)
    if existing is not None:
        if existing.get("canonical_id") != person_id:
            raise ValueError(
                f"alias {alias!r} already maps to {existing.get('canonical_id')!r} "
                f"— refusing to silently re-point it to {person_id!r}. "
                "Surface the conflict for a human decision."
            )

    # The record write comes second. Ask its question now, or a record that
    # fails leaves the map pointing at it.
    new_aliases = None
    if alias_norm not in known:
        new_aliases = list(target.get("aliases") or []) + [alias]
        _validate_for_alias(target, new_aliases)

    if existing is None:
        tier.append({"raw": alias, "canonical_id": person_id})
        atomic_write_json_locked(apath, aliases_doc, holder=source_skill)
        mapping_written = True

    # --- person record aliases union ------------------------------------------
    record_written = False
    if new_aliases is not None:
        try:
            _write_record_aliases(workspace_root, person_id, new_aliases,
                                  source_skill)
        except Exception as exc:
            exc.alias_saved = _record_holds(workspace_root, person_id, alias_norm)
            if mapping_written and not exc.alias_saved:
                doc = json.loads(apath.read_text(encoding="utf-8"))
                _people_tier(doc).remove(
                    {"raw": alias, "canonical_id": person_id})
                atomic_write_json_locked(apath, doc, holder=source_skill)
            raise
        record_written = True

    status = "added" if (mapping_written or record_written) else "exists"
    return {
        "status": status,
        "person_id": person_id,
        "alias": alias,
        "mapping_written": mapping_written,
        "record_written": record_written,
    }


#: A `person_link` answer that ends the question for good. A yes closes it as
#: surely as a no: nothing is saved either way, so asking again asks nothing.
_ALIAS_QUESTION_ANSWERED = ("applied", "edited", "declined", "superseded")


def _held_fingerprint(alias: str, person_id) -> str:
    return f"person_link:held:{_normalize_name(alias)}:{person_id}"


def held_question_answer(workspace_root, alias: str, person_id) -> str | None:
    """The owner's latest answer on this pair's held row: "yes", "no", or None
    when it is unanswered, or no such row exists (cr1#824). Reads, never
    writes. A ledger that cannot be read answers None, so the question stands."""
    if not person_id:
        return None
    from proposal_ledger import load_rows

    fingerprint = _held_fingerprint(alias, person_id)
    actions = [r.get("user_action") for r in load_rows(workspace_root, "identity-reconcile")
               if r.get("fingerprint") == fingerprint
               and r.get("user_action") in _ALIAS_QUESTION_ANSWERED]
    if not actions:
        return None
    return "yes" if actions[-1] in ("applied", "edited") else "no"


def _ask_about_name_on_file(workspace_root, person_id: str, alias: str,
                            evidence: str, source_skill: str) -> bool:
    """The one question a refused alias raises (cr1#824): a `person_link` row
    with its own fingerprint. It holds no sighting, so it must not sit on the
    one `identity_reconcile` uses for the same pair (cr1#768): a mention would
    then get `duplicate_open`, a yes here would leave it to be asked again and
    a no would cool it down with nothing asked. The two meet by reading each
    other's answer: an open or answered reconcile row means no new ask here,
    and `held_question_answer` closes a mention this row already answered.

    The spelling is taken, so a yes links nobody and the row says so. It
    carries no `person_id`, which keeps it off the Hub's in-place accept,
    whose answer is "Linked."; no person and no cluster is how apply-choices'
    `person_link` handler tells it apart. `held_for_id` on the event names the
    record the alias was going to.

    True when a new row opened; False when one is open, the owner has answered
    it, or it could not be written. No alias is written either way."""
    try:
        from brain_proposals import load_open_proposals, propose
        from proposal_ledger import load_rows

        detector = "identity-reconcile"
        fingerprint = _held_fingerprint(alias, person_id)
        same_pair = {fingerprint,
                     f"person_link:{_normalize_name(alias)}:{person_id}"}
        if any(r.get("fingerprint") in same_pair
               and r.get("user_action") in _ALIAS_QUESTION_ANSWERED
               for r in load_rows(workspace_root, detector)):
            return False
        if any(r.get("fingerprint") in same_pair
               for r in load_open_proposals(workspace_root)):
            return False
        people = entities_collection(_load_entities(Path(workspace_root)), "people")
        record = next((p for p in people if p.get("id") == person_id), {})
        name = record.get("canonical_name") or "an existing record"
        source = f" (from: {evidence})" if evidence else ""
        res = propose(
            workspace_root, kind="person_link", fingerprint=fingerprint,
            evidence=evidence or source_skill,
            action_tuples=[{"action": "confirm proposal"},
                           {"action": "dismiss proposal"},
                           {"action": "snooze proposal 7d"}],
            tier="confirm", detector=detector,
            render_line=(
                f"'{alias}' came up as another name for {name}{source}. "
                f"{alias} is a different person on file, so nothing was saved "
                "and the name stays with their record. Yes closes this. If "
                "they are one person, ask to merge the two records."),
            extra={"title": alias, "alias_name": alias, "matched_name": name,
                   "cluster_seqs": [], "cluster_fingerprints": [],
                   "held_name": True, "held_for_id": person_id})
        return res.get("status") == "proposed"
    except Exception:
        return False


def add_person_aliases(
    workspace_root: str | Path,
    rows: list[dict],
    *,
    source_skill: str = "people_writer",
    evidence: str = "",
) -> dict:
    """Many spellings, one call: `add_person_alias` per row (cr1#824). The
    whole-scan form for onboarding and ingest, and what the door's
    `add_aliases` runs, so every route meets the same refusal.

    `rows` are `{"person_id", "alias"}`, with an optional `evidence` that
    beats the call's. It declares nothing: neither `confirmed` nor `restoring`
    is reachable from here, because a list nobody answered is not an answer.

    A row that cannot be saved stops only itself, whatever stopped it: a bad
    row, a write that failed, a lock. Only the account wall stops the call,
    because it answers for the seat and not the row. Returns `{added, exists,
    held}`, each a list of `{person_id, alias}`. A `held` row carries `reason`:
    `name_on_file` (another record's own name; `other_id` is that record, and
    `asked` says a new question opened) or `conflict` (anything else; `detail`
    says what). Nothing is written for a held row. A row saved on both
    surfaces whose log then failed is `added`, with the error as `log_error`."""
    out: dict = {"added": [], "exists": [], "held": []}
    scope_error = _account_scope_error()
    for row in rows:
        is_row = isinstance(row, dict)
        person_id = row.get("person_id") if is_row else None
        alias = row.get("alias") if is_row else None
        entry = {"person_id": person_id, "alias": alias}
        try:
            if not (isinstance(person_id, str) and isinstance(alias, str)):
                raise ValueError(f"not a person_id and alias row: {row!r}")
            res = add_person_alias(workspace_root, person_id, alias,
                                   source_skill=source_skill)
        except AliasIsAnotherPersonsName as exc:
            asked = _ask_about_name_on_file(
                workspace_root, person_id, alias,
                row.get("evidence") or evidence, source_skill)
            out["held"].append(dict(entry, reason="name_on_file",
                                    other_id=exc.other_id, asked=asked))
        except scope_error:
            raise
        except Exception as exc:
            if getattr(exc, "alias_saved", False):
                out["added"].append(dict(entry, log_error=str(exc)))
            else:
                out["held"].append(dict(entry, reason="conflict", detail=str(exc)))
        else:
            out["added" if res["status"] == "added" else "exists"].append(entry)
    return out


def _put_alias_rows_back(apath: Path, removed: list, source_skill: str) -> None:
    """Undo a map removal: `removed` is `(index, row)` in file order. Re-read
    first, so a write that landed since the removal survives this one."""
    doc = json.loads(apath.read_text(encoding="utf-8"))
    tier = _people_tier(doc)
    for index, row in removed:
        tier.insert(index, row)
    atomic_write_json_locked(apath, doc, holder=source_skill)


def repoint_alias_rows(workspace_root: str | Path, from_id: str, to_id: str, *,
                       source_skill: str = "people_writer") -> dict:
    """S0-P1 (decision 158x item 7): move `aliases.json`'s person rows off a
    merged-away id onto the record it was merged into.

    The rows are the people tier of the schema's tiered map, or the legacy flat
    list (`alias_index`'s shapes: the spelling under `raw` or `alias`, the id
    under `canonical_id`, `entity_id` or `target_id`, re-pointed under the same
    key). A row naming `from_id` becomes `to_id`'s; when `to_id` already has a
    row for that spelling, `from_id`'s is dropped instead. A third person's row
    is never touched. A map with no people tier has nothing to move
    (decision 158ap S3). Idempotent: nothing naming `from_id` writes nothing.
    An unreadable map raises, and is never replaced with a fresh one.
    Answers `{"moved": n, "dropped": n}`."""
    if not from_id or not to_id or from_id == to_id:
        return {"moved": 0, "dropped": 0}
    apath = _aliases_path(Path(workspace_root))
    if not apath.exists():
        return {"moved": 0, "dropped": 0}
    try:
        doc = json.loads(apath.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        raise ValueError(
            f"aliases.json at {apath} is unreadable; refusing to overwrite it") from exc
    mappings = doc.get("mappings") if isinstance(doc, dict) else None
    if isinstance(mappings, list):
        tier = mappings
    elif isinstance(mappings, dict) and isinstance(mappings.get("people"), list):
        tier = mappings["people"]
    else:
        return {"moved": 0, "dropped": 0}

    def _id_key(m):
        return next((k for k in ("canonical_id", "entity_id", "target_id") if k in m), None)

    def _spelling(m):
        v = next((m[k] for k in ("raw", "alias") if isinstance(m.get(k), str)), None)
        return _normalize_name(v) if v is not None else None

    held = {_spelling(m) for m in tier if isinstance(m, dict) and _id_key(m)
            and m.get(_id_key(m)) == to_id and _spelling(m) is not None}
    moved = dropped = 0
    out = []
    for m in tier:
        k = _id_key(m) if isinstance(m, dict) else None
        if k and m.get(k) == from_id:
            norm = _spelling(m)
            if norm is not None and norm in held:
                dropped += 1
                continue
            m = dict(m, **{k: to_id})
            if norm is not None:
                held.add(norm)
            moved += 1
        out.append(m)
    if moved or dropped:
        tier[:] = out
        atomic_write_json_locked(apath, doc, holder=source_skill)
    return {"moved": moved, "dropped": dropped}


def remove_person_alias(
    workspace_root: str | Path,
    person_id: str,
    alias: str,
    *,
    source_skill: str = "people_writer",
) -> dict:
    """The exact inverse of `add_person_alias` (IDENT1).

    `add_person_alias` shipped with NO removal path, and that absence was
    load-bearing in the wrong direction: two separate auto rails
    (`attendee_evidence`, `contact_capture`) deliberately write no alias at
    all, purely so their reversers stay complete — "an undo that leaves
    residue is not a reversal". The cost of that omission is now visible on
    a live book: a nickname saved against one record, later found to be
    another person's name too, could not be taken back by any code path,
    so the collision had to be repaired by hand — which is exactly the kind
    of hand repair SPEC_FLOW1 forbids.

    Two writes, mirroring the two the adder makes:
      1. aliases.json — drop the `mappings.people` entry whose `raw`
         normalizes to this spelling AND whose `canonical_id` is this
         person. An entry pointing at a DIFFERENT person is left alone and
         reported (`status: "other_owner"`) — never silently re-pointed or
         deleted, the same asymmetry the adder enforces.
      2. entities.json — drop the spelling from the record's `aliases`
         array via `update_person`.

    Idempotent: nothing on file returns {"status": "absent"} and writes
    nothing. The person's CANONICAL name is never removable through here —
    a record must always have a name to be called by, and removing it would
    be a rename wearing an alias's clothes.

    The two surfaces end up agreeing when the second write fails (cr1#824).
    A record that will not validate is refused before the first write. A
    later failure raises as it came, and the map entry goes back unless the
    record had already changed: the write saves and then logs, so a failed log
    leaves the record without the alias and the map must stay without it too."""
    alias = (alias or "").strip()
    if not alias:
        raise ValueError("remove_person_alias needs a non-empty alias spelling")
    workspace_root = Path(workspace_root)
    alias_norm = _normalize_name(alias)

    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")
    if _normalize_name(target.get("canonical_name") or "") == alias_norm:
        raise ValueError(
            f"{alias!r} is {person_id}'s canonical name, not an alias — "
            "removing it would leave a record with nothing to call it by; "
            "rename through update_person if that is what you mean")

    current = list(target.get("aliases") or [])
    pruned = [a for a in current if _normalize_name(str(a)) != alias_norm]
    if len(pruned) != len(current):
        _validate_for_alias(target, pruned)

    apath = _aliases_path(workspace_root)
    mapping_removed = False
    removed_rows: list = []
    other_owner = None
    if apath.exists():
        try:
            aliases_doc = json.loads(apath.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            raise ValueError(
                f"aliases.json at {apath} is unreadable — refusing to "
                "overwrite it; restore it (cleanup keeps backups) and retry"
            )
        mappings = aliases_doc.get("mappings")
        tier = mappings if isinstance(mappings, list) else (
            (mappings or {}).get("people") if isinstance(mappings, dict) else None)
        if isinstance(tier, list):
            keep = []
            for index, m in enumerate(tier):
                if (isinstance(m, dict) and isinstance(m.get("raw"), str)
                        and _normalize_name(m["raw"]) == alias_norm):
                    if m.get("canonical_id") == person_id:
                        mapping_removed = True
                        removed_rows.append((index, m))
                        continue
                    other_owner = m.get("canonical_id")
                keep.append(m)
            if mapping_removed:
                if isinstance(mappings, list):
                    aliases_doc["mappings"] = keep
                else:
                    aliases_doc["mappings"]["people"] = keep
                atomic_write_json_locked(apath, aliases_doc, holder=source_skill)

    record_written = False
    if len(pruned) != len(current):
        try:
            _write_record_aliases(workspace_root, person_id, pruned, source_skill)
        except Exception:
            if removed_rows and _record_holds(workspace_root, person_id,
                                              alias_norm):
                _put_alias_rows_back(apath, removed_rows, source_skill)
            raise
        record_written = True

    if mapping_removed or record_written:
        status = "removed"
    elif other_owner:
        status = "other_owner"
    else:
        status = "absent"
    return {
        "status": status,
        "person_id": person_id,
        "alias": alias,
        "mapping_removed": mapping_removed,
        "record_written": record_written,
        "other_owner": other_owner,
    }


class PersonMergeRefused(ValueError):
    """S0-P1: a merge that cannot be made safely, refused before anything is
    written (a self-merge, an id not on file, a merged record that would not
    validate). `reason` is a short code; the message never names a person."""

    def __init__(self, reason: str, message: str):
        self.reason = reason
        super().__init__(message)


def _addr_key(value) -> str:
    """S0-P1 (seat 1's ask, decision 158x item 14): an address's dedupe key, the
    one the off-limits reader and P5's index use. A value `address_of` rejects
    keys on itself, stripped and lower-cased, so it is kept; two such values
    that differ only in case are kept once (the off-limits reader ignores them)."""
    v = str(value or "")
    try:
        from mail_rules import address_of
        k = address_of(v)
    except Exception:  # the import failing keeps more spellings: the safe side
        k = ""
    return k or v.strip().lower()


def _merged_addresses(keep: dict, dup: dict) -> list:
    out, seen = [], set()
    for rec in (keep, dup):
        vals = []
        if isinstance(rec.get("email"), str):
            vals.append(rec["email"])
        listed = rec.get("emails")
        if isinstance(listed, str):          # a lone string is one address, never its characters
            vals.append(listed)
        elif isinstance(listed, list):
            vals += [e for e in listed if isinstance(e, str)]
        for v in vals:
            if not v.strip():
                continue
            k = _addr_key(v)
            if k in seen:
                continue
            seen.add(k)
            out.append(v)
    return out


def _owner_before(data: dict):
    """(the owner's id, the rung that answered) from the pointer and flag rungs
    only, read through the seam (`primary_user.owner_rung`, the resolver's
    merged workspace block and people list; decision 158ap M2)."""
    from primary_user import owner_rung
    return owner_rung(data)


def merged_people(data: dict, *, keep_id: str, duplicate_id: str,
                  owner_before=None) -> tuple[list, dict, dict, dict]:
    """S0-P1: the merge, built in memory with nothing written. Answers
    `(people_after, kept_record, before_keep, before_dup)`. Raises
    PersonMergeRefused for a self-merge or an id not on file, and the schema's
    ValueError when the merged record would not validate. `merge_person_into`
    and `person_merge`'s checks both build through here.

    `owner_before` is the owner's id before the merge (default: read from
    `data`); `is_user` is carried only when the duplicate was the owner."""
    import copy

    if not keep_id or not duplicate_id or keep_id == duplicate_id:
        raise PersonMergeRefused(
            "self_merge", "a record cannot be merged into itself; nothing was written")
    people = copy.deepcopy(entities_collection(data, "people"))
    keep = next((p for p in people if p.get("id") == keep_id), None)
    dup = next((p for p in people if p.get("id") == duplicate_id), None)
    if keep is None:
        raise KeyError(f"keep_id not found: {keep_id!r}")
    if dup is None:
        raise KeyError(f"duplicate_id not found: {duplicate_id!r}")
    if owner_before is None:
        owner_before = _owner_before(data)[0]

    before_keep = copy.deepcopy(keep)
    before_dup = copy.deepcopy(dup)

    # Normalize legacy-shaped duplicate (e.g., person_064-style records with
    # display_name / current_org_id / last_seen) to canonical keys BEFORE
    # union logic runs — otherwise the strip-non-schema step at the end of
    # this function drops the duplicate's data instead of carrying it onto
    # the keeper.
    dup_normalized = _normalize_legacy_keys(dup)

    fill_if_missing = ("first_seen", "email", "role", "primary_org_id", "notes",
                       "communication_style", "reports_to_id")
    for f in fill_if_missing:
        if not keep.get(f) and dup_normalized.get(f):
            keep[f] = dup_normalized[f]
    # S0-P1: nobody reports to themselves (the fill copied a duplicate's
    # `reports_to_id = keep` onto the kept).
    if keep.get("reports_to_id") in (keep_id, duplicate_id):
        del keep["reports_to_id"]

    keep_li = keep.get("last_interaction")
    dup_li = dup_normalized.get("last_interaction")
    if keep_li and dup_li:
        keep["last_interaction"] = max(keep_li, dup_li)
    elif dup_li and not keep_li:
        keep["last_interaction"] = dup_li

    def _union(field: str) -> None:
        merged = list(dict.fromkeys(list(keep.get(field) or []) + list(dup_normalized.get(field) or [])))
        if merged:
            keep[field] = merged

    _union("aliases")
    _union("affiliation_ids")
    _union("project_ids")
    _union("nicknames")
    # S0-P1: every address of both records into `emails`, the kept's first, one
    # per address (the off-limits reader takes `email` and `emails`, so a hidden
    # duplicate's address keeps the kept hidden); the kept's `email` stays.
    addrs = _merged_addresses(keep, dup_normalized)
    if addrs and (addrs != _merged_addresses(keep, {}) or "emails" in keep):
        keep["emails"] = addrs
    # S0-P1: a personal tie wins; the owner flag only when the duplicate was the owner.
    if keep.get("tie") == "personal" or dup_normalized.get("tie") == "personal":
        keep["tie"] = "personal"
    elif not keep.get("tie") and dup_normalized.get("tie"):
        keep["tie"] = dup_normalized["tie"]
    from primary_user import carries_user_flag, set_user_flag
    if carries_user_flag(dup_normalized) and owner_before == duplicate_id:
        set_user_flag(keep)
    for f in ("cadence_override_days", "cadence_days"):
        if keep.get(f) is None and dup_normalized.get(f) is not None:
            keep[f] = dup_normalized[f]
    lt = [v for v in (keep.get("last_touched_at"), dup_normalized.get("last_touched_at")) if v]
    if lt:
        keep["last_touched_at"] = max(lt)
    # cr1#110 part 4: a merge carries every number over, once each.
    phones = list(keep.get("phones") or [])
    keys = {_phone_key(x) or x for x in phones if isinstance(x, str)}
    for x in dup_normalized.get("phones") or []:
        if isinstance(x, str) and (_phone_key(x) or x) not in keys:
            phones.append(x)
            keys.add(_phone_key(x) or x)
    if phones:
        keep["phones"] = phones
    # Train 2 part 3b: a fact the kept record lacks comes over from the other.
    for field in SETTABLE_PERSON_FIELDS:
        if not keep.get(field) and dup_normalized.get(field):
            carried = dup_normalized[field]
            if field == "introduced_by" and isinstance(carried, dict) and \
                    carried.get("person_id") in (keep_id, duplicate_id):
                continue  # nobody is their own introducer
            keep[field] = carried

    # S0-P1: the kept's connections, both records' edges, none to either record.
    conns, seen_c = [], set()
    for c in list(keep.get("connections") or []) + list(dup_normalized.get("connections") or []):
        if not isinstance(c, dict) or c.get("person_id") in (keep_id, duplicate_id):
            continue
        k = json.dumps(c, sort_keys=True, default=str)
        if k not in seen_c:
            seen_c.add(k)
            conns.append(c)
    if conns:
        keep["connections"] = conns
    else:
        keep.pop("connections", None)

    # Everyone else's pointers at the duplicate name the kept record now.
    for other in people:
        oid = other.get("id")
        if oid in (keep_id, duplicate_id):
            continue
        intro = other.get("introduced_by")
        if isinstance(intro, dict) and intro.get("person_id") == duplicate_id:
            intro["person_id"] = keep_id
            intro["name"] = keep.get("canonical_name") or intro.get("name")
        if other.get("reports_to_id") == duplicate_id:
            other["reports_to_id"] = keep_id
        if isinstance(other.get("connections"), list):
            out, seen_o = [], set()
            for c in other["connections"]:
                if isinstance(c, dict) and c.get("person_id") == duplicate_id:
                    c = dict(c, person_id=keep_id)
                k = json.dumps(c, sort_keys=True, default=str)
                if k in seen_o:
                    continue
                seen_o.add(k)
                out.append(c)
            other["connections"] = out
    intro = keep.get("introduced_by")
    if isinstance(intro, dict) and intro.get("person_id") in (keep_id, duplicate_id):
        del keep["introduced_by"]

    identifiers = list(keep.get("source_identifiers") or [])
    identifiers += [i for i in dup_normalized.get("source_identifiers") or []
                    if i not in identifiers]
    if identifiers:
        keep["source_identifiers"] = identifiers

    if dup_normalized.get("canonical_name") and dup_normalized["canonical_name"] != keep.get("canonical_name"):
        keep.setdefault("aliases", [])
        if dup_normalized["canonical_name"] not in keep["aliases"]:
            keep["aliases"].append(dup_normalized["canonical_name"])

    for k in list(keep):
        if k not in ALLOWED_PERSON_FIELDS:
            del keep[k]

    _validate_person(keep)

    people_after = [p for p in people if p.get("id") != duplicate_id]
    return people_after, keep, before_keep, before_dup


def merge_person_into(
    workspace_root: str | Path,
    *,
    keep_id: str,
    duplicate_id: str,
    source_skill: str = "people_writer",
    owner_before=None,
) -> dict:
    """Merge fields from `duplicate_id` into `keep_id`, then delete duplicate.

    The record write only. Product code merges through
    `person_merge.merge_people`, which also moves the owner pointer, the alias
    rows, the stars and the threads (S0-P1); a guard pins that nothing else
    calls this.

    Field union rules (built by `merged_people`, the same helper the checks use):
      - canonical_name / id: keep wins absolutely
      - first_seen: keep wins if set; otherwise take duplicate's. Many legacy
        records pre-date the schema's first_seen requirement and lack the
        field — taking duplicate's earliest signal is the only way to satisfy
        the validator on merge without inventing a date.
      - email / role / primary_org_id / notes / communication_style /
        reports_to_id: keep wins; only fill if missing (never a self-report)
      - last_interaction, last_touched_at: max of both
      - aliases / nicknames / affiliation_ids / project_ids /
        source_identifiers: union, dedup, order preserved
      - emails: both records' addresses (`email` and `emails`), one per address
      - tie: personal if either; is_user: only when the duplicate was the owner
      - cadence_override_days / cadence_days: keep's, else the duplicate's
      - connections: union, none to either record
      - others' introduced_by / reports_to_id / connections re-pointed
      - duplicate's canonical_name appended to keep's aliases if distinct

    The id mark (S0-P1) is stored in the same write, so the merged-away id is
    never handed out again. Logs `person_merged` event with both
    before-records and the merged result.
    """
    workspace_root = Path(workspace_root)
    data = _load_entities(workspace_root)
    mark = _person_mark(workspace_root, data)
    people_after, keep, before_keep, before_dup = merged_people(
        data, keep_id=keep_id, duplicate_id=duplicate_id, owner_before=owner_before)

    people = entities_collection(data, "people")
    high = max(mark, _highest_on_file(people))
    people[:] = people_after
    _store_mark(data, high)

    saved_from = _save_entities(workspace_root, data, source_skill)
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        _log_event(
            workspace_root,
            "person_merged",
            keep,
            source_skill,
            before={"keep": before_keep, "duplicate": before_dup},
        )
    return keep


# ---------- cr1#195: the record on file carries the OTHER person's name ----------
#
# Owner ruling, 2026-10-26: when two people share one address and the record
# holding it carries the other person's name, the split PROPOSES the rename
# for the owner's confirmation. It never renames a person record on its own,
# and it no longer mints an empty record beside the misnamed one. "Add beside,
# never displace" stays the rule for every unattended path; the rename is the
# owner's act, through `rename_person`, on the proposal rail that already
# carries `person_link` and `person_merge`.

#: The proposal kind. Its confirm is `confirm_person_rename` below.
RENAME_PROPOSAL_KIND = "person_rename"
#: The detector both raisers use, so the split and the reconcile pass share
#: one fingerprint, one open row and one cooldown.
RENAME_PROPOSAL_DETECTOR = "identity-reconcile"


def rename_proposal_fingerprint(person_id: str, new_name: str) -> str:
    return f"{RENAME_PROPOSAL_KIND}:{person_id}:{_normalize_name(new_name)}"


def propose_person_rename(
    workspace_root: str | Path,
    *,
    record: dict,
    new_name: str,
    shared_email: str = "",
    shell_id: str | None = None,
    evidence: str = "",
) -> dict:
    """Raise ONE rename question on the existing proposal rail. Writes a
    `brain_proposal` row and nothing else: no record changes here.

    `shell_id` names an empty record already holding `new_name` beside the
    misnamed one (the reconcile pass's case). Confirming that row folds the
    empty record in, which cannot be undone, so its confirm verb is
    `merge person records` and the ack says the merge is permanent.
    Returns `brain_proposals.propose`'s answer.
    """
    from brain_proposals import propose

    current = str(record.get("canonical_name") or "").strip()
    pid = record.get("id")
    if shell_id:
        actions = [{"action": "merge person records"},
                   {"action": "proposal not relevant"},
                   {"action": "snooze proposal 7d"}]
        line = (f"{current} and {new_name} share one address. {new_name} has "
                f"an empty record, and the record named {current} holds "
                f"{new_name}'s history. Fold the empty record in and rename "
                f"{current} to {new_name}?")
    else:
        actions = [{"action": "confirm proposal"},
                   {"action": "dismiss proposal"},
                   {"action": "snooze proposal 7d"}]
        line = (f"{current} and {new_name} share one address, and the record "
                f"named {current} holds {new_name}'s history. Rename it to "
                f"{new_name}?")
    extra = {"title": f"{current} / {new_name}", "new_name": new_name,
             "current_name": current}
    if shell_id:
        extra["shell_id"] = shell_id
    if shared_email:
        extra["shared_email"] = shared_email
    return propose(
        workspace_root,
        kind=RENAME_PROPOSAL_KIND,
        fingerprint=rename_proposal_fingerprint(pid, new_name),
        evidence=evidence or (f"the history on {current}'s record names "
                              f"{new_name}, never {current}"),
        action_tuples=actions,
        tier="confirm",
        detector=RENAME_PROPOSAL_DETECTOR,
        render_line=line,
        person_id=pid,
        extra=extra,
    )


def confirm_person_rename(workspace_root, proposal_id: str, *,
                          resolved_by: str,
                          source_skill: str = "apply-choices") -> dict:
    """The owner's YES to a `person_rename` row. The one confirm path for the
    rename question, whichever pass raised it (cr1#195).

    Calls `people_writer.rename_person`, so the rename writes its own
    `person_renamed` row with its own undo. A row carrying `shell_id` first
    folds that empty record in through `merge_person_into` (re-checked empty
    here, at the moment of the click), which is permanent; that is why such a
    row's verb is `merge person records`. Then the row is answered `applied`.

    Returns `{ok, status, ack, ...}`. A refusal writes nothing and leaves the
    row open: a name somebody else already holds (the rename writer's own
    sentence), a shell that has gathered history since, or a row that is no
    longer open.
    """
    import brain_proposals
    from identity_reconcile import shell_is_empty

    ws = Path(workspace_root)
    row = next((p for p in brain_proposals.open_brain_proposals(ws)
                if p.get("id") == proposal_id
                and p.get("kind") == RENAME_PROPOSAL_KIND), None)
    if row is None:
        return {"ok": False, "status": "not_open",
                "ack": "That question is already answered, so nothing "
                       "changed."}
    pid = row.get("person_id")
    new_name = str(row.get("new_name") or "").strip()
    shell_id = row.get("shell_id")
    if not pid or not new_name:
        return {"ok": False, "status": "malformed",
                "ack": "That question is missing who to rename, so nothing "
                       "changed."}
    try:
        people = entities_collection(_load_entities(ws), "people")
    except Exception as exc:
        return {"ok": False, "status": "unreadable",
                "ack": f"The roster could not be read, so nothing changed "
                       f"({type(exc).__name__})."}
    if not any(p.get("id") == pid for p in people):
        return {"ok": False, "status": "not_on_file",
                "ack": "That person is not on file any more, so nothing "
                       "changed."}
    # The name collision is decided BEFORE the permanent merge, against
    # everyone except the shell the merge would fold in.
    others = [p for p in people if p.get("id") != shell_id]
    holder, _, on_file = _other_record_holding_name(others, pid, new_name)
    if holder is not None:
        return {"ok": False, "status": "refused",
                "ack": f"Someone else on file is already called "
                       f"{on_file or new_name}, so I left this person's name "
                       f"as it was."}
    merged = None
    merge_lines: list = []
    if shell_id:
        shell = next((p for p in people if p.get("id") == shell_id), None)
        if shell is None or shell.get("status") == "archived" \
                or _normalize_name(shell.get("canonical_name") or "") \
                != _normalize_name(new_name) \
                or not shell_is_empty(ws, shell_id):
            return {"ok": False, "status": "shell_changed",
                    "ack": f"The empty record for {new_name} has changed "
                           f"since I asked, so I left both records as they "
                           f"were."}
        # S0-P1: through the one merge entry, so the fold also moves the
        # owner pointer, aliases, stars and threads (local import: no cycle).
        from person_merge import MERGED_LINE, MergeRefused, merge_people
        try:
            fold = merge_people(ws, pid, shell_id, source_skill=source_skill)
        except MergeRefused as exc:
            # decision 158ap S4: answered, never raised (the click path reads
            # ok false with its ack); nothing of this pair was written.
            return {"ok": False, "status": exc.reason, "ack": exc.line}
        merge_lines = [ln for ln in (fold.get("lines") or [])
                       if ln and ln != MERGED_LINE]
        merged = shell_id
    try:
        res = rename_person(
            ws, pid, canonical_name=new_name,
            reason="confirmed: the record's history belongs to this name",
            source_skill=source_skill)
    except PersonNameCollisionError as exc:
        return {"ok": False, "status": "refused", "ack": exc.line,
                "merged_shell_id": merged}
    brain_proposals.resolve_proposal(ws, proposal_id, "applied",
                                     resolved_by=resolved_by,
                                     source_skill=source_skill)
    ack = f"Renamed {res.get('previous_name') or 'the record'} to {new_name}."
    if merged:
        ack += (" The empty record was folded in, and that merge cannot be "
                "undone.")
        # decision 158ap S4: merge_people's own lines, which name nobody.
        if merge_lines:
            ack += " " + " ".join(merge_lines)
    return {"ok": True, "status": res.get("status"), "person_id": pid,
            "canonical_name": new_name,
            "previous_name": res.get("previous_name"),
            "batch_id": res.get("batch_id"), "merged_shell_id": merged,
            "ack": ack}


def split_person_from_shared_address(
    workspace_root: str | Path,
    *,
    folded_person_id: str,
    canonical_name: str,
    shared_email: str,
    email_provenance: dict | str,
    brain_batch_id: str,
    brain_change_class: str = "person_split",
    source_skill: str = "people_writer",
) -> dict:
    """SPEC_FLOW1 Lane F rule 4 — the INVERSE of `merge_person_into`, for the
    one shape that produced it by accident: two people on ONE record because
    they share ONE address.

    `merge_person_into` is confirm-forever and has no reverser, so a record
    that got folded this way could only be repaired by hand-editing
    entities.json. That is exactly the hand repair the spec forbids, and it is
    why this writer exists: the product does the split, on its own evidence,
    receipted and reversible.

    WHAT IT WRITES, AND WHY THAT IS ALL
      * ONE new person record, carrying `canonical_name` and `shared_email`.
      * NOTHING on the folded record. The shared address STAYS on it — both
        people really do use that address, and stripping it from the original
        would make this an edit of somebody's existing record rather than an
        addition beside it. Add beside, never displace, applies to the entity
        graph too.

    So the reversal is complete by construction: `brain_undo`'s `person_split`
    reverser archives the new record AND clears the shared address off it, and
    the graph is byte-equivalent to before — the address resolves to the
    record it always resolved to.

    THE DEDUP IT KEEPS AND THE ONE IT DELIBERATELY BYPASSES. `create_person`'s
    dedup runs `find_existing_person(name=..., email=...)`, whose Tier 1 is
    email-exact — and email-exact is PRECISELY the tier that must not refuse
    here, because a shared address is the whole premise. So the email tier is
    bypassed (the address is attached after the create) while the NAME tiers
    are run FIRST and in full, by this function, against the same shipped
    resolver: a record already carrying this canonical name means the second
    person is already on file and there is nothing to split. An ambiguous name
    lookup refuses outright. Nothing here can fork a record on a name.

    F-08 AT CAPTURE, MIRRORED. `email_provenance` is REQUIRED and the call
    raises without it. The address is only ever written because it was
    OBSERVED on the invite or thread this split was decided from; a
    provenance-less split would be storing an address on a guess, which is the
    one thing the whole identity family refuses.

    Returns one of:
      {"status": "split", "person_id", "canonical_name", "shared_email",
       "from_person_id", "record"}
      {"status": "already_on_file", "person_id", "detail"}
      {"status": "rename_proposed", "person_id", "canonical_name",
       "from_person_id", "proposal_status", "proposal_id", "detail"}
        (cr1#195: the folded record's own history is the named person's, so
        a rename question is raised instead and NOTHING is minted)
      {"status": "refused", "detail"}
    Raises ValueError on a malformed call (no provenance, no batch id, a name
    equal to the folded record's own, a record that does not hold the address).
    """
    workspace_root = Path(workspace_root)
    canonical_name = (canonical_name or "").strip()
    shared_email = (shared_email or "").strip().lower()
    if not canonical_name:
        raise ValueError("a split needs the second person's name")
    if not shared_email:
        raise ValueError("a split needs the address the two records share")
    if not email_provenance:
        raise ValueError(
            "split_person_from_shared_address needs `email_provenance` — the "
            "address is written only because it was OBSERVED on the invite or "
            "thread this split was decided from (F-08 at capture)")
    if not brain_batch_id or not brain_change_class:
        raise ValueError(
            "a split is an automatic act, so it must be reversible: "
            "brain_batch_id and brain_change_class travel together")

    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    folded = next((p for p in people if p.get("id") == folded_person_id), None)
    if folded is None:
        raise KeyError(f"no person with id {folded_person_id!r}")
    if str(folded.get("status") or "") == "archived":
        return {"status": "refused",
                "detail": "the record at that address is archived — splitting "
                          "somebody out of a retired record would resurrect "
                          "half of it"}
    if shared_email.lower() not in {e.strip().lower()
                                    for e in get_person_emails(folded)}:
        raise ValueError(
            f"{folded_person_id} does not carry {shared_email!r} — a split is "
            f"only defined on an address the two records actually share")
    if _normalize_name(folded.get("canonical_name", "")) == \
            _normalize_name(canonical_name):
        raise ValueError(
            "the split name equals the record's own name — that is the same "
            "person, not a second one")

    # The NAME tiers, in full, before anything is written. Tier 2 (exact
    # multi-token canonical) is the one that matters: it means the second
    # person already has their own record.
    try:
        by_name = find_existing_person(workspace_root, name=canonical_name)
    except MultipleCandidatesError:
        return {"status": "refused",
                "detail": "that name is ambiguous on this workspace — a split "
                          "is never the write that resolves an ambiguity"}
    if by_name is not None:
        return {"status": "already_on_file",
                "person_id": by_name.get("id"),
                "detail": "the second person is already on file"}

    # cr1#195, owner ruling 2026-10-26. The record's own history belongs to
    # the person the invite names, so the record carries the OTHER person's
    # name. Minting a record here would leave that history under the wrong
    # name and add an empty record nobody notices; renaming here would
    # displace on an unattended path. So the split ASKS, and writes nothing
    # else. The confirmed answer calls `rename_person`.
    from identity_reconcile import name_belongs_to_other

    #
    # The question holds the split back only while it is OPEN (just raised,
    # or already waiting). Once the owner has declined it the cooldown
    # suppresses it, and the split goes back to what it did before this
    # rule: the second person gets their own record. A question that could
    # not be raised at all falls through the same way. Asking must never
    # leave the second person with no record for good.
    asked = {}
    if name_belongs_to_other(workspace_root, folded, canonical_name):
        try:
            asked = propose_person_rename(
                workspace_root, record=folded, new_name=canonical_name,
                shared_email=shared_email)
        except Exception:
            asked = {}
    if asked.get("status") in ("proposed", "duplicate_open"):
        return {"status": "rename_proposed",
                "person_id": folded_person_id,
                "canonical_name": canonical_name,
                "from_person_id": folded_person_id,
                "proposal_status": asked.get("status"),
                "proposal_id": asked.get("proposal_id"),
                "detail": "the record's history belongs to the person named; "
                          "the rename is asked, never applied"}

    record = create_person(
        workspace_root,
        canonical_name=canonical_name,
        email=None,                      # attached below — see the dedup note
        needs_enrichment=True,
        source_skill=source_skill,
        brain_batch_id=brain_batch_id,
        brain_change_class=brain_change_class,
    )
    try:
        record = update_person(
            workspace_root, record["id"], source_skill=source_skill,
            email=shared_email, suppress_lineage=True,
        )
    except Exception as exc:
        # The record exists and IS stamped, so `undo` reverses it cleanly; it
        # simply has no address yet. Loud, never silent, never half-claimed.
        return {"status": "split_no_address",
                "person_id": record.get("id"),
                "canonical_name": canonical_name,
                "from_person_id": folded_person_id,
                "detail": f"the record was created but the shared address "
                          f"could not be attached: {type(exc).__name__}: {exc}"}
    return {"status": "split", "person_id": record.get("id"),
            "canonical_name": canonical_name, "shared_email": shared_email,
            "from_person_id": folded_person_id, "record": record}


def repair_person(
    workspace_root: str | Path,
    person_id: str,
    *,
    field_renames: dict[str, str] | None = None,
    drop_fields: list[str] | None = None,
    set_fields: dict[str, Any] | None = None,
    source_skill: str = "people_writer",
) -> dict:
    """Rewrite an existing record in-place to bring it back to schema. Use for
    one-off data repairs of records that pre-date the writer contract (e.g.,
    person_063 Rio Sample shape).

    Order of operations: rename → drop → set → strip-non-schema → validate.
    """
    workspace_root = Path(workspace_root)
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")

    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")

    # S0-P1 (decision 158x item 11): a repair can't renumber a person either, or
    # a merged-away id could be handed out again. Refused before anything moves.
    renames = field_renames or {}
    if "id" in (set_fields or {}) or "id" in renames or "id" in renames.values() \
            or "id" in (drop_fields or []):
        raise ImmutablePersonIdError(person_id, (set_fields or {}).get("id", "(renamed)"))

    before = dict(target)

    for old, new in (field_renames or {}).items():
        if old in target:
            target[new] = target.pop(old)

    for k in (drop_fields or []):
        target.pop(k, None)

    for k, v in (set_fields or {}).items():
        target[k] = v

    for k in list(target):
        if k not in ALLOWED_PERSON_FIELDS:
            del target[k]

    _validate_person(target)
    saved_from = _save_entities(workspace_root, data, source_skill)
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        _log_event(workspace_root, "person_repaired", target, source_skill, before=before)
    return target


# ---------- door wrappers (PEOPLEWRITE2, ruling D-W2-5) ----------
#
# people-crm's person writes cross the access layer's doors through these five
# functions and never through the raw writers above. Through the door a raise
# is `helper_failed` with a traceback tail, which a chat must never see
# (SURFACEFIX1 5.3), so each wrapper answers a JSON-able `{ok, ...}` for the
# DOMAIN refusals the raw writers raise (a duplicate, an ambiguous name, a
# one-word name, an out-of-scope account, an id that is not on file) and lets
# anything else raise as today, which the door reports. A typed refusal the
# door already knows (a lease lost, a writer with no identity) is never caught
# here: it carries `cr_refusal_reason` and the door answers it by its own line.
# `door_find_person` is the READ (on the helper door's list) and writes
# nothing; the other four are on the writer door's list, each with a row in
# `shared/WORKSPACE_ACCESS.md`'s writer table.

#: The one sentence a create answers when the record is already on file.
DOOR_DUPLICATE_LINE = "That person is already on file, so nothing new was added."
#: The one sentence an update or a fact answers for an id that is not on file.
DOOR_UNKNOWN_PERSON_LINE = "Nothing was saved, because that person is not on file yet."
#: The one sentence a write answers when the account-scope wall refused it.
DOOR_OUT_OF_SCOPE_LINE = (
    "Nothing was saved, because that contact came through an account that is "
    "not part of your business mail.")
#: The one sentence the dedup read answers when the people file cannot be read.
DOOR_UNREADABLE_LINE = (
    "Nothing was saved, because your people records could not be read just now.")
#: The one sentence an update answers when it tries to change who a record is.
DOOR_IDENTITY_FIELD_LINE = (
    "Nothing was saved, because a person's record cannot be renumbered or have "
    "its history hidden here.")
#: The keys `door_update_person` refuses (N-1): the record's identity, and the
#: switch that would drop the role and company lineage rows.
DOOR_UPDATE_REFUSED_KEYS = frozenset({"id", "suppress_lineage"})
#: `aliases` replaced the record's list, skipped the map and never met the
#: name-on-file refusal (cr1#824). A new spelling is `add_aliases`.
DOOR_ALIASES_FIELD_LINE = (
    "Nothing was saved, because a person's other names are added one spelling "
    "at a time here.")
DOOR_ADD_ALIASES_LINE = (
    "Nothing was saved, because the other names came in a form this cannot "
    "read: they go as a list of spellings.")

DOOR_SOURCE_SKILL = "people-crm"


def _account_scope_error():
    """The account-scope wall's refusal class, or a class nothing raises when
    the module is absent (the writers' own never-brick posture)."""
    try:
        from account_scope_gate import AccountScopeError
    except ImportError:
        class _Absent(Exception):
            pass
        return _Absent
    return AccountScopeError


def _scope_refusal(exc) -> dict:
    """`{reason, line}` for a refusal the account-scope wall raised. cr1#1939
    (158fg): `RecordUnreadableError` (the people record cannot be read)
    answers its own reason and line, never the out-of-scope words; every
    other refusal answers as before."""
    reason = getattr(exc, "cr_refusal_reason", None)
    if reason == "people_record_unreadable":
        return {"reason": reason, "line": getattr(exc, "line", None) or DOOR_UNREADABLE_LINE}
    return {"reason": "out_of_scope", "line": DOOR_OUT_OF_SCOPE_LINE}


def _door_candidates(candidates) -> list:
    """The ambiguous answer's candidates: id and name only, JSON-able."""
    return [{"id": c.get("id"), "canonical_name": c.get("canonical_name")}
            for c in (candidates or []) if isinstance(c, dict)]


def _person_on_file(workspace_root, person_id) -> bool:
    """True when `person_id` names a record in the people collection."""
    data = _load_entities(Path(workspace_root))
    return any(p.get("id") == person_id
               for p in entities_collection(data, "people"))


# ---------------------------------------------------------------------------
# PERSON FACTS (cr1#1012 train 2 part 3b; the fields of cr1#110)
#
# Four facts about a person, each a field on the record, each written by one
# writer here and taken back by `brain_undo` (the step-10 mandate: the
# reversers land in the same commit):
#
#   category          one of `PERSON_CATEGORIES` (#110 part 1);
#   introduced_by     who brought them to the owner, with the channel, the
#                     words that prove it and how sure that is (#110 part 2);
#   handle_with_care  the owner's own line about them, shown only to the
#                     owner (the named job ruling A4 needs for the card);
#   phones            attached and removed one number at a time (#110 part 4).
#
# The company a person works at is `door_update_person`'s `primary_org_id`
# (#110 part 5). Next step per person is not here: ruling A9 moves it to
# train 3 (#1013).
#
# THE SHAPE, as `rename_person`'s: validate, save through the locked writer,
# append ONE gated event carrying `brain_batch_id` and `brain_change_class`.
# A put-back writes the same row with `reversal_of` and neither key, so it
# heads no new batch. Saying the same thing twice writes nothing.
# ---------------------------------------------------------------------------

PERSON_CATEGORIES = (
    "Client contact", "Prospect", "Partner or referral source",
    "Peer or advisor", "Vendor or service provider", "Team or hiring",
    "Personal", "Unclear")
INTRO_CHANNELS = ("email", "imessage", "meeting", "contact_card")
#: `stated`: someone said so; `card_tag`: a contact card says so, unverified;
#: `inferred`: worked out, and kept only with its evidence.
INTRO_CONFIDENCE = ("stated", "card_tag", "inferred")
CARE_MAX_CHARS = 280
EVIDENCE_MAX_CHARS = 500
SETTABLE_PERSON_FIELDS = ("category", "introduced_by", "handle_with_care")
#: cr1#1433: three record fields this writer also sets, through the same row
#: and so the same registered reverser, for the Hub's edits (`hub_edit`):
#: the role, the address shown for them, and the company on file. The chat's
#: fact door does not take them; a chat still sets them through
#: `door_update_person`.
UNDOABLE_RECORD_FIELDS = ("role", "email", "primary_org_id")
ROLE_MAX_CHARS = 120
_EMAIL_SHAPE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
FIELD_CHANGE_CLASS = "person_field_set"
PHONE_CHANGE_CLASS = "person_phone_changed"
FIELD_BATCH_PREFIX = "pfs_"
PHONE_BATCH_PREFIX = "pph_"

DOOR_BAD_FIELD_LINE = ("Nothing was saved, because that is not something "
                       "this door sets on a person.")
DOOR_BAD_VALUE_LINES = {
    "category": ("Nothing was saved, because the category must be one of: "
                 + ", ".join(PERSON_CATEGORIES) + "."),
    "introduced_by": ("Nothing was saved. An introduction needs who made it "
                      "(someone else on file), how (email, iMessage, a "
                      "meeting or a contact card), the words that show it, "
                      "and how sure that is (stated, card tag or inferred)."),
    "handle_with_care": (f"Nothing was saved, because that note is longer "
                         f"than {CARE_MAX_CHARS} characters."),
    "role": (f"Nothing was saved, because a role is a few words, at most "
             f"{ROLE_MAX_CHARS} characters."),
    "email": "Nothing was saved, because that is not an email address.",
    "primary_org_id": "Nothing was saved, because that company is not on file.",
}
DOOR_EMAIL_TAKEN_LINE = ("Nothing was saved, because that address is on file "
                         "for someone else.")
DOOR_BAD_PHONE_LINE = "Nothing was saved, because that is not a phone number."
DOOR_FACT_FIELD_LINE = ("Nothing was saved. A person's category, who "
                        "introduced them and a care note each have their own "
                        "door, which keeps a way back.")
DOOR_PHONE_TAKEN_LINE = ("Nothing was saved, because that number is on file "
                         "for someone else.")


class PersonFieldRefused(ValueError):
    """A fact the writer will not save, with the reason and one sentence."""

    def __init__(self, reason: str, line: str):
        self.reason = reason
        self.line = line
        super().__init__(f"{reason}: {line}")


def _fact_batch_id(prefix: str, now_iso: str | None, workspace_root) -> str:
    return prefix + _rename_batch_id(now_iso, workspace_root)[len(RENAME_BATCH_PREFIX):]


def _checked_field_value(people: list, person_id: str, field: str, value,
                         now_iso: str | None, workspace_root, *,
                         restoring: bool = False):
    """The value to store, or None to clear; raises `PersonFieldRefused`.
    On a restore (an undo) a role or an address goes back exactly as it was,
    never reshaped; an address held by someone else and a company that is no
    longer on file are still refused (cr1#1433)."""
    if field not in SETTABLE_PERSON_FIELDS + UNDOABLE_RECORD_FIELDS:
        raise PersonFieldRefused("bad_field", DOOR_BAD_FIELD_LINE)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    bad = PersonFieldRefused("bad_value", DOOR_BAD_VALUE_LINES[field])
    if field == "role":
        if restoring and isinstance(value, str):
            return value
        text = " ".join(str(value).split()) if isinstance(value, str) else ""
        if not text or len(text) > ROLE_MAX_CHARS:
            raise bad
        return text
    if field == "email":
        if restoring and isinstance(value, str):
            text = value
        else:
            text = str(value).strip().lower() if isinstance(value, str) else ""
            if not _EMAIL_SHAPE.match(text):
                raise bad
        # An address is one person's: never a second record's, on a restore
        # too, so an undo cannot hand an address to two people.
        for other in people:
            if other.get("id") != person_id and text.strip().lower() in {
                    e.lower() for e in get_person_emails(other)}:
                raise PersonFieldRefused("email_taken", DOOR_EMAIL_TAKEN_LINE)
        return text
    if field == "primary_org_id":
        org_id = str(value).strip() if isinstance(value, str) else ""
        orgs = entities_collection(_load_entities(Path(workspace_root)), "orgs")
        org = next((o for o in orgs if isinstance(o, dict) and o.get("id") == org_id), None)
        if org is None or str(org.get("status") or "").lower() in (
                "merged", "deleted", "archived"):
            raise PersonFieldRefused("unknown_org", DOOR_BAD_VALUE_LINES[field])
        return org_id
    if field == "category":
        if value not in PERSON_CATEGORIES:
            raise bad
        return value
    if field == "handle_with_care":
        text = " ".join(str(value).split()) if isinstance(value, str) else ""
        if not text or len(text) > CARE_MAX_CHARS:
            raise bad
        return text
    # introduced_by
    if not isinstance(value, dict):
        raise bad
    who = str(value.get("person_id") or "").strip()
    other = next((p for p in people if p.get("id") == who), None)
    if other is None and restoring:
        other = {"canonical_name": value.get("name") or ""}
    evidence = " ".join(str(value.get("evidence") or "").split())
    day = str(value.get("date") or "").strip()
    if day:
        try:
            datetime.date.fromisoformat(day[:10])
        except ValueError:
            raise bad
    if (not who or who == person_id or other is None
            or value.get("channel") not in INTRO_CHANNELS
            or value.get("confidence") not in INTRO_CONFIDENCE
            or not evidence or len(evidence) > EVIDENCE_MAX_CHARS):
        raise bad
    stored = {"person_id": who, "name": str(other.get("canonical_name") or ""),
              "channel": value["channel"], "evidence": evidence,
              "confidence": value["confidence"],
              "date": day[:10] or None}
    stored["set_at"] = (str(value.get("set_at")) if restoring and value.get("set_at")
                        else (now_iso or _clock_now(workspace_root).strftime(
                            "%Y-%m-%dT%H:%M:%SZ")))
    return stored


def _same_fact(field: str, old, new) -> bool:
    if field == "introduced_by" and isinstance(old, dict) and isinstance(new, dict):
        keys = ("person_id", "channel", "evidence", "confidence", "date")
        return all(old.get(k) == new.get(k) for k in keys)
    return old == new


def set_person_field(workspace_root: str | Path, person_id: str, *, field: str,
                     value, source_skill: str = "people_writer",
                     brain_batch_id: str | None = None,
                     now_iso: str | None = None, stamp_batch: bool = True,
                     reversal_of: str | None = None,
                     drop_emails: list | None = None) -> dict:
    """Set (or, with `value=None`, clear) one of `SETTABLE_PERSON_FIELDS`, or
    one of `UNDOABLE_RECORD_FIELDS` (cr1#1433: the Hub's role, email and
    company edits).

    Returns `{status: "set"|"cleared"|"unchanged", person_id, field, value,
    batch_id, record}`. Raises `KeyError` for no such person and
    `PersonFieldRefused` for a field or value it will not save; nothing is
    written then. One `person_field_set` row carries the value it replaced
    (`prior_value`, `prior_present`), which is what `undo` puts back.

    cr1#1433: an `email` that replaces another keeps the replaced address on
    the record's `emails` list (`emails_added` on the row), so mail from it
    still finds this person; the undo passes those back as `drop_emails` and
    takes them off again. A `role` or `primary_org_id` that moves from one
    value to another writes the same history row `update_person` writes
    (`person_role_changed` / `person_org_changed`), on an undo too, so the
    history shows the move and the move back."""
    workspace_root = Path(workspace_root)
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")
    new = _checked_field_value(people, person_id, field, value, now_iso,
                               workspace_root, restoring=reversal_of is not None)
    present = field in target
    prior = json.loads(json.dumps(target.get(field))) if present else None
    if (new is None and not present) or (
            new is not None and present and _same_fact(field, prior, new)):
        return {"status": "unchanged", "person_id": person_id, "field": field,
                "value": prior, "batch_id": None, "record": target}
    before_rec = dict(target)
    if new is None:
        del target[field]
    else:
        target[field] = new
    emails_added: list = []
    if field == "email":
        listed = [e for e in (target.get("emails") or []) if isinstance(e, str)]
        if drop_emails:
            gone = {str(e).strip().lower() for e in drop_emails}
            kept = [e for e in listed if e.strip().lower() not in gone]
            if kept != listed:
                if kept:
                    target["emails"] = kept
                else:
                    target.pop("emails", None)
        elif isinstance(prior, str) and prior.strip() and new is not None \
                and prior.strip().lower() not in {e.strip().lower() for e in listed}:
            target["emails"] = listed + [prior]
            emails_added = [prior]
    _validate_person(target)
    saved_from = _save_entities(workspace_root, data, source_skill)
    event_data = {"person_id": person_id, "field": field, "value": new,
                  "prior_value": prior, "prior_present": present}
    if emails_added:
        event_data["emails_added"] = emails_added
    if reversal_of is not None:
        event_data["reversal_of"] = reversal_of
    batch_id = None
    if stamp_batch:
        batch_id = brain_batch_id or _fact_batch_id(FIELD_BATCH_PREFIX, now_iso,
                                                    workspace_root)
        event_data["brain_batch_id"] = batch_id
        event_data["brain_change_class"] = FIELD_CHANGE_CLASS
    from event_gate import append_event
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        append_event(_events_path(workspace_root),
                     [{"type": FIELD_CHANGE_CLASS, "source_skill": source_skill,
                       "data": event_data}], holder=source_skill)
    if field in ("role", "primary_org_id"):
        _emit_lineage_events(workspace_root, before_rec, target, source_skill)
    return {"status": "cleared" if new is None else "set", "person_id": person_id,
            "field": field, "value": new, "batch_id": batch_id, "record": target}


def normalize_phone(text) -> str | None:
    """A phone number as stored: `+1 NNN-NNN-NNNN` for the US and Canada,
    otherwise `+` and the digits; None when it is not a number."""
    raw = str(text or "").strip()
    if not raw or re.search(r"[A-Za-z]", raw):
        return None
    digits = re.sub(r"\D", "", raw)
    if not raw.startswith("+") and digits.startswith("00"):
        # 00 is the international dialling prefix most of the world uses.
        raw, digits = "+" + digits[2:], digits[2:]
    if not raw.startswith("+") and len(digits) == 10:
        digits = "1" + digits
    elif not raw.startswith("+") and not (len(digits) == 11 and digits[0] == "1"):
        return None
    if len(digits) == 11 and digits[0] == "1":
        return f"+1 {digits[1:4]}-{digits[4:7]}-{digits[7:]}"
    if 7 <= len(digits) <= 15:
        return "+" + digits
    return None


def _phone_key(text) -> str:
    norm = normalize_phone(text)
    return re.sub(r"\D", "", norm) if norm else ""


def _change_phone(workspace_root: str | Path, person_id: str, phone, *,
                  action: str, source_skill: str, brain_batch_id: str | None,
                  now_iso: str | None, stamp_batch: bool,
                  reversal_of: str | None) -> dict:
    workspace_root = Path(workspace_root)
    norm = normalize_phone(phone)
    if norm is None:
        raise PersonFieldRefused("bad_phone", DOOR_BAD_PHONE_LINE)
    key = _phone_key(norm)
    data = _load_entities(workspace_root)
    people = entities_collection(data, "people")
    target = next((p for p in people if p.get("id") == person_id), None)
    if target is None:
        raise KeyError(f"no person with id {person_id!r}")
    phones = [p for p in (target.get("phones") or []) if isinstance(p, str)]
    mine = [p for p in phones if _phone_key(p) == key]
    if action == "attach":
        if mine:
            return {"status": "unchanged", "person_id": person_id, "phone": mine[0],
                    "batch_id": None, "record": target}
        holder = next((p for p in people if p.get("id") != person_id and any(
            _phone_key(x) == key for x in (p.get("phones") or []) if isinstance(x, str))), None)
        if holder is not None:
            raise PersonFieldRefused("phone_taken", DOOR_PHONE_TAKEN_LINE)
        target["phones"] = phones + [norm]
        stored = norm
    else:
        if not mine:
            return {"status": "unchanged", "person_id": person_id, "phone": norm,
                    "batch_id": None, "record": target}
        rest = [p for p in phones if _phone_key(p) != key]
        if rest:
            target["phones"] = rest
        else:
            target.pop("phones", None)
        stored = mine[0]
    _validate_person(target)
    saved_from = _save_entities(workspace_root, data, source_skill)
    event_data = {"person_id": person_id, "phone": stored, "phone_action": action}
    if reversal_of is not None:
        event_data["reversal_of"] = reversal_of
    batch_id = None
    if stamp_batch:
        batch_id = brain_batch_id or _fact_batch_id(PHONE_BATCH_PREFIX, now_iso,
                                                    workspace_root)
        event_data["brain_batch_id"] = batch_id
        event_data["brain_change_class"] = PHONE_CHANGE_CLASS
    from event_gate import append_event
    with _log_or_unsave(workspace_root, data, source_skill, saved_from):
        append_event(_events_path(workspace_root),
                     [{"type": PHONE_CHANGE_CLASS, "source_skill": source_skill,
                       "data": event_data}], holder=source_skill)
    return {"status": "attached" if action == "attach" else "removed",
            "person_id": person_id, "phone": stored, "batch_id": batch_id,
            "record": target}


def attach_phone(workspace_root, person_id, phone, *, source_skill="people_writer",
                 brain_batch_id=None, now_iso=None, stamp_batch=True,
                 reversal_of=None) -> dict:
    """Attach one number to a person. `unchanged` when they already carry it
    in any spelling; `PersonFieldRefused` (`bad_phone`, `phone_taken`)
    otherwise refused, with nothing written."""
    return _change_phone(workspace_root, person_id, phone, action="attach",
                         source_skill=source_skill, brain_batch_id=brain_batch_id,
                         now_iso=now_iso, stamp_batch=stamp_batch,
                         reversal_of=reversal_of)


def remove_phone(workspace_root, person_id, phone, *, source_skill="people_writer",
                 brain_batch_id=None, now_iso=None, stamp_batch=True,
                 reversal_of=None) -> dict:
    """Remove one number from a person, matched in any spelling; `unchanged`
    when they do not carry it."""
    return _change_phone(workspace_root, person_id, phone, action="remove",
                         source_skill=source_skill, brain_batch_id=brain_batch_id,
                         now_iso=now_iso, stamp_batch=stamp_batch,
                         reversal_of=reversal_of)


def _door_fact(fn, workspace_root, person_id, *args, **kwargs) -> dict:
    """A fact writer through the door: `{ok: true, status, batch_id, ...}`, or
    `ok: false` with `reason` and one `line`, nothing written."""
    if not _person_on_file(workspace_root, person_id):
        return {"ok": False, "reason": "unknown_person",
                "line": DOOR_UNKNOWN_PERSON_LINE}
    scope_error = _account_scope_error()
    try:
        out = fn(workspace_root, person_id, *args, **kwargs)
    except PersonFieldRefused as exc:
        return {"ok": False, "reason": exc.reason, "line": exc.line}
    except scope_error as exc:
        return {"ok": False, **_scope_refusal(exc)}
    out = {k: v for k, v in out.items() if k != "record"}
    return {"ok": True, **out}


def door_set_person_field(workspace_root: str | Path, *, person_id: str,
                          field: str, value=None,
                          source_skill: str = DOOR_SOURCE_SKILL) -> dict:
    """`set_person_field` through the writer door: a person's category,
    introducer or handle-with-care line, set or (`value` null) cleared. The
    record fields the Hub sets through the same writer (cr1#1433) are not
    this door's: they are refused here, as before."""
    if field not in SETTABLE_PERSON_FIELDS:
        return {"ok": False, "reason": "bad_field", "line": DOOR_BAD_FIELD_LINE}
    return _door_fact(lambda ws, pid: set_person_field(
        ws, pid, field=field, value=value, source_skill=source_skill),
        workspace_root, person_id)


def door_attach_phone(workspace_root: str | Path, *, person_id: str, phone: str,
                      source_skill: str = DOOR_SOURCE_SKILL) -> dict:
    """`attach_phone` through the writer door."""
    return _door_fact(attach_phone, workspace_root, person_id, phone,
                      source_skill=source_skill)


def door_remove_phone(workspace_root: str | Path, *, person_id: str, phone: str,
                      source_skill: str = DOOR_SOURCE_SKILL) -> dict:
    """`remove_phone` through the writer door."""
    return _door_fact(remove_phone, workspace_root, person_id, phone,
                      source_skill=source_skill)


def door_find_person(
    workspace_root: str | Path,
    *,
    name: str | None = None,
    email: str | None = None,
    aliases: list[str] | None = None,
) -> dict:
    """The dedup read through the helper door: `{ok: true, match}` (the record
    or null), or `{ok: false, reason: "ambiguous", candidates}` where
    `find_existing_person` raises `MultipleCandidatesError`, or `{ok: false,
    reason: "unreadable", line}` when the people file cannot be opened or
    parsed. Writes nothing."""
    try:
        match = find_existing_person(workspace_root, name=name, email=email,
                                     aliases=aliases)
    except MultipleCandidatesError as exc:
        return {"ok": False, "reason": "ambiguous",
                "candidates": _door_candidates(exc.candidates)}
    except (OSError, ValueError):  # ValueError: a JSON or a UTF-8 decode error (N-5)
        # An unreadable people file is never a null match (that would send
        # the caller on to a create over a damaged anchor, FS-15): it is a
        # stop, said in one sentence, and nothing is written.
        return {"ok": False, "reason": "unreadable",
                "line": DOOR_UNREADABLE_LINE}
    return {"ok": True, "match": match}


def door_create_person(
    workspace_root: str | Path,
    *,
    canonical_name: str,
    primary_org_id: str | None = None,
    email: str | None = None,
    role: str | None = None,
    notes: str | None = None,
    aliases: list[str] | None = None,
    affiliation_ids: list[str] | None = None,
    project_ids: list[str] | None = None,
    first_seen: str | None = None,
    last_interaction: str | None = None,
    needs_enrichment: bool = False,
    provenance: dict | None = None,
    source_ref: str | None = None,
    account_address: str | None = None,
    source_skill: str = DOOR_SOURCE_SKILL,
    confirmed_different_person: bool = False,
) -> dict:
    """`create_person` through the writer door. Dedup runs unless the OWNER
    has confirmed this is a different person who shares a name on file
    (`confirmed_different_person`, PEOPLEDUP1 cr1#247): the door never
    exposed `skip_dedup`, so on a merged seat a second Sam Sample was refused
    every time and the second person's meetings and promises landed on the
    first. The flag is the owner's answer to the duplicate refusal, carried by
    people-crm, never set on the chat's own judgement; it skips the dedup and
    nothing else (the scope wall and the one-word-name refusal still apply).
    Answers `{ok: true, id, canonical_name}`, or `ok: false` with `reason`
    `duplicate` (and `existing_id`), `ambiguous` (and `candidates`),
    `single_word_name` or `out_of_scope`, each with nothing written."""
    scope_error = _account_scope_error()
    try:
        record = create_person(
            workspace_root, canonical_name=canonical_name,
            primary_org_id=primary_org_id, email=email, role=role,
            notes=notes, aliases=aliases, affiliation_ids=affiliation_ids,
            project_ids=project_ids, first_seen=first_seen,
            last_interaction=last_interaction,
            needs_enrichment=needs_enrichment, provenance=provenance,
            source_ref=source_ref, account_address=account_address,
            source_skill=source_skill,
            # the JSON boolean true and nothing else: the door binds
            # arguments untyped, and a chat that spells "false" must not
            # skip the dedup (review of cr1#247)
            skip_dedup=(confirmed_different_person is True),
        )
    except DuplicatePersonError as exc:
        return {"ok": False, "reason": "duplicate",
                "existing_id": exc.person_id,
                "canonical_name": exc.canonical_name,
                "line": DOOR_DUPLICATE_LINE}
    except MultipleCandidatesError as exc:
        return {"ok": False, "reason": "ambiguous",
                "candidates": _door_candidates(exc.candidates)}
    except SingleWordNameRefused as exc:
        return {"ok": False, "reason": "single_word_name", "line": exc.line}
    except scope_error as exc:
        return {"ok": False, **_scope_refusal(exc)}
    return {"ok": True, "id": record.get("id"),
            "canonical_name": record.get("canonical_name")}


def door_update_person(
    workspace_root: str | Path,
    *,
    person_id: str,
    source_skill: str = DOOR_SOURCE_SKILL,
    add_aliases: list[str] | None = None,
    alias_evidence: str = "",
    **fields: Any,
) -> dict:
    """`update_person` through the writer door. Answers `{ok: true, id,
    record}`, or `ok: false` with `reason` `identity_field`, `aliases_field`,
    `bad_add_aliases`, `unknown_person` or `out_of_scope`, each with nothing
    written. A field the schema refuses still raises, as today, and nothing
    is written then either: the fields go first, the spellings after.

    `add_aliases` saves new spellings through `add_person_aliases`, the only
    alias route on a merged seat (cr1#824), and the answer then also carries
    `aliases_added` (the spellings written) and `aliases_held` (its `held`
    rows). A held spelling is an answer, not a failure: it was not saved, the
    one question is raised, and the caller does nothing more. `alias_evidence`
    is the line that question shows.

    `id` is the record's identity and `suppress_lineage` hides a role or
    company move from the history; neither is a change a chat can carry
    (REVIEW_W2_PEOPLEWRITE2 N-1: `id` passed through `update_person`, which
    has taken it since the base, left two records with one id and another
    person gone from the book)."""
    if DOOR_UPDATE_REFUSED_KEYS & set(fields):
        return {"ok": False, "reason": "identity_field",
                "line": DOOR_IDENTITY_FIELD_LINE}
    # Train 2 part 3b: these are set only by their own door, which checks
    # them and records a way back.
    if set(SETTABLE_PERSON_FIELDS) & set(fields):
        return {"ok": False, "reason": "fact_field",
                "line": DOOR_FACT_FIELD_LINE}
    if "aliases" in fields:
        return {"ok": False, "reason": "aliases_field",
                "line": DOOR_ALIASES_FIELD_LINE}
    if add_aliases is not None and not (
            isinstance(add_aliases, list)
            and all(isinstance(a, str) for a in add_aliases)):
        return {"ok": False, "reason": "bad_add_aliases",
                "line": DOOR_ADD_ALIASES_LINE}
    if not _person_on_file(workspace_root, person_id):
        return {"ok": False, "reason": "unknown_person",
                "line": DOOR_UNKNOWN_PERSON_LINE}
    scope_error = _account_scope_error()
    answer: dict = {"ok": True, "id": person_id}
    try:
        if fields or add_aliases is None:
            answer["record"] = update_person(workspace_root, person_id,
                                             source_skill=source_skill, **fields)
        if add_aliases is not None:
            res = add_person_aliases(
                workspace_root,
                [{"person_id": person_id, "alias": a} for a in add_aliases],
                source_skill=source_skill, evidence=alias_evidence)
            answer["aliases_added"] = [r["alias"] for r in res["added"]]
            answer["aliases_held"] = res["held"]
            log_errors = [r for r in res["added"] if r.get("log_error")]
            if log_errors:
                answer["aliases_log_errors"] = log_errors
            people = entities_collection(_load_entities(Path(workspace_root)),
                                         "people")
            answer["record"] = next(p for p in people if p.get("id") == person_id)
    except scope_error as exc:
        return {"ok": False, **_scope_refusal(exc)}
    return answer


def door_record_person_fact(
    workspace_root: str | Path,
    *,
    person_id: str,
    fact: str,
    source_ref: str,
    category: str | None = None,
    source_skill: str = DOOR_SOURCE_SKILL,
) -> dict:
    """`record_person_fact` through the writer door: one `person_fact_observed`
    row. Answers `{ok: true, person_id, canonical_name, fact, category}`, or
    `{ok: false, reason: "unknown_person"}` with nothing written."""
    if not _person_on_file(workspace_root, person_id):
        return {"ok": False, "reason": "unknown_person",
                "line": DOOR_UNKNOWN_PERSON_LINE}
    event = record_person_fact(workspace_root, person_id, fact, source_ref,
                               category=category, source_skill=source_skill)
    data = event.get("data") or {}
    return {"ok": True, "person_id": person_id,
            "canonical_name": data.get("canonical_name"),
            "fact": data.get("fact"), "category": data.get("category")}


def _add_on_the_guard(workspace_root, *, canonical_name, email, email_provenance,
                      role, primary_org_id, provenance, source_ref,
                      account_address, source_kind, source_user_id,
                      source_company, evidence, source_skill,
                      brain_batch_id=None) -> dict:
    """The add a model judged, held to the guard the runs hold (cr1#825, on
    cr1#754's ruling): the sighting is judged with the open rows of its name
    by `identity_reconcile.classify_cluster`, and anything short of the auto
    tier goes on the queue as a sighting. The refusals keep main's order and
    come before any row, so a walled account or a one-word name writes
    nothing. A shared inbox or an address with no source is no identifier and
    sits on no row."""
    from confirm_flow import person_source_kind
    import identity_reconcile as ir

    ws = Path(workspace_root)
    name = str(canonical_name or "").strip()
    scope = {"provenance": provenance, "source_ref": source_ref,
             "account_address": account_address}
    observed = email if email and email_provenance else None
    address = None if observed and ir.is_role_address(observed) else observed
    sighting = {
        "name": name, "source_ref": source_ref or f"door:{source_skill}",
        # A pointer's own scheme beats the word beside it, so one meeting
        # cannot be called two sources. No pointer is no source.
        "kind": (person_source_kind(source_ref)
                 or person_source_kind(None, source_kind)) if source_ref else None,
        "source_user_id": source_user_id, "source_company": source_company,
        "inferred_role": role,
        "inferred_org": ir._record_org_name(ws, {"primary_org_id": primary_org_id})
        or None,
        "evidence": (f"{name} <{address}>" if address else evidence)
        or "named in a source you are working on"}
    dropped = {"email_dropped_no_provenance": bool(email and not email_provenance)}

    record, said = ir.sighting_on_file(ws, sighting)
    if said == "same":
        return {"status": "on_file", "person_id": record.get("id"),
                "record": None}
    if said == "different":
        _enforce_record_scope(ws, holder=source_skill, **scope)
        return {**ir.ask_about_sighting(ws, sighting, source_skill=source_skill),
                **dropped}
    matches = list_same_name_people(ws, name)
    if matches:
        return {"status": "needs_confirm", "matches": matches, "record": None}
    refuse_single_word_name(name)
    _enforce_record_scope(ws, holder=source_skill, **scope)
    existing = find_existing_person(ws, name=name, email=observed)
    if existing:
        raise DuplicatePersonError(existing["id"], existing.get("canonical_name"))

    cluster, verdict = ir.judge_sighting(ws, sighting)
    if verdict["tier"] != "auto":
        return {**ir.ask_about_sighting(ws, sighting, source_skill=source_skill),
                **dropped}
    kept = verdict.get("email")
    seen_on = ir.cluster_observed_email(cluster)[1] or {}
    extra = {k: v for k, v in (("role", role or cluster.get("inferred_role")),
                               ("primary_org_id", primary_org_id),
                               ("account_address", account_address),
                               ("provenance", provenance),
                               ("source_ref", source_ref)) if v}
    # cr1#1011: an add through the door carries its own undo batch on the
    # `person_created` row (the ATTENDEE1 stamp), so `brain_undo.undo_batch`
    # archives it. Before, a door add from one sighting left no row a batch
    # could reach, and reversibility is what licenses the automatic tier.
    import secrets

    # A bulk import (train 2 part 3c) hands its own batch, so one undo takes
    # back the people it added with the facts it wrote.
    batch_id = brain_batch_id or (
        "pdoor_" + _clock_now(ws).strftime("%Y%m%dT%H%M%SZ") + "_"
        + secrets.token_hex(3))
    answer = auto_add_person(
        ws, canonical_name=name, email=kept, source_skill=source_skill,
        email_provenance=(email_provenance if kept == address else
                          {"via": "person_proposal",
                           "proposal_seq": seen_on.get("seq"),
                           "source_ref": seen_on.get("source_ref")}),
        source_identifiers=ir.cluster_source_identifiers(cluster, ws),
        brain_batch_id=batch_id,
        brain_change_class="person_org_creation_structured_fact", **extra)
    if answer.get("status") == "added":
        answer = {**answer, "batch_id": batch_id}
        ir.close_sightings(ws, cluster, answer["record"]["id"],
                           source_skill=source_skill)
    return {**answer, **dropped}


def door_auto_add_person(
    workspace_root: str | Path,
    *,
    canonical_name: str,
    email: str | None = None,
    email_provenance: dict | str | None = None,
    role: str | None = None,
    primary_org_id: str | None = None,
    provenance: dict | None = None,
    source_ref: str | None = None,
    account_address: str | None = None,
    source_kind: str | None = None,
    source_user_id: str | None = None,
    source_company: str | None = None,
    evidence: str | None = None,
    source_skill: str = DOOR_SOURCE_SKILL,
) -> dict:
    """The add a model judged, through the writer door: the same-name gate,
    then the two-source guard (`_add_on_the_guard`, cr1#825). Answers `ok:
    true` with `status` `added`, `needs_confirm` (nothing written), `asked`
    (the name went on the queue as a sighting, `already_asked` when it held
    one like it), `already_answered` (the owner has answered this name, no
    question is open, nothing written) or `on_file` (the source's id or an
    address is this person's, nothing written), or `ok: false` with the create
    refusals `door_create_person` names, nothing written.

    `source_kind` is the kind of record the mention came from
    (`confirm_flow.PERSON_SOURCE_KINDS`). A known `source_ref` scheme wins
    over it, no `source_ref` is no source, and one pointer is one source
    whatever kind it is called. `source_user_id` and `source_company` are the source's own fields
    for this person. `role` and `primary_org_id` go on the record and count
    for nothing here: a title is no identifier and the org is the model's
    pick."""
    return _guarded_add(
        workspace_root, canonical_name=canonical_name, email=email,
        email_provenance=email_provenance, role=role,
        primary_org_id=primary_org_id, provenance=provenance,
        source_ref=source_ref, account_address=account_address,
        source_kind=source_kind, source_user_id=source_user_id,
        source_company=source_company, evidence=evidence,
        source_skill=source_skill)


def _guarded_add(workspace_root, *, brain_batch_id=None, **kwargs) -> dict:
    """`door_auto_add_person`'s body, with the batch a bulk import hands in."""
    scope_error = _account_scope_error()
    try:
        answer = _add_on_the_guard(workspace_root, brain_batch_id=brain_batch_id,
                                   **kwargs)
    except DuplicatePersonError as exc:
        return {"ok": False, "reason": "duplicate",
                "existing_id": exc.person_id,
                "canonical_name": exc.canonical_name,
                "line": DOOR_DUPLICATE_LINE}
    except MultipleCandidatesError as exc:
        return {"ok": False, "reason": "ambiguous",
                "candidates": _door_candidates(exc.candidates)}
    except SingleWordNameRefused as exc:
        return {"ok": False, "reason": "single_word_name", "line": exc.line}
    except scope_error as exc:
        return {"ok": False, **_scope_refusal(exc)}
    return {"ok": True, **answer}


# ---------------------------------------------------------------------------
# BULK IMPORT OF PERSON FACTS (cr1#1012 train 2 part 3c; #110's bulk import)
#
# Moves a workspace's CRM facts in: a JSON list of rows, each naming a person
# and any of `category`, `introduced_by` and `phones`. Each fact goes through
# the part 3b writer that owns it, so the checks, the rows and the put-backs
# are that writer's own. Every row of one import shares ONE batch, so a
# single `undo` takes the whole import back. A re-run writes nothing it
# already wrote (each writer answers `unchanged`): the import is idempotent.
#
# A row is all or nothing: one fact the writer would refuse skips the whole
# row, with the reason, and the rest of the list goes on.
#
# A row whose person is not on file is a sighting, judged by the guard
# `door_auto_add_person` holds. Owner ruling C1 (cr1#1011): a person seen once
# by full name is added without asking only when a task board, deal or
# contract source states their company. Added, their facts land in the same
# batch; otherwise the name goes on the queue as a question and the row's
# facts wait for a re-run. The row's email is used to find someone on file,
# never as evidence for an add: a list is not an observed address. The undo
# takes back every fact and every person the import added; a question it
# raised stays on the queue to be answered or dismissed (the guard's own rows
# carry no batch).
#
# Not here: whole people from a list (emails, roles, companies) are cr1#189,
# and contact files are cr1#506. An import never clears a fact either: a
# missing or empty value leaves what is on file alone.
# ---------------------------------------------------------------------------

IMPORT_BATCH_PREFIX = "pimp_"
IMPORT_MAX_ROWS = 2000
IMPORT_FACT_KEYS = ("category", "introduced_by", "phones")
IMPORT_WHO_KEYS = ("person_id", "name", "email")
IMPORT_SOURCE_KEYS = ("source_ref", "source_kind", "source_company")
IMPORT_ROW_KEYS = IMPORT_WHO_KEYS + IMPORT_FACT_KEYS + IMPORT_SOURCE_KEYS
IMPORT_INTRO_WHO_KEYS = ("person_id", "name", "email")

IMPORT_LINES = {
    "no_rows": "Nothing was imported, because no list of people was given.",
    "too_many": (f"Nothing was imported, because the list is longer than "
                 f"{IMPORT_MAX_ROWS} rows. Split it and import each part."),
    "bad_path": ("Nothing was imported, because that list could not be read "
                 "from inside the workspace."),
    "bad_row": "Skipped, because the row is not a person with facts.",
    "not_a_fact": ("Skipped. Only a person's category, who introduced them and "
                   "their phone numbers are imported here; adding whole people "
                   "from a list is not built yet."),
    "no_person": "Skipped, because the row names nobody.",
    "no_facts": "Skipped, because the row has no category, introducer or phone number.",
    "not_on_file": ("Skipped, because that person is not on file and the row "
                    "names no source to judge them by."),
    "ambiguous": "Skipped, because that name fits more than one person. Give the id.",
    "one_word": ("Skipped, because one word is not enough to be sure who that "
                 "is. Give the full name or the id."),
    "already_answered": ("Skipped, because you have already answered about that "
                         "name, so it is not asked again. If they belong on file, "
                         "add them, then import again."),
    "write_failed": ("Stopped on this row, because the record could not be "
                     "saved. Anything already written is in the import's undo."),
    "merged": ("Skipped, because that record was merged into another. Use the "
               "record it was merged into."),
    "introducer_not_found": ("Skipped, because the person named as the "
                             "introducer is not on file."),
    "introducer_ambiguous": ("Skipped, because the introducer's name fits more "
                             "than one person. Give their id."),
    "asked": ("Not yet: that person is not on file, so the name went to you as "
              "a question. Import the list again once you have answered."),
    "needs_confirm": ("Not yet: someone with that name is already on file. Say "
                      "whether it is them, then import again."),
}


def _import_line(reason: str) -> str:
    return IMPORT_LINES.get(reason, IMPORT_LINES["bad_row"])


def _skip(reason: str, line: str | None = None, **extra) -> dict:
    return {"status": "skipped", "reason": reason,
            "line": line or _import_line(reason), **extra}


def _import_rows_from(workspace_root: Path, rows, rows_path):
    """(rows, None) or (None, refusal)."""
    if rows is None and rows_path:
        try:
            root = Path(workspace_root).resolve()
            source = (root / str(rows_path)).resolve()
            source.relative_to(root)
            rows = json.loads(source.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None, {"ok": False, "reason": "bad_path",
                          "line": _import_line("bad_path")}
        if isinstance(rows, dict):
            rows = rows.get("rows")
    if not isinstance(rows, list) or not rows:
        return None, {"ok": False, "reason": "no_rows", "line": _import_line("no_rows")}
    if len(rows) > IMPORT_MAX_ROWS:
        return None, {"ok": False, "reason": "too_many", "line": _import_line("too_many")}
    return rows, None


def _import_who(workspace_root: Path, people: list, who: dict):
    """(record, None) for the person a row or an introducer names, (None,
    "not_on_file"), (None, "ambiguous") or (None, "merged")."""
    pid = str(who.get("person_id") or "").strip()
    if pid:
        rec = next((p for p in people if p.get("id") == pid), None)
    else:
        name = str(who.get("name") or "").strip() or None
        email = str(who.get("email") or "").strip() or None
        if not name and not email:
            return None, "no_person"
        try:
            rec = find_existing_person(workspace_root, name=name, email=email)
        except MultipleCandidatesError:
            return None, "ambiguous"
        # One word is never enough to be sure who is meant: part of several
        # names it fits more than one person, part of one it is still a guess.
        if rec is None and name and len(name.split()) == 1:
            fits = list_same_name_people(workspace_root, name)
            if len(fits) > 1:
                return None, "ambiguous"
            if fits:
                return None, "one_word"
    if rec is None:
        return None, "not_on_file"
    if str(rec.get("status") or "").lower() in ("merged", "deleted"):
        return None, "merged"
    return rec, None


def _import_facts_of(row: dict) -> dict:
    """The facts a row carries, empty values left out."""
    out = {}

    def given(v) -> bool:
        return v is not None and not (isinstance(v, str) and not v.strip())

    if given(row.get("category")):
        out["category"] = row["category"]
    if isinstance(row.get("introduced_by"), dict) and row["introduced_by"]:
        out["introduced_by"] = row["introduced_by"]
    elif row.get("introduced_by") not in (None, "", {}):
        out["introduced_by"] = row["introduced_by"]  # refused when checked
    phones = row.get("phones")
    if isinstance(phones, str):
        phones = [phones]
    if isinstance(phones, list):
        phones = [p for p in phones if given(p)]
        if phones:
            out["phones"] = phones
    elif given(phones):
        out["phones"] = [phones]
    return out


def _import_plan(workspace_root: Path, people: list, target: dict, facts: dict,
                 now_iso: str | None):
    """[(fact, value, would)] for each fact, `would` being `set` or
    `unchanged`; or raises `PersonFieldRefused` for the first fact the
    writer would refuse, with the reason."""
    pid = target["id"]
    plan = []
    if "category" in facts:
        new = _checked_field_value(people, pid, "category", facts["category"],
                                   now_iso, workspace_root)
        same = "category" in target and target.get("category") == new
        plan.append(("category", new, "unchanged" if same else "set"))
    if "introduced_by" in facts:
        given = facts["introduced_by"]
        if not isinstance(given, dict):
            raise PersonFieldRefused("bad_value", DOOR_BAD_VALUE_LINES["introduced_by"])
        who = {k: given.get(k) for k in IMPORT_INTRO_WHO_KEYS}
        rec, why = _import_who(workspace_root, people, who)
        if rec is None:
            reason = ("introducer_ambiguous" if why in ("ambiguous", "one_word")
                      else "introducer_not_found")
            raise PersonFieldRefused(reason, _import_line(reason))
        value = {k: v for k, v in given.items() if k not in IMPORT_INTRO_WHO_KEYS}
        value["person_id"] = rec["id"]
        new = _checked_field_value(people, pid, "introduced_by", value,
                                   now_iso, workspace_root)
        same = ("introduced_by" in target
                and _same_fact("introduced_by", target.get("introduced_by"), new))
        plan.append(("introduced_by", value, "unchanged" if same else "set"))
    mine = {_phone_key(x) for x in (target.get("phones") or []) if isinstance(x, str)}
    for phone in facts.get("phones") or []:
        norm = normalize_phone(phone)
        if norm is None:
            raise PersonFieldRefused("bad_phone", DOOR_BAD_PHONE_LINE)
        key = _phone_key(norm)
        if key not in mine and any(
                p.get("id") != pid and any(_phone_key(x) == key for x in
                                           (p.get("phones") or []) if isinstance(x, str))
                for p in people):
            raise PersonFieldRefused("phone_taken", DOOR_PHONE_TAKEN_LINE)
        plan.append(("phones", norm, "unchanged" if key in mine else "set"))
        mine.add(key)
    return plan


def _import_write(workspace_root: Path, pid: str, plan: list, *, batch_id: str,
                  source_skill: str, now_iso: str | None) -> list:
    out = []
    for fact, value, _would in plan:
        if fact == "phones":
            done = attach_phone(workspace_root, pid, value, source_skill=source_skill,
                                brain_batch_id=batch_id, now_iso=now_iso)
            out.append({"fact": "phone", "value": done["phone"],
                        "status": "unchanged" if done["status"] == "unchanged" else "set"})
        else:
            done = set_person_field(workspace_root, pid, field=fact, value=value,
                                    source_skill=source_skill,
                                    brain_batch_id=batch_id, now_iso=now_iso)
            out.append({"fact": fact, "status": done["status"]})
    return out


def _import_row(workspace_root: Path, i: int, row, *, batch_id: str,
                source_skill: str, preview: bool, now_iso: str | None) -> dict:
    if not isinstance(row, dict):
        return {"row": i, **_skip("bad_row")}
    extra = sorted(k for k in row if k not in IMPORT_ROW_KEYS)
    if extra:
        return {"row": i, **_skip("not_a_fact"), "keys": extra}
    facts = _import_facts_of(row)
    if not facts:
        return {"row": i, **_skip("no_facts")}
    people = entities_collection(_load_entities(workspace_root), "people")
    target, why = _import_who(workspace_root, people, row)
    head = {"row": i, "name": str(row.get("name") or "")}
    if why in ("no_person", "ambiguous", "one_word", "merged"):
        return {**head, **_skip(why)}
    if target is None and str(row.get("person_id") or "").strip():
        return {**head, **_skip("not_on_file", DOOR_UNKNOWN_PERSON_LINE)}
    added = None
    if target is None:
        if not row.get("source_ref"):
            return {**head, **_skip("not_on_file")}
        # The facts are checked before the guard runs, so a row the writers
        # would refuse adds nobody (all or nothing holds for the add too).
        try:
            _import_plan(workspace_root, people, {"id": None}, facts, now_iso)
        except PersonFieldRefused as exc:
            return {**head, **_skip(exc.reason, exc.line)}
        if preview:
            return {**head, "status": "would_judge",
                    "line": ("Not on file: the import would judge this name "
                             "by its source before writing anything.")}
        answer = _guarded_add(
            workspace_root, brain_batch_id=batch_id,
            canonical_name=str(row.get("name") or ""), email=None,
            email_provenance=None, role=None, primary_org_id=None,
            provenance=None, source_ref=row.get("source_ref"),
            account_address=None, source_kind=row.get("source_kind"),
            source_user_id=None, source_company=row.get("source_company"),
            evidence=None, source_skill=source_skill)
        if not answer.get("ok"):
            return {**head, **_skip(answer.get("reason") or "bad_row",
                                    answer.get("line"))}
        status = answer.get("status")
        if status == "already_answered":
            return {**head, **_skip("already_answered")}
        if status in ("asked", "already_asked"):
            return {**head, "status": "asked", "line": _import_line("asked")}
        if status == "needs_confirm":
            return {**head, "status": "asked", "reason": "needs_confirm",
                    "line": _import_line("needs_confirm")}
        pid = answer.get("person_id") or (answer.get("record") or {}).get("id")
        people = entities_collection(_load_entities(workspace_root), "people")
        target = next((p for p in people if p.get("id") == pid), None)
        if target is None:
            return {**head, **_skip("not_on_file")}
        added = status == "added"
    head["person_id"] = target["id"]
    head["name"] = str(target.get("canonical_name") or head["name"])
    try:
        plan = _import_plan(workspace_root, people, target, facts, now_iso)
    except PersonFieldRefused as exc:
        return {**head, **_skip(exc.reason, exc.line), **({"added": True} if added else {})}
    if preview:
        return {**head, "status": "preview",
                "facts": [{"fact": "phone" if f == "phones" else f, "would": w}
                          for f, _v, w in plan]}
    try:
        written = _import_write(workspace_root, target["id"], plan,
                                batch_id=batch_id, source_skill=source_skill,
                                now_iso=now_iso)
    except PersonFieldRefused as exc:
        return {**head, **_skip(exc.reason, exc.line)}
    except _account_scope_error() as exc:
        said = _scope_refusal(exc)
        return {**head, **_skip(said["reason"], said["line"])}
    except (ValueError, OSError, KeyError):
        return {**head, **_skip("write_failed"), **({"added": True} if added else {})}
    changed = added or any(f["status"] != "unchanged" for f in written)
    return {**head, "status": "written" if changed else "unchanged",
            "facts": written, **({"added": True} if added else {})}


def _batch_landed(workspace_root: Path, batch_id: str) -> bool:
    """True when any row in the log carries this import's batch: an add whose
    row was then skipped still needs its undo named."""
    try:
        with open(_events_path(workspace_root), encoding="utf-8") as fh:
            return any(batch_id in line for line in fh)
    except OSError:
        return True


def import_person_facts(workspace_root: str | Path, rows: list, *,
                        source_skill: str = "people_writer",
                        preview: bool = False,
                        now_iso: str | None = None) -> dict:
    """Import a list of person facts (the block comment above). Answers
    `{ok: true, preview, batch_id, counts, rows}`, `batch_id` null when
    nothing was written; each row says `written`, `unchanged`, `asked`,
    `skipped` (with `reason` and one `line`), or in a preview `preview` /
    `would_judge`. A preview writes nothing at all."""
    workspace_root = Path(workspace_root)
    batch_id = _fact_batch_id(IMPORT_BATCH_PREFIX, now_iso, workspace_root)
    results = []
    for i, row in enumerate(rows):
        try:
            results.append(_import_row(workspace_root, i, row, batch_id=batch_id,
                                       source_skill=source_skill, preview=preview,
                                       now_iso=now_iso))
        except PersonFieldRefused as exc:
            results.append({"row": i, **_skip(exc.reason, exc.line)})
        except (ValueError, OSError):
            results.append({"row": i, **_skip("write_failed")})
    counts: dict[str, int] = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    wrote = not preview and _batch_landed(workspace_root, batch_id)
    out = {"ok": True, "preview": preview, "batch_id": batch_id if wrote else None,
           "counts": counts, "rows": results}
    if wrote:
        out["undo_line"] = "Say undo to take this whole import back."
    return out


def door_import_person_facts(workspace_root: str | Path, *, rows: list | None = None,
                             rows_path: str | None = None, preview: bool = False,
                             source_skill: str = DOOR_SOURCE_SKILL) -> dict:
    """`import_person_facts` through the writer door. `rows` is the list
    itself; a long list is landed in the workspace first and named by
    `rows_path` (workspace-relative), because the door's argument fence caps
    what it walks. `preview: true` answers what each row would do and writes
    nothing."""
    workspace_root = Path(workspace_root)
    found, refusal = _import_rows_from(workspace_root, rows, rows_path)
    if refusal:
        return refusal
    return import_person_facts(workspace_root, found, source_skill=source_skill,
                               preview=bool(preview))


# ---------- CLI ----------

def _parse_kv(items: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for item in items:
        if "=" not in item:
            raise SystemExit(f"bad key=value arg: {item!r}")
        k, v = item.split("=", 1)
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Canonical writer for person records in entities.json."
    )
    parser.add_argument("--workspace", required=True, help="Workspace root.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_find = sub.add_parser("find", help="Look up an existing person.")
    p_find.add_argument("--name")
    p_find.add_argument("--email")
    p_find.add_argument("--alias", action="append", default=[])

    p_create = sub.add_parser("create", help="Create a new person record.")
    p_create.add_argument("--canonical-name", required=True)
    p_create.add_argument("--primary-org-id")
    p_create.add_argument("--email")
    p_create.add_argument("--role")
    p_create.add_argument("--notes")
    p_create.add_argument("--alias", action="append", default=[])
    p_create.add_argument("--first-seen")
    p_create.add_argument("--source-skill", default="people_writer-cli")
    p_create.add_argument("--skip-dedup", action="store_true")

    p_update = sub.add_parser("update", help="Update fields on an existing person.")
    p_update.add_argument("--id", required=True)
    p_update.add_argument("--field", action="append", default=[],
                          help="key=value, repeatable. JSON values supported.")
    p_update.add_argument("--source-skill", default="people_writer-cli")

    p_merge = sub.add_parser("merge", help="Merge duplicate into keeper.")
    p_merge.add_argument("--keep-id", required=True)
    p_merge.add_argument("--duplicate-id", required=True)
    p_merge.add_argument("--source-skill", default="people_writer-cli")

    p_repair = sub.add_parser("repair", help="Repair a malformed record in place.")
    p_repair.add_argument("--id", required=True)
    p_repair.add_argument("--rename", action="append", default=[],
                          help="old_key=new_key, repeatable.")
    p_repair.add_argument("--drop", action="append", default=[],
                          help="field name, repeatable.")
    p_repair.add_argument("--set", dest="setters", action="append", default=[],
                          help="key=value, repeatable. JSON values supported.")
    p_repair.add_argument("--source-skill", default="people_writer-cli")

    args = parser.parse_args()
    ws = Path(args.workspace)

    if args.cmd == "find":
        result = find_existing_person(ws, name=args.name, email=args.email, aliases=args.alias)
        print(json.dumps(result, indent=2) if result else "null")
        return 0 if result else 1

    if args.cmd == "create":
        try:
            record = create_person(
                ws,
                canonical_name=args.canonical_name,
                primary_org_id=args.primary_org_id,
                email=args.email,
                role=args.role,
                notes=args.notes,
                aliases=args.alias or None,
                first_seen=args.first_seen,
                source_skill=args.source_skill,
                skip_dedup=args.skip_dedup,
            )
        except DuplicatePersonError as e:
            print(f"DUPLICATE {e.person_id} {e.canonical_name}", file=sys.stderr)
            return 2
        print(json.dumps(record, indent=2))
        return 0

    if args.cmd == "update":
        record = update_person(ws, args.id,
                               source_skill=args.source_skill,
                               **_parse_kv(args.field))
        print(json.dumps(record, indent=2))
        return 0

    if args.cmd == "merge":
        from person_merge import merge_people  # S0-P1: the one merge entry
        res = merge_people(ws, args.keep_id, args.duplicate_id,
                           source_skill=args.source_skill)
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "repair":
        renames = dict(item.split("=", 1) for item in args.rename) if args.rename else None
        record = repair_person(ws, args.id,
                               field_renames=renames,
                               drop_fields=args.drop or None,
                               set_fields=_parse_kv(args.setters) or None,
                               source_skill=args.source_skill)
        print(json.dumps(record, indent=2))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
