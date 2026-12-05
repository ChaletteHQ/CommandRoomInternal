#!/usr/bin/env python3
"""
commitment_state.py — THE commitment-state projector (Phase 2 Stage A, 2026-07).

WHY THIS EXISTS
===============
Surfaces disagreed on the one number that matters: within 24 hours of the
2026-07-01 audit, COMMITMENT_AGING said 104 open, MASTER_TRACKER said 54, and a
live cru_match replay said 105. Bug #85 (coach 4 vs brief 18) already proved
customers notice. The root cause is N aggregators: every surface re-derived
"how many commitments are open" with its own filters.

This module is the single projector for commitment state (Build Guide
2026-07-01 §4 Phase 2 Stage A). It absorbs brief_state.py (v3.14.8+), which
was already the deterministic commitment-state computer for the morning brief
and the commitments orchestrator — brief_state.py remains as a compat shim
importing from here, so every existing caller keeps working forever.

THE TWO CONTRACTS
=================
1. **One open set.** `load_open_commitments` (re-exported from cru_match,
   where the loader lives next to the shape-alias helpers it depends on) is
   the only definition of "open commitment". As of Stage A the loader also
   folds `commitment_updated` deferrals (data.new_due) into the effective
   due date — see cru_match.load_open_commitments — so a deferred item stops
   rendering overdue. Before Stage A those events were write-only: written by
   the orchestrator's `push to [date]` verb and the CRU schedule-shift path,
   read by nothing.
2. **One counting API.** `commitment_counts(workspace_root)` (I/O wrapper)
   and `count_commitments(open_commitments, ...)` (pure, same math) are the
   ONLY place open/overdue/undated/by-direction counts come from. Every
   surface that renders a commitment count — MASTER_TRACKER renderer,
   COMMITMENT_AGING, morning-brief header, coach headline, the Commitments
   orchestrators, value surfaces — MUST call one of them. The
   acceptance test is tests/run_commitment_state_test.py; it fails when a
   counting surface reads around this module.

`compute_brief_state` (below, promoted from brief_state.py) computes its
`counts` block through `count_commitments`, so the brief header, the coach
headline, and `commitment_counts()` are the same number by construction.

THE DROP RULES (why a "you owe" item does NOT surface under Needs Attention)
===========================================================================
Applied in priority order; first match wins and is recorded in `dropped` for
auditability:

1. calendar_action — a calendar event with the counter-party fulfills a
   scheduling commitment (delegates to cru_match Path 5). Closes the v3.14.7
   bug at the surfacing layer regardless of whether the daily resolver has run.
2. email_reply — the linked thread's latest message is FROM the user; they
   already replied, so the ball is not on them (morning-briefing Step 3c).
3. recent_activity — the linked thread had ANY activity in the last 7 days; the
   work is probably done but not formally closed, so surfacing it as overdue is
   noise (morning-briefing Step 3b 7-day stopgap).

Header counts (you owe / they owe / stuck) count ALL open commitments and are
NOT affected by the drops — the header preserves true workspace state; only the
surfaced Needs-Attention list is filtered. This matches the pre-existing
contract in morning-briefing Step 3b.

Pure functions over data the caller supplies (no connector I/O; the only file
I/O lives in the explicitly-named `commitment_counts` /
`compute_and_log_brief_state` / `latest_brief_state_event` wrappers).
"""
from __future__ import annotations
try:
    from text_clip import clip  # noqa: E402
except ImportError:  # pragma: no cover — direct-path fallback
    import sys as _sys_tc
    from pathlib import Path as _Path_tc
    _sys_tc.path.insert(0, str(_Path_tc(__file__).resolve().parent))
    from text_clip import clip  # noqa: E402

import datetime
import re
import sys
import unicodedata
from typing import Any, Iterable, Optional

# Reuse the canonical shape-aware readers + the calendar matcher so there is ONE
# definition of "open commitment", "owner", "due", and "calendar fulfills this".
try:
    from cru_match import (
        _commitment_field,
        _commitment_id,
        _is_pending_review,
        load_open_commitments,
        match_calendar_to_commitments,
        partition_subitems,
    )
except ImportError:
    from pathlib import Path as _Path

    sys.path.insert(0, str(_Path(__file__).resolve().parent))
    from cru_match import (
        _commitment_field,
        _commitment_id,
        _is_pending_review,
        load_open_commitments,
        match_calendar_to_commitments,
        partition_subitems,
    )

# PROV1 — the close-family source pointer. Every closer canonicalizes through
# Layer A4 (connector_adapters.provenance) before append, so `data.source_ref`
# is a resolvable key and never a raw spelling a reader has to re-normalize.
try:
    from connector_adapters.provenance import (  # noqa: E402
        PROVENANCE_MISSING_KEY,
        REF_GRAIN_KEY,
        REF_GRAIN_SURFACE_MINTED,
        SOURCE_REF_KEY,
        SourceRefError,
        close_provenance_fields,
        dedup_key_of,
    )
except ImportError:  # pragma: no cover — direct-path fallback
    from pathlib import Path as _Path_pv

    sys.path.insert(0, str(_Path_pv(__file__).resolve().parent))
    from connector_adapters.provenance import (  # noqa: E402
        PROVENANCE_MISSING_KEY,
        REF_GRAIN_KEY,
        REF_GRAIN_SURFACE_MINTED,
        SOURCE_REF_KEY,
        SourceRefError,
        close_provenance_fields,
        dedup_key_of,
    )


def _now_iso() -> str:
    """UTC to the second — the resolution every minted receipt in this codebase
    already uses (`needs_review_queue._now_iso`, `watch_gate._now_iso`). Kept as
    a module-level name so a test can drive the clock at one seam instead of
    monkeypatching `datetime`."""
    return datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _mint_surface_ref(source_skill, now_iso=None) -> str:
    """THE minted floor pointer: `session:<surface>:<instant>` (SPEC PROVMINT1
    §2-1). ONE helper, ONE home — every writer that needs this shape calls
    here, and no module outside this one spells it locally.

    WHY IT IS REAL PROVENANCE, not a placebo. It names WHO closed the item
    (the surface the gesture arrived on) and WHEN (to the second). That is a
    smaller grain than `gmail:<message-id>` — it points at the act rather than
    at an artifact — but it is a true fact about the close, and it is the only
    fact available when a human types "mark done" in a chat. The grain marker
    (`_minted_pointer_fields`) is what stops a reader mistaking it for the
    bigger thing.

    THE TIME COMPONENT IS LOAD-BEARING, not decoration. Without it every close
    a surface ever performs carries one identical string, which resolves to
    nothing and still counts as `with_pointer` in
    `closure_index.pointer_coverage` — a constant that inflates the very metric
    the provenance work exists to produce (review F-2, and the EODFIX1 per-day
    `pack_run` constant, both of that class).

    `now_iso`: the caller's own gesture instant. Passed by every caller that
    performs ONE act over MANY ids, so the batch reads as one act rather than
    N; omitted only when the writer genuinely is the gesture.
    """
    skill = str(source_skill or "").strip() or "unknown-surface"
    return f"session:{skill}:{now_iso or _now_iso()}"


def _minted_pointer_fields(source_skill, now_iso=None) -> dict:
    """The minted ref PLUS its grain marker — the two halves are one shape and
    are never written apart. A minted pointer with no marker is exactly the
    silent coverage inflation §0-1 refuses; a marker with no pointer is a
    field naming nothing."""
    fields = close_provenance_fields(_mint_surface_ref(source_skill, now_iso))
    fields[REF_GRAIN_KEY] = REF_GRAIN_SURFACE_MINTED
    return fields


def _close_pointer_fields(source_ref=None, extra_data=None, *,
                          default_provider=None, mint_for=None, now_iso=None) -> dict:
    """The pointer fragment for ONE close-family write (PROV1 §3.2, PROVMINT1
    §2-1).

    Resolution order — CALLER FIRST, THEN THE FLOOR. This is the same
    prefer-the-better-ref-then-mint shape `watch_gate.confirm_review_rows`
    already used at its own call site; it is generalized here rather than
    forked, so there is one answer to "what pointer does this write carry":

      1. the explicit `source_ref` argument;
      2. a pointer the caller threaded through `extra_data` (the chat-reconcile
         leg has carried one there since CHATSCAN1 — it must not be re-marked
         just because the parameter is newer than the caller);
      3. `mint_for` → the minted surface receipt + its grain marker;
      4. nothing (no `mint_for`) → the honest `provenance_missing` marker.

    A writer that passes `mint_for` can never reach shape 4 — that is the whole
    inversion: prose ASKS for the better pointer, and the module catches what
    prose misses, instead of the pointer existing only where a caller
    remembered it.

    Raises SourceRefError BEFORE the writer lock is taken, so a malformed
    pointer refuses without touching the file.
    """
    ref = source_ref
    if ref is None and isinstance(extra_data, dict):
        ref = extra_data.get(SOURCE_REF_KEY)
    if mint_for and (ref is None or (isinstance(ref, str) and not ref.strip())):
        return _minted_pointer_fields(mint_for, now_iso)
    return close_provenance_fields(ref, default_provider=default_provider)


def _title_snapshot(commitment_event) -> dict:
    """`{"title": <the commitment's title>}`, or `{}` (SPEC EODFIX1 §2-2).

    A tombstone that names only an id is a tombstone every downstream reader
    has to join back to the log to render. Every other win writer stamps the
    name of the thing it moved; this one never did, which is why the End of
    Day's wins block was structurally blind to closes (`_WIN_SPECS`).

    SNAPSHOT, not a pointer: it records what the commitment was CALLED at the
    moment it closed. A later retitle does not rewrite history, and a reader
    that wants the current title still has the id.

    Absent or empty title → no key at all. An empty string would satisfy the
    presence checks downstream and render as a nameless row, which is the
    defect wearing the fix's clothes.
    """
    title = _commitment_field(commitment_event, "title")
    if isinstance(title, str) and title.strip():
        return {"title": clip(title.strip())}
    return {}


RECENT_ACTIVITY_WINDOW_DAYS = 7

# Read-side kind default: commitments written before the Phase 1 gate carry no
# data.kind; they are promises (the behavior-preserving default the gate also
# stamps). Old shapes stay readable forever — never backfill kind on disk.
KIND_DEFAULT = "promise"


def _parse_date(value: Optional[str]) -> Optional[datetime.date]:
    """Best-effort parse of a due-date / timestamp string to a date. Accepts
    full ISO timestamps ("2026-05-29T08:00:00Z") and bare dates ("2026-05-29").
    Returns None if unparseable — callers treat None as "no known due date"
    (never overdue), the conservative choice.
    """
    if not value or not isinstance(value, str):
        return None
    head = value.strip()[:10]
    try:
        return datetime.date.fromisoformat(head)
    except ValueError:
        return None


def is_overdue(due_value: Optional[str], now_iso: str) -> bool:
    """True iff `due_value` parses to a date strictly before today's date.
    Unparseable / missing due → False (an undated commitment is not overdue).
    """
    due = _parse_date(due_value)
    if due is None:
        return False
    today = _parse_date(now_iso)
    if today is None:
        return False
    return due < today


def overdue_days(due_value: Optional[str], now_iso: str):
    """How many whole days past its due date an item is, or None when it is
    not overdue at all (SPEC OVERDUE1 DD-3).

    Deliberately the SAME parse and the SAME "strictly before today" boundary
    `is_overdue` uses, and deliberately in this module rather than in the
    surface that needs it: two derivations of "how late is this" is how a row
    renders `overdue: True` beside "0 days overdue". `None` for a missing,
    unparseable, or not-yet-due date — the caller's threshold comparison then
    fails closed (an item with no known age never crosses a fatigue bar).
    """
    due = _parse_date(due_value)
    if due is None:
        return None
    today = _parse_date(now_iso)
    if today is None:
        return None
    delta = (today - due).days
    return delta if delta > 0 else None


def _age_in_days(ts_value: Optional[str], now_iso: str):
    """Whole days between a capture's ts and now, or None when either end is
    unparseable. Date-granular on purpose: the brief's lane ranks by age band,
    and an hours-precise age would reorder the list between two fires on the
    same day for no reason a reader could see."""
    when = _parse_date(ts_value)
    today = _parse_date(now_iso)
    if when is None or today is None:
        return None
    return max(0, (today - when).days)


def commitment_kind(ev: dict) -> str:
    """Read a commitment event's `data.kind`, defaulting missing/empty to
    `promise` (pre-Phase-1 events carry no kind; they are promises)."""
    d = ev.get("data") or {}
    kind = d.get("kind")
    return kind if isinstance(kind, str) and kind else KIND_DEFAULT


def later_route(ev: dict, user_person_id) -> str:
    """t3 FB-3 (M ruling 2026-07-16): where a row's 'Later…' click lands.

    Returns "defer" when the item is the user's own (owner_id == the primary
    user — a due-date shift is meaningful, dispatch writes commitment_updated
    with data.new_due) and "snooze" for everything else (owed-to-you /
    unowned / visibility-only — shifting a date the counterparty owns would
    rewrite THEIR commitment from a view-management click; the truthful
    action is a chat_dismissal carrying data.snooze_until via the mute
    ledger: the item stays open and simply stops rendering until the date).

    Same ownership test count_commitments uses for the you-owe bucket. An
    unresolvable primary user (None) degrades to "snooze" — never mutate a
    due date on an item we can't prove is the user's own.
    """
    owner = _commitment_field(ev, "owner_id")
    if owner and user_person_id and owner == user_person_id:
        return "defer"
    return "snooze"


def _now_calendar_day(now_iso, workspace_path=None):
    """The calendar day `now_iso` falls on WHERE THE USER IS — the anchor for
    "N days from today" (REVIEW_CUTC_2026-09-06 F-4; the HYGIENE9 R4 class).

      - a bare `YYYY-MM-DD` → that day (a value that never carried a time is
        not shifted);
      - a timestamp with a workspace → the day in the workspace timezone
        (`tz.to_local`, naive read as UTC per its contract): an evening push
        stamped `2026-09-07T01:30:00Z` is 18:30 PT on Sep 6, and "7" counts
        from Sep 6 — never from the next UTC day;
      - a timestamp with no workspace (or a tz that cannot resolve) → the day
        in the offset the input carried, the same rule `_later_when` and
        `due_reanchor.render_moved_phrase` use — never a UTC re-slice of an
        offset-carrying stamp;
      - unparseable → None.
    """
    raw = str(now_iso or "").strip()
    if not raw:
        return None
    if len(raw) == 10 and raw.count("-") == 2:
        return _parse_date(raw)
    if workspace_path is not None:
        try:
            from tz import to_local
            local = to_local(raw, workspace_path=workspace_path)
            if local is not None:
                return local.date()
        except Exception:
            pass
    try:
        return datetime.datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except (TypeError, ValueError):
        return _parse_date(raw)


def parse_later_when(text, now_iso: str, workspace_path=None):
    """Deterministic slice of the 'Later…' when-input (t3 FB-3): a bare
    number of days ("5", "5 days", "5d") or an ISO date ("2026-08-01",
    full timestamps accepted). Returns the target date as an ISO date
    string, or None when the text needs the orchestrator's natural-language
    date parsing ("next friday", "end of month") — None is a hand-off, not an
    error. A day word ("tomorrow", a weekday, "next week") is read here too
    (cr1#1658, `day_word`).

    A number parses as TODAY + N days, where today is the calendar day
    `now_iso` falls on in the WORKSPACE timezone when `workspace_path` is
    given (`_now_calendar_day` — REVIEW_CUTC F-4: the day used to be sliced
    off `now_iso` as given, so a UTC clock stamp after 17:00 PT counted from
    the next day and "7" on a Sunday evening landed on Monday). Callers pass
    the workspace root; `now_iso` may be the UTC clock stamp. 0 and negatives
    are rejected (None) so a typo like "-3" falls through to the NL layer's
    clearer error surface.
    """
    if not text or not isinstance(text, str):
        return None
    today = _now_calendar_day(now_iso, workspace_path)
    if today is None:
        return None
    s = text.strip().lower()
    m = re.fullmatch(r"(\d{1,3})\s*(?:d|day|days)?", s)
    if m:
        days = int(m.group(1))
        if days <= 0:
            return None
        return (today + datetime.timedelta(days=days)).isoformat()
    d = _parse_date(text.strip())
    if d is not None:
        return d.isoformat()
    md = _month_day(s, today)
    if md is not None:
        return md.isoformat()
    dw = day_word(s, today)
    if dw is not None:
        return dw.isoformat()
    return None


# cr1#1658 change 1: the day words the Hub's day buttons and a typed Later
# or Remind me use. Each names a day after today: "tomorrow"; a weekday
# ("thu", "Thursday", "this Thursday") is the next such day, a week out when
# today is that day; "next week" is the Monday of next week. "next Thursday"
# is left unread (it means this week's or next week's to different people),
# and so is any other phrase; None still hands off.
_WEEKDAYS = {w: i for i, names in enumerate(
    (("mon", "monday"), ("tue", "tues", "tuesday"), ("wed", "weds", "wednesday"),
     ("thu", "thur", "thurs", "thursday"), ("fri", "friday"),
     ("sat", "saturday"), ("sun", "sunday"))) for w in names}


def day_word(s, today):
    """The day a day word names, after `today`, or None (cr1#1658)."""
    s = " ".join(str(s or "").strip().lower().rstrip(".").split())
    if not s or today is None:
        return None
    if s == "tomorrow":
        return today + datetime.timedelta(days=1)
    if s == "next week":
        return today + datetime.timedelta(days=7 - today.weekday())
    if s.startswith("this "):
        s = s[5:]
    if s in _WEEKDAYS:
        ahead = (_WEEKDAYS[s] - today.weekday()) % 7
        return today + datetime.timedelta(days=ahead or 7)
    return None


# cr1#1292: a date typed as a month and a day ("Dec 1", "December 1st",
# "1 Dec", "Dec 1, 2027"). The Hub's Snooze box takes free text and has no
# natural-language layer behind it, so this is the whole reading there.
# Anything else (a weekday, "next week", a slashed date whose order is
# ambiguous) still hands off as None.
_MONTHS = {m: i for i, names in enumerate(
    (("jan", "january"), ("feb", "february"), ("mar", "march"),
     ("apr", "april"), ("may",), ("jun", "june"), ("jul", "july"),
     ("aug", "august"), ("sep", "sept", "september"), ("oct", "october"),
     ("nov", "november"), ("dec", "december")), start=1) for m in names}
_MONTH_RE = "(" + "|".join(sorted(_MONTHS, key=len, reverse=True)) + r")\.?"
_DAY_RE = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR_RE = r"(?:,?\s+(\d{4}))?"
_MONTH_DAY_RES = (
    (re.compile(rf"{_MONTH_RE}\s+{_DAY_RE}{_YEAR_RE}"), (1, 2, 3)),
    (re.compile(rf"{_DAY_RE}\s+(?:of\s+)?{_MONTH_RE}{_YEAR_RE}"), (2, 1, 3)),
)


def _month_day(s: str, today):
    """The day `s` names as a month and a day, or None. With no year it is
    the next such day on or after `today`; an impossible day is None."""
    for rx, (mi, di, yi) in _MONTH_DAY_RES:
        m = rx.fullmatch(s)
        if not m:
            continue
        month, day = _MONTHS[m.group(mi)], int(m.group(di))
        year = int(m.group(yi)) if m.group(yi) else today.year
        try:
            got = datetime.date(year, month, day)
        except ValueError:
            return None
        if not m.group(yi) and got < today:
            try:
                got = datetime.date(year + 1, month, day)
            except ValueError:
                return None
        return got
    return None


#: cr1#1292: a date that was typed but cannot be read is refused with a
#: question, never dropped. `{text}` is what was typed.
LATER_UNREADABLE_ASK = (
    'Which day should it come back? I could not read "{text}" as a date. '
    "Type a date like Dec 1, a day like Thursday, or a number of days. Nothing moved.")


def later_unreadable_ask(text) -> str:
    """The question a surface relays when `parse_later_when` could not read
    what was typed (cr1#1292). The typed text is quoted back, shortened."""
    shown = " ".join(str(text or "").split())[:60]
    return LATER_UNREADABLE_ASK.format(text=shown)


LATER_SNOOZE_VIA = "later"


def _later_when(when_iso: str) -> tuple:
    """`(calendar_day, utc_stamp)` for one Later… — the SAME input read the two
    ways its two legs need, from ONE parse.

      calendar_day  the date the user NAMED, in the offset their input carried
                    ("2026-07-22"). This is what `data.new_due` gets: a due
                    date is a calendar day, not an instant.
      utc_stamp     the same moment normalized to UTC in the exact shape the
                    mute ledger writes its own `snooze_until`
                    (`%Y-%m-%dT%H:%M:%SZ`), so one ledger holds one format.
                    This is what `data.snooze_until` gets: a mute expiring IS
                    an instant.

    THE TWO ARE NOT INTERCHANGEABLE, and treating them as one was a real bug
    (review N-2). The defer leg used to take `utc_stamp[:10]`, so
    `2026-07-22T20:00:00-07:00` — an evening push in the fleet's most common
    timezone, and a shape the orchestrator's natural-language date parse
    genuinely produces — became `03:00Z the NEXT day`, and the due date landed
    a day after the one the user named. The snooze leg's UTC reading is
    correct and unchanged: hiding a row until 20:00 local IS 03:00Z, and the
    row re-surfaces exactly when they meant.

    A bare date ("2026-07-22" — what `parse_later_when` returns) and a naive
    datetime are both read as UTC, so both legs agree on them; that day at
    00:00Z is what "hidden until Friday" means — the row is back ON Friday,
    not after it. TIME-CARRYING INPUT IS AN ACCEPTED SHAPE, deliberately: see
    `apply_later`'s contract note.
    """
    raw = str(when_iso or "").strip()
    try:
        dt = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        raise ValueError(
            "apply_later needs an ISO date/timestamp for when_iso — run "
            "commitment_state.parse_later_when (or the orchestrator's "
            "natural-language date parse) FIRST; a push with no date moves "
            f"nothing and would still be receipted. Got: {when_iso!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    # The calendar day comes off the value AS GIVEN — before any conversion.
    calendar_day = dt.date().isoformat()
    utc_stamp = dt.astimezone(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    return calendar_day, utc_stamp


# cr1#166 (owner ruling, 2026-10-26): a Later… with an EARLIER date than the
# live hold is refused, never written. The mute ledger keeps every unexpired
# mute live, so a second, earlier mute brings nothing back sooner; writing it
# and answering `snoozed` told the user it worked when it did not. The status
# is its own word (classified as a refusal in `apply_audit`), and the ack is
# the one plain sentence the surface relays.
LATER_NOT_SOONER_STATUS = "not_sooner"
LATER_NOT_SOONER_ACK = (
    "That item is already hidden until a later date, and Later… cannot "
    "bring it back sooner, so nothing moved.")
#: cr1#849: a push to a date already gone is refused before anything is
#: written, on both legs. "Today" is the workspace-local day of the clock
#: the caller holds (`_now_calendar_day`), the same anchor `parse_later_when`
#: counts days from, so an evening push west of UTC is judged on its own day.
LATER_PAST_STATUS = "in_the_past"
LATER_PAST_ACK = "{day} has already passed, so nothing moved. Pick today or a later date."
#: cr1#1541: the time of day the owner planned an item for, on the Hub's
#: Week. A commitment has a date and no time; a planned move carries the time
#: as two optional fields on the move's own row (`plan_at`, "HH:MM" on the
#: quarter hour, and `plan_minutes`), so the Week draws the item where he put
#: it. Every other reader ignores them.
PLAN_MINUTES = (30, 60, 120)
_PLAN_AT_RE = re.compile(r"^([01]\d|2[0-3]):(00|15|30|45)$")


def plan_fields(plan) -> dict:
    """`{"plan_at", "plan_minutes"}` from a planned time `{"at": "HH:MM",
    "minutes": n}`, or {} for no plan. Raises ValueError on a time this
    cannot read back, before anything is written."""
    if plan is None:
        return {}
    if not isinstance(plan, dict):
        raise ValueError("a planned time is {at, minutes}")
    at, mins = plan.get("at"), plan.get("minutes")
    if not isinstance(at, str) or not _PLAN_AT_RE.match(at):
        raise ValueError("a planned time is HH:MM on the quarter hour")
    if isinstance(mins, bool) or mins not in PLAN_MINUTES:
        raise ValueError("a planned length is 30, 60 or 120 minutes")
    return {"plan_at": at, "plan_minutes": int(mins)}


# cr1#2210 (owner, 2026-11-27: "the original due date remains the source of
# truth"; S7 5.12's planner store): time planned for an item on the Week is
# its own row, never a date move. `plan_time` appends ONE `time_planned` row
# (the day, the time of day, the length, the plan's batch); the item keeps
# its due date and stays on every list. The row names the item under its own
# key (`plan_commitment_id`), never `commitment_id`, so a plan is not a hand
# on the item for any other reader: not a touch, not a move, not activity.
# Take back (the plan's batch through `brain_undo.REVERSERS["time_planned"]`)
# APPENDS one `time_plan_removed` naming the row by seq; the row stays in
# history. `plan_blocks` is the one reader.
TIME_PLANNED_TYPE = "time_planned"
TIME_PLAN_REMOVED_TYPE = "time_plan_removed"
TIME_PLAN_CLASS = "time_planned"
#: g112: a block the one-time bring-over (g118) made from an old plan names
#: that plan's batch here, so the old plan's Put it back takes the block back
#: too (`brain_undo._in_batch`) and the page shows it under that plan.
PLAN_OF_KEY = "plan_of"
_PLAN_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def plan_blocks(events) -> dict:
    """READ. cr1#2210: `{commitment id: {day, at, minutes, batch, seq}}`, the
    newest `time_planned` row for each item that no `time_plan_removed`
    takes back. An item whose newest plan was taken back shows the plan
    before it, if that one stands. Pure over `events`; never writes.

    Review S1 of #2317: a take back names its row by seq AND item
    (`removes_seq`, `plan_commitment_id`), so a seq two computers handed out
    twice never hides another item's block."""
    removed = set()
    rows = []
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if ev.get("type") == TIME_PLAN_REMOVED_TYPE and isinstance(d.get("removes_seq"), int):
            removed.add((d["removes_seq"], str(d.get("plan_commitment_id") or "")))
        elif ev.get("type") == TIME_PLANNED_TYPE and isinstance(ev.get("seq"), int):
            rows.append(ev)
    out: dict = {}
    for ev in rows:
        d = ev["data"]
        cid = str(d.get("plan_commitment_id") or "")
        if (ev["seq"], cid) in removed:
            continue
        day = str(d.get("plan_day") or "")
        try:
            f = plan_fields({"at": d.get("plan_at"), "minutes": d.get("plan_minutes")})
        except ValueError:
            continue
        if not cid or not _PLAN_DAY_RE.match(day):
            continue
        if cid not in out or ev["seq"] > out[cid]["seq"]:
            out[cid] = {"day": day, "at": f["plan_at"], "minutes": f["plan_minutes"],
                        "batch": str(d.get("brain_batch_id") or ""), "seq": ev["seq"],
                        "plan_of": str(d.get(PLAN_OF_KEY) or "")}
    return out


def plan_time(workspace_root, commitment_id, *, day: str, plan: dict, actor_id: str,
              source_skill: str, brain_batch_id: str, plan_of: str = "") -> dict:
    """WRITE. cr1#2210: plan time for one OPEN item on the Week, and nothing
    else: ONE `time_planned` row (`plan_day`, `plan_at`, `plan_minutes`, the
    plan's batch with change class `time_planned`, so the plan's Put it back
    takes it back). The item's due date, its hides and its lists are not
    touched. Raises ValueError, before the lock, on a day or a time this
    cannot read. Answers:
      `planned`   the row landed (`seq`);
      `already`   the item's standing plan is this same time in this same
                  plan: nothing is written (a second Apply of one press);
      `not_open`  the item is closed or unknown: nothing is written."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3
    from cru_match import _commitment_id, load_open_commitments
    from event_gate import append_event
    from events_io import load_all

    day = str(day or "")
    if not _PLAN_DAY_RE.match(day):
        raise ValueError("a planned day is YYYY-MM-DD")
    datetime.date.fromisoformat(day)
    f = plan_fields(plan)
    if not f:
        raise ValueError("a planned time is {at, minutes}")
    cid = str(commitment_id or "")
    batch = str(brain_batch_id or "")
    if not cid or not batch:
        raise ValueError("a planned time names its item and its plan's batch")
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"plan_time:{source_skill}"):
        if not any(str(_commitment_id(e)) == cid for e in load_open_commitments(events_path)):
            return {"status": "not_open", "commitment_id": cid}
        standing = plan_blocks(load_all(workspace_root)).get(cid)
        if standing and (standing["day"], standing["at"], standing["minutes"], standing["batch"]) == (
                day, f["plan_at"], f["plan_minutes"], batch):
            return {"status": "already", "commitment_id": cid, "seq": standing["seq"]}
        ev = {
            "type": TIME_PLANNED_TYPE,
            "source_skill": source_skill,
            "data": {"plan_commitment_id": cid, "plan_day": day, **f,
                     "planned_by": str(actor_id or ""),
                     "brain_batch_id": batch, "brain_change_class": TIME_PLAN_CLASS,
                     "source_ref": f"user:week_plan:{batch}"},
        }
        if plan_of:
            ev["data"][PLAN_OF_KEY] = str(plan_of)
        landed = append_event(events_path, [ev], holder=source_skill)
    row = (landed[0] if isinstance(landed, list) and landed else {}) or {}
    return {"status": "planned", "commitment_id": cid, "day": day, **f, "seq": row.get("seq")}


def remove_time_plan(workspace_root, plan_seq, *, undone_by: str, source_skill: str,
                     batch_id: str = "") -> dict:
    """WRITE. cr1#2210: take back one `time_planned` row by its seq (the
    `brain_undo.REVERSERS["time_planned"]` writer). Review S1 of #2317: with
    `batch_id` (the change's own batch, as the reverser hands it) the row must
    carry that batch too, so a seq two computers handed out twice never takes
    back another item's plan. Nothing about the item is
    touched, so nothing newer on the item refuses it. Answers `removed` (ONE
    `time_plan_removed` row appended), `already_undone`, or `undo_refused` +
    why `not_found`. The planned row stays in history."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3
    from event_gate import append_event
    from events_io import load_all

    try:
        want = int(plan_seq)
    except (TypeError, ValueError):
        return {"status": STATUS_UNDO_REFUSED, "why": "not_found", "commitment_id": ""}
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"plan_time_undo:{source_skill}"):
        events = [e for e in load_all(workspace_root) if isinstance(e, dict)]
        row = next((e for e in events if e.get("seq") == want and e.get("type") == TIME_PLANNED_TYPE
                    and (not batch_id or str((e.get("data") or {}).get("brain_batch_id") or "") == str(batch_id))), None)
        if row is None:
            return {"status": STATUS_UNDO_REFUSED, "why": "not_found", "commitment_id": ""}
        cid = str((row.get("data") or {}).get("plan_commitment_id") or "")
        if any(e.get("type") == TIME_PLAN_REMOVED_TYPE and (e.get("data") or {}).get("removes_seq") == want
               and str((e.get("data") or {}).get("plan_commitment_id") or "") == cid for e in events):
            return {"status": "already_undone", "commitment_id": cid}
        ev = {
            "type": TIME_PLAN_REMOVED_TYPE,
            "source_skill": source_skill,
            "data": {"removes_seq": want, "plan_commitment_id": cid, "undone_by": str(undone_by or ""),
                     "source_ref": f"undo:{source_skill}:seq:{want}"},
        }
        landed = append_event(events_path, [ev], holder=source_skill)
    got = (landed[0] if isinstance(landed, list) and landed else {}) or {}
    return {"status": "removed", "commitment_id": cid, "removes_seq": want, "seq": got.get("seq")}


def _live_hold_until(events_path, target_id: str, now_iso: str, *,
                     include_due_moves: bool = True):
    """The latest expiry among the LIVE mutes on `target_id` at `now_iso`,
    as a UTC datetime, or None when nothing live hides it. Read through the
    ledger's own liveness rule (`mute_ledger.live_mutes`: unexpired and
    uncleared), so this writer and every surface that hides the row agree on
    what is live. The mute is matched to the item through
    `mute_ledger.item_snoozes` (cr1#1292), the reading every surface shares,
    so a mute that names the item by its seq counts as a live hold here as
    it hides the row there."""
    from cru_match import load_events_defensively
    from mute_ledger import item_snoozes
    from pathlib import Path as _Path
    p = _Path(events_path)
    if not p.exists():
        return None
    events, _skipped = load_events_defensively(p)
    until = item_snoozes(events, now_iso,
                         include_due_moves=include_due_moves).get(str(target_id))
    if not until:
        return None
    try:
        exp = datetime.datetime.fromisoformat(str(until).replace("Z", "+00:00"))
    except ValueError:
        return None
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=datetime.timezone.utc)
    return exp


def apply_later(
    workspace_root,
    commitment_id,
    *,
    when_iso: str,
    actor_id: str,
    source_skill: str,
    reason: str = "pushed to a later date",
    surface: str = "",
    brain_batch_id: Optional[str] = None,
    now_iso: Optional[str] = None,
    hide_batch_id: Optional[str] = None,
    plan: Optional[dict] = None,
) -> dict:
    """THE `push to [date]` writer (APPLYAUDIT1 part 3).

    cr1#1541: `plan` (`{"at": "HH:MM", "minutes": n}`, optional) is the
    time of day the owner planned the item for on the Hub's Week. It rides
    the move's own row as `plan_at` and `plan_minutes` (`plan_fields`), on
    either leg, and changes nothing else this writer does: the date, the hide
    and the batch are as for any move. A time this cannot read refuses
    before the lock (ValueError), so nothing half-planned is written.

    cr1#1366: the hiding leg always carries a batch, `brain_batch_id` when
    the surface has one, else `hide_batch_id` (one batch a caller minted for
    a line and the copies folded under it, so one undo takes them back
    together), else one minted here. The date leg is batched as before.

    POLICY1-B (b) — ATTENDED_TEST_v5.27.0 B2.4: the deferral carries
    `prior_due` (the row's EFFECTIVE due at write time, `None` when it had
    none) and `brain_change_class: commitment_due`, so `restore_due` — the
    registered reverser — can put the row back EXACTLY, including back to
    no date. Before this the product said, verbatim, "there's no sanctioned
    way to clear a due date, only to set one." `brain_batch_id` is optional:
    a surface that batches its taps may stamp it so a bare `undo` lists the
    deferral; a per-item undo hands this writer's `undo` handle to
    `undo_later`, which undoes the move by its seq (cr1#1355).

    `later_route` decides WHERE a Later… click lands; until now nothing
    performed the landing. Every surface that offers the verb — commitment
    triage, My Plate, the End of Day — read the route and then hand-appended
    its own event from prose. A hand-append returns no writer result, so the
    Apply receipt had no `status` to derive an outcome from and booked every
    single `push to [date]` as an error (7 of the defect register's 93). The
    dispatch was also two subtly different hand-shapes in three places.

    One call now does both legs and says which one happened:

      {"status": "deferred", ...}  the item is the user's OWN, so its due date
        moves: a `commitment_updated` carrying `data.new_due`, which
        `cru_match.load_open_commitments` folds read-side (history is never
        rewritten). It also carries `data.hidden_until`, so the item is
        hidden on every surface until that day (owner ruling 2026-11-17 on
        cr1#1292, read by `mute_ledger.item_snoozes`). Classified OK.
      {"status": "snoozed", ...}   the item is owed TO the user (or unowned),
        so the date the counterparty owns is NOT touched: a `chat_dismissal`
        carrying `data.target_id` + `data.snooze_until`, the mute-ledger
        fields. The commitment stays OPEN and simply stops rendering until
        then. Classified OK — the write landed; the item is dealt with.
      {"status": "not_open", ...}  the commitment is closed. Deferring a
        tombstone moves nothing, so nothing is written (the same refusal
        `reassign_commitment` gives, and already never-optimistic).
      {"status": "not_sooner", ...}  snooze leg only (cr1#166): the item is
        already hidden by a live mute that runs PAST the date asked for.
        Every unexpired mute keeps the row hidden, so a second, earlier mute
        would bring nothing back sooner while the receipt said it had.
        Nothing is written; the result carries `held_until` (the live hold's
        expiry, UTC) and `ack`, the plain sentence the surface relays.
        Classified as a refusal, so the receipt never books it ok. Since
        cr1#1292 the defer leg refuses the same way when a live mute runs
        past the new date.

    `when_iso` is REQUIRED and must already be RESOLVED — this writer does no
    date parsing, deliberately: `parse_later_when` owns the deterministic
    slice and the orchestrator owns natural language, and a writer that
    quietly accepted "sometime soon" would write a mute that never expires.
    Raises ValueError on anything unparseable, BEFORE the lock.

    RESOLVED MEANS ISO, NOT NECESSARILY A BARE DATE. A full offset-carrying
    timestamp is an accepted shape — the orchestrator's natural-language parse
    produces one ("tomorrow evening"), and the dispatch table routes that parse
    straight into this argument. The two legs then read it differently, and
    that split is the fix for review N-2:
      * the DUE DATE is the calendar day the user NAMED, taken in the offset
        their own input carried. Reading it off a UTC-normalized stamp instead
        moved every evening push west of UTC forward a day.
      * the MUTE EXPIRY is an instant, stored UTC like every other
        `snooze_until` in the ledger.
    `_later_when` returns both from one parse; neither leg re-derives the
    other's value.

    NOT IDEMPOTENT, and that is the design (review N-6). The snooze leg copies
    `mute_ledger.hold_item`'s event shape but does NOT route through it, so
    hold_item's no-extend guard — "a user repeating themselves must not
    silently extend the clock" — does not cover this path: pushing the same
    row twice writes two events and the later date wins. That is right for a
    verb whose whole content is a date the user chose, and wrong for a
    weak-evidence hold, which is why the two stay separate writers. Do not
    assume the ledger's guard applies here.

    THE DIRECTION IS RULED (owner ruling on cr1#166, 2026-10-26). A repeated
    Later with a LATER date extends the hold, as above. A Later with an
    EARLIER date than the live hold is refused (`not_sooner`) and writes
    nothing: the ledger keeps every unexpired mute live, so pulling a row
    back sooner would need a ledger change, and pull-in is not wanted now.
    The live hold is read inside the writer lock, at `now_iso` (the caller's
    clock when it passes one, else this module's `_now_iso`).

    Same guard set as its sibling lifecycle writers: id normalization over
    legacy spellings, loud CommitmentIdError on no match, scan→append inside
    the writer lock (R1c).
    """
    calendar_day, utc_stamp = _later_when(when_iso)
    planned = plan_fields(plan)   # cr1#1541: refuses an unreadable time first
    # cr1#849 - a date already gone moves nothing, on either leg.
    today = _now_calendar_day(now_iso or _now_iso(), workspace_root)
    if today is not None and calendar_day < today.isoformat():
        try:
            from due_reanchor import render_moved_phrase
            day = render_moved_phrase(calendar_day, workspace_path=workspace_root) or calendar_day
        except Exception:  # noqa: BLE001 - the date itself is the floor
            day = calendar_day
        if day != calendar_day and calendar_day[:4] != today.isoformat()[:4]:
            day = f"{day}, {calendar_day[:4]}"
        return {"status": LATER_PAST_STATUS, "commitment_id": str(commitment_id),
                "when": calendar_day, "today": today.isoformat(),
                "ack": LATER_PAST_ACK.format(day=day)}
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"apply_later:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        route = later_route(target, actor_id)
        asked = datetime.datetime.strptime(
            utc_stamp, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc)
        if route == "defer":
            # cr1#1292 (owner ruling 2026-11-17): the owner's own item is
            # hidden until its new date too, so a live mute that runs past
            # that date is refused here as on the snooze leg (cr1#166). Only
            # the mute ledger counts: the item's own earlier date change is
            # replaced by this one, so a nearer date is still allowed.
            held = _live_hold_until(events_path, cid, now_iso or _now_iso(),
                                    include_due_moves=False)
            if held is not None and asked < held:
                return {"status": LATER_NOT_SOONER_STATUS,
                        "commitment_id": cid, "route": route,
                        "when": calendar_day,
                        "held_until": held.astimezone(
                            datetime.timezone.utc).strftime(
                                "%Y-%m-%dT%H:%M:%SZ"),
                        "ack": LATER_NOT_SOONER_ACK}
            # (b) — the row's EFFECTIVE due right now, read through the ONE
            # projection (the loader's fold: capture due + every later
            # deferral + any clear), so the reverser can restore it exactly.
            prior_due = effective_due(events_path, cid)
            data: dict = {
                "commitment_id": cid,
                # N-2: the day the user NAMED, in their own offset — never
                # a slice off the UTC stamp (that is the day-shift bug).
                "new_due": calendar_day,
                "prior_due": prior_due,   # (b): None means "it had no date"
                "pushed_by": actor_id,
                "reason": (reason or "")[:200],
                "brain_change_class": DUE_CHANGE_CLASS,
                # cr1#1292 (owner ruling 2026-11-17): hidden until that day,
                # on every surface, through `mute_ledger.item_snoozes`.
                "hidden_until": utc_stamp,
            }
            data.update(planned)   # cr1#1541: the planned time of day, when one
            if brain_batch_id:
                data["brain_batch_id"] = str(brain_batch_id)
            if isinstance(target.get("seq"), int):
                data["commitment_seq"] = target["seq"]
            ev = {
                "type": "commitment_updated",
                "source_skill": source_skill,
                "primary_thread_id": target.get("primary_thread_id") or "",
                "data": data,
            }
        else:
            # cr1#166: an earlier date than the live hold is refused here,
            # inside the lock and before anything is written.
            held = _live_hold_until(events_path, cid, now_iso or _now_iso(),
                                    include_due_moves=False)
            if held is not None and asked < held:
                return {"status": LATER_NOT_SOONER_STATUS,
                        "commitment_id": cid, "route": route,
                        "when": utc_stamp,
                        "held_until": held.astimezone(
                            datetime.timezone.utc).strftime(
                                "%Y-%m-%dT%H:%M:%SZ"),
                        "ack": LATER_NOT_SOONER_ACK}
            data = {
                "target_id": cid,
                "snooze_until": utc_stamp,
                "reason": (reason or "")[:200],
                "via": LATER_SNOOZE_VIA,
            }
            data.update(planned)   # cr1#1541: the planned time of day, when one
            if surface:
                data["surface"] = surface
            # NO Loop-2 suppression identity here, and that is deliberate.
            # apply-choices Step 3f stamps `item_class` + `entity_id` +
            # `fingerprint` on the dismissals it writes so a repeated "no"
            # becomes learnable. A Later… is not a "no": the user picked a
            # DATE, and mining it as a suppression preference would teach a
            # rule they never stated. Worse, the fingerprint would be
            # class-wide — a commitment id is not one of the entity prefixes
            # `surface_preferences.normalize_dismissal` recognises, so three
            # deferrals of three DIFFERENT items would read as one repeated
            # refusal of a whole class. Leaving the identity off makes that
            # normalizer skip the row by construction, which is the honest
            # outcome. Suppression itself is unaffected: `live_mutes` and
            # `active_dismissal_target_ids` key on target_id + snooze_until.
            ev = {
                # `primary_thread_id` stays EMPTY here, exactly as
                # `mute_ledger.hold_item` writes it: a mute is view management,
                # and stamping the commitment's thread on it would make hiding
                # a row read as activity ON that project to every recency
                # surface that folds the envelope. The commitment id lives in
                # `data.target_id`, which is what the ledger keys on.
                "type": "chat_dismissal",
                "source_skill": source_skill,
                "primary_thread_id": "",
                "data": data,
            }
        # cr1#1291: a date given to an item that waits on an event replaces
        # the wait, in the same append, so the item is back in its own lane.
        # cr1#1322: the end rides the date's own batch, so its undo brings the
        # wait back. On the hidden leg the mute joins that batch too (class
        # `chat_dismissal`), so the undo lifts it as well; a mute that ends no
        # wait stays as it was.
        # A surface with no batch of its own (End of Day, a chat Later) gets
        # one minted for the pair, so a bare undo puts the wait back too.
        # cr1#1366 (owner's reversible word, 2026-11-16): a mute that ends no
        # wait gets a batch and the class too (the surface's own, or one
        # minted for it), so a bare undo, the merged seat and the Hub's Put
        # it back can take it back, as triage's own undo can.
        from commitment_wait import end_wait_event, item_waits, mint_batch_id, _load
        pair = brain_batch_id
        waits = cid in item_waits(_load(events_path), now_iso or _now_iso())
        if route != "defer":
            # A hide that ends a wait keeps a batch of its own (cr1#1345: its
            # per-item undo takes the batch, which must hold this one Later).
            pair = pair or (None if waits else hide_batch_id) or mint_batch_id(
                now_iso or _now_iso())
            ev["data"]["brain_batch_id"] = pair
            ev["data"]["brain_change_class"] = "chat_dismissal"
        elif waits:
            pair = pair or mint_batch_id(now_iso or _now_iso())
            ev["data"]["brain_batch_id"] = pair
        ending = end_wait_event(events_path, target, cid, actor_id=actor_id,
                                source_skill=source_skill, reason="given a date",
                                now_iso=now_iso or _now_iso(), brain_batch_id=pair)
        from event_gate import append_event
        stamped = append_event(events_path, [ev] + ([ending] if ending else []),
                               holder=source_skill)
    from event_seq import event_seq
    move_seq = event_seq(stamped[0]) if stamped else None
    out = {"status": "deferred" if route == "defer" else "snoozed",
           "commitment_id": cid, "route": route,
           "when": calendar_day if route == "defer" else utc_stamp,
           "event": ev}
    if route == "defer":
        out["prior_due"] = ev["data"].get("prior_due")
    # cr1#1345: what a surface's own per-item undo hands to `undo_later`: the
    # move's seq (cr1#1355), and, when this Later ended a wait, the batch the
    # date (or the hiding) and the wait end share, so the undo brings both
    # back together.
    out["undo"] = {"commitment_id": cid, "route": route, "seq": move_seq,
                   "wait_batch": pair if ending else None}
    if route == "defer":
        out["undo"]["prior_due"] = out["prior_due"]
    # CUT-C item 5 (ATTENDED_TEST_v5.28.0 B2.5 — "Friday, Sep 13" for a
    # Sunday): the ack RELAYS this string; it never composes a weekday. Both
    # legs name the calendar day the user NAMED (the `new_due` written on the
    # defer leg; the day the row is back on the snooze leg — a bare date
    # means "back ON that day", per `_later_when`), rendered by the one
    # composer `due_reanchor.render_moved_phrase` in the workspace timezone.
    from due_reanchor import render_moved_phrase
    out["moved_phrase"] = render_moved_phrase(calendar_day, workspace_root)
    # cr1#1292: the product reads the snooze back, naming the item and the
    # day: "<title>, back <day>." on both legs, since both hide the item
    # until then (owner ruling 2026-11-17; the defer leg also moves its due
    # date to that day). A surface relays `ack` as given.
    title = " ".join(str(_commitment_field(target, "title")
                         or (target.get("data") or {}).get("summary") or "").split())[:80]
    day = out["moved_phrase"] or calendar_day
    said = f"back {day}."
    out["ack"] = f"{title}, {said}" if title else said[:1].upper() + said[1:]
    return out


# CUT-C item 5 (ATTENDED_TEST_v5.28.0 B2.5) — THE DISPATCHER'S REFUSAL of a
# Later… that arrived with no date. The widget contract (F-17,
# shared/CHAT_ACTION_WIDGET.md) holds Apply on the missing value, so a
# `push to [date]` with an empty input can only reach apply-choices from a
# page that was NOT the transport's (hand-assembled from pieces, the shape
# the v5.28.0 runner admitted to). `apply_later` already raises on an empty
# `when_iso`; the dispatcher must never reach it on that shape, and must
# never turn the gap into a free question ("when do you want it back?" —
# no new question classes, M 2026-09-03). It says what is missing and how to
# give it, in ONE line, and re-offers the row. `later_needs_input` is the
# test; `later_missing_ack` is the line; the receipt outcome is an error
# (the row stays on the page — a refusal never suppresses it).
LATER_MISSING_STATUS = "missing_when"
LATER_MISSING_INPUT_ACK = (
    "Later… on item {n} needs a date — pick a date or a number of days on "
    "that row and Apply again. Nothing moved.")


def folded_under(workspace_root, commitment_id, now_iso: Optional[str] = None) -> list:
    """The copies folded under one plate line, as the plate shows it now
    (`plate_view.build_plate`, the fold the owner saw and the Hub reads), or
    [] when the line has none or the plate cannot be read. Read only."""
    try:
        from plate_view import build_plate
        view = build_plate(str(workspace_root), now_iso=now_iso)
    except Exception:  # noqa: BLE001 - no plate: no copy is known
        return []
    if not isinstance(view, dict) or view.get("ok") is False or view.get("error"):
        return []
    for row in view.get("rows") or []:
        if isinstance(row, dict) and str(row.get("id")) == str(commitment_id):
            return [str(f) for f in row.get("folded_ids") or []]
    return []


def apply_later_covering_folded(
    workspace_root,
    commitment_id,
    *,
    when_iso: str,
    actor_id: str,
    source_skill: str,
    reason: str = "pushed to a later date",
    surface: str = "",
    brain_batch_id: Optional[str] = None,
    now_iso: Optional[str] = None,
    folded_ids: Optional[list] = None,
    counted_ids: Optional[set] = None,
    plan: Optional[dict] = None,
) -> dict:
    """cr1#1541: `plan`, a planned time of day, goes on the line's own move
    only (`apply_later`'s `plan`): the line is the block the Week draws, and
    a copy folded under it moves with it as any copy does, with no time.

    `apply_later` on a plate line, and on the copies folded under it
    (owner ruling of 2026-11-12 on cr1#1012, option (b)): every surface that
    snoozes or pushes a folded line (the Hub's Snooze, commitment-triage's
    Later…, End of Day's push to [date], My Plate's push) calls this, so no
    copy stays counted or listed while its line is moved.

    As on the Hub (cr1#1133): only copies the overdue number counts move
    (`open_list.counted_ids`). A copy that is not late, or has no date, keeps
    its own date: a push never pulls a later date in or gives one. Each copy
    goes through `apply_later` itself, so it carries its own record (the
    owner's own copy moves its date; one owed to the owner is hidden until
    then) and is undone on its own; a copy that fails never undoes the line.
    The copies are moved only when the line's own write landed.

    `folded_ids` and `counted_ids` let a caller that already holds the plate
    and the verdict pass them in; otherwise they are read here
    (`folded_under`, `open_list.counted_ids`), and an unreadable verdict
    covers no copy. Answers `apply_later`'s dict for the line, plus
    `covered` (the copy ids moved) and `copies` ([{id, result}], every copy
    tried, for the caller's audit)."""
    # The verdict and the fold are read BEFORE the line moves: once it is
    # pushed it is no longer late, and the plate unfolds what was under it.
    # The verdict first, because it is cheap: a counted copy is only ever
    # folded under a counted line (`commitment_cluster.unfold_counted`,
    # cr1#1067), so a line the number does not count has no copy to cover
    # and the plate is never built for it.
    if counted_ids is None and folded_ids is None:
        try:
            from open_list import counted_ids as _counted
            counted_ids = _counted(workspace_root, now_iso)
        except Exception:  # noqa: BLE001 - no verdict: cover no copy
            counted_ids = set()
    if folded_ids is None:
        folded_ids = (folded_under(workspace_root, commitment_id, now_iso)
                      if str(commitment_id) in {str(x) for x in counted_ids or ()}
                      else [])
    if folded_ids and counted_ids is None:
        try:
            from open_list import counted_ids as _counted
            counted_ids = _counted(workspace_root, now_iso)
        except Exception:  # noqa: BLE001 - no verdict: cover no copy
            counted_ids = set()
    # cr1#1366 (review round): a surface with no batch of its own gets one
    # for the line's hide and its copies' hides, so one undo takes the whole
    # Later back instead of one listing entry per copy.
    hide_batch = None
    if not brain_batch_id and folded_ids:
        from commitment_wait import mint_batch_id
        hide_batch = mint_batch_id(now_iso or _now_iso())
    res = apply_later(workspace_root, commitment_id, when_iso=when_iso,
                      actor_id=actor_id, source_skill=source_skill, reason=reason,
                      surface=surface, brain_batch_id=brain_batch_id, now_iso=now_iso,
                      hide_batch_id=hide_batch, plan=plan)
    out = dict(res or {})
    out["covered"], out["copies"] = [], []
    if out.get("status") not in ("deferred", "snoozed") or not folded_ids:
        return out
    counted = {str(x) for x in counted_ids or ()}
    for fid in folded_ids:
        if str(fid) not in counted:
            continue
        try:
            fh = apply_later(workspace_root, str(fid), when_iso=when_iso,
                             actor_id=actor_id, source_skill=source_skill,
                             reason=reason, surface=surface,
                             brain_batch_id=brain_batch_id, now_iso=now_iso,
                             hide_batch_id=hide_batch)
        except Exception as exc:  # noqa: BLE001 - the line's write stands
            fh = {"status": "error", "error": type(exc).__name__}
        out["copies"].append({"id": str(fid), "result": fh})
        if (fh or {}).get("status") in ("deferred", "snoozed"):
            out["covered"].append(str(fid))
    return out


#: The one sentence a surface adds when a push also moved copies folded under
#: the line (cr1#1012 ruling (b)). `{n}` is how many.
FOLDED_COVERED_ONE = "The copy folded under it, too."
FOLDED_COVERED_MANY = "The {n} copies folded under it, too."


def folded_covered_line(covered) -> str:
    """The sentence for `apply_later_covering_folded`'s `covered`, or ""."""
    n = len(covered or [])
    if not n:
        return ""
    return FOLDED_COVERED_ONE if n == 1 else FOLDED_COVERED_MANY.format(n=n)


def later_needs_input(when_input) -> bool:
    """True when a `push to [date]` arrived with NO usable when-input (None,
    empty, whitespace, or a non-string payload) — the dispatcher refuses it
    with `later_missing_ack` instead of calling `apply_later`."""
    if when_input is None:
        return True
    if isinstance(when_input, dict):
        when_input = when_input.get("when") or when_input.get("input") or ""
    if not isinstance(when_input, str):
        return True
    return not when_input.strip()


def later_missing_ack(display_n) -> dict:
    """The one-line refusal for a date-less Later…, plus the handler result
    the receipt derives its outcome from (`status: missing_when` → error,
    never ok — the row was not dealt with). Names the missing input and how
    to supply it; asks nothing."""
    n = str(display_n if display_n not in (None, "") else "?")
    return {"status": LATER_MISSING_STATUS,
            "ack": LATER_MISSING_INPUT_ACK.format(n=n)}


# POLICY1-B DD-6 / D10 — PARKED IS A HINT, NOT A STATE. A `commitment_updated`
# carrying `status_hint: "parked"` + `park_reason` leaves the row OPEN, on the
# plate, in the brief's lane, rendered under PARKED with its reason line —
# never hidden, never a closure. Un-parking writes `status_hint: null` with
# the movement that caused it. The loader (`cru_match.load_open_commitments`)
# folds the NEWEST hint onto the projected row; `plate_view` reads it there
# (P7). Every park an automatic leg writes carries the change class so `undo`
# un-parks it by name.
PARK_CHANGE_CLASS = "commitment_park"
STATUS_HINT_PARKED = "parked"

# MF-5 (night 11c, CARD1) — WHOSE WORDS THE PARK REASON IS.
#
# LEAK3 built the contract and left it with no writer: `chat_output_renderer
# .customer_typed(item, "reason")` answers True only when the item carries
# `reason_origin: "customer"`, and nothing in the tree wrote that key. The
# consequence was not theoretical — a customer who typed `park 12 because the
# vendor is on leave` had his own sentence scanned as machine text, and a file
# name inside it made the whole render REFUSE rather than blank the name.
# Meanwhile `plate_view` kept a legacy arm (`reason_stored`) alive purely
# because there was no stamp to read instead, which exempted the PRODUCT's own
# stored why-lines from the scan they exist for.
#
# The rule, and it is two conditions because either alone is wrong:
#   * the park names a PERSON as the one who did it (`parked_by` is a person
#     id — `event_types.is_person_actor`), and
#   * it was written under a CUSTOMER VERB, not a rail (`event_types
#     .is_machine_source` says no).
# A rail that parks under its own name fails the first; a scheduled pass that
# somehow carried a person id fails the second — the same two-sided test
# `resolve_actor` already applies to every act's actor, asked here of the
# WORDS instead of the deed. Anything else is unstamped, and an unstamped
# reason is machine text and faces the whole scan (LEAK3's safe direction).
#
# A caller that KNOWS better may say so: `reason_origin` in `extra_data`
# wins, which is how `exit_doors`' silence park stamps `product` on words it
# composed itself.
#
# SWITCH2 5.4 (M's ruling 11, 2026-09-18) — AND THE READERS NOW AGREE. The
# sentence above ("anything else is unstamped, and an unstamped reason is
# machine text") was true of the chat gate and NOT of the plate's row line,
# which carried a legacy arm reading a missing stamp as the customer's words.
# That arm is gone: `plate_view._customer_typed` is the whole test on every
# surface, and this stamp is the only thing that makes a reason the
# customer's anywhere.
#
# Rows written BEFORE this stamp existed carry no origin and therefore read
# as machine text. There is no permanent legacy arm for them and no product
# write that backfills them: a one-shot stamp pass over the historical rows
# is an OPERATOR act on M's word, and this lane did not build it.
REASON_ORIGIN_KEY = "reason_origin"
REASON_ORIGIN_CUSTOMER = "customer"
REASON_ORIGIN_PRODUCT = "product"


def park_reason_origin(parked_by, source_skill) -> str:
    """`"customer"` when a person typed this reason under a customer verb,
    `"product"` otherwise. ONE derivation, so the single-row park and the
    batch park can never disagree about whose words a reason is."""
    try:
        from event_types import is_machine_source, is_person_actor
    except ImportError:  # pragma: no cover — direct-path import
        import sys as _sys
        from pathlib import Path as _P
        _sys.path.insert(0, str(_P(__file__).resolve().parent))
        from event_types import is_machine_source, is_person_actor
    if is_person_actor(parked_by) and not is_machine_source(source_skill):
        return REASON_ORIGIN_CUSTOMER
    return REASON_ORIGIN_PRODUCT


def park_commitment(
    workspace_root,
    commitment_id,
    *,
    reason: str,
    parked_by: str,
    source_skill: str,
    brain_batch_id: Optional[str] = None,
    extra_data: Optional[dict] = None,
) -> dict:
    """DD-6 — park an OPEN row: one `commitment_updated` with
    `status_hint: parked` + `park_reason`. Refuses (writes nothing) a closed
    row (`not_open`) and an already-parked row (`already_parked`). A reason
    is required: a parked row with no reason line is a hidden row."""
    if not str(reason or "").strip():
        raise ValueError("park_commitment needs a reason — a parked row "
                         "renders its reason line, and one with none is hidden")
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"park_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        if effective_status_hint(events_path, cid) == STATUS_HINT_PARKED:
            return {"status": "already_parked", "commitment_id": cid}
        data: dict = dict(extra_data or {})
        data.update({
            "commitment_id": cid,
            "status_hint": STATUS_HINT_PARKED,
            "park_reason": str(reason).strip()[:200],
            "reason": str(reason).strip()[:200],
            "parked_by": parked_by,
            "brain_change_class": PARK_CHANGE_CLASS,
        })
        # MF-5 — whose words the reason is. A caller that already said so in
        # `extra_data` keeps its answer (the silence park's `product`).
        data.setdefault(REASON_ORIGIN_KEY,
                        park_reason_origin(parked_by, source_skill))
        if brain_batch_id:
            data["brain_batch_id"] = str(brain_batch_id)
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {"type": "commitment_updated", "source_skill": source_skill,
              "primary_thread_id": target.get("primary_thread_id") or "",
              "data": data}
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "parked", "commitment_id": cid, "event": ev}


def unpark_commitment(
    workspace_root,
    commitment_id,
    *,
    unparked_by: str,
    source_skill: str,
    reason: str = "movement",
    movement_ref: Optional[str] = None,
    keep_wait: bool = False,
) -> dict:
    """DD-6 — un-park: one `commitment_updated` with `status_hint: null`
    (an explicit null, so the fold sees the hint END); the movement that
    caused it rides in `reason` (no separate field — G29: a field nobody
    reads is a dead field). `already_open` when the row is not parked.
    `keep_wait` (an undo, cr1#1322): a row that now waits on an event is
    the owner's later word, so it is refused (`undo_refused`), not un-parked."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"unpark_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        if effective_status_hint(events_path, cid) != STATUS_HINT_PARKED:
            return {"status": "already_open", "commitment_id": cid}
        if keep_wait:
            from commitment_wait import UNDO_CHANGED, STATUS_UNDO_REFUSED, waiting_ids
            if cid in waiting_ids(events_path):
                return {"status": STATUS_UNDO_REFUSED, "commitment_id": cid, "why": UNDO_CHANGED}
        why = str(reason or "movement").strip()
        if movement_ref:
            why = f"{why} ({movement_ref})"
        data: dict = {
            "commitment_id": cid,
            "status_hint": None,
            "unparked": True,
            "reason": why[:200],
            "unparked_by": unparked_by,
        }
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {"type": "commitment_updated", "source_skill": source_skill,
              "primary_thread_id": target.get("primary_thread_id") or "",
              "data": data}
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "unparked", "commitment_id": cid, "event": ev}


def park_commitments(workspace_root, rows, *, parked_by: str, source_skill: str) -> list:
    """F-6 — park MANY rows under ONE lock with ONE index scan and ONE
    open-set read, N events in one append. `rows` are
    `{commitment_id, reason, brain_batch_id?, extra_data?}`. Per-row statuses
    mirror `park_commitment` (`parked` / `not_open` / `already_parked` /
    `refused` for a blank reason / `not_found`); nothing raises per row."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    from event_gate import append_event
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    results: list = []
    with events_writer_lock(events_path, holder=f"park_commitments:{source_skill}"):
        index = _scan_commitment_index(events_path)
        hints = _effective_status_hints(events_path)
        evs: list = []
        for row in rows or []:
            rid = row.get("commitment_id")
            reason = str(row.get("reason") or "").strip()
            if not reason:
                results.append({"status": "refused", "commitment_id": rid,
                                "detail": "a park needs a reason"})
                continue
            try:
                cid = normalize_commitment_id(rid, index)
            except CommitmentIdError:
                results.append({"status": "not_found", "commitment_id": rid})
                continue
            target = index["by_id"][cid]
            if _currently_closed(index, cid, target.get("seq")):
                results.append({"status": "not_open", "commitment_id": cid})
                continue
            if hints.get(cid) == STATUS_HINT_PARKED:
                results.append({"status": "already_parked", "commitment_id": cid})
                continue
            data: dict = dict(row.get("extra_data") or {})
            data.update({"commitment_id": cid, "status_hint": STATUS_HINT_PARKED,
                         "park_reason": reason[:200], "reason": reason[:200],
                         "parked_by": parked_by, "brain_change_class": PARK_CHANGE_CLASS})
            # MF-5 — the same derivation as the single-row park; a caller
            # that stamped its own origin in `extra_data` keeps it.
            data.setdefault(REASON_ORIGIN_KEY,
                            park_reason_origin(parked_by, source_skill))
            if row.get("brain_batch_id"):
                data["brain_batch_id"] = str(row["brain_batch_id"])
            if isinstance(target.get("seq"), int):
                data["commitment_seq"] = target["seq"]
            ev = {"type": "commitment_updated", "source_skill": source_skill,
                  "primary_thread_id": target.get("primary_thread_id") or "", "data": data}
            evs.append(ev)
            hints[cid] = STATUS_HINT_PARKED   # a second row for the same id in one batch is already_parked
            results.append({"status": "parked", "commitment_id": cid, "event": ev})
        if evs:
            append_event(events_path, evs, holder=source_skill)
    return results


def unpark_commitments(workspace_root, commitment_ids, *, unparked_by: str,
                       source_skill: str, reason: str = "movement",
                       extra_data: Optional[dict] = None, keep_wait: bool = False) -> list:
    """F-6 — the batch twin of `unpark_commitment`: one lock, one scan, one
    open-set read, N `status_hint: null` events in one append. Statuses per
    row: `unparked` / `not_open` / `already_open` / `not_found`, and with
    `keep_wait` (an undo, cr1#1322) `undo_refused` for a row that waits."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    from event_gate import append_event
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    results: list = []
    with events_writer_lock(events_path, holder=f"unpark_commitments:{source_skill}"):
        index = _scan_commitment_index(events_path)
        hints = _effective_status_hints(events_path)
        waits: set = set()
        if keep_wait:
            from commitment_wait import UNDO_CHANGED, STATUS_UNDO_REFUSED, waiting_ids
            waits = waiting_ids(events_path)
        evs: list = []
        for rid in commitment_ids or []:
            try:
                cid = normalize_commitment_id(rid, index)
            except CommitmentIdError:
                results.append({"status": "not_found", "commitment_id": rid})
                continue
            target = index["by_id"][cid]
            if _currently_closed(index, cid, target.get("seq")):
                results.append({"status": "not_open", "commitment_id": cid})
                continue
            if hints.get(cid) != STATUS_HINT_PARKED:
                results.append({"status": "already_open", "commitment_id": cid})
                continue
            if cid in waits:
                results.append({"status": STATUS_UNDO_REFUSED, "commitment_id": cid,
                                "why": UNDO_CHANGED})
                continue
            # EXIT1 FIX ROUND 2 (review R-5) — `extra_data` first, so a
            # caller can carry its change class, its batch id and what the
            # park it is undoing said, and can never overwrite the fields
            # that make this an un-park.
            data: dict = dict(extra_data or {})
            data.update({"commitment_id": cid, "status_hint": None, "unparked": True,
                         "reason": str(reason or "movement").strip()[:200],
                         "unparked_by": unparked_by})
            if isinstance(target.get("seq"), int):
                data["commitment_seq"] = target["seq"]
            ev = {"type": "commitment_updated", "source_skill": source_skill,
                  "primary_thread_id": target.get("primary_thread_id") or "", "data": data}
            evs.append(ev)
            hints[cid] = None
            results.append({"status": "unparked", "commitment_id": cid, "event": ev})
        if evs:
            append_event(events_path, evs, holder=source_skill)
    return results


def _effective_status_hints(events_jsonl_path) -> dict:
    """{open commitment id: status_hint or None} in ONE open-set read."""
    try:
        from cru_match import _commitment_id as _cid_of, load_open_commitments
        return {_cid_of(r): ((r.get("data") or {}).get("status_hint") or None)
                for r in load_open_commitments(events_jsonl_path)}
    except Exception:  # pragma: no cover
        return {}


def effective_status_hint(events_jsonl_path, commitment_id):
    """The row's `status_hint` as the open-set projection sees it (None when
    none, or the row is not open)."""
    try:
        from cru_match import _commitment_id as _cid_of, load_open_commitments
        for row in load_open_commitments(events_jsonl_path):
            if _cid_of(row) == str(commitment_id):
                return (row.get("data") or {}).get("status_hint") or None
    except Exception:  # pragma: no cover
        return None
    return None


# POLICY1-B F-9 — the reassign change class and the counterparty-clear
# marker. A `commitment_reassigned` carrying `counterparty_restored: true`
# puts the counterparty back to `new_counterparty_id` (a person) or, with
# `counterparty_cleared: true` and `new_counterparty_id: null`, to NONE —
# and touches nothing else on the projection (no pending flag, no question):
# the flags are the `commitment_confirm` reverser's to restore. The gate's
# 4b rule admits the cleared shape ONLY with the marker.
REASSIGN_CHANGE_CLASS = "commitment_reassign"
COUNTERPARTY_CLEARED_KEY = "counterparty_cleared"
COUNTERPARTY_RESTORED_KEY = "counterparty_restored"


# ---------------------------------------------------------------------------
# WHO ACTED — the additive stamp beside every act (ATTRIB2 vocabulary)
# ---------------------------------------------------------------------------
#
# TTL1 fix round 1 (reviewer F-2). ATTRIB2 threads `actor=` through the two
# writers IT needed (`close_commitment`, `reopen_commitment`) and stamps
# `data.actor_kind` so no surface has to infer who did a thing. The two
# writers a QUESTION EXPIRY goes through — the reassign that applies a
# card's likely answer, and the clear that takes a row off the queue —
# were not among them, so a timeout wrote two acts that read as the
# customer's own gesture: `actor_kind` absent, no actor field ATTRIB2
# recognises, and `is_customer_act` therefore answering True. On a merged
# tree the morning brief and End of Day would have credited M with a
# question he never answered — the seqs 15503-15506 regression, one lane
# over.
#
# The argument is spelled `actor` and takes the same sentinel
# (`event_types.MACHINE`) for the same reason: one vocabulary, read by name.
# It is OPTIONAL everywhere and defaults to the writer's existing actor
# field, so every shipped call site writes the byte-identical event it wrote
# before — except for the additive `actor_kind`, which is what the reader
# wants. Guarded import: `event_types.resolve_actor` arrives WITH ATTRIB2,
# and until then the same two values are written directly rather than left
# blank, so the merged tree needs no backfill.
_ACTOR_KIND_KEY = "actor_kind"
_ACTOR_MACHINE = "machine"
_ACTOR_PERSON = "person"


def _resolve_act_actor(actor, *, source_skill, user_confirmed: bool = False):
    """`(actor_value, actor_kind)` for one act — ATTRIB2's answer when that
    branch is in the tree, and its own vocabulary written directly when it
    is not."""
    try:
        from event_types import resolve_actor as _ra
        return _ra(actor, source_skill=source_skill,
                   user_confirmed=user_confirmed)
    except Exception:
        pass
    raw = actor.strip() if isinstance(actor, str) else actor
    if raw == _ACTOR_MACHINE:
        return (str(source_skill or "system").strip() or "system",
                _ACTOR_MACHINE)
    if isinstance(raw, str) and re.match(r"^person_\d+$", raw, re.IGNORECASE):
        return raw, _ACTOR_PERSON
    if not raw or not isinstance(raw, str):
        return (str(source_skill or "system").strip() or "system",
                _ACTOR_MACHINE)
    if raw.lower() == "system" or raw == str(source_skill or "").strip():
        return raw, _ACTOR_MACHINE
    return raw, _ACTOR_PERSON


def effective_parties(events_jsonl_path, commitment_id) -> dict:
    """The row's owner / counterparty as the OPEN-SET projection sees them
    now, or None for each — through the loader, so writer and readers agree."""
    try:
        from cru_match import _commitment_id as _cid_of, load_open_commitments
        for row in load_open_commitments(events_jsonl_path):
            if _cid_of(row) == str(commitment_id):
                d = row.get("data") or {}
                return {"owner_id": d.get("owner_id") or None,
                        "counterparty_id": d.get("counterparty_id") or None,
                        "counterparty_name": d.get("counterparty_name") or None}
    except Exception:  # pragma: no cover
        pass
    return {"owner_id": None, "counterparty_id": None, "counterparty_name": None}


def restore_counterparty(
    workspace_root,
    commitment_id,
    *,
    prior_counterparty_id,
    prior_counterparty_name=None,
    actor_id: str,
    source_skill: str,
    reason: str = "counterparty put back",
    brain_batch_id: Optional[str] = None,
) -> dict:
    """POLICY1-B F-9 — put a row's counterparty back EXACTLY: to
    `prior_counterparty_id`, or to NONE when it is None. ONE
    `commitment_reassigned` through the gate carrying `counterparty_restored`
    (and `counterparty_cleared` + `new_counterparty_id: null` for the none
    case — the 4b exception). The projection restores the counterparty and
    nothing else. A closed row moves nothing."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"restore_counterparty:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        current = effective_parties(events_path, cid)
        pid = str(prior_counterparty_id).strip() if prior_counterparty_id else None
        data: dict = {
            "commitment_id": cid,
            "reassigned_by": actor_id,
            "reason": (reason or "")[:200],
            "confirmed": False,
            "new_counterparty_id": pid,
            "prior_counterparty_id": current.get("counterparty_id"),
            "prior_counterparty_name": current.get("counterparty_name"),
            COUNTERPARTY_RESTORED_KEY: True,
            "brain_change_class": REASSIGN_CHANGE_CLASS,
        }
        if pid and prior_counterparty_name:
            data["new_counterparty_name"] = str(prior_counterparty_name)
        if pid is None:
            data[COUNTERPARTY_CLEARED_KEY] = True
        if brain_batch_id:
            data["brain_batch_id"] = str(brain_batch_id)
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_reassigned",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "restored", "commitment_id": cid, "counterparty_id": pid,
            "cleared": pid is None, "event": ev}


# POLICY1-B (b) — the due-change class and its two markers. A
# `commitment_updated` carrying `due_cleared: true` (and `new_due: null`)
# means UNDATED AGAIN: the loader folds it (`cru_match.load_open_commitments`
# — the ONE projection) and every reader of `due` on the open set sees None,
# exactly as it sees a row that never had a date. Legacy readers that test
# `new_due` truthily do not see the clear and keep the last date; the loader
# is the reader that matters, and it is the one updated.
DUE_CHANGE_CLASS = "commitment_due"
DUE_CLEARED_KEY = "due_cleared"


def effective_due(events_jsonl_path, commitment_id):
    """The row's due as the OPEN-SET projection sees it now (capture due +
    later deferrals + any clear), or None. Reads through the loader so the
    writer and the readers agree on one value."""
    try:
        from cru_match import _commitment_id as _cid_of, load_open_commitments
        for row in load_open_commitments(events_jsonl_path):
            if _cid_of(row) == str(commitment_id):
                d = row.get("data") or {}
                v = d.get("due")
                return str(v) if v else None
    except Exception:  # pragma: no cover — a read failure must not block a write
        return None
    return None


#: cr1#1344: an undo of a date move that would erase a newer date writes
#: nothing and answers `undo_refused` with this `why` (`brain_undo` words it).
DUE_UNDO_NEWER = "newer_date"
#: ...and when the book holds no record of the move being undone.
DUE_UNDO_UNRECORDED = "unrecorded"
#: cr1#1355: `restore_due(prior_due=DUE_FROM_MOVE, undoing_seq=<seq>)` puts
#: back the date the move at that seq recorded, read from the book.
DUE_FROM_MOVE = object()


def _due_already_ack(title: str) -> str:
    """The plain line for an undo of a date move already put back (cr1#1355)."""
    return f"{title or 'That item'}: that change was already put back, so nothing was written."


def _due_set(d: dict) -> Optional[str]:
    """The date a `commitment_updated` sets, by the loader's own chain, or
    None (a clear, or no date at all)."""
    v = d.get("new_due") or d.get("due") or d.get("due_date")
    return str(v) if v else None


def _writes_due(d: dict) -> bool:
    """True when the update moves the item's date, as the loader folds it:
    a date, or the sanctioned clear (`cru_match.load_open_commitments`)."""
    return _due_set(d) is not None or d.get(DUE_CLEARED_KEY) is True


def _same_day(a, b) -> bool:
    if a in (None, "") or b in (None, ""):
        return a in (None, "") and b in (None, "")
    if str(a) == str(b):
        return True
    try:
        return _later_when(str(a))[0] == _later_when(str(b))[0]
    except ValueError:
        return False


def _due_undo_ack(title: str, why: str) -> str:
    """The plain line for a refused date undo, naming the item (cr1#1344)."""
    name = title or "That item"
    if why == DUE_UNDO_UNRECORDED:
        return f"{name}: the date move is not on record, so I left it."
    return f"{name} has a newer date, so I left it."


def _due_undo_verdict(events_path, cid: str, *, undoing_seq, prior_due,
                      undoing_batch: Optional[str], current) -> dict:
    """cr1#1344: may an undo put `cid`'s date back to `prior_due` without
    erasing a newer date? Read inside the events lock.

    The item's date moves are walked in book order as a stack: a reversal
    (`reversal_of`) takes its own move out, a move a `brain_change_undone`
    marker names is already out, and an older put-back with no `reversal_of`
    takes out the newest move it exactly inverts. cr1#2378: a reversal of
    such a put-back (the put-back itself undone) puts the move it took out
    back on the stack, so that move can still be undone. The move being undone is
    the one at `undoing_seq` (the change ref), or, for a surface's per-item
    undo that holds only the `prior_due` the move returned, the one live
    `commitment_due` move that recorded that `prior_due`; two such moves,
    or none, and it is not on record (review round: taking the newest of
    several picked another surface's move).

    {"act_seq": <seq>} when the move still holds the item (it is the newest
    live move and the date on the item is the one it set). Otherwise
    {"why": ...}: `newer_date` when a later move or a different date stands,
    `unrecorded` when the book holds no such move, `already` when it was
    undone before."""
    from commitment_wait import _load, _target
    from event_seq import coerce_seq, event_seq

    events = _load(events_path)
    marked: set = set()
    moves: list = []
    batch_of: dict = {}
    for ev in events:
        if not isinstance(ev, dict):
            continue
        et = ev.get("type") or ev.get("event")
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if et == "brain_change_undone":
            ref = str(d.get("change_ref") or "")
            if ref.startswith("seq:"):
                try:
                    n = float(ref[4:])
                    marked.add(int(n) if n.is_integer() else n)
                except ValueError:
                    pass
            continue
        sq = event_seq(ev)
        if et != "commitment_updated" or sq is None or _target(d, ev) != cid:
            continue
        if d.get("brain_batch_id"):
            batch_of[sq] = d["brain_batch_id"]
        moves.append((sq, d))
    chain: list = []
    # cr1#2378: the move each older put-back took out, by the put-back's seq,
    # so a reversal of that put-back puts the move back on the stack
    taken_by: dict = {}
    sibling_put_back = False
    for sq, d in moves:
        rv = coerce_seq(d.get("reversal_of")) if d.get("reversal_of") is not None else None
        if rv is not None:
            chain = [(s, x) for s, x in chain if s != rv]
            if rv in taken_by:
                chain.append(taken_by.pop(rv))
                chain.sort(key=lambda t: t[0])
            if (undoing_batch and batch_of.get(rv) == undoing_batch
                    and undoing_seq is not None and sq > undoing_seq):
                sibling_put_back = True   # this undo's own batch, already reversed
            continue
        if not _writes_due(d):
            continue
        if "restored_by" in d:
            # An older put-back with no `reversal_of`: it undid the newest
            # live move it exactly inverts.
            for i in range(len(chain) - 1, -1, -1):
                s, x = chain[i]
                if (_same_day(_due_set(x), d.get("prior_due"))
                        and _same_day(x.get("prior_due"), _due_set(d))):
                    taken_by[sq] = chain.pop(i)
                    break
            continue
        if sq in marked:
            continue
        chain.append((sq, d))
    if undoing_seq is None:
        live = [(s, x) for s, x in chain
                if x.get("brain_change_class") == DUE_CHANGE_CLASS
                and "prior_due" in x and _same_day(x.get("prior_due"), prior_due)]
        if len(live) != 1:
            return {"why": DUE_UNDO_UNRECORDED}
        undoing_seq = live[0][0]
    act = next((x for s, x in moves if s == undoing_seq), None)
    if act is None or not _writes_due(act):
        return {"why": DUE_UNDO_UNRECORDED}
    if not any(s == undoing_seq for s, _x in chain):
        return {"why": "already"}
    if chain[-1][0] != undoing_seq:
        return {"why": DUE_UNDO_NEWER}
    if not _same_day(current, _due_set(act)):
        # The date on the item is not the one this move set. Only this
        # undo's own batch may already have put it back (a date given to a
        # waiting item, whose wait end's undo restored the date first).
        if not (sibling_put_back and _same_day(current, act.get("prior_due"))):
            return {"why": DUE_UNDO_NEWER}
    return {"act_seq": undoing_seq, "act": act}

def _restored_hide(events_path, cid: str, new_due: str):
    """The `hidden_until` a restore carries back (cr1#1292), or None.

    Undoing the newest of two Laters puts the date back to the one the
    earlier Later set, and that Later hid the item until then: the restore
    copies its `hidden_until`, so the undo does not bring the item back
    early. Read as the loader keys a due change (`str(target)`): the due
    change before the newest one, when it set this same date."""
    from cru_match import load_events_defensively
    from pathlib import Path as _Path
    p = _Path(events_path)
    if not p.exists():
        return None
    events, _skipped = load_events_defensively(p)
    changes = []
    for ev in events:
        if (ev.get("type") or ev.get("event")) != "commitment_updated":
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        target = d.get("commitment_id") or d.get("target_id") or ev.get("commitment_id")
        if not target or str(target) != str(cid):
            continue
        if d.get("new_due") or d.get("due") or d.get("due_date") or d.get("due_cleared") is True:
            changes.append(d)
    if len(changes) < 2:
        return None
    prev = changes[-2]
    if (prev.get("new_due") or prev.get("due") or prev.get("due_date")) != new_due:
        return None
    return prev.get("hidden_until") or None


def restore_due(
    workspace_root,
    commitment_id,
    *,
    prior_due=DUE_FROM_MOVE,
    actor_id: str,
    source_skill: str,
    reason: str = "due date put back",
    brain_batch_id: Optional[str] = None,
    keep_wait: bool = False,
    undoing_batch: Optional[str] = None,
    undoing_seq=None,
    plan: Optional[dict] = None,
) -> dict:
    """POLICY1-B (b) — put a row's due back EXACTLY: to `prior_due` (a
    calendar day) or, when `prior_due` is None, to NO DATE. The sanctioned
    "clear the due" write: ONE `commitment_updated` through the same gate,
    `new_due: <date>` or `new_due: null` + `due_cleared: true`, carrying the
    due it replaced as `prior_due` (so a restore is itself restorable).

    This is what the `commitment_due` reverser calls, and what a surface's
    per-item undo calls with the `prior_due` the deferral returned. A row
    that is closed moves nothing (`not_open`). An unparseable `prior_due`
    refuses before the lock — a restore must never write a date it cannot
    read back. `keep_wait` (an undo of batch `undoing_batch`, cr1#1322):
    refused (`undo_refused`, nothing written) while the item waits on an
    event, unless that wait is the one this batch ended and its undo has
    just put back; and refused when this batch also ended a wait whose undo
    was refused, so the date and the wait go back together or not at all.

    cr1#1344: a restore is always an undo of one date move, and it never
    erases a newer date. The move is the one at `undoing_seq` (the change
    ref `brain_undo` holds) or, for a surface's per-item undo, the one live
    move that recorded this `prior_due` (two or none: refused). When a later move stands on
    the item, or its date is no longer the one that move set, nothing is
    written: `undo_refused` with `why: newer_date` and an `ack` naming the
    item. A move undone before answers `already_undone`. The restore
    carries `reversal_of: <the move's seq>`, so the next undo of an older
    move sees this one taken out.

    cr1#1355: an undo by seq puts back the date THAT move recorded, read
    from the book, so two moves on one item, or two that recorded the same
    earlier date, each undo exactly their own. `prior_due` may be left out
    (`DUE_FROM_MOVE`) when `undoing_seq` is given; a `prior_due` the caller
    passes that disagrees with the move's own is refused as `unrecorded`,
    nothing written (a stale or crossed handle never writes its date). An
    undo of a move already put back answers `already_undone` with an `ack`.

    Review of #1606: `plan` (`{plan_at, plan_minutes, plan_batch_id}`,
    optional) is the Week plan block of the move whose date this puts back,
    carried on the put-back row so the block stands again. The plan's batch
    rides as `plan_batch_id`, never `brain_batch_id`: a row in the plan's
    batch would be reversed by the plan's own Put it back."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    from_move = prior_due is DUE_FROM_MOVE
    if from_move and undoing_seq is None:
        raise ValueError("restore_due needs prior_due, or undoing_seq to read it from the move")
    if not from_move and prior_due not in (None, ""):
        _later_when(str(prior_due))   # an unparseable date refuses before the lock
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"restore_due:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        if keep_wait:
            from commitment_wait import UNDO_CHANGED, STATUS_UNDO_REFUSED, batch_wait_end, waiting_ids
            ended, put_back = batch_wait_end(events_path, cid, undoing_batch)
            if (ended and not put_back) or (cid in waiting_ids(events_path) and not put_back):
                return {"status": STATUS_UNDO_REFUSED, "commitment_id": cid, "why": UNDO_CHANGED}
        current = effective_due(events_path, cid)
        verdict = _due_undo_verdict(events_path, cid, undoing_seq=undoing_seq,
                                    prior_due=prior_due, undoing_batch=undoing_batch,
                                    current=current)
        title = " ".join(str(_commitment_field(target, "title")
                             or (target.get("data") or {}).get("summary") or "").split())[:80]
        if verdict.get("why") == "already":
            return {"status": "already_undone", "commitment_id": cid,
                    "ack": _due_already_ack(title)}
        act = verdict.get("act") or {}
        if verdict.get("why"):
            pass   # refused above: newer date or not on record
        elif undoing_seq is not None:
            # cr1#1355: by seq, the date to put back is the move's own. A move
            # that recorded none, or a caller's date that disagrees, writes
            # nothing.
            if "prior_due" not in act or (
                    not from_move and not _same_day(prior_due, act.get("prior_due"))):
                verdict = {"why": DUE_UNDO_UNRECORDED}
            else:
                prior_due = act.get("prior_due")
        if verdict.get("why"):
            return {"status": "undo_refused", "commitment_id": cid, "why": verdict["why"],
                    "due": current,
                    "ack": _due_undo_ack(title, verdict["why"])}
        new_due = None
        if prior_due not in (None, ""):
            try:
                new_due = _later_when(str(prior_due))[0]
            except ValueError:
                return {"status": "undo_refused", "commitment_id": cid,
                        "why": DUE_UNDO_UNRECORDED, "due": current,
                        "ack": _due_undo_ack(title, DUE_UNDO_UNRECORDED)}
        data: dict = {
            "commitment_id": cid,
            "new_due": new_due,
            "prior_due": current,
            "restored_by": actor_id,
            "reason": (reason or "")[:200],
            "brain_change_class": DUE_CHANGE_CLASS,
            "reversal_of": verdict["act_seq"],  # cr1#1344: the move this undoes
        }
        if new_due is None:
            data[DUE_CLEARED_KEY] = True
        else:
            hide = _restored_hide(events_path, cid, new_due)
            if hide:
                data["hidden_until"] = hide
        if brain_batch_id:
            data["brain_batch_id"] = str(brain_batch_id)
        if plan and new_due is not None and "plan_at" in plan:
            data["plan_at"] = plan["plan_at"]
            data["plan_minutes"] = plan.get("plan_minutes")
            if plan.get("plan_batch_id"):
                data["plan_batch_id"] = str(plan["plan_batch_id"])
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "restored", "commitment_id": cid, "due": new_due,
            "cleared": new_due is None, "event": ev}


def _event_seq_of(ev):
    """The event's seq, normalized (`event_seq.event_seq`)."""
    from event_seq import event_seq
    return event_seq(ev)


def _later_undo_ack(title: str) -> str:
    """The plain line for a refused Later undo that ended a wait (cr1#1345)."""
    return f"{title or 'That item'} changed after that, so I left it."


def _own_hide_batch(events_path, cid: str, hide_seq) -> Optional[str]:
    """cr1#1366: the batch the hide at `hide_seq` carries, when every change
    in it is on `cid` (a per-item undo must never reverse another item), or
    None. Read only."""
    from commitment_wait import _load, _target
    events = [ev for ev in _load(events_path) if isinstance(ev, dict)]
    own = next((ev for ev in events if ev.get("type") == "chat_dismissal"
                and _event_seq_of(ev) == hide_seq), None)
    bid = ((own or {}).get("data") or {}).get("brain_batch_id")
    if not bid:
        return None
    mine = [ev for ev in events if isinstance(ev.get("data"), dict)
            and ev["data"].get("brain_batch_id") == bid and ev["data"].get("brain_change_class")]
    keys = {cid}
    try:
        from mute_ledger import _item_keys
        keys = _item_keys(events, cid)
    except Exception:  # noqa: BLE001 - the plain id is the floor
        pass
    if not mine or any(str(_target(ev["data"], ev)).strip() not in keys for ev in mine):
        return None
    return str(bid)


def undo_later(workspace_root, handle, *, actor_id: str, source_skill: str,
               reason: str = "triage undo") -> dict:
    """cr1#1345: a surface's own per-item undo of one Later, off the `undo`
    handle `apply_later` answered (`{commitment_id, route, seq, wait_batch,
    prior_due}`), under the reverser contract a bare `undo` uses.

    A Later that ended a wait (`wait_batch` set) is undone through
    `brain_undo.undo_batch` for that batch, so the date (or the hiding, on an
    item owed to the owner) and the wait come back together or not at all
    (cr1#1322). A plain date move goes through `restore_due` by the move's
    seq (cr1#1355), never under a newer date or a newer wait (cr1#1344). A
    plain hiding is lifted by its seq (`mute_ledger.clear_dismissal`). A
    handle cached before this change (no seq) falls back to the move that
    recorded its `prior_due`.

    Answers `restored` (the item reads as before the Later), `already_undone`,
    or `undo_refused` with `why` and an `ack` naming the item; nothing is
    written on a refusal. `partial` would mean the batch put back only part
    of it; it is booked a refusal too, and its `ack` says so."""
    h = handle if isinstance(handle, dict) else {}
    if isinstance(h.get("undo"), dict):
        h = h["undo"]
    cid = str(h.get("commitment_id") or "")
    if not cid:
        raise ValueError("undo_later needs the Later's undo handle (its commitment_id)")
    from pathlib import Path as _Path
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    index = _scan_commitment_index(events_path)
    cid = normalize_commitment_id(cid, index)
    target = index["by_id"][cid]
    title = " ".join(str(_commitment_field(target, "title")
                         or (target.get("data") or {}).get("summary") or "").split())[:80]

    def _refused(why: str) -> dict:
        ack = (_due_undo_ack(title, why) if why in (DUE_UNDO_UNRECORDED, DUE_UNDO_NEWER)
               else _later_undo_ack(title))
        return {"status": "undo_refused", "commitment_id": cid, "why": why, "ack": ack}

    if (h.get("seq") is None and not h.get("wait_batch") and h.get("route") != "snooze"
            and "prior_due" in h):
        # A handle cached before cr1#1345 holds only `prior_due`: find the one
        # live move that recorded it, and when that move's batch also ended a
        # wait, undo the two together (review round: the bare restore lost the
        # wait and answered `restored`).
        found = _due_undo_verdict(events_path, cid, undoing_seq=None,
                                  prior_due=h.get("prior_due"), undoing_batch=None,
                                  current=effective_due(events_path, cid))
        if found.get("act_seq") is not None:
            from commitment_wait import _load as _wload, batch_wait_end
            act = next((ev for ev in _wload(events_path) if isinstance(ev, dict)
                        and _event_seq_of(ev) == found["act_seq"]), None)
            bid = ((act or {}).get("data") or {}).get("brain_batch_id")
            h = {**h, "seq": found["act_seq"], "route": "defer"}
            if bid and batch_wait_end(events_path, cid, bid)[0]:
                h["wait_batch"] = bid

    batch = h.get("wait_batch")
    if not batch and h.get("route") == "snooze" and h.get("seq") is not None:
        # cr1#1366: a plain hiding carries its own batch now; when that batch
        # holds this Later and nothing else, it is undone through the batch,
        # so the marker is written and no other door offers it again. A hide
        # from a run that holds other items, or one written before the batch
        # (none), is lifted by its seq below.
        batch = _own_hide_batch(events_path, cid, h.get("seq"))
    if batch:
        from commitment_wait import _load, _target
        mine = [ev for ev in _load(events_path) if isinstance(ev, dict)
                and isinstance(ev.get("data"), dict)
                and ev["data"].get("brain_batch_id") == batch
                and ev["data"].get("brain_change_class")]
        # The batch must hold this one Later and nothing else: undoing a
        # surface's whole run from a per-item undo would reverse other items.
        if not mine or any(_target(ev["data"], ev) != cid for ev in mine):
            return _refused(DUE_UNDO_UNRECORDED)
        if h.get("route") != "snooze":
            # Review round: the wait end's own reverser accepts the date its
            # batch set, even when a newer move set that same date since; the
            # batch would then put the wait back and clear the newer date,
            # with the date's own reverser refusing after. So the date move
            # must still hold the item before anything is written.
            seq = h.get("seq")
            if seq is None:
                seq = next((_event_seq_of(ev) for ev in mine
                            if ev["data"].get("brain_change_class") == DUE_CHANGE_CLASS), None)
            if seq is None:
                return _refused(DUE_UNDO_UNRECORDED)
            pre = _due_undo_verdict(events_path, cid, undoing_seq=seq,
                                    prior_due=h.get("prior_due"), undoing_batch=None,
                                    current=effective_due(events_path, cid))
            # "already": the date is back; the batch undo answers for the rest.
            if pre.get("why") and pre["why"] != "already":
                return _refused(pre["why"])
        from brain_undo import undo_batch
        out = undo_batch(workspace_root, {"kind": "brain_batch", "batch_id": str(batch)},
                         undone_by=actor_id, source_skill=source_skill, user_confirmed=True)
        st = out.get("status")
        if st == "undone":
            res = {"status": "restored", "commitment_id": cid,
                   "due": effective_due(events_path, cid),
                   "wait_restored": bool(h.get("wait_batch")), "batch": out}
            if h.get("route") == "snooze":
                res["lifted"] = True
            return res
        if st == "already":
            return {"status": "already_undone", "commitment_id": cid,
                    "ack": _due_already_ack(title)}
        if out.get("n_undone"):
            return {"status": "partial", "commitment_id": cid, "batch": out,
                    "ack": f"{title or 'That item'}: only part of it went back. Check it on your plate."}
        refused = next((r for r in out.get("results") or [] if r.get("refused")), None)
        res = _refused((refused or {}).get("why") or "changed")
        res["batch"] = out
        return res
    if h.get("route") == "snooze":
        seq = h.get("seq")
        if seq is None:
            return _refused(DUE_UNDO_UNRECORDED)
        from mute_ledger import (STATUS_NEWER_CHANGE, STATUS_NEWER_HIDE, DismissalNotFoundError,
                                 clear_dismissal)
        try:
            # cr1#1364: never under a newer hide on the item; the clear is
            # keyed by target too, so it would take the newer hide out.
            cl = clear_dismissal(workspace_root, seq, cleared_by=actor_id,
                                 source_skill=source_skill, reason=reason,
                                 as_undo=True)
        except DismissalNotFoundError:
            return _refused(DUE_UNDO_UNRECORDED)
        # cr1#1366: nor under a newer date or wait on it.
        if cl.get("status") in (STATUS_NEWER_HIDE, STATUS_NEWER_CHANGE):
            return _refused("changed")
        if cl.get("status") == "cleared":
            return {"status": "restored", "commitment_id": cid, "lifted": True}
        return {"status": "already_undone", "commitment_id": cid,
                "ack": _due_already_ack(title)}
    if "prior_due" not in h and h.get("seq") is None:
        return _refused(DUE_UNDO_UNRECORDED)
    # cr1#1355: by the move's seq, the date put back is the one that move
    # recorded; the cached `prior_due` is only the fallback for a handle
    # cached without a seq (found above), never a second source of truth.
    out = restore_due(workspace_root, cid,
                      prior_due=DUE_FROM_MOVE if h.get("seq") is not None else h.get("prior_due"),
                      actor_id=actor_id, source_skill=source_skill, reason=reason,
                      keep_wait=True, undoing_batch=None, undoing_seq=h.get("seq"))
    if out.get("status") == "undo_refused" and not out.get("ack"):
        # A newer wait stands on the item (cr1#1322's refusal carries no line).
        out = {**out, "ack": _later_undo_ack(title)}
    return out


def _within_recent_window(activity_iso: Optional[str], now_iso: str,
                          *, days: int = RECENT_ACTIVITY_WINDOW_DAYS) -> bool:
    """True iff `activity_iso` is within `days` of `now_iso` (inclusive)."""
    act = _parse_date(activity_iso)
    now = _parse_date(now_iso)
    if act is None or now is None:
        return False
    return (now - act).days <= days and act <= now


# Default: a sent-reconcile cursor older than this many days is "stale".
RECONCILE_STALE_DAYS = 1


def reconcile_is_stale(sent_reconcile_cursor: Optional[str], now_iso: str,
                       *, days: int = RECONCILE_STALE_DAYS) -> bool:
    """True iff sent-mail reconciliation is behind: the cursor is absent, or it
    is more than `days` days older than now. When True, the brief MUST soften any
    commitment the user owes — they may have already completed it by a sent email
    that hasn't been reconciled yet — instead of telling them to redo it. This is
    the deterministic floor for Bug #98: even if a given run skips the actual
    reconciliation fetch, the brief still won't send the CEO to redo done work."""
    cur = _parse_date(sent_reconcile_cursor)
    now = _parse_date(now_iso)
    if cur is None or now is None:
        return True
    if (cur - now).days > 1:
        # CURSORCLAMP1 (cr1#149): a cursor dated well AFTER now (a bad hand
        # edit, a corrupted write, a clock a month out) used to read as fresh
        # forever, since the gap is negative. It says nothing true about when
        # reconciliation last ran, so it reads as stale: the brief softens its
        # claims rather than telling the owner nothing needs redoing. ONE day
        # of lead is tolerated on purpose: the cursor is a UTC instant while
        # the drivers hand this reader the workspace's LOCAL date, so an
        # evening reconcile on a US workspace writes a cursor dated tomorrow
        # in UTC minutes after it ran (review of cr1#149).
        return True
    return (now - cur).days > days


# -----------------------------------------------------------------------------
# The one counting API (Stage A)
# -----------------------------------------------------------------------------

# The four headline buckets, as ids. Spelled once so no surface invents its
# own spelling of a bucket name (F-47 P2b / F-56: four different open counts
# in one day came from each surface folding buckets its own way).
BUCKET_YOU_OWE = "you_owe"
BUCKET_OWED_TO_YOU = "owed_to_you"
BUCKET_UNOWNED = "unowned"
BUCKET_UNCONFIRMED = "unconfirmed"
HEADLINE_BUCKETS = (BUCKET_YOU_OWE, BUCKET_OWED_TO_YOU, BUCKET_UNOWNED,
                    BUCKET_UNCONFIRMED)


def bucket_of(commitment_event: dict,
              user_person_id: Optional[str]) -> str:
    """THE headline-bucket membership predicate for ONE top-level commitment.

    `count_commitments` counts by calling this; any surface that has to place
    a row in a bucket (SPEC_BOARD1's board tabs and pinned strips) calls the
    SAME function rather than re-deriving ownership. That is the whole point:
    a bucket count and a bucket membership that disagree is the F-56 defect
    class, and it can only be prevented structurally — one predicate, two
    readers.

    Returns one of `HEADLINE_BUCKETS`:

      unconfirmed  — pending_review (INTAKE 2026-07-31: a queue member, not
                     an open commitment; it counts in that ONE tile and
                     nowhere else, so it is checked FIRST)
      you_owe      — a resolvable owner that IS the primary user
      owed_to_you  — a resolvable owner that is someone else
      unowned      — no resolvable owner_id (extraction gap; still open)

    `user_person_id=None` (unresolvable primary user) degrades exactly as
    `count_commitments` documents: nothing matches the user, so every owned
    item reads as owed_to_you.

    Expects a TOP-LEVEL item (callers partition sub-items out first via
    `cru_match.partition_subitems`) — a sub-item is a step of a promise, not a
    promise, and never carries a bucket of its own.
    """
    if _is_pending_review(commitment_event):
        return BUCKET_UNCONFIRMED
    owner = _commitment_field(commitment_event, "owner_id")
    if owner and user_person_id and owner == user_person_id:
        return BUCKET_YOU_OWE
    if owner:
        return BUCKET_OWED_TO_YOU
    return BUCKET_UNOWNED


# ---------------------------------------------------------------------------
# PLATE1 D8 (2026-09-03) — no surface renders lanes without a primary user
# ---------------------------------------------------------------------------

# The one plain line every surface renders when it cannot tell whose
# workspace this is. Spelled once: the plate, the brief, the daily chats and
# the counting API all say the same sentence, and none of them render a
# "you owe 0 / owed to you 231" lane in its place (the F-56 class: the
# operator book read exactly that for weeks because the pointer was unset).
PRIMARY_USER_REFUSAL_LINE = (
    "I could not work out whose workspace this is, so I can't sort what's "
    "yours from what's owed to you. Nothing was rendered — update Command "
    "Room and the update sets the owner pointer for you.")


class PrimaryUserUnresolvedError(ValueError):
    """`count_commitments` was asked to bucket by direction with no primary
    user. Before PLATE1 the call DEGRADED (you_owe=0, everything owed to
    you) and every surface rendered that lie as numbers. Now it refuses;
    the surface renders `PRIMARY_USER_REFUSAL_LINE` and no lanes. A caller
    that genuinely needs only the user-independent numbers (total / overdue
    / undated) passes `unresolved_ok=True` and gets the old degrade — and
    must never render a direction bucket from that result."""

    def __init__(self, message: str = PRIMARY_USER_REFUSAL_LINE):
        super().__init__(message)


def count_commitments(
    open_commitments: list[dict],
    *,
    user_person_id: Optional[str] = None,
    now_iso: Optional[str] = None,
    movement: Optional[dict] = None,
    unresolved_ok: bool = False,
) -> dict:
    """Canonical commitment counts over an already-loaded open set (pure).

    PLATE1 D8 (2026-09-03): `user_person_id=None` RAISES
    `PrimaryUserUnresolvedError` unless the caller passes
    `unresolved_ok=True`. The degrade documented below ("nothing matches the
    user, so every owned item reads as owed_to_you") is exactly the number
    the operator book rendered for weeks with the pointer unset; a surface
    must refuse with one plain line instead of rendering it. The escape is
    for user-independent readers only (the tracker's `total`).

    THE one place the open/overdue/undated/by-direction math lives. Every
    number a surface renders about open commitments comes from this function —
    directly, via `commitment_counts(workspace_root)`, or via
    `compute_brief_state(...)["counts"]` (which delegates here).

    INTAKE (2026-07-31) — pending_review items are QUEUE MEMBERS, not open
    commitments. A `data.pending_review` item is an UNCONFIRMED extraction:
    the extractor guessed, nobody has agreed it is real work, and
    cru_match._is_pending_review already bars it from auto-close and chase.
    So it counts in ONE place — `unconfirmed`, the pointer to the
    needs-your-call queue — and in no other tally here: not `total`, not the
    direction buckets, not overdue/undated/by_kind, not stuck/blocked.
    Confirming one (commitment_state.clear_review_flags /
    confirm_commitment_owner) moves it into the ordinary numbers with no
    other change; dropping one closes it with resolution=dropped. This is a
    DELIBERATE repoint of `total`: before it, an extractor could inflate the
    user's open book by guessing.

    Keys:
      total     — count of NON-pending top-level items: the open book the
                  user is actually carrying. The canonical headline every
                  surface reports (Bug #85 / A85: never you_owe + they_owe,
                  never a confidence- or staleness-filtered subset — the
                  pending exclusion is the one carve-out, and it has its own
                  visible counter).
      you_owe   — owner is the primary user (direction: user owes).
      they_owe  — owner is someone else (direction: owed to the user).
      unowned   — no resolvable owner_id (extraction gap; still open, still in
                  total — omitting these was the v3.18.4 A85 16-vs-18 split).
      overdue   — overdue per the EFFECTIVE due (the loader has already folded
                  `commitment_updated` deferrals, so a pushed item is not
                  overdue). 0 when now_iso is not supplied.
      stuck     — DEPRECATED alias of `overdue`, kept for readers written
                  before v4.5.2 R1b. The number was always overdue-by-due-date;
                  "stuck" was a false label (the printed caption promised a
                  no-movement/blocked metric the system never computed).
                  Never render the word "stuck" for THIS number; render
                  "overdue". The REAL stuck metric is headline["stuck"]
                  (v4.6.0 MC2, below) — this alias's value deliberately does
                  NOT change meaning (extend, don't repoint: pre-R1b readers
                  still get the number they always got).
      undated   — no parseable due date at all (S2 target: < 30% of open).
      by_kind   — open count per data.kind (missing kind reads as `promise`).
      headline  — THE four headline buckets + overdue (v4.5.2 R4 — the one
                  bucket export; F-47 P2b / F-56). Every surface that renders
                  bucket numbers (morning brief, the daily Commitments chat,
                  commitment-triage) renders THESE, verbatim:
                    you_owe / owed_to_you / unowned — CONFIRMED items only
                      (pending_review excluded from all three);
                    unconfirmed — pending_review items, their own line
                      (per the W4b design: unconfirmed items are not owned
                      yet — folding them into a direction is how one day
                      produced four different open counts). INTAKE: this is
                      a POINTER count into the needs-your-call queue, NOT a
                      slice of `total`;
                    needs_review — alias of `unconfirmed`, for readers that
                      name the queue rather than the flag;
                    overdue — same as top-level `overdue` (confirmed set);
                    total — same as top-level `total` (confirmed set).
                  Invariant (INTAKE): you_owe + owed_to_you + unowned
                  == total, and `unconfirmed` sits OUTSIDE that partition
                  (pre-INTAKE it was the fourth term). No surface may
                  re-derive its own buckets or fold unowned/unconfirmed into
                  a direction.
                  v4.6.0 MC2 extends the export (existing keys untouched)
                  with the REAL stuck metric — present ONLY when the caller
                  supplies `movement` (a derive_commitment_movement map) and
                  now_iso:
                    stuck   — open items with no movement for 21+ days OR
                              blocked on a named person (commitment_activity.
                              classify_commitments — THE one derivation);
                    blocked — the subset whose newest movement is an
                              unanswered outbound chase to a named person
                              (blocked ⊆ stuck).
                  When `movement` is not supplied the keys are ABSENT (not
                  0) — "not computed" must never render as "none stuck".

    `movement` — optional {commitment_id: CommitmentMovement} from
    commitment_activity.derive_commitment_movement. Pure callers derive it
    once per fire and pass it; the commitment_counts(workspace_root) wrapper
    derives it automatically.

    `user_person_id=None` (unresolvable primary user) degrades safely: nothing
    matches the user, so you_owe=0 and every owned commitment counts as
    they_owe — total/overdue/undated/by_kind stay exact.

    SUB1 D2 (M ruling 2026-07-16) — a parent with 3 open sub-items counts as
    **1**, not 4: the supplied open set is partitioned via
    cru_match.partition_subitems into TOP-LEVEL items (no live parent link in
    the same set — orphan children count here; they are real open work) and
    SUB-ITEMS, and every number above — total, the four headline buckets,
    overdue, undated, by_kind, stuck/blocked — is computed over the
    TOP-LEVEL partition only. The invariant holds over that partition. This
    is NOT a repoint of a shipped number: every existing workspace has zero
    sub-items, so every existing output is byte-identical (the MC1
    vacuous-safety argument). Counting children in `total` would punish the
    user for planning (decomposing one item jumps 12 → 15 and the headline
    lies about how many real-world promises exist — the W4c volume class).
    Two ADDITIVE headline keys when (and only when) sub-items exist:
      subitems_open                 — open sub-items in the supplied set;
      subitems_done_of_open_parents — closed children of still-open parents
                                      (from the loader's n_subitems_done
                                      stamp; 0 for raw unprojected input).
    ABSENT when the workspace has no sub-items — the MC2 "absent, never a
    guessed 0" rule.
    """
    if user_person_id is None and not unresolved_ok:
        raise PrimaryUserUnresolvedError()
    from cru_match import partition_subitems
    top_level, sub_items = partition_subitems(open_commitments)
    you_owe = they_owe = unowned = overdue = undated = 0
    unconfirmed = 0
    by_kind: dict[str, int] = {}
    _bucket = bucket_of  # THE membership predicate (see its docstring)
    # INTAKE — a pending_review item is a QUEUE MEMBER, not an open
    # commitment. It increments `unconfirmed` (the pointer count) and is
    # skipped from every other tally: direction buckets, overdue, undated,
    # by_kind, and the stuck/blocked classification input below. An
    # extractor's guess must not inflate a number the user reads as "how
    # many promises am I carrying".
    confirmed_top: list[dict] = []
    for ev in top_level:
        bucket = _bucket(ev, user_person_id)
        if bucket == BUCKET_UNCONFIRMED:
            unconfirmed += 1
            continue
        confirmed_top.append(ev)
        if bucket == BUCKET_YOU_OWE:
            you_owe += 1
        elif bucket == BUCKET_OWED_TO_YOU:
            they_owe += 1
        else:
            unowned += 1
        due = _commitment_field(ev, "due")
        if _parse_date(due) is None:
            undated += 1
        elif now_iso and is_overdue(due, now_iso):
            overdue += 1
        kind = commitment_kind(ev)
        by_kind[kind] = by_kind.get(kind, 0) + 1
    headline = {
        "total": len(confirmed_top),
        "you_owe": you_owe,
        "owed_to_you": they_owe,
        "unowned": unowned,
        "unconfirmed": unconfirmed,
        # Alias for readers that name the queue rather than the flag.
        "needs_review": unconfirmed,
        "overdue": overdue,
    }
    if movement is not None and now_iso:
        # v4.6.0 MC2 — the real stuck/blocked metric, from THE one derivation
        # (F-54 cross-surface-split rule: no surface computes its own).
        # SUB1: classified over top-level items only — a child never renders
        # as its own stuck row (its activity bubbles to the parent).
        # INTAKE: classified over the CONFIRMED top-level partition — an
        # unconfirmed extraction cannot be "stuck"; nobody has agreed it is
        # work yet.
        from commitment_activity import classify_commitments
        cls = classify_commitments(confirmed_top, movement, now_iso)
        headline["stuck"] = len(cls["stuck"])
        headline["blocked"] = len(cls["blocked"])
    # SUB1 D2 — the two ADDITIVE keys, present only when sub-items exist
    # (absent, never a guessed 0): open children in the supplied set + closed
    # children of still-open parents (the loader's n_subitems_done stamp).
    subitems_done = 0
    for ev in top_level:
        n = (ev.get("data") or {}).get("n_subitems_done")
        if isinstance(n, int) and not isinstance(n, bool):
            subitems_done += n
    if sub_items or subitems_done:
        headline["subitems_open"] = len(sub_items)
        headline["subitems_done_of_open_parents"] = subitems_done
    return {
        # Canonical open-commitment total == len(top_level): one real-world
        # promise per line (SUB1 D2 — sub-items are steps of a top-level
        # item, never additional promises; zero sub-items → byte-identical
        # to the pre-SUB1 len(open_commitments)). Both the brief header and
        # the coach MUST report THIS number (Bug #85 + the A85 followup).
        # you_owe + they_owe alone drops ownerless items.
        # INTAKE: pending_review items are NOT in this total — they are the
        # needs-your-call queue, counted separately as headline.unconfirmed.
        "total": len(confirmed_top),
        "you_owe": you_owe,
        "they_owe": they_owe,
        "unowned": unowned,
        "overdue": overdue,
        "stuck": overdue,  # deprecated alias — see docstring; never render as "stuck"
        "undated": undated,
        "by_kind": by_kind,
        "headline": headline,
    }


# ---------------------------------------------------------------------------
# WALKFIX1 Item E — THE unconfirmed vocabulary
# ---------------------------------------------------------------------------

# The renderer prose for a row whose title is missing entirely. Spelled once
# and shared by the widget and the board so the two surfaces cannot describe
# the same broken row differently. It says REPAIR because that is the action:
# a title-less row is a damaged record, not a row the user forgot to name.
UNTITLED_PLACEHOLDER = "(untitled — needs repair)"

# The escalation block's own name. The header now carries a reconciliation
# sentence after it, so the NAME is spelled here and the lane key below is what
# any consumer should identify the block by — a rendered sentence is a label,
# never an identifier.
UNCONFIRMED_SECTION_LABEL = "Unconfirmed"

# The stable, non-rendered key on the escalation section. Three shipped suites
# used to find that block by matching its title string; the moment the title
# gained a reconciliation they all broke, which is the point — a surface's
# rendered text is allowed to change and its identity is not.
UNCONFIRMED_LANE = "unconfirmed"


def unconfirmed_slices(*, queue_total, shown: int, escalated: int) -> dict:
    """THE derivation behind every unconfirmed number this product renders.

    Three surfaces show three different unconfirmed numbers, and on the
    2026-08-10 walk they read 198 / 110 / 89 with nothing on any of them
    saying which slice of what each one was. All three are correct; none of
    them was legible. The fix is vocabulary, not arithmetic — but the
    vocabulary only stays true if the three labels come from ONE computation,
    so this function owns all three.

    Inputs, all derived by the caller from the SAME bucketing pass:
      queue_total  the whole pending-review queue (the headline tile's value)
      shown        rows the escalation strip/section actually renders
      escalated    how many of those rows are in the unconfirmed BUCKET

    `shown - escalated` is the crossing set: rows the escalation selector
    pinned that the bucket predicate does not call unconfirmed — the ownerless
    escalation is the live case, and it is a verified non-bug, which is
    exactly why the label has to name it instead of quietly absorbing it.

    Returns the numbers plus the three rendered labels. `None`/unreadable
    `queue_total`, or a total that cannot be reconciled against what is shown,
    degrades every label to its plain form: a reconciliation of one number is
    noise and an invented total is worse than none.
    """
    try:
        shown = int(shown)
        escalated = int(escalated)
    except (TypeError, ValueError):
        shown, escalated = 0, 0
    if isinstance(queue_total, bool) or not isinstance(queue_total, int):
        queue_total = None
    crossing = max(0, shown - escalated)
    remainder = (queue_total - escalated) if queue_total is not None else None
    # Nothing left to reconcile — no remainder AND no crossing row — is the
    # degrade case, not a sentence: "5 rows — 5 escalated of 5" restates one
    # number three times. A negative remainder means the inputs disagree, and
    # an invented total is worse than none.
    degraded = (queue_total is None or remainder is None
                or remainder < 0 or (remainder == 0 and crossing == 0))

    out = {
        "queue_total": queue_total,
        "shown": shown,
        "escalated": escalated,
        "crossing": crossing,
        "remainder": remainder,
        "degraded": degraded,
    }
    if degraded:
        out["section_title"] = UNCONFIRMED_SECTION_LABEL
        out["board_heading_tail"] = f"({shown})"
        out["quick_read"] = None
        return out

    # "Unconfirmed — 110 rows, 109 escalated of 198, plus 1 unowned"
    #
    # The section KEEPS ITS NAME. The spec's draft header dropped the noun
    # ("110 rows — 109 escalated of 198, plus 1 unowned"), and on a surface
    # whose whole job here is legibility a header with no subject is a step
    # backwards: the section header is the only place the widget says what the
    # block IS. Same shape as the board strip's heading, so the two surfaces
    # read as one product.
    parts = [f"{shown} rows", f"{escalated} escalated of {queue_total}"]
    if crossing:
        parts.append(f"plus {crossing} unowned")
    out["section_title"] = f"{UNCONFIRMED_SECTION_LABEL} — " + ", ".join(parts)
    # The board strip pins only rows the strip itself renders, so its heading
    # is the same sentence without the crossing term.
    out["board_heading_tail"] = (
        f"{escalated} escalated of {queue_total} unconfirmed · "
        f"say `needs your call` for the rest") if remainder else f"({shown})"
    noun = ("extraction waiting" if remainder == 1 else "extractions waiting")
    out["quick_read"] = (
        f"{remainder} unconfirmed {noun} (not yet escalated; "
        f"{queue_total} total) — say `needs your call` to clear them."
        if remainder else None)
    return out


def commitment_counts(
    workspace_root,
    *,
    user_person_id: Optional[str] = None,
    now_iso: Optional[str] = None,
) -> dict:
    """THE counting API (Stage A acceptance): load the canonical open set from
    the workspace and return `count_commitments` over it.

    Resolves the primary user via primary_user.resolve_primary_user when not
    supplied, and `now` from the wall clock when not supplied (pass now_iso
    explicitly in tests). Surfaces that already hold the open list (to render
    rows) call `count_commitments(opens, ...)` instead — same math, no second
    read.

    v4.6.0 MC2 — derives the movement map itself (it has the workspace), so
    the returned headline carries the real stuck/blocked numbers. Both scans
    are memoized per file state; the derivation never blocks the counts — a
    movement-scan failure degrades to a headline WITHOUT stuck/blocked
    (absent, never a guessed 0).
    """
    from pathlib import Path as _Path

    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    opens = load_open_commitments(events_path)
    if user_person_id is None:
        try:
            from primary_user import resolve_primary_user
            user_person_id = resolve_primary_user(workspace_root)
        except Exception:
            user_person_id = None
    asked_now = now_iso
    if now_iso is None:
        now_iso = datetime.date.today().isoformat()
    movement = None
    try:
        from commitment_activity import derive_commitment_movement
        movement = derive_commitment_movement(events_path)
    except Exception:
        movement = None
    counts = count_commitments(
        opens, user_person_id=user_person_id, now_iso=now_iso, movement=movement
    )
    # cr1#1012 (train 2): the overdue number is the open list's, the one
    # the Hub and the brief show (the owner's ruling of 2026-11-11). A list
    # that cannot be read leaves the book's own number and says so.
    # The caller's own instant, or none: the open list then reads today in
    # the workspace's timezone, as the Hub and the brief do (never the
    # machine's date, which differs near midnight).
    from open_list import stamp_overdue_or_book
    return stamp_overdue_or_book(counts, workspace_root, asked_now)


# -----------------------------------------------------------------------------
# Meeting-linked commitments (v4.5.2 C1 — the F-44 visibility fix)
# -----------------------------------------------------------------------------
#
# F-44: the 7 items the Jul 7 sweep recovered — two of them about the NEXT
# MORNING's 9:15 — appeared nowhere in that morning's brief or chase, because
# every ranking bucket keys on the due date (overdue / due-near / aging) and
# the captures were undated with empty counterparty fields. Relevance to
# today's meetings is a ranking signal of its own: an open commitment whose
# counterparty is in the room, or whose text names someone in the room, is
# surfaced regardless of due date, kind, or thread activity.


def _name_tokens(name: Optional[str]) -> list[str]:
    """Lowercase word tokens of a display name / free text, possessives and
    punctuation stripped ("Bo's" -> "bo")."""
    if not name or not isinstance(name, str):
        return []
    out = []
    for raw in name.lower().replace("'s ", " ").split():
        tok = "".join(c for c in raw if c.isalpha())
        if tok.endswith("s") and raw.endswith("'s"):
            tok = tok[:-1]
        if tok:
            out.append(tok)
    return out


def _one_edit_apart(a: str, b: str) -> bool:
    """True iff strings are equal or one insert/delete/substitute apart —
    catches transcript-spelling drift like "Skylar" vs the resolved
    "Skyler" (the exact F-44 item) without fuzzy-matching short names."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = j = edits = 0
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
            continue
        edits += 1
        if edits > 1:
            return False
        if la == lb:
            i += 1
        j += 1
    return True


def _tokens_match(a: str, b: str) -> bool:
    """Name-token equality with single-edit tolerance for tokens long enough
    that a typo/ASR variant can't collide with a different real name (>= 5
    chars both). Short names ("Bo", "Rio") must match exactly."""
    if not a or not b:
        return False
    if a == b:
        return True
    return len(a) >= 5 and len(b) >= 5 and _one_edit_apart(a, b)


def _commitment_match_text(ev: dict) -> str:
    """The text a name-mention is looked for in: title + summary +
    free-text counterparty/owner names (all shapes via _commitment_field)."""
    d = ev.get("data") or {}
    parts = [
        _commitment_field(ev, "title") or "",
        d.get("summary") or "",
        d.get("counterparty_name") or "",
        d.get("owner_external") or "",
    ]
    return " ".join(p for p in parts if p)


def match_commitments_to_meetings(
    open_commitments: list[dict],
    meetings: Iterable[dict],
    *,
    user_person_id: Optional[str] = None,
) -> list[dict]:
    """Match open commitments to today's meetings by counterparty OR
    name-mention (v4.5.2 C1 / F-44). Pure — no I/O.

    `meetings`: iterable of {"meeting_id", "title", "attendee_person_ids":
    [...], "attendee_names": [...]}. The caller builds these from today's
    calendar pull, resolving attendee emails to person_ids and expanding
    attendee display names with their alias spellings from aliases.json —
    the matcher itself does no entity resolution.

    A commitment links to a meeting when EITHER:
      - counterparty: its counterparty_id OR owner_id is an attendee
        (the primary user is ignored — they attend their own meetings), or
      - name_mention: an attendee's name appears in the commitment's
        title/summary/free-text name fields (full-name substring, or
        given-name token match with single-edit tolerance for >= 5-char
        tokens — "Skylar" in a sweep summary matches attendee "Skyler").

    Deliberately applies NO due-date, kind, pending_review, or activity
    filter: a missing due date must not make a meeting-relevant item
    invisible on the day of the meeting (F-44's failure). Consumers render
    pending_review items as needing confirmation, not as confirmed chase.

    Returns one row per (commitment, first matching meeting):
      {commitment_id, title, kind, due, owner_id, counterparty_id,
       pending_review, meeting_id, meeting_title, match, matched_name}
    """
    meeting_list = []
    for m in meetings or []:
        att_ids = {
            pid for pid in (m.get("attendee_person_ids") or [])
            if pid and pid != user_person_id
        }
        att_names = []
        for n in (m.get("attendee_names") or []):
            toks = _name_tokens(n)
            if toks:
                att_names.append((n, toks))
        meeting_list.append((m, att_ids, att_names))
    if not meeting_list:
        return []

    from commitment_parties import counterparty_ids as _cp_ids
    out: list[dict] = []
    for ev in open_commitments:
        # MC1: the FULL counterparty roster (legacy single + list) — a
        # meeting is relevant when ANY of a multi-counterparty commitment's
        # people is in the room, not just the first.
        cp_ids = _cp_ids(ev)
        owner_id = _commitment_field(ev, "owner_id")
        text = _commitment_match_text(ev).lower()
        text_tokens = _name_tokens(text)

        for m, att_ids, att_names in meeting_list:
            match = None
            matched_name = None
            cp_hit = next((c for c in cp_ids if c in att_ids), None)
            if cp_hit or (owner_id and owner_id in att_ids):
                match = "counterparty"
                matched_name = cp_hit or owner_id
            else:
                for display, toks in att_names:
                    full = " ".join(toks)
                    if full and full in " ".join(text_tokens):
                        match, matched_name = "name_mention", display
                        break
                    # Given-name token match (first token of the attendee name)
                    # against every token of the commitment text.
                    given = toks[0]
                    if any(_tokens_match(given, t) for t in text_tokens):
                        match, matched_name = "name_mention", display
                        break
            if match:
                row = {
                    "commitment_id": _commitment_id(ev),
                    "title": _commitment_field(ev, "title") or "",
                    "kind": commitment_kind(ev),
                    "due": _commitment_field(ev, "due"),
                    "owner_id": owner_id,
                    "counterparty_id": (cp_ids[0] if cp_ids else None),
                    "counterparty_ids": cp_ids,
                    "pending_review": _is_pending_review(ev),
                    "meeting_id": m.get("meeting_id"),
                    "meeting_title": m.get("title") or "",
                    "match": match,
                    "matched_name": matched_name,
                }
                # SUB1 D5 — meeting-match deliberately KEEPS seeing children
                # (F-44: a step relevant to today's meeting must surface on
                # the day of the meeting); the row carries the parent link so
                # renderers show "part of: [parent]".
                d_ev = ev.get("data") or {}
                if isinstance(d_ev.get("parent_id"), str) and d_ev.get("parent_id"):
                    row["parent_id"] = d_ev["parent_id"]
                    if d_ev.get("parent_title"):
                        row["parent_title"] = d_ev["parent_title"]
                out.append(row)
                break  # first matching meeting wins; one row per commitment
    return out


# -----------------------------------------------------------------------------
# Brief state (promoted from brief_state.py, v3.14.8+)
# -----------------------------------------------------------------------------


def compute_brief_state(
    *,
    open_commitments: list[dict],
    user_person_id: str,
    now_iso: str,
    threads: Optional[dict] = None,
    calendar_events: Optional[Iterable[dict]] = None,
    thread_activity: Optional[dict] = None,
    sent_reconcile_cursor: Optional[str] = None,
    todays_meetings: Optional[Iterable[dict]] = None,
    commitment_movement: Optional[dict] = None,
    workspace_root=None,
    snooze_now_iso: Optional[str] = None,
) -> dict:
    """Compute the deterministic commitment state for a brief / commitments fire.

    Inputs (all caller-supplied; this function does NO connector I/O):
      open_commitments: list of open commitment event dicts, exactly as returned
        by `load_open_commitments`.
      user_person_id: the primary user's person_id.
      now_iso: current time as an ISO string (caller passes it — keeps the
        function pure and testable; never call datetime.now() in here).
      threads: optional dict keyed by thread_id →
        {"latest_sender_is_user": bool, "latest_msg_ts": iso}. The caller resolves
        each linked thread's latest message once (Gmail get_thread) and records
        whether the user was the latest sender. Threads not present → no
        email_reply drop applied for that commitment.
      calendar_events: optional iterable of Path-5-shaped calendar event dicts
        ({attendee_person_ids, summary, created_ts, accepted_by, calendar_event_id}).
        Passed straight to `match_calendar_to_commitments`.
      thread_activity: optional dict keyed by thread_id → latest-activity ISO
        string (max ts of any event on that thread). Drives the 7-day stopgap.
      todays_meetings: optional iterable of today's meetings
        ({"meeting_id", "title", "attendee_person_ids", "attendee_names"} —
        see match_commitments_to_meetings). When supplied, the returned
        state carries `meeting_linked`: open commitments relevant to today's
        meetings by counterparty or name-mention, REGARDLESS of due date,
        kind, or thread activity (v4.5.2 C1 / F-44 — an undated sweep
        capture about today's 9:15 must not be invisible on the day of the
        9:15). Both directions; the needs_attention drop rules deliberately
        do NOT apply to this list.
      commitment_movement: optional {commitment_id: CommitmentMovement} from
        commitment_activity.derive_commitment_movement (v4.6.0 MC2). When
        supplied, counts["headline"] carries the real stuck/blocked numbers.
        compute_and_log_brief_state derives it automatically from the
        workspace; direct callers of THIS pure function pass it themselves.
      workspace_root: optional workspace path, forwarded to Path 5
        (`match_calendar_to_commitments`) for F-28 — the roster reader needs
        the entity graph to see that one person written as BOTH a
        `counterparty_id` and that person's free-text name is ONE
        counterparty, not two. Without it Path 5's MC1 downgrade carries a
        parameter nothing fills (the post-review F-1 dead-rail finding). This
        function still does no I/O of its own — it forwards the path to
        callees that do. `None` is byte-identically pre-F-28.
        CLUSTCOUNT1 (2026-08-26) extends the forward: the same path also
        reaches `commitment_cluster.render_clusters`, so `counts["headline"]`
        gains `information_count` / `information_line` ("9 items, 41 rows")
        whenever the confirmed open set actually clusters. `None` here is
        also byte-identically pre-CLUSTCOUNT1 on this axis.

    Returns:
      {
        "counts": count_commitments(open_commitments, ...) — the canonical
            counting API's dict verbatim (total/you_owe/they_owe/unowned/
            stuck/undated/by_kind), with `counts["headline"]` additionally
            carrying `information_count` / `information_line` when
            CLUSTCOUNT1's clustering pass (above) found something to fold —
            absent otherwise, never a guessed pair of equal numbers,
        "needs_attention": [  # you-owe items that survived ALL drops
            {"commitment_id", "title", "owner_id", "thread_id", "due",
             "overdue": bool}
        ],
        "dropped": [ {"commitment_id", "reason"} ],  # reason in
            # {"calendar_action", "email_reply", "recent_activity"}
        "meeting_linked": match_commitments_to_meetings(...) rows ([] when
            todays_meetings not supplied),
      }

    Surfacing scope: `needs_attention` contains only commitments the USER owes —
    the "ball is on you" / "reply to X" class where the recurring bug lived.
    Counter-party-owed items ("they owe") are counted in the header but resolved
    by the inbound/transcript paths, not surfaced-then-dropped here.
    """
    threads = threads or {}
    thread_activity = thread_activity or {}
    # cr1#1292: a snoozed item (any surface's snooze or hold on it, and the
    # owner's own item a Later moved, ruling 2026-11-17) is not on the brief
    # or the End of Day bookend until its date, the same set the plate
    # leaves out. Read here, where every caller holding the workspace
    # (the brief writer, the composed brief pack, the End of Day) passes.
    # A snooze ends at an instant, so it is read at `snooze_now_iso`, the
    # caller's real clock, when given: the drivers hand `now_iso` over as a
    # bare local day, and reading a snooze at that day's midnight UTC would
    # disagree with the Hub for hours.
    _snz_at = snooze_now_iso or now_iso
    if workspace_root is not None and open_commitments and _snz_at:
        from mute_ledger import drop_snoozed, workspace_item_snoozes
        open_commitments = drop_snoozed(
            open_commitments, workspace_item_snoozes(workspace_root, _snz_at))[0]
    # Deterministic Bug #98 floor: is sent-mail reconciliation behind?
    reconcile_stale = reconcile_is_stale(sent_reconcile_cursor, now_iso)

    # Counts come from THE counting API — the brief header, the coach headline,
    # and commitment_counts() are the same number by construction (Stage A).
    # PLATE1 D8 — the brief and the day-close adopt the plate in night 2.
    # Until then a pack on an unresolvable workspace still BUILDS (the
    # scheduled fire must not crash), but it carries the refusal line under
    # `primary_user_unresolved` so the adopted brief prints that line and no
    # lanes. The degrade is explicit here, never the silent default.
    primary_user_unresolved = None if user_person_id else PRIMARY_USER_REFUSAL_LINE
    counts = count_commitments(
        open_commitments, user_person_id=user_person_id, now_iso=now_iso,
        movement=commitment_movement,
        unresolved_ok=user_person_id is None,
    )

    # SUB1 D2/D5 — needs_attention iterates TOP-LEVEL you-owe items only: a
    # parent row carries its progress; a child never renders as its own brief
    # line (orphan children partition top-level and surface normally).
    from cru_match import partition_subitems
    top_level_commitments, _sub_items = partition_subitems(open_commitments)

    # CLUSTCOUNT1 (REVIEW_PR62 F-3 / DEV-1) — the bookend counters learn the
    # information count. CLUSTER1 made every QUEUE surface state one line per
    # real-world item; the two bookends (end-of-day, morning brief) could not
    # follow it in that build because `count_commitments` is a pure reader
    # over an already-loaded list, with no workspace in hand to run the
    # clusterer. THIS function already holds `workspace_root` (F-28, for
    # Path 5's roster read) — the SAME clusterer the queues consult
    # (`commitment_cluster.render_clusters` / `information_count`) runs here,
    # over the SAME confirmed top-level set `count_commitments` just counted:
    # `top_level_commitments` (above) minus pending-review, via
    # `_is_pending_review` — the one predicate `bucket_of` itself gates on,
    # reused rather than re-derived, so this set is byte-for-byte
    # `count_commitments`'s own `confirmed_top` (headline["total"] counts it).
    #
    # Additive and drop-empty, the CLUSTER1 contract one level up: the keys
    # land on `counts["headline"]` ONLY when `workspace_root` is supplied AND
    # something actually clusters. A workspace with no clusters — or a caller
    # that still hands over no `workspace_root` — renders BYTE-IDENTICAL to
    # pre-CLUSTCOUNT1 output; `render_clusters` is the same defensive wrapper
    # every queue calls, so a clustering failure degrades to nothing here too,
    # never to a broken bookend.
    if workspace_root is not None:
        try:
            from commitment_cluster import information_count, render_clusters

            confirmed_top = [ev for ev in top_level_commitments
                             if not _is_pending_review(ev)]
            clusters = render_clusters(confirmed_top,
                                       workspace_root=workspace_root,
                                       now_iso=now_iso)
            # cr1#1067 (owner ruling 2026-11-12, unfold): a copy the overdue
            # number counts is never folded under a line it does not count,
            # here as on the plate and in triage, so an unfolded copy is an
            # item of its own on the bookend too. (The bookend still counts
            # observed rows and folds across blocks, which the plate does
            # not; that gap predates this.) An unreadable list leaves the
            # folds as they were.
            from commitment_cluster import unfold_counted
            try:
                from open_list import counted_ids as _counted_ids
                _counted = _counted_ids(workspace_root, now_iso)
            except Exception:  # noqa: BLE001 - never a guessed verdict
                _counted = None
            clusters = unfold_counted(clusters, _counted)
            if clusters:
                n_rows = len(confirmed_top)
                n_items = information_count(n_rows, clusters)
                noun_items = "item" if n_items == 1 else "items"
                noun_rows = "row" if n_rows == 1 else "rows"
                counts["headline"]["information_count"] = n_items
                counts["headline"]["information_line"] = (
                    f"{n_items} {noun_items}, {n_rows} {noun_rows}")
        except Exception as exc:  # pragma: no cover — a bookend must render
            import sys as _sys
            _sys.stderr.write(
                f"[commitment_state] bookend clustering skipped: {exc}\n")

    you_owe_commitments: list[dict] = [
        ev for ev in top_level_commitments
        if _commitment_field(ev, "owner_id") == user_person_id
        # INTAKE — an unconfirmed extraction is a queue member, not work the
        # user owes: it never enters needs_attention and never reaches the
        # calendar matcher (which could otherwise auto-resolve a guess).
        and not _is_pending_review(ev)
    ]
    # cr1#1291: an item that waits on an event never leads the brief or the
    # day-close: it is off the numbered list (it stays in the counts, as on
    # the plate). Read here, so every caller of this function agrees.
    if workspace_root is not None:
        try:
            from commitment_wait import item_waits
            from events_io import load_events_owner_scoped
            _waits = item_waits(load_events_owner_scoped(str(workspace_root))[0], now_iso)
        except Exception:  # noqa: BLE001 - no ledger read: nothing is known waiting
            _waits = {}
        if _waits:
            you_owe_commitments = [ev for ev in you_owe_commitments
                                   if str(_commitment_id(ev)) not in _waits]

    # Calendar-action drops: one batch call over all you-owe commitments.
    calendar_resolved_ids: set[str] = set()
    if calendar_events:
        cal_results = match_calendar_to_commitments(
            open_commitments=you_owe_commitments,
            user_person_id=user_person_id,
            calendar_events=calendar_events,
            # F-28 — the entity graph is what tells Path 5's MC1 downgrade that
            # one person written as an id AND that person's name is one
            # counterparty. Absent → the raw union, pre-F-28.
            workspace_root=workspace_root,
        )
        calendar_resolved_ids = {
            r["commitment_id"] for r in cal_results
            if r["recommendation"] == "auto_resolve"
        }

    needs_attention: list[dict] = []
    dropped: list[dict] = []

    for ev in you_owe_commitments:
        cid = _commitment_id(ev)
        thread_id = ev.get("primary_thread_id") or ""

        # Priority order: first matching drop wins.
        if cid in calendar_resolved_ids:
            dropped.append({"commitment_id": cid, "reason": "calendar_action"})
            continue
        t = threads.get(thread_id)
        if t and t.get("latest_sender_is_user"):
            dropped.append({"commitment_id": cid, "reason": "email_reply"})
            continue
        if _within_recent_window(thread_activity.get(thread_id), now_iso):
            dropped.append({"commitment_id": cid, "reason": "recent_activity"})
            continue

        due = _commitment_field(ev, "due")
        row = {
            "commitment_id": cid,
            "title": _commitment_field(ev, "title") or "",
            "owner_id": user_person_id,
            "thread_id": thread_id,
            "due": due,
            "overdue": is_overdue(due, now_iso),
            # CAPTUREFLOW §D — the brief's lane ranks due-then-age, so the
            # capture's own ts has to ride the row. Additive, and deliberately
            # the RAW ts rather than a derived age: a now-relative number on a
            # substrate-shaped row is a date bomb (G14's class) the moment
            # anything goldens or caches it. `cap_needs_attention` derives the
            # age itself, from this value and its own `now_iso`.
            "captured_ts": ev.get("ts") or "",
            # When True the brief MUST soften this item (you may have already sent
            # the email that closes it) rather than telling the CEO to redo it.
            "reconcile_stale": reconcile_stale,
        }
        # SUB1 D5 — parent progress rides the row ("2 of 3 sub-items done ·
        # next: …"); keys present only when the item HAS sub-items (the MC2
        # absent-not-0 rule). Values come from the loader's stamps verbatim.
        d_ev = ev.get("data") or {}
        if isinstance(d_ev.get("n_subitems_open"), int) or isinstance(
                d_ev.get("n_subitems_done"), int):
            row["n_subitems_open"] = d_ev.get("n_subitems_open") or 0
            row["n_subitems_done"] = d_ev.get("n_subitems_done") or 0
            if d_ev.get("next_subitem_due"):
                row["next_subitem_due"] = d_ev["next_subitem_due"]
            if d_ev.get("all_subitems_resolved"):
                row["all_subitems_resolved"] = True
        # SPEC OVERDUE1 DD-3 — the overdue-ask mark rides the lane row, so the
        # End of Day's slipped block can stay a PURE function of the rows it is
        # handed (it does no I/O and must not start). Present only when the
        # item actually carries one, the same absent-not-empty rule the SUB1
        # stamps above follow: a row with no key has never been asked about.
        # The value is the projection's own fold verbatim — nothing here
        # re-derives it, and nothing here decides what it means.
        asked_mark = asked_mark_of(ev)
        if asked_mark is not None:
            row["asked"] = dict(asked_mark)
        needs_attention.append(row)

    # Meeting relevance is its own ranking signal (F-44): matched over the
    # FULL open set (both directions), with none of the needs_attention
    # drops — an item about a meeting happening today is surfaced even when
    # undated, task-kind, pending_review, or on a recently-active thread.
    meeting_linked = match_commitments_to_meetings(
        open_commitments, todays_meetings or [], user_person_id=user_person_id
    )

    return {
        "counts": counts,
        # PLATE1 D8 — None when the user resolved; the one plain line otherwise.
        "primary_user_unresolved": primary_user_unresolved,
        "needs_attention": needs_attention,
        "dropped": dropped,
        "meeting_linked": meeting_linked,
        # True iff sent-mail reconciliation is behind (cursor stale/absent). The
        # brief reads this to soften you-owe items instead of telling the CEO to
        # redo work they may have already completed by an unreconciled send.
        "reconcile_stale": reconcile_stale,
    }


# ---------------------------------------------------------------------------
# CAPTUREFLOW §D — the morning brief's needs-attention lane, capped
# ---------------------------------------------------------------------------
#
# The lane was unbounded: 72 rows on the audited workspace, in a surface whose
# whole job is to be readable before coffee. `compute_brief_state` still
# returns the FULL list — the header counts stay unfiltered (the :299 doctrine:
# a cap is a render bound, never a silence, and a count that quietly shrinks is
# its own dishonesty) — and this is the render bound the brief applies on top.

BRIEF_ATTENTION_CAP = 5          # M's ruling, CAPTUREFLOW §0.5 #4
BRIEF_ROTATION_AGE_DAYS = 14     # nothing older than this can stay unseen


def attention_age_days(row: dict, now_iso: str):
    """A lane row's age in whole days, from its `captured_ts`. None when the
    row carries no parseable ts — an unknown age sorts last rather than
    pretending to be brand new, and never rotates."""
    return _age_in_days(row.get("captured_ts"), now_iso)


def _attention_rank(row: dict) -> tuple:
    """Due-then-age. Dated items lead, earliest due first; undated items
    follow, oldest capture first; an unknown capture time sorts last inside
    its band. Pure in the row alone — no clock — so the ORDER of a lane is
    stable across a day and two fires cannot disagree about it."""
    due = _parse_date(row.get("due"))
    captured = _parse_date(row.get("captured_ts"))
    return (
        0 if due is not None else 1,
        due.toordinal() if due is not None else 0,
        0 if captured is not None else 1,
        captured.toordinal() if captured is not None else 0,
        str(row.get("commitment_id") or ""),
    )


def cap_needs_attention(rows, *, cap: int = BRIEF_ATTENTION_CAP,
                        now_iso: str = "",
                        rotation_age_days: int = BRIEF_ROTATION_AGE_DAYS
                        ) -> dict:
    """Rank the needs-attention lane and bound it at `cap`.

    Returns `{"shown": [...], "n_total": int, "n_more": int,
              "more_line": str, "rotated_in": str|None}`.

    THE ROTATION RULE — no item can be suppressed forever. Ranking alone would
    park a low-priority row below the fold permanently: it never ages into the
    top five because five other things always outrank it, and a lane that
    silently never shows a real promise is the same defect as no lane at all.
    So whenever the overflow contains items older than `rotation_age_days`, ONE
    of them takes the last slot, chosen round-robin by the DATE of the fire
    (`now_iso`'s ordinal modulo the aged set). Deterministic — the same day
    yields the same choice, so a re-fire is not a reshuffle — and every aged
    item comes up within `len(aged)` days.

    No new state: the rotation is a pure function of the day and the current
    overflow, which is what keeps it honest across machines (a per-machine
    "last shown" ledger would rotate differently on M's laptop than on his
    desktop). Pure — no I/O."""
    ranked = sorted(list(rows or []), key=_attention_rank)
    cap = max(0, int(cap))
    n_total = len(ranked)
    if n_total <= cap:
        return {"shown": ranked, "n_total": n_total, "n_more": 0,
                "more_line": "", "rotated_in": None}

    shown = ranked[:cap]
    overflow = ranked[cap:]
    rotated_in = None
    if cap > 0:
        aged = []
        for r in overflow:
            age = attention_age_days(r, now_iso)
            if isinstance(age, int) and age >= int(rotation_age_days):
                aged.append(r)
        if aged:
            today = _parse_date(now_iso)
            pick = aged[(today.toordinal() if today else 0) % len(aged)]
            shown = shown[:cap - 1] + [pick]
            overflow = [r for r in ranked[cap:] if r is not pick]
            overflow.insert(0, ranked[cap - 1])
            rotated_in = str(pick.get("commitment_id") or "")

    n_more = n_total - len(shown)
    noun = "one" if n_more == 1 else "more"
    return {
        "shown": shown,
        "n_total": n_total,
        "n_more": n_more,
        # 'commitment triage' is the registered trigger; a bare "triage" routes
        # to inbox-triage, which is a different surface entirely.
        "more_line": (f"…and {n_more} {noun} — say `commitment triage` for "
                      f"the full list."),
        "rotated_in": rotated_in,
    }


#: NUMBER1 3.5 (routed in from SCHEDVIEW1) — how long two identical
#: `brief_state` payloads are read as ONE render arriving twice. The same
#: fifteen minutes `surface_drivers._REFIRE_RECEIPT_GUARD` uses for a
#: re-fired receipt, deliberately: one idiom, two writers, so a reader who
#: knows one knows the other. The guard is on the PAYLOAD, not the clock
#: alone — a book that moved between two fires writes two rows however
#: close together they are.
BRIEF_STATE_REFIRE_GUARD = datetime.timedelta(minutes=15)


def _brief_state_projection(workspace_root, plate_open, now_iso):
    """THE PROJECTION for the audit row, or `None` (NUMBER1 3.4).

    Never guesses and never falls back to a second arithmetic: a caller
    that already built the plate hands its `open` straight in; nobody else
    gets an answer this module invented.
    """
    if isinstance(plate_open, bool):
        return None
    if isinstance(plate_open, int):
        return plate_open
    try:
        from plate_view import surface_numbers
        nums = surface_numbers(workspace_root, now_iso=now_iso)
        if nums.get("ok") is False:
            return None
        value = nums.get("open")
        return int(value) if isinstance(value, int) else None
    except Exception:  # noqa: BLE001 — an audit read never breaks a brief
        return None


def _brief_state_already_written(events_path, payload) -> bool:
    """True when this exact `brief_state` payload was written inside the
    guard (NUMBER1 3.5). Reads the tail only; unreadable means "write it",
    because a missed row is the defect this event exists to catch."""
    try:
        import json as _json
        from event_time import parse_ts
        from pathlib import Path as _Path
        p = _Path(events_path)
        if not p.exists():
            return False
        now = datetime.datetime.now(datetime.timezone.utc)
        # Every computer's own log too (cr1#1061 slice 3): a brief written on
        # the other computer within the guard is still this payload's twin.
        from events_io import merged_lines
        lines = merged_lines(p, encoding="utf-8")
        for line in reversed(lines[-400:]):
            if '"brief_state"' not in line:
                continue
            try:
                ev = _json.loads(line)
            except Exception:
                continue
            if not isinstance(ev, dict) or ev.get("type") != "brief_state":
                continue
            when = parse_ts(ev.get("ts"))
            if when is None or (now - when) > BRIEF_STATE_REFIRE_GUARD:
                return False
            if ev.get("data") == payload:
                return True
        return False
    except Exception:  # noqa: BLE001
        return False


def compute_and_log_brief_state(workspace_root, *, source_skill="morning-briefing",
                                fired_via=None, plate_open=None,
                                **kwargs):
    """Compute the brief state AND emit a `brief_state` audit event carrying the
    CODE's real numbers (Bug #99).

    Why this exists: the brief was caught hand-rolling its counts instead of
    calling `compute_brief_state` (it matched the function's output by luck, then
    bypassed the drop rules it would get subtly wrong over time). You can't force
    a pure, cheap function call with a narration gate — but you CAN make the
    bypass DETECTABLE, the same way the `sent_reconcile` audit event made a skipped
    reconcile detectable (Bug #98-v3). The brief renders from THIS wrapper's
    return value; the wrapper emits a `brief_state` event whose counts come from
    `compute_brief_state` itself (not from anything the model typed). A brief with
    no `brief_state` event for its fire bypassed the computer — checkable in the
    verify loop, no honesty self-report required.

    `kwargs` are passed straight through to `compute_brief_state`.

    v4.6.0 MC2 — derives the commitment movement map from the workspace when
    the caller didn't pass one, so the brief's headline carries the real
    stuck/blocked numbers with no extra orchestrator step. A derivation
    failure degrades to a headline without the keys — never a guessed 0,
    never a blocked brief.

    BRIEFFIX1 Item C (2026-08-09, second-eyes F1) — the event now records WHICH
    KIND OF FIRE wrote it. It is emitted on BOTH paths (the scheduled
    orchestrator's driver and the on-demand "brief me"), and before this it
    carried no discriminator at all: no `fired_via`, no mode, and the same
    `source_skill` either way. Anything reading it therefore could not tell a
    hand-run brief from a scheduled one — which is how the receipt-ordering
    check came to read every manual brief as the defect it was built to catch.

    NUMBER1 3.4 (night 11d) — `plate_open` is THE PROJECTION
    (`plate_view.plate_numbers(view)["open"]`), passed by a caller that
    already built the plate for this same instant and derived here when
    it is not. `data.counts.total` states it, and the confirmed-only book
    `compute_brief_state` counts keeps its own name beside it
    (`counts.open_confirmed`). The 2026-09-16 brief wrote 342 and 305
    into this event while the plate rendered 354: two internal numbers
    for one book, neither of them the one any surface showed (A4, B2.5).
    A derivation that fails writes `projection: null` and leaves
    `counts.total` as the confirmed number — never a guessed equality.

    NUMBER1 3.5 (routed in from SCHEDVIEW1) — ONE ROW PER RENDER. This
    function appends unconditionally and is called once per computation,
    so a fire that computed the state three times wrote three audit rows
    and the receipt-ordering check read the newest of three. A row whose
    payload and `fired_via` match one already written inside
    `BRIEF_STATE_REFIRE_GUARD` is the same render arriving again and
    writes nothing; two genuinely separate fires differ in their payload
    or fall outside the guard and both still write.

    The default is `manual` on purpose, per RECEIPT_CONTRACT § Run-mode
    detection: an unlabelled fire is treated as the interactive one, because
    mislabelling a manual costs a missing note while mislabelling a scheduled
    fabricates history (F-47 P1a). Callers that KNOW pass the value.

    BRIEFDOOR1 MUST 4 (ruling R-RW3-8) — THE WRITER IS NAMED FIRST. On a
    merged seat's sandbox VM this asks `receipts.require_writer_identity`
    before anything is computed, and a run that cannot name its writer
    refuses with the one sentence instead of landing a row stamped
    `machine_id_fallback` (the audit write below swallows its own failures,
    so a refusal left to the append would vanish into a silent no-row). A
    legacy or local seat is not a VM seat: nothing is asked and nothing
    changes.
    """
    try:
        import receipts as _receipts
    except Exception:  # noqa: BLE001 — an older runtime: today's behaviour
        _receipts = None
    if _receipts is not None and _receipts._is_vm_seat():
        _receipts.require_writer_identity(workspace_root=workspace_root)
    if "commitment_movement" not in kwargs:
        try:
            from pathlib import Path as _Path
            from commitment_activity import derive_commitment_movement
            kwargs["commitment_movement"] = derive_commitment_movement(
                _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
            )
        except Exception:
            pass
    # F-28 — this wrapper HOLDS the workspace, so Path 5's roster fix reaches
    # the brief/commitments fires rather than sitting behind a parameter nothing
    # fills. `setdefault`, so an explicit caller value still wins.
    kwargs.setdefault("workspace_root", workspace_root)
    # cr1#1292: `compute_brief_state` leaves a snoozed item out itself.
    state = compute_brief_state(**kwargs)
    # cr1#1012 (train 2): the brief's overdue number is the open list's, the
    # same number the Hub's Today strip and Commitments badge show (the
    # owner's ruling of 2026-11-11, closing cr1#976). The book's own count
    # kept pending rows out but observed and snoozed rows in; the list's
    # rule is one function (`open_list.in_headline_overdue`). A list that
    # cannot be read leaves the book's number and says so in the row.
    from open_list import stamp_state_overdue
    stamp_state_overdue(state, workspace_root, kwargs.get("now_iso"))

    def _normalize_fired_via(value):
        """The canonical spelling, or the environment's, or `manual`.

        MECHANICAL, NOT MODEL-SUPPLIED (fix round 2). The walk's hand-typed
        brief landed `scheduled` in the ledger, because the only thing that
        decided was a value a model typed. Now: a caller that KNOWS still
        wins, and a caller that says nothing gets `CR_FIRED_VIA` — which only
        the bootloader sets, and only because the bootloader IS the scheduled
        fire. An interactive chat carries no such variable and lands `manual`.

        Import-tolerant: the audit write must never be what breaks a brief.
        """
        try:
            from receipts import FIRED_VIA, resolve_fired_via
            via = resolve_fired_via(value)
            return via if via in FIRED_VIA else "manual"
        except Exception:  # noqa: BLE001
            return value if value in ("scheduled", "manual", "catchup") else "manual"

    try:
        from pathlib import Path as _Path
        from atomic_write import atomic_append_jsonl as _append
        events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
        # seq/ts are auto-stamped inside the writer lock; the Phase 1 gate
        # validates the type (brief_state is registered in events.schema.json).
        # by_kind is dropped from the audit payload to keep the event small;
        # "stuck" is dropped because it is a deprecated alias of "overdue"
        # (v4.5.2 R1b) — new events never carry the false label.
        counts = {k: v for k, v in state["counts"].items()
                  if k not in ("by_kind", "stuck")}
        # NUMBER1 3.4 -- the projection, or an honest null.
        confirmed = counts.get("total")
        projection = _brief_state_projection(workspace_root, plate_open,
                                             kwargs.get("now_iso"))
        counts["open_confirmed"] = confirmed
        if projection is not None:
            counts["total"] = projection
        payload = {
            "counts": counts,
            "projection": projection,
            "n_needs_attention": len(state["needs_attention"]),
            "n_meeting_linked": len(state.get("meeting_linked") or []),
            "reconcile_stale": state["reconcile_stale"],
            # Which kind of fire computed this (BRIEFFIX1 Item C / F1).
            # Normalized through the receipt vocabulary so `catchup`,
            # `user-trigger` and the rest land in one spelling.
            "fired_via": _normalize_fired_via(fired_via),
        }
        # WHO wrote it, the same way every other receipt says so. This row is
        # the brief's audit trail and was the one receipt in the walk with no
        # writer at all; `machine_fields` is the single stamp helper, so the
        # identity, the VM suppression and the fallback flag arrive here
        # already decided. Import-tolerant: the audit write never blocks a
        # brief, and the dedup above compares payloads that both carry it.
        try:
            from receipts import machine_fields as _machine_fields
            payload.update(_machine_fields())
        except Exception:  # noqa: BLE001
            pass
        # NUMBER1 3.5 -- one row per render.
        if not _brief_state_already_written(events_path, payload):
            _append(events_path, [{
                "type": "brief_state",
                "source_skill": source_skill,
                "data": payload,
            }])
    except Exception:
        # Never let the audit write block the brief — the state is what matters.
        pass
    return state


def latest_brief_state_event(workspace_root) -> dict | None:
    """Return the most recent `brief_state` event's data dict (Bug #99 check), or
    None if the brief never logged one — i.e. it bypassed compute_brief_state."""
    from cru_match import load_events_defensively
    from pathlib import Path as _Path
    p = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    if not p.exists():
        return None
    latest = None
    # EVGUARD — was a hand-rolled loop whose `except Exception` wrapped only
    # the parse, so a bare-string line reached `e.get()` and raised
    # AttributeError out of the function (Sub-bug #14b, second half). The
    # canonical loader skips both malformed shapes; since_ts=None = full history.
    events, _skipped = load_events_defensively(p, since_ts=None)
    for e in events:
        if e.get("type") == "brief_state":
            latest = e
    return (latest or {}).get("data") if latest else None


# -----------------------------------------------------------------------------
# The single closure path (Phase 2 Stage B, F2)
# -----------------------------------------------------------------------------
#
# 408 closure events had ever been written to M's live substrate when the
# 2026-07-01 audit ran; only 43 matched a commitment. 291 carried no readable
# id and 74 carried orphan ids that matched nothing — dead letters, written by
# five different closers each constructing its own event. close_commitment()
# is the ONE way a commitment closes from Stage B on: it normalizes legacy id
# shapes to the canonical id, refuses loudly when nothing matches (no more
# orphan tombstones), is idempotent over the FULL resolved-id set (not
# log-resolution's last-200-lines window), never auto-resolves a
# pending_review item, and appends through the Phase 1 gate.

import re as _re

VALID_RESOLUTIONS = ("done", "dropped", "superseded")

# CLOSEID1 — how a closer established WHICH commitment it is closing. Not a
# confidence score and not a match type: `id` and `number` both mean the target
# arrived already resolved (a widget's embedded `data.id`; a row on a receipt
# whose positions this fire rendered itself), `title` means a human's words
# were turned into an id by matching, which is the one door the wrong-close
# came through. `session` (CLOSEID2) means the session resolved the id ITSELF
# — its own scan of the substrate, its own hand-built picker — and that door
# does not exist: the writer refuses it unconditionally, because a
# session-resolved id never inherits the pre-confirmed status of a
# surface-resolved one.
# `match` (POLICY1-A, CLOSEID2 R6 / review F5): the closer resolved the id by
# SCORING THE SUBSTRATE — a matcher's door, stated honestly. It is not "id"
# (no surface embedded it) and it is not "session" (no model picked it): the
# ledger records that the target was chosen by a title/evidence match, and the
# writer requires `data.match_score` beside it so the claim is gradable.
RESOLVED_BY_MATCH_VALUES = ("id", "number", "title", "session", "match")
MATCH_DOOR = "match"
# CUT-A — the prose closers whose direct transcript close the door refuses
# (kept in sync with `commitment_policy_pass.TRANSCRIPT_PROSE_CLOSERS`; spelled
# here too so the writer never imports the pass it is a door for). Widened
# 2026-09-06 with `team-intelligence` (REVIEW_CUTA F2: its Writes contract
# still named this writer as its closer). Compared lower-cased.
_TRANSCRIPT_PROSE_CLOSERS = frozenset({"meeting-notes", "follow-up-ritual", "team-intelligence"})


def _transcript_closes_on(workspace_root) -> bool:
    """CUT-A belt (F1b) — the writer's own read of the closing-on-evidence
    switch, by identity through `commitment_policy.transcript_closes_enabled`
    (the policy module, not the pass — the writer never imports the pass it
    is a door for). Any failure to read is OFF; never fails open."""
    try:
        from commitment_policy import transcript_closes_enabled as _tce
        return _tce(workspace_root) is True
    except Exception:  # noqa: BLE001 — an unreadable switch is OFF
        return False


# EXIT1 — route 2's rail, spelled HERE as well as in `exit_doors`, for the
# same reason `_TRANSCRIPT_PROSE_CLOSERS` is: the writer is a DOOR for that
# pass and must not import it. The lane's suite pins the two spellings equal,
# so they cannot drift silently.
_OWN_WORD_CONFIRMED_BY = "own_word"
_OWN_WORD_SOURCE_SKILL = "exit-own-word"

# EXIT1 FIX ROUND 3 (review L-4) — WHICH ROUTE closed it is a LABEL, and
# `extra_data` is free-form, so any skill could stamp one on a plain close
# and have it counted as an automatic exit it never was. The three routes
# and the rails that own them; a close from anybody else loses the label
# (the close itself is real and stands — it just stops claiming a rail's
# argument). An unknown route belongs to nobody and is dropped the same way.
_EXIT_ROUTE_KEY = "exit_route"
_EXIT_ROUTE_OWNERS = {
    "own_word": (_OWN_WORD_SOURCE_SKILL,),
    "fact": ("exit-proof", "calendar-close"),
    "silence": ("exit-silence",),
}


def _own_word_closes_on(workspace_root) -> bool:
    """EXIT1 — the writer's own read of the own-word switch, by identity
    through `commitment_policy.flow_switch_enabled`. DEFAULT ON and
    fail-to-ON, unlike the transcript switch above and for the stated
    reason: what this gates is an act with a receipt and an `undo`, and the
    alternative to the act is a question. An unreadable settings file is not
    a customer saying stop."""
    try:
        from commitment_policy import EXIT_OWN_WORD_CLOSES_KEY, flow_switch_enabled
        return flow_switch_enabled(workspace_root, EXIT_OWN_WORD_CLOSES_KEY) is True
    except Exception:  # noqa: BLE001 — an unreadable switch keeps the default
        return True
MATCH_KEY = "resolved_by_match"

# CLOSEID2 — the SESSION LANE: skills whose closes arrive from an ad-hoc chat
# turn, where the "surface" is the session itself. In this lane an unstated
# resolved_by_match cannot mean "the surface embedded the id" — there is no
# surface but the model — so the writer refuses silence instead of letting it
# inherit the id-keyed door (the 2026-08-24 Skip closed three live items
# through exactly that silence). Membership is deliberately the catch-all
# alone: every other closer's ids arrive from queue rows, numbered receipts,
# watch entries, or widget payloads (sweep, SPEC_CLOSEID2 §3), and adding a
# skill here is a statement that its closes have no surface anchor either.
SESSION_RESOLVED_SOURCES = frozenset({"workspace-manager"})
# DD-3 — how many candidates the ONE ambiguity row lists. Past three, a "which
# of these did you mean" list stops being an answer and becomes the list the
# user was already looking at.
MAX_AMBIGUOUS_CANDIDATES = 3

# Legacy id spellings observed in the live substrate (F2): bare int 86,
# "86", "seq_86", "event_086", "commitment_seq_86" — all meaning "the
# commitment event at seq N". Canonical definition lives in event_types
# (v4.5.2 R1c — the write gate rejects explicit commitment ids that collide
# with this namespace, so read-side resolution and write-side validation
# can never drift apart); the local fallback keeps import order safe.
try:
    from event_types import LEGACY_SEQ_ID_RE as _LEGACY_SEQ_ID_RE
except Exception:  # pragma: no cover
    _LEGACY_SEQ_ID_RE = _re.compile(r"^(?:commitment_seq_|event_|seq_)?0*(\d+)$")


class CommitmentIdError(ValueError):
    """A closure referenced an id that matches no commitment. Fail loud —
    writing the tombstone anyway is how 74 orphan closures happened."""


class PendingReviewError(ValueError):
    """Refused to auto-resolve a pending_review commitment. Extraction flagged
    it as uncertain; only an explicit user confirmation may close it
    (deep-audit 2026-05-29 finding #9 / F2)."""


class OpenSubitemsError(ValueError):
    """Refused to close a parent commitment that still has open sub-items
    (SUB1 D3). A silent close would orphan the children; the caller must
    either close/drop the children first or pass close_subitems=True from an
    explicit user confirmation ("this also closes its N open sub-items")."""


class TranscriptCloseWithheldError(ValueError):
    """CUT-A (M ruling R-A, 2026-09-06) — refused a DIRECT transcript-evidence
    close from a prose closer. meeting-notes Step 5e-bis and follow-up-ritual
    used to tell the model to call this writer itself, with no policy pass, no
    refusals and no switch (the v5.28.0 attended test's B1.1 re-run went
    through exactly that door). Those steps now call
    `commitment_policy_pass.apply_meeting_closes`; a call that still arrives
    here from one of them (or team-intelligence) on a meeting pointer
    (`granola:`), with no user confirmation and either not through the policy
    pass's `match` door or while closing on evidence is OFF, is refused by
    name so a model that ignores the prose — or hand-stamps the pass's own
    `match` fields — still cannot close. The message states the rule and the
    ON verb only; it never names a bypass argument (REVIEW_CUTA F1a)."""


class OwnWordCloseWithheldError(ValueError):
    """EXIT1 (SPEC_FLOW1 Lane B item 2) — refused a close that claimed the
    OWN-WORD door without being the own-word rail, or while that rail is
    switched off.

    Route 2 closes a promise on the OWNER'S OWN completion sentence. That is
    a real door and it is deliberately narrow: `exit_doors` reads the OWNER'S
    OWN TURNS ONLY, so a sentence in somebody else's mouth never reaches it.
    The gap the reviewer of CUT-A named is that a door is only as narrow as
    its writer: a caller with any `source_skill` at all could hand-stamp the
    fields and close on a transcript quote without going near the transcript
    closer — which is OFF, and stays off. So the writer asks the two
    questions the rail's own narrowness rests on: is this the own-word rail,
    and is the own-word switch on for this workspace? Anything else is
    refused by name and nothing is written.

    The message states the rule and the customer's own OFF/ON words; it never
    names an argument that would get round it."""


class AmbiguousTargetError(ValueError):
    """Refused to close a commitment that was picked by NAME rather than by id
    (CLOSEID1). The 2026-08-22 End of Day fire closed one item against evidence
    that belonged to another, reopened it, and closed the right one — three
    ledger events in one fire — because a first-hit name match was allowed to
    close. Identity comes from the id the surface already resolved, or from
    exactly one unambiguous open match that the user confirmed; everything
    weaker PROPOSES (`propose_ambiguous_close`) and writes nothing to the
    commitment.

    Carries `candidates` — the open items the name matched — so the caller can
    say WHICH ones it saw instead of apologising in the abstract.
    """

    def __init__(self, message: str, candidates: Optional[list] = None,
                 query: str = ""):
        super().__init__(message)
        self.candidates = list(candidates or [])
        self.query = query or ""


def _closer_target_id(ev: dict) -> str:
    """The id a commitment_resolved / thread_resolved / commitment_superseded
    event closes. Since BUG-8330 item 1 this IS load_open_commitments' chain —
    both sides import closure_index, so the mirror holds by construction
    instead of by comment."""
    from closure_index import closer_target_id
    return closer_target_id(ev)


def _closer_target_seqs(ev: dict) -> list[int]:
    """The F3 amnesty half of the closer chain (Stage C): seqs a closure
    references via `data.commitment_seq` / `data.source_event_seq`. Shared
    fold — see `_closer_target_id`."""
    from closure_index import closer_target_seqs
    return closer_target_seqs(ev)


def _scan_commitment_index(events_jsonl_path) -> dict:
    """One pass over events.jsonl → the closure working set:
      by_id:  canonical id (_commitment_id) → commitment event
      by_seq: seq (int)                     → commitment event
      resolved_ids:  ids CURRENTLY closed (order-aware since Stage D: a
                     commitment_reopened AFTER the closure reopens it — S4
                     undo; a later re-close closes it again)
      resolved_seqs: commitment seqs currently closed via the F3 seq aliases
      kind_by_id:    effective-kind overrides from commitment_reclassified
      superseded_onto: superseded cid → survivor cid, from non-split
                     `commitment_superseded` events (SUB1 D3b: children of a
                     merged-away parent belong to the SURVIVOR read-side; the
                     writer honors the same re-point when it looks for a
                     parent's open children)
      children_of:   raw on-disk data.parent_id → [child commitment events]
                     (SUB1 — resolve through superseded_onto at query time
                     via `_live_children`)
    Mirrors load_open_commitments' state machine exactly.
    """
    from cru_match import load_events_defensively
    from closure_index import ClosureIndex
    from pathlib import Path as _Path

    by_id: dict[str, dict] = {}
    by_seq: dict[int, dict] = {}
    # BUG-8330 item 1: closure/reopen state folds through the SHARED
    # closure_index (the same object load_open_commitments builds), so the
    # write-side pre-flight can never drift from the read-side projection.
    # The four *_at keys stay in the returned dict for shape compat — they
    # are the ClosureIndex's own maps.
    closure = ClosureIndex()
    kind_by_id: dict[str, str] = {}
    kind_by_seq: dict[int, str] = {}
    superseded_onto: dict[str, str] = {}
    children_of: dict[str, list] = {}

    def _index_dict() -> dict:
        return {"by_id": by_id, "by_seq": by_seq, "closure": closure,
                "closed_ids_at": closure.closed_ids_at,
                "closed_seqs_at": closure.closed_seqs_at,
                "reopened_ids_at": closure.reopened_ids_at,
                "reopened_seqs_at": closure.reopened_seqs_at,
                "kind_by_id": kind_by_id, "kind_by_seq": kind_by_seq,
                "superseded_onto": superseded_onto, "children_of": children_of}

    p = _Path(events_jsonl_path)
    if not p.exists():
        return _index_dict()
    events, _skipped = load_events_defensively(p)
    for idx, ev in enumerate(events):
        et = ev.get("type") or ev.get("event") or ""
        d = ev.get("data") or {}
        closure.fold(idx, ev)
        if et == "commitment":
            by_id[_commitment_id(ev)] = ev
            seq = ev.get("seq")
            if isinstance(seq, int):
                by_seq[seq] = ev
            pid = d.get("parent_id")
            if isinstance(pid, str) and pid.strip():
                children_of.setdefault(pid.strip(), []).append(ev)
        elif et == "commitment_superseded" and not d.get("split_into"):
            # SUB1 D3b — merge re-point map (mirrors the loader's merged_onto
            # fold): a non-split supersession transfers the closed parent's
            # children to the survivor read-side. Split closers stay skipped.
            cid = _closer_target_id(ev)
            survivor = d.get("superseded_by") or d.get("survivor_id")
            if cid and survivor:
                superseded_onto[str(cid)] = str(survivor)
        elif et == "commitment_reclassified":
            new_kind = d.get("new_kind") or d.get("new_type")
            target = d.get("target_id") or d.get("commitment_id")
            if new_kind and target:
                kind_by_id[str(target)] = new_kind
            v = d.get("target_seq")
            if new_kind and isinstance(v, int) and not isinstance(v, bool):
                kind_by_seq[v] = new_kind

    # POLICY1-A F1 — ONE projection of `pending_review`. The writers' guards
    # used to test the RAW capture flag on `by_id[cid]`, while every matcher
    # reads the FOLDED row from `load_open_commitments` (owner_confirmed /
    # review_flags_cleared / review_flags_set / reassignment / the BUG-8330
    # re-evaluation). A row captured pending and later confirmed by "Mine" or
    # "Keep both" therefore recommended `auto_resolve` and was refused at the
    # writer — 11 open rows on the operator's book could never auto-close.
    # The index now carries the loader's own verdict per open id, computed
    # from the SAME event snapshot inside the same lock, and
    # `_projected_pending_review` reads it (raw flag only as the fallback for
    # a row the loader did not project, e.g. a masked account).
    pending_by_id: dict[str, bool] = {}
    try:
        from cru_match import load_open_commitments as _load_open
        for row in _load_open(events_jsonl_path, events=events):
            pending_by_id[_commitment_id(row)] = _is_pending_review(row)
    except Exception:  # pragma: no cover — the raw flag stays the floor
        pending_by_id = {}
    out = _index_dict()
    out["pending_by_id"] = pending_by_id
    # cr1#1608: where a row this process folds in after the read sits in
    # append order (`close_commitments_one_write`).
    out["n_events"] = len(events)
    return out


def _projected_pending_review(index: dict, cid: str, target: dict) -> bool:
    """POLICY1-A F1 — the writer-side pending guard reads the loader's
    projection (see `_scan_commitment_index`), never the raw capture flag
    alone. Falls back to the raw flag for an id the projection does not
    carry, so nothing that was refused before is silently admitted."""
    proj = index.get("pending_by_id") if isinstance(index, dict) else None
    if isinstance(proj, dict) and cid in proj:
        return bool(proj[cid])
    return _is_pending_review(target)


def _resolve_survivor(superseded_onto: dict, cid: str) -> str:
    """Follow the merge re-point chain (superseded → survivor) to its live
    end, cycle-safe. Identity when the id was never superseded (SUB1 D3b)."""
    seen: set = set()
    while cid in superseded_onto and cid not in seen:
        seen.add(cid)
        cid = superseded_onto[cid]
    return cid


def _live_children(index: dict, parent_cid: str) -> list[dict]:
    """OPEN child commitments whose EFFECTIVE parent is `parent_cid` (SUB1):
    on-disk data.parent_id resolved through the merge re-point chain, closure
    state per the same order-aware math the loader uses. Orphan children of a
    CLOSED parent still resolve here — the caller decides what that means."""
    out: list[dict] = []
    for raw_pid, kids in index["children_of"].items():
        if _resolve_survivor(index["superseded_onto"], raw_pid) != parent_cid:
            continue
        for ch in kids:
            ch_cid = _commitment_id(ch)
            status = _commitment_field(ch, "status") or "open"
            if status not in ("open", "overdue"):
                continue
            if not _currently_closed(index, ch_cid, ch.get("seq")):
                out.append(ch)
    return out


def _currently_closed(index: dict, cid: str, seq) -> bool:
    """CURRENT closure state of one commitment, cross-keyed over both the id
    chain and the F3 seq aliases: closed iff the latest closure (either
    keying) comes after the latest reopen (either keying) in append order.
    This IS load_open_commitments' per-commitment math — both delegate to
    the shared closure_index fold (BUG-8330 item 1), so the two can never
    disagree."""
    return index["closure"].is_closed(cid, seq)


def effective_kind(index: dict, target: dict) -> str:
    """Effective kind of a commitment given reclassification markers (latest
    marker wins over the captured data.kind; missing → promise forever)."""
    cid = _commitment_id(target)
    seq = target.get("seq")
    override = index["kind_by_id"].get(cid) or (
        index["kind_by_seq"].get(seq)
        if isinstance(seq, int) and not isinstance(seq, bool) else None
    )
    return override or commitment_kind(target)


def normalize_commitment_id(raw, index: dict) -> str:
    """Resolve any observed id spelling to the commitment's canonical id.

    Accepts: the canonical `data.id` (cmt_<ulid> or any explicit id), the
    synthesized `commitment_seq_<n>` fallback, and every legacy seq spelling —
    int `86`, `"86"`, `"seq_86"`, `"event_086"`, `"commitment_seq_86"`.
    Raises CommitmentIdError when nothing matches — an unmatched closure is a
    dead letter and MUST NOT be written.
    """
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise CommitmentIdError("empty commitment id")
    raw_s = str(raw).strip()

    # 1. Exact canonical-id match (covers cmt_<ulid>, explicit ids, and the
    #    synthesized commitment_seq_<n> form for id-less commitments).
    if raw_s in index["by_id"]:
        return raw_s

    # 2. Legacy seq spellings → the commitment event at that seq.
    m = _LEGACY_SEQ_ID_RE.match(raw_s)
    if m:
        ev = index["by_seq"].get(int(m.group(1)))
        if ev is not None:
            return _commitment_id(ev)

    raise CommitmentIdError(
        f"commitment id {raw!r} matches no commitment event (checked "
        f"{len(index['by_id'])} ids and {len(index['by_seq'])} seqs). "
        "Refusing to write an orphan tombstone — pass the commitment's "
        "data.id verbatim (widgets embed it; never re-derive or abbreviate)."
    )


_TITLE_PUNCT_RE = _re.compile(r"[^0-9a-z]+")


def _title_key(value) -> str:
    """Normalized comparison key for a commitment title: casefolded, every
    non-alphanumeric run collapsed to one space, ends trimmed. Deliberately
    NOT a fuzzy matcher — this key decides whether two strings are the SAME
    title, and every loosening of it widens the wrong-close blast radius."""
    return _TITLE_PUNCT_RE.sub(" ", str(value or "").casefold()).strip()


def _title_tokens(value) -> list[str]:
    key = _title_key(value)
    return [t for t in key.split(" ") if t]


def _title_candidate(ev: dict) -> dict:
    return {
        "id": _commitment_id(ev),
        "title": _commitment_field(ev, "title") or "",
        "owner_id": _commitment_field(ev, "owner_id") or "",
        "due": _commitment_field(ev, "due") or "",
    }


def resolve_commitment_by_title(index, text, *, open_only: bool = True) -> dict:
    """Resolve a user's WORDS to a commitment — or refuse, with the candidates.

    Returns `{"ok": bool, "id": str|None, "candidates": [{id, title, owner_id,
    due}], "query": str, "stage": "exact"|"token"|None}`.

    CLOSEID1 DD-1. This is the resolver every name-keyed close must go through,
    and its contract is the whole point: **it never returns a first hit.**
    - exact-normalized title match first (`_title_key`); if that stage hits at
      all, it is the ONLY stage consulted — a weaker match can never outvote an
      exact one;
    - otherwise a token match: every token of the query must appear in the
      title's tokens (so a bare first name matches every item that names that
      person, which is exactly the ambiguity we want SEEN);
    - exactly one hit -> `ok: True` with its id;
    - two or more -> `ok: False` and every candidate, because "the first one"
      is how the 2026-08-22 fire closed the wrong promise;
    - zero -> `ok: False`, empty candidates.

    `index` is the `_scan_commitment_index` working set, or a workspace root
    (str/Path) to scan — prose callers hold a workspace, not an index, and a
    resolver they cannot call from the surface that needs it is a resolver that
    gets re-implemented inline.

    `open_only=True` (default) considers only commitments that are currently
    open: a closed item is not something a name may re-close, and leaving them
    in would let old history manufacture ambiguity forever.
    """
    if not isinstance(index, dict):
        from pathlib import Path as _P
        index = _scan_commitment_index(_P(index) / "_hq" / "data" / "events.jsonl")

    query = str(text or "").strip()
    out = {"ok": False, "id": None, "candidates": [], "query": query,
           "stage": None}
    q_key = _title_key(query)
    q_tokens = _title_tokens(query)
    if not q_key or not q_tokens:
        return out

    pool: list[dict] = []
    for cid, ev in index["by_id"].items():
        if open_only:
            status = _commitment_field(ev, "status") or "open"
            if status not in ("open", "overdue"):
                continue
            if _currently_closed(index, cid, ev.get("seq")):
                continue
        pool.append(ev)

    exact = [ev for ev in pool
             if _title_key(_commitment_field(ev, "title")) == q_key]
    if exact:
        hits, stage = exact, "exact"
    else:
        hits, stage = ([ev for ev in pool
                        if set(q_tokens) <= set(_title_tokens(
                            _commitment_field(ev, "title")))],
                       "token")
    if not hits:
        return out

    out["stage"] = stage
    out["candidates"] = [_title_candidate(ev) for ev in hits]
    if len(hits) == 1:
        out["ok"] = True
        out["id"] = _commitment_id(hits[0])
    return out


def close_commitment(
    workspace_root,
    commitment_id,
    *,
    resolved_by: str,
    evidence: str,
    source_skill: str,
    resolution: str = "done",
    primary_thread_id: Optional[str] = None,
    user_confirmed: bool = False,
    confirmed_by: Optional[str] = None,
    extra_data: Optional[dict] = None,
    close_subitems: bool = False,
    resolved_by_match: Optional[str] = None,
    title_candidates: Optional[int] = None,
    title_query: Optional[str] = None,
    source_ref=None,
    mint_now_iso=None,
    actor=None,
) -> dict:
    """THE closure path (F2). Every closer — log-resolution, apply-choices,
    the workspace-manager catch-all, reconcile-sent, the Commitments
    orchestrator, meeting-notes / follow-up-ritual — closes through this
    function. Matching logic stays with the callers (cru_match Paths 1–5
    unchanged); only the event write lives here.

    Args:
      commitment_id: canonical data.id, or any legacy spelling (bare int,
        "86", "seq_86", "event_086", "commitment_seq_86") — normalized via
        seq lookup. Loud CommitmentIdError when nothing matches.
      resolved_by: person_id (or "sent_reconcile" for the silent task).
      evidence: ≤200-char human-readable reason (truncated here).
      resolution: done | dropped | superseded (S1's one closure vocabulary).
      primary_thread_id: defaults to the commitment event's own thread.
      user_confirmed: True ONLY for an explicit user action (✓ click, typed
        "mark done", one-click confirm). A pending_review commitment refuses
        to close without it OR without `confirmed_by` (below).
      confirmed_by: POLICY1-A (M ruling 2026-09-03) — the NON-HUMAN door on a
        pending_review target: evidence, named. `"transcript"` is the only
        caller today (a later meeting said the work was done and the match met
        the close bar), and it lifts the pending guard for THIS call only.
        `user_confirmed` stays False — nobody was asked — and the closure
        carries `data.confirmed_by`, so every reader can tell a machine
        confirmation from a human one. It REQUIRES the words that justify it:
        a non-empty `evidence` quote and a real `source_ref`; without either
        the close is refused and nothing is written. It does NOT lift any
        other guard: a cascade over a pending sub-item, a name-picked target
        and the session lane all refuse exactly as before.
      extra_data: optional additional data keys (e.g. Bug #51's
        resolved_via_wrapper_seq). Never overrides the canonical keys.
      resolved_by_match: CLOSEID1/CLOSEID2 — HOW the caller picked this
        target. `"id"` (the surface embedded it), `"number"` (a row on a
        receipt whose positions this fire itself rendered), `"title"` (the
        user's words), `"session"` (the session resolved the id itself), or
        None = unstated, the pre-CLOSEID1 default that every programmatic
        closer still writes byte-identically. Two values are policed by
        REFUSING: `"title"` closes only when the user confirmed it AND the
        name resolved to exactly one open item; `"session"` NEVER closes —
        a session-resolved id takes the one-question path
        (`propose_ambiguous_close`) or re-enters through the user's words
        (`resolve_commitment_by_title` + the title door). And in the session
        lane (`SESSION_RESOLVED_SOURCES` — the chat catch-all, where the
        "surface" is the session itself) None refuses too: silence no longer
        inherits the id-keyed door there, the caller must state which door
        it came through. Every refusal raises AmbiguousTargetError with the
        candidates and writes nothing. When stated, the value is stamped on
        `data.resolved_by_match` so the ledger records how identity was
        established, not just that something closed.
      actor: ATTRIB2 (2026-09-07) — WHO closed it, when that is not the same
        question as `resolved_by`. `resolved_by` keeps its own long-standing
        meaning and its bytes (a person id, or the rail's name on the silent
        task); this argument only decides the ADDITIVE `data.actor_kind` stamp
        the customer surfaces read before they say "you". A close or a drop a
        background pass wrote on its own judgment stamps `machine` whatever
        the call site passed, an explicit `user_confirmed=True` tap by a real
        person stamps `person`, and `actor=event_types.MACHINE` says so on any
        source — INCLUDING one that also passes `user_confirmed=True`, because
        on the backlog sweep's review tier that flag is a PERMISSION rather
        than a person (fix round 1). THE
        REGRESSION: End of Day's "1 thing you let go" on 2026-09-07 was the
        undo chat's own drop (seq 15520, `source_skill: "meeting-notes"`),
        credited to M, who had asked for no such thing.
      title_candidates: how many open items the caller's name match hit. Only
        read when `resolved_by_match="title"`; anything but 1 refuses.
      title_query: the user's actual WORDS. This is the difference between a
        chokepoint and an honor system: given the query, this writer
        re-derives the candidate set itself through
        `resolve_commitment_by_title` and refuses on what IT finds, so a caller
        that asserts "one match" while its own first-hit logic looked past a
        second one is refused anyway. That caller-asserted count is exactly the
        shape of the prose contract that failed on 2026-08-22. REQUIRED with
        `title_candidates` since TITLEQUERY1 (cr1#154): a count with no words
        to re-check it against is refused, never consulted on its own.
      source_ref: PROV1 — the pointer back to the thing that justified this
        close, canonicalized through Layer A4 before append
        (`gmail:<message-id>`, `granola:<meeting-id>`, either Slack spelling,
        `session:<receipt-id>` for a human/chat close). A close is NEVER
        blocked for want of one — and since PROVMINT1 it is never UNSOURCED
        either: pass nothing and this writer MINTS `session:<source_skill>:
        <now>` and stamps `ref_grain: "surface_minted"` beside it, so the
        event points at the act that closed it (who, and when) and says
        out loud that that is all it points at. `provenance_missing` is
        unreachable from this writer. Pass a real artifact pointer whenever
        you hold one: the mint is the FLOOR, never the ceiling, and a
        caller-passed ref wins with no grain marker.
        A MALFORMED pointer is
        refused loudly (SourceRefError) before the writer lock is taken —
        garbage in `data.source_ref` is worse than no pointer, because every
        reader downstream treats that key as resolvable evidence. The cascade
        children inherit the parent's pointer: the parent's evidence is what
        justified closing them.
      close_subitems: SUB1 D3 — closing a parent with OPEN sub-items raises
        OpenSubitemsError unless this is True (from a one-line user confirm:
        "this also closes its N open sub-items"). The cascade then closes
        the children FIRST (each an ordinary per-child closure, evidence
        "parent closed", inheriting the caller's user_confirmed and
        resolution), then the parent — crash-safe ordering: a failure
        mid-cascade leaves closed children + an OPEN parent (recoverable),
        never a closed parent with silently-orphaned open children. A
        pending_review child blocks an unconfirmed cascade exactly as it
        blocks a direct close (the error names WHICH child, F-59). The
        whole sequence runs inside the one writer-lock span. Programmatic
        closers (reconcile-sent, CRU auto_resolve) NEVER pass True — they
        downgrade to a propose (cru_match.parent_blocks_auto_resolve).
      mint_now_iso: PROVMINT1 — the GESTURE's instant, for the minted fallback
        only (the event's own `ts` still comes from the append gate; this never
        touches it). A caller performing ONE act over MANY ids reads the clock
        once and passes it to every close, so the batch carries one receipt
        instead of N — one gesture, one act. Omit it and the writer reads the
        clock itself, which is right when the write IS the gesture. Ignored
        entirely when a real pointer is supplied.

    Returns {"status": "closed", "commitment_id": <canonical>, "event": {...}}
    or {"status": "already_resolved", "commitment_id": <canonical>} (idempotent
    over the FULL resolved-id set — the last-200-lines window log-resolution
    used could re-close anything older than the tail). Callers MUST honor
    already_resolved as a NO-OP: acknowledge it honestly ("that one was
    already closed") and never fall back to a hand-built tombstone append —
    83 duplicate resolve-on-top-of-resolve tombstones in the live history
    came from blind re-closes (v4.5.2 R1c).

    Concurrency (v4.5.2 R1c): the scan -> state-check -> append sequence runs
    INSIDE the events writer lock. Before this, two concurrent orchestrators
    closing the same id could both scan, both see "open", and both append —
    the read-then-write race that mints duplicate tombstones no matter how
    honest each caller is. The lock is reentrant per thread, so the nested
    acquire inside append_event/atomic_append_jsonl just increments depth.
    """
    if resolution not in VALID_RESOLUTIONS:
        raise ValueError(
            f"invalid resolution {resolution!r} (allowed: {VALID_RESOLUTIONS})"
        )
    if (resolved_by_match is not None
            and resolved_by_match not in RESOLVED_BY_MATCH_VALUES):
        raise ValueError(
            f"invalid resolved_by_match {resolved_by_match!r} "
            f"(allowed: {RESOLVED_BY_MATCH_VALUES}, or None when unstated)"
        )
    # POLICY1-A — the machine confirmation door. Evidence is the whole of
    # its authority, so it is refused without a quote and without a pointer.
    if confirmed_by is not None:
        confirmed_by = str(confirmed_by).strip()
        if not confirmed_by:
            raise ValueError(
                f"refusing to close {commitment_id!r}: confirmed_by was passed "
                "empty. State what confirmed it (e.g. 'transcript') or pass "
                "nothing.")
        if not str(evidence or "").strip():  # the door's own QUOTE refusal
            raise ValueError(
                f"refusing to close {commitment_id!r}: confirmed_by="
                f"{confirmed_by!r} needs the words that confirmed it — the "
                "verbatim completion turn — as evidence. A machine "
                "confirmation with nothing to read is exactly the row nobody "
                "can grade.")
        if not str(source_ref or "").strip():  # the door's own POINTER refusal
            raise ValueError(
                f"refusing to close {commitment_id!r}: confirmed_by="
                f"{confirmed_by!r} needs a real source_ref (the meeting or "
                "message the evidence came from). The minted surface receipt "
                "is not a source for a close nobody asked about.")
        # EXIT1 — the OWN-WORD door, guarded at the writer. `own_word` is the
        # confirmation route 2 claims, and it is claimable only by route 2's
        # own rail and only while the customer's own-word switch is on. Both
        # halves matter: the first stops a forged own-word close from any
        # other skill string (the gap REVIEW_CUTA named on the match door),
        # the second means the OFF word turns the route off AT THE WRITER,
        # not merely at the caller that agrees to read it.
        if confirmed_by == _OWN_WORD_CONFIRMED_BY:
            if str(source_skill or "").strip().lower() != _OWN_WORD_SOURCE_SKILL:
                raise OwnWordCloseWithheldError(
                    f"refusing to close {commitment_id!r}: {source_skill} may "
                    "not close on your own word. A completion sentence closes "
                    "a promise only through the pass that reads YOUR OWN turns "
                    "of a dictation or a call — no other caller may claim it. "
                    "Nothing was written.")
            if not _own_word_closes_on(workspace_root):
                raise OwnWordCloseWithheldError(
                    f"refusing to close {commitment_id!r}: closing when you "
                    "say it is done is switched off for this workspace (say "
                    "`turn on closing when I say it is done` to put it back). "
                    "Nothing was written.")
    # CUT-A (R-A) — belt-and-braces for the prose closers: a meeting-notes /
    # follow-up-ritual / team-intelligence close on transcript evidence must
    # come through the policy pass (`resolved_by_match='match'`) AND only while
    # closing on evidence is ON, or be a user's own tap. The pass itself never
    # reaches this door while OFF; the switch is read here too (REVIEW_CUTA
    # F1b) so a caller that hand-stamps the pass's own `match` fields cannot
    # walk round the belt. User taps, log-resolution, apply-choices and the
    # mail rails all pass this door untouched. Compares are case-folded
    # (REVIEW_CUTA F2): `Meeting-Notes` on `GRANOLA:x` is the same call.
    _prose_closer = str(source_skill or "").strip().lower() in _TRANSCRIPT_PROSE_CLOSERS
    _meeting_ref = str(source_ref or "").strip().lower().startswith("granola:")
    _closes_on = _transcript_closes_on(workspace_root) if (_prose_closer and _meeting_ref) else False  # CUT-A belt (F1b): the match door opens only while closing on evidence is ON
    if (_prose_closer and _meeting_ref and not user_confirmed
            and (resolved_by_match != MATCH_DOOR or not _closes_on)):  # CUT-A belt: a prose closer never closes on a transcript directly
        raise TranscriptCloseWithheldError(
            f"refusing to close {commitment_id!r}: {source_skill} may not close "
            "on transcript evidence directly — a transcript close comes only "
            "through commitment_policy_pass.apply_meeting_closes (the policy "
            "pass, which honours its three refusals), and only while closing "
            "on evidence is on (the verb is `turn on closing on evidence`). "
            "Nothing was written.")
    # POLICY1-A — the matcher's door must be gradable and quoted. `match`
    # requires a numeric `extra_data.match_score` and a non-empty evidence
    # string; and the retired fixed f-string ("Past meeting transcript (...)")
    # is refused from ANY transcript-rail close (D5 / DD-3) — evidence is the
    # completion turn, verbatim, or nothing closes.
    if resolved_by_match == MATCH_DOOR:
        ms = (extra_data or {}).get("match_score") if isinstance(extra_data, dict) else None
        if not isinstance(ms, (int, float)) or isinstance(ms, bool):
            raise ValueError(
                f"refusing to close {commitment_id!r}: resolved_by_match='match' "
                "needs a numeric extra_data['match_score'] beside it — a matcher "
                "door without its score is a claim nobody can grade")
        if not str(evidence or "").strip():
            raise ValueError(
                f"refusing to close {commitment_id!r}: resolved_by_match='match' "
                "needs the words that matched as evidence (the completion turn)")
    if source_skill == "past-meetings" or resolved_by_match == MATCH_DOOR:
        from commitment_policy import refuse_fixed_evidence as _refuse_fixed
        _refuse_fixed(evidence, where=f"close_commitment({source_skill})")
    # PROV1 — resolve the pointer BEFORE the lock. A malformed ref refuses with
    # nothing written and no lock held; a missing one is MINTED here (PROVMINT1),
    # once, for the parent and every cascade child — so a cascade reads as one
    # act with one receipt rather than N receipts one second apart.
    pointer_fields = _close_pointer_fields(source_ref, extra_data,
                                           mint_for=source_skill,
                                           now_iso=mint_now_iso)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"

    with events_writer_lock(events_path, holder=f"close_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        plan = _close_plan(
            index, commitment_id, resolved_by=resolved_by, evidence=evidence,
            source_skill=source_skill, resolution=resolution,
            primary_thread_id=primary_thread_id, user_confirmed=user_confirmed,
            confirmed_by=confirmed_by, extra_data=extra_data,
            close_subitems=close_subitems, resolved_by_match=resolved_by_match,
            title_candidates=title_candidates, title_query=title_query,
            pointer_fields=pointer_fields, actor=actor, source_ref=source_ref)
        if plan["status"] != "closed":
            return plan
        from event_gate import append_event
        if plan["children"]:
            # Children FIRST (crash-safe), as their own append, then the
            # parent, all in this lock span.
            append_event(events_path, plan["children"], holder=source_skill)
        ev = plan["event"]
        append_event(events_path, [ev], holder=source_skill)
    cid = plan["commitment_id"]
    closed_subitem_ids = plan["closed_subitems"]
    result = {"status": "closed", "commitment_id": cid, "event": ev}
    if closed_subitem_ids:
        # SUB1 D3 — the cascade's child ids, in close order: the dispatch
        # layer caches these alongside the parent id so a batch undo reopens
        # the whole family (reopen is per-item; see reopen_commitment).
        result["closed_subitems"] = closed_subitem_ids
    return result


def _close_plan(index: dict, commitment_id, *, resolved_by: str, evidence: str,
                source_skill: str, resolution: str, primary_thread_id,
                user_confirmed: bool, confirmed_by, extra_data, close_subitems: bool,
                resolved_by_match, title_candidates, title_query, pointer_fields,
                actor, source_ref=None) -> dict:
    """THE closure path's decision and its rows, with nothing written (cr1#1608).

    `close_commitment` takes the lock, reads the index and calls this, then
    appends what it answers; `close_commitments_one_write` calls it once per
    row under ONE lock and ONE index read, folding each answer into the index
    before the next row, and appends every row in one write. One function
    decides, so the batch and N single closes write the same rows in the same
    order. Raises exactly what `close_commitment` raises, before anything is
    written. Answers `{status: "already_resolved", commitment_id}`, or
    `{status: "closed", commitment_id, children, event, closed_subitems}`.

    PROV1: `pointer_fields` is what `_close_pointer_fields` resolved from the
    caller's `source_ref` before the lock (a malformed ref refuses with no
    lock held). Given none, the plan resolves `source_ref` itself."""
    if pointer_fields is None:
        pointer_fields = _close_pointer_fields(source_ref, extra_data, mint_for=source_skill)
    cid = normalize_commitment_id(commitment_id, index)
    target = index["by_id"][cid]

    # CLOSEID1 DD-2 — a target picked by NAME does not get to close itself.
    # This sits BEFORE the already-closed check on purpose: a caller that
    # guessed at the target should be told it guessed, not handed a cheerful
    # "already done" about an item it never identified.
    if resolved_by_match == "title":
        # F-3 — an empty-but-PRESENT query is not "no query". `""` and
        # `"   "` are falsy, and letting them fall through to the
        # caller-asserted count would hand the door straight back to the
        # honor system this guard exists to replace — a caller whose match
        # produced nothing would look identical to one that never matched.
        # Present-and-blank is its own refusal; only None means "not
        # supplied".
        if title_query is not None and not str(title_query).strip():
            raise AmbiguousTargetError(
                f"refusing to close {cid!r}: resolved_by_match='title' "
                "with an EMPTY query. A blank string is not the absence of "
                "a name match, it is a name match that resolved nothing — "
                "pass the user's actual words, or do not claim a title "
                "resolution.",
                candidates=[], query="")
        derived = (resolve_commitment_by_title(index, title_query)
                   if title_query else None)
        # TITLEQUERY1 (cr1#154): a candidate count with NO query is a
        # count nobody here can re-check. Re-running the name search is
        # the whole safety of this lane; a caller that passes
        # title_candidates alone would skip it and hand the door back to
        # the honour system. Only the user's words make a count checkable.
        if derived is None and title_candidates is not None:
            raise AmbiguousTargetError(
                f"refusing to close {cid!r}: resolved_by_match='title' "
                f"with title_candidates={title_candidates!r} but no "
                "title_query. A count without the user's words cannot be "
                "re-checked here — pass title_query (the words the match "
                "was made from) so the search runs again, or do not claim "
                "a title resolution.",
                candidates=[], query="")
        candidates = list(derived["candidates"]) if derived else []
        n_hits = (len(candidates) if derived is not None
                  else title_candidates)
        named = f" for {title_query!r}" if title_query else ""
        if not user_confirmed:
            raise AmbiguousTargetError(
                f"refusing to close {cid!r}{named}: the target was resolved "
                "from a NAME and nobody confirmed it. A name match may "
                "propose (propose_ambiguous_close) — only an explicit user "
                "confirmation may close one.",
                candidates=candidates, query=title_query or "")
        if n_hits is None:
            raise AmbiguousTargetError(
                f"refusing to close {cid!r}{named}: resolved_by_match="
                "'title' but the caller reported no candidate count. Pass "
                "title_candidates AND title_query (the user's words) from "
                "resolve_commitment_by_title — an unmeasured name match is "
                "the first-hit close by another name, and a count without "
                "the words cannot be re-checked (cr1#154).",
                candidates=candidates, query=title_query or "")
        if int(n_hits) != 1:
            raise AmbiguousTargetError(
                f"refusing to close {cid!r}{named}: the name matched "
                f"{int(n_hits)} open items, not one. Nothing was written — "
                "propose them instead (propose_ambiguous_close) and let "
                "the user say which they meant.",
                candidates=candidates, query=title_query or "")
        if derived is not None and derived.get("id") != cid:
            raise AmbiguousTargetError(
                f"refusing to close {cid!r}{named}: the caller's own words "
                f"resolve to {derived.get('id')!r}, not to the id it asked "
                "to close. The target and the evidence disagree — this is "
                "the 2026-08-22 wrong-close shape exactly.",
                candidates=candidates, query=title_query or "")

    # Order-aware, cross-keyed CURRENT state (Stage C seq-alias mirror +
    # Stage D reopen awareness): a closed-then-reopened commitment is open
    # again and MAY be re-closed.
    if _currently_closed(index, cid, target.get("seq")):
        return {"status": "already_resolved", "commitment_id": cid}

    # CLOSEID2 — the rule, named: a close whose ids were resolved by the
    # SESSION rather than by a rendered surface requires the same
    # one-question path a name match does. The 2026-08-24 chat turn
    # scanned the substrate itself, rendered its own picker, and Skip —
    # the decline-to-answer control — closed all three candidates,
    # because an unstated resolved_by_match inherited the id-keyed door
    # by default. Two clauses close that — and they sit AFTER the
    # already-closed check, unlike the title guard above: a name-picked
    # close is a GUESS about identity and must be told so, but a bare or
    # session-labeled id is a missing/failed label on a target the caller
    # named exactly, and the documented already_resolved no-op ("that one
    # was already closed") stays reachable for the session lane's
    # legitimate double-tap retries. Nothing is written on either path.
    if resolved_by_match == "session":
        raise AmbiguousTargetError(
            f"refusing to close {cid!r}: the session resolved this id "
            "itself, and a session-resolved id never inherits the "
            "pre-confirmed status of a surface-resolved one (CLOSEID2). "
            "Route the user's words through resolve_commitment_by_title "
            "and close on its singular confirmed answer, or ask the one "
            "question (propose_ambiguous_close, passing "
            "resolved_by_match='session' so the row says what it is). A "
            "decline on that question — Skip, dismiss, timeout, empty "
            "submit — is NO ACTION, never a close.",
            candidates=[], query="")
    if resolved_by_match is None and source_skill in SESSION_RESOLVED_SOURCES:
        raise AmbiguousTargetError(
            f"refusing to close {cid!r}: {source_skill!r} is the session "
            "lane, where an unstated resolved_by_match means the model "
            "picked the target itself (CLOSEID2) — silence does not "
            "inherit surface trust here. State the door ONLY IF IT IS "
            "TRUE: resolved_by_match='id' (a widget embedded this id), "
            "'number' (the user said a row number from a receipt this "
            "session rendered), or 'title' with title_query=<the user's "
            "words>. An id you resolved yourself has no door — declare "
            "'session' or take the one-question path "
            "(propose_ambiguous_close) instead; never claim a surface "
            "that did not render.",
            candidates=[], query="")

    # POLICY1-A F1 — the SAME projection the matcher read (see
    # `_projected_pending_review`): a row the user confirmed ("Mine" /
    # "Keep both") is not pending here either.
    #
    # M ruling 2026-09-03 — TWO doors lift this guard now: an explicit
    # user action (`user_confirmed`) and named evidence (`confirmed_by`,
    # validated above: a quote and a pointer). Silence still refuses.
    if (_projected_pending_review(index, cid, target)
            and not user_confirmed and not confirmed_by):
        raise PendingReviewError(
            f"commitment {cid!r} is pending_review — extraction flagged it as "
            "uncertain, so it may only close on an explicit user confirmation "
            "(pass user_confirmed=True from a user-initiated action) or on "
            "named evidence (confirmed_by=, with the quote and its source). "
            "Surface it for review instead of auto-resolving."
        )

    # SUB1 D3 — no silent cascade, no silently-orphaned children.
    open_kids = _live_children(index, cid)
    closed_subitem_ids: list[str] = []
    child_closers: list[dict] = []
    if open_kids:
        if not close_subitems:
            titles = ", ".join(
                repr(_commitment_field(k, "title") or _commitment_id(k))
                for k in open_kids[:3]
            )
            raise OpenSubitemsError(
                f"commitment {cid!r} has {len(open_kids)} open "
                f"sub-item(s) ({titles}{'…' if len(open_kids) > 3 else ''}) "
                "— closing the parent also closes them. Confirm with the "
                "user, then pass close_subitems=True; or close/drop the "
                "sub-items individually first."
            )
        # Pre-check EVERY child before writing anything (atomic refuse):
        # a pending_review child blocks an unconfirmed cascade, and the
        # ack must say WHICH child blocked and why (F-59).
        if not user_confirmed:
            for k in open_kids:
                if _projected_pending_review(index, _commitment_id(k), k):
                    raise PendingReviewError(
                        f"sub-item {_commitment_id(k)!r} "
                        f"({(_commitment_field(k, 'title') or '')!r}) of "
                        f"commitment {cid!r} is pending_review — the "
                        "cascade may only close it on an explicit user "
                        "confirmation (pass user_confirmed=True). Nothing "
                        "was closed."
                    )
        # Children FIRST (crash-safe: a mid-cascade failure leaves closed
        # children + an open parent — recoverable — never a closed parent
        # with open children), then the parent, all in this lock span.
        for k in open_kids:
            k_cid = _commitment_id(k)
            closed_subitem_ids.append(k_cid)
            child_closers.append({
                "type": "commitment_resolved",
                "source_skill": source_skill,
                "primary_thread_id": k.get("primary_thread_id") or "",
                "data": {
                    "commitment_id": k_cid,
                    "resolved_by": resolved_by,
                    "evidence": "parent closed",
                    "resolution": resolution,
                    # EODFIX1 — the title SNAPSHOT (see the parent's note).
                    **_title_snapshot(k),
                    # PROV1 — a cascade child is closed on the PARENT's
                    # evidence, so it carries the parent's pointer (or the
                    # parent's missing-marker). A child tombstone with no
                    # provenance at all would be the least auditable close
                    # in the system: nobody typed it and nothing cites it.
                    **pointer_fields,
                },
            })

    data = dict(extra_data) if isinstance(extra_data, dict) else {}
    # ATTRIB2 — WHO acted, stamped BESIDE `resolved_by` (never instead of
    # it). Popped first for the same reason the door and the pointer are:
    # this is a statement THIS writer makes about how it was called, so a
    # caller must not be able to smuggle one in through extra_data and make
    # the product's own drop read as the customer's.
    from event_types import ACTOR_KIND_KEY as _AKK
    from event_types import resolve_actor as _resolve_actor
    data.pop(_AKK, None)
    # The "explicit user action" flag wins over the source: a tap is the
    # customer's whatever surface carried it. FIX ROUND 1: it does NOT
    # win over a call site that says `actor=event_types.MACHINE`, and it
    # does not turn a rail's own name into a person. On the backlog
    # sweep's review tier `user_confirmed=True` is a PERMISSION — the
    # module's own words, "what lets an unconfirmed extraction close at
    # all" — not a report that anybody tapped, so a drain close was
    # stamping `person` and End of Day would have said "N things you let
    # go" about the lapse drain again (B2.2, one tier over).
    _actor_kind = _resolve_actor(
        resolved_by if actor is None else actor,
        source_skill=source_skill,
        user_confirmed=(user_confirmed is True))[1]
    data.update({
        "commitment_id": cid,
        "resolved_by": resolved_by,
        _AKK: _actor_kind,
        "evidence": clip(evidence),
        "resolution": resolution,
        # EODFIX1 — the title SNAPSHOT. Additive, never required: every
        # other win writer stamps the name of the thing it moved, and this
        # one did not, so the End of Day's wins block could only ever see
        # a close by joining back to the commitment. The join stays (it is
        # the half that covers the closes already on disk and any writer
        # that is not this function); the snapshot is what makes a close
        # written from here legible without one.
        **_title_snapshot(target),
    })
    # CLOSEID1 — HOW identity was established, recorded beside the close.
    # Popped first for the same reason the PROV1 pointer is: this is a
    # statement THIS writer makes about how it was called, so a caller must
    # not be able to smuggle one in through extra_data and make a
    # name-picked close read as an id-keyed one. Omitted entirely when the
    # caller did not state it, so every existing closer writes the
    # byte-identical event it wrote before.
    data.pop(MATCH_KEY, None)
    if resolved_by_match is not None:
        data[MATCH_KEY] = resolved_by_match
    # POLICY1-A — WHO/WHAT confirmed it. Popped first for the same reason
    # the door is: this is a statement THIS writer makes about how it was
    # called, so a caller must not be able to smuggle one in through
    # extra_data and make an ordinary close read as a confirmed one.
    data.pop("confirmed_by", None)
    if confirmed_by:
        data["confirmed_by"] = confirmed_by
    # EXIT1 FIX ROUND 3 (review L-4) — the ROUTE label, kept only for the
    # rail that owns it. Same reason as the two pops above: this is a
    # statement about WHO closed the row, so a caller must not be able to
    # hand one in and have an ordinary tap-close counted as an automatic
    # exit. The close still happens; only the borrowed label goes.
    _route = str(data.get(_EXIT_ROUTE_KEY) or "").strip()
    if _route and str(source_skill or "").strip().lower() not in \
            _EXIT_ROUTE_OWNERS.get(_route, ()):
        data.pop(_EXIT_ROUTE_KEY, None)
    # PROV1 last: the CANONICAL pointer wins over whatever spelling arrived
    # through extra_data, and the marker can never sit next to a real ref.
    # PROVMINT1: the GRAIN marker is popped with them — it is a statement
    # this writer makes about its OWN pointer, so a caller must not be able
    # to hand one in beside a real ref and make an artifact pointer read as
    # a mint (or the reverse).
    data.pop(PROVENANCE_MISSING_KEY, None)
    data.pop(SOURCE_REF_KEY, None)
    data.pop(REF_GRAIN_KEY, None)
    data.update(pointer_fields)
    ev = {
        "type": "commitment_resolved",
        "source_skill": source_skill,
        "primary_thread_id": (
            primary_thread_id
            if primary_thread_id is not None
            else target.get("primary_thread_id") or ""
        ),
        "data": data,
    }

    return {"status": "closed", "commitment_id": cid, "children": child_closers,
            "event": ev, "closed_subitems": closed_subitem_ids}


def ambiguous_close_sentence(query: str, candidates: list) -> str:
    """The one sentence a refused name-close says out loud (CLOSEID1 DD-3).

    Named and returned rather than described in prose because the refusal is
    the FEATURE: a fire that silently proposes instead of closing looks, to the
    CEO, exactly like a fire that did nothing.
    """
    n = len(candidates or [])
    q = str(query or "").strip()
    if n == 0:
        return (f"Nothing open matches '{q}', so I did not close anything. "
                "Tell me which item you mean and I will close that one.")
    word = {1: "One", 2: "Two", 3: "Three"}.get(n, str(n))
    plural = "item" if n == 1 else "items"
    where = "it" if n == 1 else ("both" if n == 2 else "all of them")
    return (f"{word} open {plural} match '{q}' — I have put "
            f"{where} in needs your call rather than guess.")


AMBIGUITY_EVIDENCE_SHAPE = (
    "a title match on '{query}' — {n} open items matched it, so this is a "
    "question about which one, not a close"
)


def propose_ambiguous_close(
    workspace_root,
    *,
    query: str,
    source_skill: str,
    evidence: str = "",
    candidates: Optional[list] = None,
    proposed_resolution: str = "auto_resolve",
    evidence_ts: Optional[str] = None,
    source_ref=None,
    max_candidates: int = MAX_AMBIGUOUS_CANDIDATES,
    resolved_by_match: str = "title",
) -> dict:
    """Where a refused name-close LANDS (CLOSEID1 DD-3, reshaped by review).

    **ONE question, not N.** An ambiguity is a single either/or — "two open
    items match what you said; which did you mean?" — carried on ONE
    `commitment_review_proposed` row that names every candidate. The first
    build wrote one row per candidate, which is three things wrong at once: it
    is net-new INFLOW into a queue already measured as an inflow problem (436
    open, 25/day in against 8/day out); it presents an either/or as N
    independent yes/no questions with the SAME evidence attached and nothing on
    screen saying only one can be true; and a `confirm all` over that pile
    closes BOTH candidates, which is the wrong close returning one hop later
    through the bulk path. One row makes the ask count 1, so the trade is
    honestly "one question replaces one wrong close plus a reopen plus a
    re-close".

    **The row cannot be swept.** Its evidence states, in the words the fence
    reads, that it is a title match — so `watch_gate.weakness_reason` returns
    `TITLE_MATCH_REASON` and `screen_bulk_accept` HOLDS it in every bulk
    gesture. `has_completion_signal=False` holds it a second, independent way.
    Neither is decoration: this row IS a title match, and nothing assessed
    completion for any single candidate. The only way past the fence is a human
    naming that row's own number, which is `screen_bulk_accept`'s
    `individually_named` escape hatch working exactly as designed.

    **`data.commitment_id` is an identity ANCHOR, never a close target.** The
    queue keys rows by commitment id, so the row needs one; the ambiguity does
    not belong to any single commitment. Readers that mean to act on this row
    read `ambiguous_candidates` — the full [{id, title}] set — and ask the
    user. A reader that closes the anchor because it is the anchor has
    reintroduced the first-hit close.

    It touches NOTHING on the commitments: no tombstone, no marker, no reopen.

    Returns `{"status", "query", "candidates", "anchor_id", "proposed",
    "truncated", "rows", "sentence", "event"}`.
    """
    from pathlib import Path as _Path
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    index = _scan_commitment_index(events_path)
    if candidates is None:
        candidates = resolve_commitment_by_title(index, query)["candidates"]
    candidates = list(candidates or [])

    # An either/or needs two sides. A cap of 1 would truncate a real
    # ambiguity down to its FIRST hit, and a one-candidate row renders as
    # "close this one?" against the anchor — the first-hit close this
    # whole build exists to kill, resurfaced as a proposal. Any positive
    # cap floors at 2; 0 still means "propose nothing".
    cap = max(2, int(max_candidates)) if int(max_candidates) > 0 else 0
    listed = candidates[:cap]
    truncated = max(0, len(candidates) - len(listed))

    out = {
        "status": "nothing_to_propose",
        "query": str(query or ""),
        "candidates": candidates,
        "anchor_id": None,
        "proposed": [],
        "truncated": truncated,
        "rows": 0,
        "sentence": ambiguous_close_sentence(query, candidates),
        "event": None,
    }
    carried = [
        {"id": str(c.get("id") or "").strip(),
         "title": str(c.get("title")
                      or _commitment_field(index["by_id"].get(
                          str(c.get("id") or "").strip()) or {}, "title") or "")}
        for c in listed if str(c.get("id") or "").strip()
    ]
    if not carried:
        return out

    anchor = carried[0]["id"]
    target = index["by_id"].get(anchor) or {}

    try:
        from cru_match import build_pending_review_event
    except ImportError:  # pragma: no cover
        sys.path.insert(0, str(_Path(__file__).resolve().parent))
        from cru_match import build_pending_review_event

    # The evidence the FENCE reads. `weakness_reason` looks for the title-match
    # marker in this text and nothing else, so the row's own honest description
    # of itself is what holds it — not a flag some renderer might ignore.
    fence_evidence = AMBIGUITY_EVIDENCE_SHAPE.format(
        query=str(query or "").strip(), n=len(carried))
    if evidence:
        fence_evidence = f"{fence_evidence}. What was said: {clip(evidence)}"

    ev = build_pending_review_event(
        commitment_id=anchor,
        primary_thread_id=target.get("primary_thread_id") or "",
        source_skill=source_skill,
        proposed_resolution=proposed_resolution,
        # No scored rail produced this — a string hit more than one promise.
        # Claiming a score would let an accept surface read a number no
        # matcher computed.
        score=0.0,
        evidence=fence_evidence,
        next_seq=None,
        title=carried[0]["title"],
        # The caller assessed completion for the PHRASE, never for a single
        # candidate. False is the honest answer and it holds the row a second
        # way, independent of the evidence text.
        has_completion_signal=False,
        evidence_ts=evidence_ts,
    )
    data = dict(ev.get("data") or {})
    # CLOSEID2 — the row says how its CANDIDATES were resolved. "title" (the
    # default, and every pre-CLOSEID2 caller's truth): a human's words were
    # matched. "session": the session's own scan produced them — the one
    # place that value ever reaches disk, so an audit can tell a
    # model-resolved ambiguity from a human one. The bulk fence is untouched
    # either way: `weakness_reason` reads the EVIDENCE TEXT, not this key.
    if resolved_by_match not in ("title", "session"):
        raise ValueError(
            f"invalid resolved_by_match {resolved_by_match!r} for an "
            "ambiguity row (allowed: 'title', 'session') — 'id' and 'number' "
            "are surface doors, and a surface-resolved id is never ambiguous")
    data[MATCH_KEY] = resolved_by_match
    data["ambiguous_query"] = clip(str(query or ""))
    # The LIST, not a count: a reader that must ask "which did you mean" needs
    # the ids and the titles. A bare count told nobody anything, which is why
    # it had no reader.
    data["ambiguous_candidates"] = carried
    data["ambiguous_truncated"] = truncated
    data["auto_close_blocked"] = True
    if source_ref is not None:
        data[SOURCE_REF_KEY] = source_ref
    ev["data"] = data

    from event_gate import append_event
    append_event(events_path, [ev], holder=source_skill)

    out.update({
        "status": "proposed",
        "anchor_id": anchor,
        "proposed": [c["id"] for c in carried],
        "rows": 1,
        "event": ev,
    })
    return out


def resolve_thread(
    workspace_root,
    target_id,
    *,
    source_skill: str,
    kind: str = "unknown",
    source_artifact: Optional[str] = None,
    resolved_by: Optional[str] = None,
    primary_thread_id: Optional[str] = None,
    extra_data: Optional[dict] = None,
    source_ref=None,
) -> dict:
    """THE `thread_resolved` writer (PROV1).

    `thread_resolved` is the third member of the closer family
    (`closure_index.CLOSER_TYPES`) and was the only one with no writer in
    code: log-resolution hand-composed the JSON in prose, so the one closer
    that most often fires from a raw dashboard click was also the one nothing
    could stamp a pointer onto. This function is that writer — same envelope
    the skill has always emitted (`data.id` / `data.kind` /
    `data.source_artifact`), now with the close-family pointer contract.

    Deliberately NOT a commitment closer: a commitment closes through
    `close_commitment`, which normalizes legacy id spellings, refuses orphan
    tombstones, and honors the pending_review floor. This writer covers the
    non-commitment kinds (meeting, inbox, priority) and the back-compat
    `thread_resolved` twin log-resolution still appends after a canonical
    close. The append gate keeps the wall up either way: a `thread_resolved`
    whose target CLAIMS the commitment namespace and resolves to nothing is
    refused at append time (`event_gate._check_closure_resolves`).

    `source_ref`: the pointer that justified the resolve — the dashboard
    click's session/receipt id (`session:<id>`), or the message / meeting the
    artifact was built from. Absent → `provenance_missing: true`, never a
    blocked write; malformed → SourceRefError before anything is appended.

    Returns {"status": "resolved", "target_id": <str>, "event": {...}}.
    """
    tid = str(target_id or "").strip()
    if not tid:
        raise ValueError(
            "resolve_thread needs a target id — a thread_resolved event that "
            "names nothing closes nothing and is a dead letter by construction"
        )
    pointer_fields = _close_pointer_fields(source_ref, extra_data)

    from pathlib import Path as _Path
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"

    data = dict(extra_data) if isinstance(extra_data, dict) else {}
    data.update({
        "id": tid,
        "kind": (kind or "unknown").strip() or "unknown",
        "source_artifact": source_artifact,
    })
    if resolved_by:
        data["resolved_by"] = resolved_by
    data.pop(PROVENANCE_MISSING_KEY, None)
    data.pop(SOURCE_REF_KEY, None)
    data.pop(REF_GRAIN_KEY, None)
    data.update(pointer_fields)

    ev = {
        "type": "thread_resolved",
        "source_skill": source_skill,
        "primary_thread_id": primary_thread_id or "",
        "data": data,
    }
    from event_gate import append_event
    append_event(events_path, [ev], holder=source_skill)
    return {"status": "resolved", "target_id": tid, "event": ev}


def supersede_commitment(
    workspace_root,
    survivor_id,
    superseded_id,
    *,
    merged_by: str,
    source_skill: str,
    evidence: str = "",
    user_confirmed: bool = False,
    auto_merge: bool = False,
    auto_merge_evidence: Optional[dict] = None,
    brain_batch_id: Optional[str] = None,
    brain_change_class: Optional[str] = None,
    source_ref=None,
) -> dict:
    """THE merge writer (v4.6.0 C4): two open items are the same real-world
    commitment → close the duplicate with a `commitment_superseded` event that
    names the survivor and unions the provenance. Restoration, not invention —
    the loader has honored `commitment_superseded` as a closer since v3.14.5
    (people-crm Gate 2 contract) with no writer emitting it, and the live
    history carries `resolution: "duplicate"` ×14 + `superseded_by_seq` from
    the era when supersession existed. This is the event the confirm flow's
    Merge verb (W4b) lands on; until W4b ships the surface is the chat phrase
    documented in commitment-triage's SKILL.md ("merge those two" / "same
    commitment").

    Semantics:
      - The SUPERSEDED item closes (the projector already treats
        `commitment_superseded` as a closer via the standard id + seq-alias
        chains — data.commitment_id / data.commitment_seq reference it).
      - The SURVIVOR stays exactly as it is on disk; the event carries
        `data.superseded_by` (survivor's canonical id) +
        `data.merged_source_refs` (union of both sides' source_refs), and
        `load_open_commitments` folds that provenance onto the survivor's
        in-memory copy (`data.merged_source_refs` / `data.merged_from`) —
        history is never rewritten.
      - Same guard set as close_commitment (one closure doctrine): id
        normalization over legacy spellings, loud CommitmentIdError on no
        match, idempotent when the superseded item is already closed,
        pending_review floor (merging IS the adjudication of a suspected
        duplicate, so it requires an explicit user action —
        user_confirmed=True), scan→append inside the writer lock (R1c).
      - survivor == superseded (after normalization) is a hard error, and a
        CLOSED survivor is allowed — the duplicate of an already-done thing
        is itself done; the closure is still correct.
      - SUB1 D3b: the superseded item's SUB-ITEMS transfer to the survivor
        READ-SIDE — the loader (and the writer index) re-point `parent_id`
        through the supersession chain on in-memory copies only; no history
        rewrite, no per-child event. This is why a merge needs no cascade
        guard: the children stay open, just under the survivor.

    AUTOAPPLY §4c — the pending-review floor's carve-out. `auto_merge=True`
    satisfies the floor in place of `user_confirmed`, and REQUIRES
    `auto_merge_evidence` (the gate's predicate + score + batch stamps) so
    it can never be used as a bare override. The doctrine: the floor
    ("merging IS the adjudication") governs FLAGGED SUSPECTS — a
    human-ambiguity queue. `commitment_dedup.auto_merge_eligible` fires only
    where there is no ambiguity left to adjudicate (owner ids equal,
    counterparty ids overlapping, near-verbatim title, different writers),
    so there is no human decision being taken away. The evidence lands on
    the event, which is also what makes the merge undoable: the stamps carry
    `brain_batch_id` + `brain_change_class` for `brain_undo`.

    SWEEPBACK — `brain_batch_id` / `brain_change_class` for a USER-CONFIRMED
    merge. Before this, the undo stamps could only ride the `auto_merge_evidence`
    dict, which is read ONLY when `auto_merge=True` — so a merge the user
    approved was unreachable by `brain_undo.undo_batch`, while a merge nobody
    approved was reversible. The backlog sweep merges only on an explicit
    approval and must still land in its one `swb_` batch, so the two stamps are
    now first-class parameters. They travel TOGETHER (one without the other is a
    ValueError, same rule as `people_writer` / `org_writer`): a `brain_batch_id`
    with no `brain_change_class` is a row `_changes_for_brain_batch` silently
    skips, which is an undo handle that looks present and reverses nothing. The
    class must be one `brain_undo.REVERSERS` knows — pass `"commitment_merge"`,
    whose reverser reopens the absorbed item and puts the pair back on the flag
    tier. Both None (the default) = pre-SWEEPBACK behavior, byte-identical.

    PROV1 — `source_ref` is the pointer to what justified THIS merge (the
    sweep receipt / session id for a user-confirmed merge, the gate's batch for
    an auto-merge), canonicalized through Layer A4 and stamped on the event;
    nothing passed lands `provenance_missing: true`. It is a different fact
    from `data.merged_source_refs`, which is the union of the two ABSORBED
    items' own capture provenance and is left exactly as history wrote it —
    conflating the two would rewrite the merged items' capture story into a
    claim about the merge decision.
    """
    if (brain_batch_id is None) != (brain_change_class is None):
        raise ValueError(
            "brain_batch_id and brain_change_class travel together — a batch id "
            "with no change class is a row brain_undo skips, i.e. an undo handle "
            "that looks present and reverses nothing"
        )
    # PROV1 — refuse a malformed pointer before the lock (same posture as
    # close_commitment); an absent one becomes the marker.
    pointer_fields = _close_pointer_fields(source_ref)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"

    with events_writer_lock(events_path, holder=f"supersede_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        survivor_cid = normalize_commitment_id(survivor_id, index)
        superseded_cid = normalize_commitment_id(superseded_id, index)
        if survivor_cid == superseded_cid:
            raise ValueError(
                f"survivor and superseded resolve to the same commitment "
                f"({survivor_cid!r}) — a merge needs two distinct items"
            )
        survivor = index["by_id"][survivor_cid]
        superseded = index["by_id"][superseded_cid]

        if _currently_closed(index, superseded_cid, superseded.get("seq")):
            return {
                "status": "already_resolved",
                "commitment_id": superseded_cid,
                "survivor_id": survivor_cid,
            }

        if auto_merge and not (isinstance(auto_merge_evidence, dict)
                               and auto_merge_evidence.get("auto_predicate")):
            raise ValueError(
                "auto_merge=True requires auto_merge_evidence carrying an "
                "auto_predicate — the §4c carve-out records WHY it did not "
                "ask, or it is a bare override of the pending-review floor"
            )
        if _projected_pending_review(index, _commitment_id(superseded), superseded) and not (user_confirmed or auto_merge):
            raise PendingReviewError(
                f"commitment {superseded_cid!r} is pending_review — a merge "
                "adjudicates a suspected duplicate, so it may only happen on "
                "an explicit user confirmation (pass user_confirmed=True "
                "from a user-initiated action such as the Merge verb or the "
                "'merge those two' chat phrase), or through the AUTOAPPLY "
                "§4c gate (auto_merge=True + auto_merge_evidence)."
            )

        # Provenance union — survivor's ref first, then the absorbed one(s).
        # PROV2: two case-variant spellings of ONE artifact are one provenance
        # entry, so the union dedups on the DERIVED identity while storing each
        # pointer's own bytes — the stored ref stays resolvable, the list stays
        # honest about how many distinct sources are folded in.
        refs: list[str] = []
        ref_keys: set = set()
        for ev in (survivor, superseded):
            ref = (ev.get("data") or {}).get("source_ref") or ev.get("source_ref")
            if not (isinstance(ref, str) and ref.strip()):
                continue
            key = dedup_key_of(ref)
            if key in ref_keys:
                continue
            ref_keys.add(key)
            refs.append(ref)

        data: dict = {
            "commitment_id": superseded_cid,
            "superseded_by": survivor_cid,
            "resolved_by": merged_by,
            "resolution": "duplicate",
            "evidence": clip(evidence or f"merged into {survivor_cid}"),
            "merged_source_refs": refs,
        }
        # Seq aliases on BOTH sides: commitment_seq feeds the F3 closer chain
        # for the superseded item; survivor_seq is diagnostic (mirrors the
        # historic superseded_by_seq breadcrumb).
        if isinstance(superseded.get("seq"), int):
            data["commitment_seq"] = superseded["seq"]
        if isinstance(survivor.get("seq"), int):
            data["survivor_seq"] = survivor["seq"]
        if auto_merge:
            # §7 — the audit trail rides the event, not a vanished chat:
            # WHICH clause fired, at what score, in which undoable batch.
            data["auto_merge"] = True
            for k, v in (auto_merge_evidence or {}).items():
                if v not in (None, ""):
                    data[k] = v
        if brain_batch_id is not None:
            # SWEEPBACK — the undo handle for a merge the USER approved. Set
            # AFTER the auto_merge fold so an explicit batch id wins over one
            # that arrived inside `auto_merge_evidence`; the two paths are
            # mutually exclusive in practice (nothing auto-merges inside a
            # sweep), and "the explicit argument wins" is the only rule that
            # cannot surprise a caller.
            data["brain_batch_id"] = brain_batch_id
            data["brain_change_class"] = brain_change_class

        # PROV1 LAST — the pointer for the MERGE DECISION, alongside (never
        # instead of) the absorbed items' own capture refs in
        # `merged_source_refs`. Stamped after the auto_merge fold so an
        # evidence dict carrying its own `source_ref` spelling cannot land an
        # un-canonicalized value in the field readers treat as resolvable.
        # PROVMINT1: this writer never mints, so it never stamps a grain — and
        # popping the key means an evidence dict cannot stamp one on its behalf.
        data.pop(PROVENANCE_MISSING_KEY, None)
        data.pop(SOURCE_REF_KEY, None)
        data.pop(REF_GRAIN_KEY, None)
        data.update(pointer_fields)

        ev = {
            "type": "commitment_superseded",
            "source_skill": source_skill,
            "primary_thread_id": (
                superseded.get("primary_thread_id")
                or survivor.get("primary_thread_id")
                or ""
            ),
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {
        "status": "superseded",
        "commitment_id": superseded_cid,
        "survivor_id": survivor_cid,
        "event": ev,
    }


def edit_commitment_wording(
    workspace_root,
    commitment_id,
    *,
    edited_by: str,
    source_skill: str,
    new_title: Optional[str] = None,
    new_summary: Optional[str] = None,
    reason: str = "wording fix",
    source_ref: Optional[str] = None,
) -> dict:
    """THE wording-fix writer (v4.6.0 S4 — the `fix wording` verb).

    A mis-extracted summary/title was uncorrectable before S4: the loader
    ignored non-due `commitment_updated` events, so nothing the user said
    changed what surfaces rendered. This appends a `commitment_updated`
    carrying `data.new_title` / `data.new_summary`; the projector folds the
    latest of each field into the projected item (newest wins per field) and
    the original wording stays in history — append-only, never rewritten.

    Same guard set as the other lifecycle writers: id normalization over
    legacy spellings, loud CommitmentIdError on no match, scan→append inside
    the writer lock (R1c). Editing a CLOSED item is allowed — the fold only
    affects the open projection, and correcting history's wording for future
    search/prep is legitimate.
    """
    new_title = (new_title or "").strip() or None
    new_summary = (new_summary or "").strip() or None
    if not (new_title or new_summary):
        raise ValueError(
            "edit_commitment_wording needs new_title and/or new_summary — "
            "an empty wording fix changes nothing"
        )
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"edit_wording:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        data: dict = {
            "commitment_id": cid,
            "edited_by": edited_by,
            "reason": (reason or "")[:200],
        }
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        if new_title:
            data["new_title"] = new_title[:300]
        if new_summary:
            data["new_summary"] = new_summary[:500]
        if source_ref:
            data["source_ref"] = source_ref  # cr1#766: what caused it
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "updated", "commitment_id": cid, "event": ev}


# ---------------------------------------------------------------------------
# cr1#1463: add context to a commitment, and take it back
# ---------------------------------------------------------------------------
#
# The note is a `note` row, the shape `orphan_note.reroute_orphan_note`
# writes (`data.summary` + `data.via`), so history and the readers that know
# `note` read it as they always have. It names the item the way every
# commitment row does (`data.commitment_id` + `data.commitment_seq`), so the
# Hub's wording Undo and any other "has anything touched it since" verdict
# see it as a hand on the item. It carries its own undo handle
# (`brain_batch_id` + `brain_change_class`), so a bare `undo`, even in a fresh
# chat, can take it back through `brain_undo.REVERSERS["commitment_note"]`.
#
# Take back APPENDS one `commitment_note_retracted` naming the note by seq;
# the note row stays in history, as a person fact does under
# `entity_fact_retracted`. The retraction names the item under its own key
# (`note_commitment_id`), never `commitment_id`, so it is not itself a hand
# on the item for any other undo: an undo is not a touch.

NOTE_VIA = "commitment_context"
NOTE_CHANGE_CLASS = "commitment_note"
NOTE_RETRACT_TYPE = "commitment_note_retracted"
NOTE_BATCH_PREFIX = "ctx_"
#: The Hub's own cap on a typed note (`cockpit_helpers.NOTE_CAP`).
NOTE_CAP = 2000
NOTE_SOURCE_REF = "user:commitment_context"
STATUS_UNDO_REFUSED = "undo_refused"   # the word brain_undo's receipt reads

NOTE_ADDED_LINE = "Added your note to {title}."
NOTE_SAME_LINE = "{title} already has that note; nothing was written."
NOTE_EMPTY_LINE = "The note was empty; nothing was written."
NOTE_CLOSED_LINE = "{title} is closed, so the note was not added; nothing was written."
NOTE_UNKNOWN_LINE = "That commitment is not on your book; nothing was written."
#: S3r-9a (decisions 158ak, 158bx): the screen's two lines live with the screen
#: (`note_screen`); named here too, so this writer's answer and its callers
#: read one constant. Neither names anyone or repeats the note.
from note_screen import NOTE_HELD_LINE, NOTE_HELD_UNREAD_LINE  # noqa: E402

#: The rows that are the book's own bookkeeping about a gesture, never a hand
#: on an item: an undo's marker, a note's take back, an Apply receipt.
_NOT_A_HAND = frozenset({"brain_change_undone", NOTE_RETRACT_TYPE, "apply_choices_applied"})


def _note_text(note) -> str:
    """The typed words, control characters out, spaces tidied, capped.

    S3r-9a fix (decision 158av, S1): a format character (Unicode `Cf`: a soft
    hyphen, a zero-width space, a word joiner) prints nothing, so it is dropped,
    never turned into a space: a space would split a hidden name past the
    screen, which folds those characters away for exactly that reason."""
    text = "".join("" if unicodedata.category(ch) == "Cf" else (ch if ch.isprintable() else " ")
                   for ch in str(note or ""))
    return " ".join(text.split())[:NOTE_CAP].strip()


def _note_batch_id() -> str:
    import secrets

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"{NOTE_BATCH_PREFIX}{stamp}-{secrets.token_hex(4)}"


def _retracted_note_seqs(events: Iterable[dict]) -> set:
    out: set = set()
    for ev in events or []:
        if isinstance(ev, dict) and ev.get("type") == NOTE_RETRACT_TYPE:
            d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            if isinstance(d.get("retracts_seq"), int):
                out.add(d["retracts_seq"])
    return out


def without_retracted_notes(events: Iterable[dict]) -> list:
    """READ. `events` with every commitment note that was taken back left out
    (cr1#1463), for a reader of `note` rows that shows them as current: the
    end-of-day notes, a thread's recent activity. Every other row, and every
    note no take back names, passes through unchanged. Pure.

    cr1#1586: a bring-in link (`bring_in.is_link_note`) taken back by a
    `bring_in_item_undone` row is left out the same way."""
    from bring_in import is_link_note, taken_back_seqs

    events = [e for e in events or [] if isinstance(e, dict)]
    gone = _retracted_note_seqs(events)
    links_gone = taken_back_seqs(events)
    if not gone and not links_gone:
        return events
    return [e for e in events if not (_is_context_note(e) and e.get("seq") in gone)
            and not (is_link_note(e) and e.get("seq") in links_gone)]


def _is_context_note(ev: dict) -> bool:
    d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
    return ev.get("type") == "note" and d.get("via") == NOTE_VIA and bool(d.get("commitment_id"))


def commitment_notes(events: Iterable[dict], commitment_id) -> list:
    """READ. The notes on `commitment_id` that stand, oldest first, as
    `[{text, seq, ts, by}]`. A note taken back is left out; it stays in the
    log. Pure."""
    events = [e for e in events or [] if isinstance(e, dict)]
    gone = _retracted_note_seqs(events)
    cid = str(commitment_id or "")
    out = []
    for ev in events:
        if not _is_context_note(ev) or ev.get("seq") in gone:
            continue
        d = ev["data"]
        if str(d.get("commitment_id")) != cid:
            continue
        out.append({"text": str(d.get("summary") or ""), "seq": ev.get("seq"),
                    "ts": str(ev.get("ts") or ""), "by": str(d.get("noted_by") or "")})
    return out


def _on_open_view(events_path, cid: str) -> bool:
    """Whether the projector shows `cid` as open now. A failed read is no."""
    try:
        from cru_match import _commitment_id, load_open_commitments

        return any(_commitment_id(r) == cid for r in load_open_commitments(events_path))
    except Exception:  # noqa: BLE001 - unsure is not open
        return False


def _open_title(events_path, cid: str, target: dict) -> str:
    """The words the item shows now (its wording folded), else its capture's."""
    try:
        from cru_match import _commitment_id, load_open_commitments

        row = next((r for r in load_open_commitments(events_path) if _commitment_id(r) == cid), None)
    except Exception:  # noqa: BLE001 - the capture's own words then
        row = None
    for src in (row, target):
        d = (src or {}).get("data") if isinstance((src or {}).get("data"), dict) else {}
        words = " ".join(str(d.get("title") or d.get("summary") or "").split())
        if words:
            return words[:120]
    return "That commitment"


def add_commitment_note(
    workspace_root,
    commitment_id,
    note,
    *,
    noted_by: str,
    source_skill: str,
    source_ref: Optional[str] = None,
    screen_hidden: bool = False,
) -> dict:
    """WRITE. cr1#1463: record ONE note on an OPEN commitment, as the owner's
    own word ("add context to <commitment>: <note>").

    S3r-9a (decisions 158ak, 158bx, 158cg): `screen_hidden=True` screens the
    words first, before the lock, through `note_screen`: the raw words in
    every reading of their invisible marks, and the words as they would be
    stored, cut at NOTE_CAP. A note that names someone hidden (prose mode,
    `followup_draft.hidden_reason`) answers `held`; one that cannot be
    screened (who is hidden cannot be read, or too many runs of marks)
    answers `held_unread`, with the screen's own line.
    Neither writes, takes the lock or repeats any word of the note. Off by
    default, so every other caller is unchanged.

    Answers `{status, line, commitment_id, ...}`:
      `noted`         one `note` row written; carries `seq` and `batch_ref`,
                      the handle `brain_undo.undo_batch` takes it back by;
      `already_noted` this note already stands on the item; nothing written;
      `needs_input`   the note was empty; nothing written;
      `not_open`      the item is closed; nothing written;
      `not_found`     no commitment answers to the id; nothing written;
      `held`          (screen on) the note names someone hidden; nothing written;
      `held_unread`   (screen on) who is hidden cannot be read, or the note has more
                      runs of hidden characters than can be checked; nothing written.

    The verdict and the append happen inside the writer lock, so a close that
    lands between the read and the write cannot be missed. The text is stored
    as typed (control characters out, spaces tidied, capped at NOTE_CAP), the
    way the orphan-note path stores its own; the event gate's rules apply to
    it as to every row.
    """
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3

    text = _note_text(note)
    if not text:
        return {"status": "needs_input", "line": NOTE_EMPTY_LINE,
                "commitment_id": str(commitment_id or "")}
    if screen_hidden:
        # Before the lock (a screen never holds the event writers) and before
        # the index read (a held note says nothing about the item). Fails
        # closed: an unreadable list, or a screen that raises, files nothing.
        # The RAW words, two readings (158bx M1): a format mark dropped can
        # join two words, one read as a space can split a name.
        import note_screen as _ns

        held = _ns.screen_note_words(workspace_root, note, stored=text)
        if held is not None:
            # This answer goes to its callers (the Hub maps it to a refusal; the
            # chat says its line) and never to apply_audit, which reads `held`
            # as mute_ledger's success word (158cg N1).
            status = "held" if held["status"] == _ns.STATUS_HELD else "held_unread"
            return {"status": status, "line": held["line"], "commitment_id": str(commitment_id or "")}
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"commitment_note:{source_skill}"):
        index = _scan_commitment_index(events_path)
        try:
            cid = normalize_commitment_id(commitment_id, index)
        except CommitmentIdError:
            return {"status": "not_found", "line": NOTE_UNKNOWN_LINE,
                    "commitment_id": str(commitment_id or "")}
        target = index["by_id"][cid]
        seq = target.get("seq") if isinstance(target.get("seq"), int) else None
        title = _open_title(events_path, cid, target)
        # Closed by the closure chain, or left off the open view by the
        # projector (a capture whose own status is not open, an id twin): a
        # note there would land where nothing shows it, so it is refused.
        if _currently_closed(index, cid, seq) or not _on_open_view(events_path, cid):
            return {"status": "not_open", "line": NOTE_CLOSED_LINE.format(title=title),
                    "commitment_id": cid}
        from events_io import load_all

        standing = commitment_notes(load_all(workspace_root), cid)
        same = next((n for n in standing if n["text"] == text), None)
        if same is not None:
            return {"status": "already_noted", "line": NOTE_SAME_LINE.format(title=title),
                    "commitment_id": cid, "seq": same["seq"]}
        bid = _note_batch_id()
        data: dict = {
            "summary": text,
            "via": NOTE_VIA,
            "commitment_id": cid,
            "noted_by": noted_by,
            "source_ref": source_ref or NOTE_SOURCE_REF,
            "brain_batch_id": bid,
            "brain_change_class": NOTE_CHANGE_CLASS,
        }
        if seq is not None:
            data["commitment_seq"] = seq
        ev = {
            "type": "note",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event

        landed = append_event(events_path, [ev], holder=source_skill)
    row = (landed[0] if isinstance(landed, list) and landed else {}) or {}
    return {"status": "noted", "line": NOTE_ADDED_LINE.format(title=title), "commitment_id": cid,
            "seq": row.get("seq"), "batch_ref": {"kind": "brain_batch", "batch_id": bid}}


def _note_hand(ev: dict, keys: set, capture_seq, undo_rows: set) -> bool:
    """Whether a log row is a write on the item a note sits on (cr1#1463).

    A hand is any row naming the item, in any spelling of its id or by its
    capture seq, through the chains the loader and the closers read: a close,
    a reopen, a date or a hide, a wording fix, a reassign, another note, a
    reminder pinned to it (`data.ref`), a Hub press on it. Not a hand: the
    rows an undo wrote (they carry `reversal_of` or `undone_by`, or sit on a
    Hub undo's `wrote_seqs`), the undo's own marker, a note's take back, an
    Apply receipt, and a pure bookkeeping mark the product files about an
    item nobody touched (a watch, an overdue ask, a park hint), which
    `commitment_activity` rules is not movement."""
    import commitment_activity as ca
    import hub_edit
    from closure_index import closer_target_id

    etype = ev.get("type") or ev.get("event")
    if etype in _NOT_A_HAND or ev.get("seq") in undo_rows:
        return False
    d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
    if d.get("reversal_of") is not None or d.get("undone_by"):
        return False
    # Two undo doors stamp neither mark: a hide lifted by an undo
    # (`mute_ledger.clear_dismissal(as_undo=True)` writes `seq_only`), and a
    # counterparty put back by `restore_counterparty`.
    if etype == "chat_dismissal_cleared" and d.get("seq_only"):
        return False
    if etype == "commitment_reassigned" and d.get(COUNTERPARTY_RESTORED_KEY):
        return False
    if etype == hub_edit.EVENT:
        # cr1#1383: a Hub Add context press's own record is not a hand: the
        # note it made is its own row, judged as one (another note is a hand).
        return d.get("action") not in ("undo", "context") and str(d.get("target_id") or "") in keys
    if etype in ("reminder", "reminder_updated") and str(d.get("ref") or "") in keys:
        return True
    ids, seqs = ca.event_commitment_refs(ev)
    named = any(str(i) in keys for i in ids) or closer_target_id(ev) in keys
    if not named and not (isinstance(capture_seq, int) and capture_seq in seqs):
        return False
    return not ca._is_bookkeeping_update(ev)


def retract_commitment_note(workspace_root, note_seq, *, undone_by: str, source_skill: str,
                            reason: str = "the note was taken back") -> dict:
    """WRITE. Take back one note `add_commitment_note` wrote, by its seq (the
    `brain_undo.REVERSERS["commitment_note"]` writer, cr1#1463).

    The verdict comes first, judged by seq, before anything is written (the
    cr1#1364 contract):
      `undo_refused` + why `not_found`  no such note on the book;
      `already_undone`                  it was already taken back;
      `undo_refused` + why `changed`    a newer write landed on the item
                                        (`_note_hand`); the note stands.
    Otherwise ONE `commitment_note_retracted` row is appended and the answer
    is `retracted`. The note leaves the item's current view; the note row
    stays in history."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3
    from events_io import load_all
    from mute_ledger import _item_keys

    try:
        want = int(note_seq)
    except (TypeError, ValueError):
        return {"status": STATUS_UNDO_REFUSED, "why": "not_found", "commitment_id": ""}
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"commitment_note_undo:{source_skill}"):
        events = [e for e in load_all(workspace_root) if isinstance(e, dict)]
        note = next((e for e in events if e.get("seq") == want and _is_context_note(e)), None)
        if note is None:
            return {"status": STATUS_UNDO_REFUSED, "why": "not_found", "commitment_id": ""}
        cid = str(note["data"].get("commitment_id") or "")
        if want in _retracted_note_seqs(events):
            return {"status": "already_undone", "commitment_id": cid}
        keys = _item_keys(events, cid)
        capture_seq = note["data"].get("commitment_seq")
        if isinstance(capture_seq, int):
            keys.update({str(capture_seq), f"seq_{capture_seq}", f"event_{capture_seq}",
                         f"commitment_seq_{capture_seq}"})
        import hub_edit

        undo_rows = hub_edit.undo_seqs(events)  # a Hub undo's own writer rows
        for e in events:
            s = e.get("seq")
            if isinstance(s, int) and s > want and _note_hand(e, keys, capture_seq, undo_rows):
                return {"status": STATUS_UNDO_REFUSED, "why": "changed", "commitment_id": cid,
                        "newer_seq": s}
        ev = {
            "type": "commitment_note_retracted",  # NOTE_RETRACT_TYPE
            "source_skill": source_skill,
            "data": {"retracts_seq": want, "note_commitment_id": cid, "undone_by": undone_by,
                     "reason": (reason or "")[:200],
                     "source_ref": f"undo:{source_skill}:seq:{want}"},
        }
        from event_gate import append_event

        landed = append_event(events_path, [ev], holder=source_skill)
    row = (landed[0] if isinstance(landed, list) and landed else {}) or {}
    return {"status": "retracted", "commitment_id": cid, "retracts_seq": want, "seq": row.get("seq")}


def reassign_commitment(
    workspace_root,
    commitment_id,
    *,
    reassigned_by: str,
    source_skill: str,
    new_owner_id: Optional[str] = None,
    new_counterparty_id: Optional[str] = None,
    new_owner_name: Optional[str] = None,
    new_counterparty_name: Optional[str] = None,
    reason: str = "",
    confirmed: bool = False,
    brain_batch_id: Optional[str] = None,
    brain_change_class: Optional[str] = None,
    actor=None,
    source_ref: Optional[str] = None,
) -> dict:
    """THE reassignment writer (v4.6.0 S4). Today "not mine" DISCARDS a
    cross-attendee capture; this ROUTES it instead — the item leaves the
    user's you-owe bucket and lands on the new owner (or gains a new
    counterparty) with full history preserved.

    `confirmed` marks an explicit user action naming the person — the W4b
    Theirs→[name] confirm verb and the "that's actually [name]'s" chat phrase
    both pass True. Anything programmatic or inferred passes False, and the
    projector then stamps `pending_review` on the projected item: it counts
    in the unconfirmed bucket and NEVER enters chase until confirmed (the
    W4b guardrail — no auto-email on a guessed owner).

    Guards: id normalization over legacy spellings, loud CommitmentIdError on
    no match, refuses a CLOSED item ({"status": "not_open"} — reopen it
    first; reassigning a tombstone routes nothing), at least one of
    new_owner_id / new_counterparty_id required, scan→append inside the
    writer lock (R1c).

    TTL1 fix round 1 (reviewer F-2) — `actor`. WHO made this reassignment,
    when that is not the same question as `reassigned_by`. A card question
    the QUESTION-EXPIRY engine settles because nobody answered it is the
    product's own act, not the customer's, and pass `actor=MACHINE` says so
    on any source. Omitted, it falls back to `reassigned_by`, so every
    existing call site keeps its bytes apart from the additive
    `data.actor_kind` stamp the customer surfaces read before saying "you".
    """
    if not (new_owner_id or new_counterparty_id):
        raise ValueError(
            "reassign_commitment needs new_owner_id and/or "
            "new_counterparty_id — a reassignment must route the item "
            "somewhere (to DROP an item use close_commitment with "
            "resolution='dropped')"
        )
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"reassign_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        # POLICY1-B F-9 — what the projection said BEFORE this write, so a
        # reverser can put the row back exactly (including "no counterparty").
        prior = effective_parties(events_path, cid)
        # TTL1 F-2 — WHO acted, stamped BESIDE `reassigned_by`, never
        # instead of it (ATTRIB2's posture for the closure family).
        _actor_kind = _resolve_act_actor(
            reassigned_by if actor is None else actor,
            source_skill=source_skill,
            user_confirmed=bool(confirmed))[1]
        data: dict = {
            "commitment_id": cid,
            "reassigned_by": reassigned_by,
            _ACTOR_KIND_KEY: _actor_kind,
            "reason": (reason or "")[:200],
            "confirmed": bool(confirmed),
        }
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        if source_ref:
            data["source_ref"] = source_ref  # cr1#766: what caused it
        if new_owner_id:
            data["new_owner_id"] = new_owner_id
            if new_owner_name:
                data["new_owner_name"] = new_owner_name
        if new_counterparty_id:
            data["new_counterparty_id"] = new_counterparty_id
            data["prior_counterparty_id"] = prior.get("counterparty_id")   # F-9: None = it had none
            data["prior_counterparty_name"] = prior.get("counterparty_name")
            if new_counterparty_name:
                data["new_counterparty_name"] = new_counterparty_name
        if brain_batch_id:
            data["brain_batch_id"] = str(brain_batch_id)
            data["brain_change_class"] = brain_change_class or REASSIGN_CHANGE_CLASS
        ev = {
            "type": "commitment_reassigned",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "reassigned", "commitment_id": cid, "event": ev}


# ---------------------------------------------------------------------------
# PLATE1 P3 (2026-09-03) — `not mine` disowns; it never closes
# ---------------------------------------------------------------------------

# The question vocabulary a user verb can write onto an open commitment.
# ATTRIB1 owns the full vocabulary (`who_is_you`, `whose_is_this`, ...);
# PLATE1 defines the one its verb writes. A row carrying a question is a
# question, not work: `plate_view` puts it in CONFIRM (system-written) or
# PARKED (user-written — the user already answered "not mine", the open
# question is for someone else), and the review-expiry drain never lapses a
# user-written one to `dropped` (a decline must not become a closure).
QUESTION_WHOSE_IS_THIS = "whose_is_this"
QUESTION_BY_USER_VERB = "user_verb"
QUESTION_BY_SYSTEM = "system"
DISOWN_REASON_DEFAULT = "you said this isn't yours"


def _commitment_id_of(ev: dict) -> str:
    d = ev.get("data") or {}
    return d.get("id") or f"commitment_seq_{ev.get('seq')}"


def disown_commitment(
    workspace_root,
    commitment_id,
    *,
    disowned_by: str,
    source_skill: str,
    reason: str = DISOWN_REASON_DEFAULT,
) -> dict:
    """THE `not mine` writer (PLATE1 P3). Before: `not mine` CLOSED the item
    as dropped (a cross-attendee capture discarded). Now it DISOWNS: the
    owner is cleared, a `whose_is_this` question is written with the user's
    provenance, and the item stays OPEN on the book — parked on the plate,
    exempt from the unconfirmed drain, never lapsing to dropped.

    Appends ONE `commitment_updated` carrying `data.owner_cleared: true`,
    `data.question: "whose_is_this"`, `data.question_by: "user_verb"`. The
    projector folds all three (owner_id -> "", question + provenance ride the
    projected item). `previous_owner_id` rides the event so `undo_disown` can
    hand the item back (through `confirm_commitment_owner`), or withdraw the
    question when there was no owner to hand it to (DISOWNUNDO1, cr1#162).

    Guards: id normalization over legacy spellings, loud CommitmentIdError
    on no match, refuses a CLOSED item ({"status": "not_open"}), an already
    disowned item is a no-op ({"status": "already_disowned"}, nothing
    written), scan->append inside the writer lock (R1c).
    """
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"disown_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        # Idempotent: read the PROJECTED owner (the index carries the raw
        # capture; a prior disown is a later commitment_updated). A second
        # event that says nothing new is noise in an append-only log.
        from cru_match import load_open_commitments, _commitment_field
        current = None
        for ev in load_open_commitments(events_path):
            if _commitment_id_of(ev) == cid:
                current = ev
                break
        prev_owner = _commitment_field(current, "owner_id") if current else None
        cur_d = (current.get("data") or {}) if current else {}
        if (current is not None and not prev_owner
                and cur_d.get("question") == QUESTION_WHOSE_IS_THIS
                and cur_d.get("question_by") == QUESTION_BY_USER_VERB):
            return {"status": "already_disowned", "commitment_id": cid}
        data: dict = {
            "commitment_id": cid,
            "owner_cleared": True,
            "previous_owner_id": prev_owner or "",
            "question": QUESTION_WHOSE_IS_THIS,
            "question_by": QUESTION_BY_USER_VERB,
            "disowned_by": disowned_by,
            "reason": (reason or "")[:200],
        }
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "disowned", "commitment_id": cid,
            "previous_owner_id": prev_owner or "", "event": ev}


def undo_disown(
    workspace_root,
    commitment_id,
    *,
    undone_by: str,
    source_skill: str,
) -> dict:
    """DISOWNUNDO1 (cr1#162) — THE undo of `not mine`. The disown parks the
    item with a `whose_is_this` question and records `previous_owner_id`.
    Undo used to be "confirm_commitment_owner back to previous_owner_id",
    which hands the item back when there was an owner and does NOTHING when
    there was none (`confirm_commitment_owner` refuses an empty owner): the
    marker stayed, the item stayed parked, and the reply said it was undone.

    Two honest answers now:
      * the item had an owner  -> that owner is restored through
        `confirm_commitment_owner` (the question clears with it):
        `{"status": "owner_restored", "owner_id": ..., "reversed": True}`;
      * the item had no owner  -> ONE `commitment_updated` with
        `question_cleared: true` withdraws the question; the owner stays
        empty, the item returns to the surface it came from:
        `{"status": "question_cleared", "reversed": True}`.
    An item that is not currently disowned answers
    `{"status": "not_disowned", "reversed": False}` and writes nothing, so
    the undo reply can say so instead of claiming a reversal.

    One limit, inherited from the projector's one-slot-per-item fold: a
    Keep-both the disown overwrote is not restored by this undo (the item's
    `pending_review` reads as the raw capture's again).
    """
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"undo_disown:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid, "reversed": False}
        from cru_match import load_events_defensively, load_open_commitments
        current = None
        for ev in load_open_commitments(events_path):
            if _commitment_id_of(ev) == cid:
                current = ev
                break
        cur_d = (current.get("data") or {}) if current else {}
        if not (cur_d.get("question") == QUESTION_WHOSE_IS_THIS
                and cur_d.get("question_by") == QUESTION_BY_USER_VERB):
            return {"status": "not_disowned", "commitment_id": cid, "reversed": False}
        prev_owner = ""
        events, _skipped = load_events_defensively(events_path, since_ts=None)
        for ev in events:
            d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            if (ev.get("type") == "commitment_updated" and d.get("owner_cleared")
                    and str(d.get("commitment_id") or "") == cid):
                prev_owner = str(d.get("previous_owner_id") or "")
        if prev_owner:
            out = confirm_commitment_owner(
                workspace_root, cid, owner_id=prev_owner, confirmed_by=undone_by,
                source_skill=source_skill, reason="undo of not mine: handed back to its owner")
            return {"status": "owner_restored", "commitment_id": cid, "owner_id": prev_owner,
                    "reversed": True, "event": out.get("event")}
        data: dict = {
            "commitment_id": cid,
            "question_cleared": True,
            "question_was": QUESTION_WHOSE_IS_THIS,
            "undone_by": undone_by,
            "reason": "undo of not mine: the item had no owner, so the question is withdrawn",
        }
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "question_cleared", "commitment_id": cid, "reversed": True, "event": ev}


def confirm_commitment_owner(
    workspace_root,
    commitment_id,
    *,
    owner_id: str,
    confirmed_by: str,
    source_skill: str,
    owner_name: Optional[str] = None,
    reason: str = "user confirmed ownership",
) -> dict:
    """THE Mine writer (v4.6.1 W4b confirm flow). An unconfirmed capture —
    pending_review, unowned, or an inferred owner — is claimed by the user
    ("Mine"): ownership folds to `owner_id` and the pending_review flag
    clears, so the item leaves the unconfirmed bucket and joins the
    confirmed you-owe direction.

    Appends a `commitment_updated` carrying `data.owner_confirmed: true` +
    `data.new_owner_id`; the projector folds it (append-order-aware against
    reassignments — a later unconfirmed reassign re-stamps pending_review).
    Distinct from reassign_commitment on purpose: Mine CLAIMS, Theirs ROUTES
    — the event vocabulary keeps the two adjudications distinguishable in
    history.

    Guards: id normalization over legacy spellings, loud CommitmentIdError
    on no match, refuses a CLOSED item ({"status": "not_open"}), scan→append
    inside the writer lock (R1c). No pending_review floor — the explicit
    click IS the adjudication.
    """
    if not owner_id:
        raise ValueError("confirm_commitment_owner needs an owner_id — "
                         "'Mine' claims the item for a specific person")
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"confirm_owner:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        data: dict = {
            "commitment_id": cid,
            "new_owner_id": owner_id,
            "owner_confirmed": True,
            "pending_review": False,
            "confirmed_by": confirmed_by,
            "reason": (reason or "")[:200],
        }
        if owner_name:
            data["new_owner_name"] = owner_name
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "confirmed", "commitment_id": cid, "event": ev}


def clear_review_flags(
    workspace_root,
    commitment_id,
    *,
    cleared_by: str,
    source_skill: str,
    note: str = "confirmed distinct",
    source_ref=None,
    mint_now_iso=None,
    brain_batch_id: Optional[str] = None,
    brain_change_class: Optional[str] = None,
    confirmed_by: Optional[str] = None,
    actor=None,
) -> dict:
    """THE Keep-both writer (v4.6.1 W4b / C4). A suspected duplicate the
    user adjudicates as a real, separate item: appends a `commitment_updated`
    carrying `data.review_flags_cleared: true`; the projector clears
    `pending_review`, `review_reason`, AND the C4 `suspected_duplicate_of` /
    `suspected_duplicate_score` flags read-side — both items stay open, the
    capture event is never rewritten.

    Same guard set as confirm_commitment_owner: id normalization, loud
    CommitmentIdError on no match, refuses a CLOSED item ({"status":
    "not_open"}), scan→append inside the writer lock (R1c).

    PROVMINT1 §0-2 — `source_ref` / `mint_now_iso`. This writer STRUCTURALLY
    could not carry a pointer before, which is the whole finding behind the
    walk's six unmarked `commitment_updated` events: they were not a caller
    forgetting, they were a signature with nowhere to put one. This write
    asserts an EXTERNAL fact ("these two really are different things"), so it
    belongs to the pointer contract exactly as the close does — caller ref
    wins, and nothing supplied mints `session:<source_skill>:<now>` with
    `ref_grain: "surface_minted"`. Same semantics as `close_commitment`; see
    its docstring for why the mint's time component is load-bearing.

    ATTENDEE1 — `brain_batch_id` / `brain_change_class` are OPTIONAL and both
    default None, so every shipped caller writes a byte-identical event. They
    exist because a clear written by an AUTOMATIC gesture has to be reversible
    in the SAME batch as whatever caused it: ATTENDEE1's evidence path creates
    a person and drains the rows that person released, and one `undo` must take
    back both halves or the receipt is lying about what it did. The stamped
    class is `commitment_confirm`, whose registered reverser routes through
    `needs_review_queue.undo_confirm_items` -> `restore_review_flags` — the
    additive mirror of this very event, so the reversal path is the shipped one
    and nothing here forks a second way to un-clear a row. They travel together
    or raise, per the house rule (see `supersede_commitment`).

    ATTRIB1-B A10 — `confirmed_by` names the DOOR the confirmation came
    through (`user_pick` — the meeting card; `own_recap` — the user's own
    sent recap; `default_applied` — the lapse applied the ladder's default).
    Optional; None writes the byte-identical pre-A10 event. It is
    provenance the change feed and the replay read; it never changes the
    fold.

    TTL1 fix round 1 (reviewer F-2) — `actor`. WHO cleared the flag, when
    that is not the same question as `cleared_by`. A clear the
    QUESTION-EXPIRY engine writes because a question timed out — the "track
    it" default, and the second half of the card default — is the product's
    own act; `actor=MACHINE` stamps `data.actor_kind: "machine"` so no
    surface tells the customer they answered something they never saw.
    Omitted, it falls back to `cleared_by` and the event is byte-identical
    to before apart from that additive stamp.
    """
    if (brain_batch_id is None) != (brain_change_class is None):
        raise ValueError(
            "brain_batch_id and brain_change_class travel together — a batch "
            "id with no change class is a clear `undo_batch` will list and "
            "then refuse to reverse")
    pointer_fields = _close_pointer_fields(source_ref, mint_for=source_skill,
                                           now_iso=mint_now_iso)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"clear_review:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        # TTL1 F-2 — WHO acted, beside `cleared_by` and never instead of it.
        _actor_kind = _resolve_act_actor(
            cleared_by if actor is None else actor,
            source_skill=source_skill)[1]
        data: dict = {
            "commitment_id": cid,
            "review_flags_cleared": True,
            "pending_review": False,
            "cleared_by": cleared_by,
            _ACTOR_KIND_KEY: _actor_kind,
            "note": (note or "")[:200],
        }
        data.update(pointer_fields)
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        if brain_batch_id is not None:
            data["brain_batch_id"] = brain_batch_id
            data["brain_change_class"] = brain_change_class
        if confirmed_by:
            data["confirmed_by"] = str(confirmed_by)[:60]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "cleared", "commitment_id": cid, "event": ev}


def flag_duplicate_for_review(
    workspace_root,
    commitment_id,
    *,
    suspected_duplicate_of: str,
    reason: str,
    flagged_by: str,
    source_skill: str,
    score=None,
) -> dict:
    """THE flag-tier fallback writer (AUTOAPPLY §4c, review F-1/F-3/F-6) —
    the additive MIRROR of `clear_review_flags`.

    WHY IT EXISTS. The §4c auto-merge gate is evaluated at capture and
    APPLIED a fire later (the D1 split), so the decision can go stale in
    between: the survivor gets closed, the stamp ages past the window, or a
    human reverses the merge. Every one of those cases must land the pair
    back on the FLAG TIER — a visible question — never a silent skip and
    never a silent drop, because C4's whole guarantee is that a duplicate
    always becomes a question. The capture event is on disk and append-only,
    so `data.pending_review` cannot be edited onto it; this appends a
    `commitment_updated` carrying `data.review_flags_set: true` and the
    projector folds `pending_review` / `review_reason` /
    `suspected_duplicate_of` / `suspected_duplicate_score` onto the item's
    in-memory copy — exactly the shape `flag_suspected_duplicates` writes at
    capture, reached through an additive event instead of a rewrite.

    The flag is also self-fencing: `_is_pending_review` is a bar on BOTH
    sides of the auto-merge gate, so a flagged pair structurally cannot be
    auto-merged again while the flag stands. Clearing it is the user's call
    (`clear_review_flags`, the Keep-both verb).

    Same guard set as `clear_review_flags`: id normalization over legacy
    spellings, loud CommitmentIdError on no match, refuses a CLOSED item
    ({"status": "not_open"} — a closed item has no question left to ask),
    scan→append inside the writer lock (R1c). NOT idempotent by itself: the
    caller short-circuits on the PROJECTED `pending_review` before calling,
    which is the only reading that sees a previously folded flag.
    """
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"flag_review:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        data: dict = {
            "commitment_id": cid,
            "review_flags_set": True,
            "pending_review": True,
            "review_reason": (reason or "looks like a duplicate")[:200],
            "suspected_duplicate_of": str(suspected_duplicate_of),
            "flagged_by": flagged_by,
        }
        if score is not None:
            data["suspected_duplicate_score"] = score
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "flagged", "commitment_id": cid,
            "suspected_duplicate_of": str(suspected_duplicate_of), "event": ev}


# UNCONFIRM1 — the reason an un-confirmed item carries when neither the caller
# nor the capture event can say why it was ever a question. Honest about what
# it knows: the user reversed their own answer, so the row is a question again.
RESTORE_DEFAULT_REVIEW_REASON = "you un-confirmed this — it needs your call again"


def restore_review_flags(
    workspace_root,
    commitment_id,
    *,
    restored_by: str,
    source_skill: str,
    review_reason: Optional[str] = None,
    note: str = "un-confirmed at the user's request",
) -> dict:
    """THE un-confirm writer (UNCONFIRM1) — the additive mirror of
    `clear_review_flags` for a confirm the USER reversed.

    WHY IT EXISTS. `clear_review_flags` is what the needs-your-call queue's
    `confirm` writes, and until now the only additive writer that reversed
    that fold was `flag_duplicate_for_review` — which REQUIRES a
    `suspected_duplicate_of` and is named, documented and schema-described
    for duplicate PAIRS ("system-written, not user-driven",
    COMMITMENT_SCHEMA.md). Reversing a confirm through it meant passing an
    empty target: benign in the projection (the fold stamps the duplicate
    flag only `if entry.get("duplicate_of")`, and `""` is falsy) and
    permanently wrong on disk, where the event carries
    `suspected_duplicate_of: ""` written by a duplicate-named writer and
    nothing anywhere says a person un-confirmed anything. That residue is
    what this writer removes. `flag_duplicate_for_review` keeps the duplicate
    case and is unchanged.

    Appends ONE `commitment_updated` carrying the EXISTING fold key
    `data.review_flags_set: true` — so there is ZERO reader change: the
    projector sorts adjudications by append index (`cru_match` — latest
    wins), and a `review_flags_set` appended after a `review_flags_cleared`
    puts the item back in `load_needs_review` carrying its reason. It also
    carries `data.review_flags_restored: true`, which no reader consumes: it
    is provenance, so a history reader can tell an un-confirm from a
    duplicate flag without inferring it from an absent key. And it takes NO
    duplicate target from the caller — there is no such parameter, and
    refusing to accept one is the point of the writer.

    THE DUPLICATE LINK IS RESTORED, NOT DISCARDED (amendment 2026-08-03,
    review finding MF-3). The first draft omitted `suspected_duplicate_of`
    flatly, and that was too broad: `load_needs_review` includes items flagged
    as suspected duplicates AT CAPTURE, so this queue's `confirm` runs on
    them, and the confirm fold NULLS the field
    (`cru_match` — `patch["suspected_duplicate_of"] = None` on `clear_flags`)
    while the flagset branch only re-stamps it `if entry.get("duplicate_of")`.
    A flat omission therefore destroyed a real duplicate link permanently, and
    visibly: the confirm-flow row picks its verb set with
    `bool(suspected_duplicate_of)`, so the un-confirmed row rendered a context
    tag still saying "looks like a duplicate" with the Merge verb GONE. An
    undo must return the item to the state it was in before the gesture. So
    the writer re-carries `suspected_duplicate_of` AND
    `suspected_duplicate_score` FROM THE TARGET CAPTURE EVENT, read inside
    the lock — the same substrate-derived mechanism it uses for
    `review_reason`. When the capture carries no link, the key is OMITTED
    ENTIRELY: never `""`, never `None`, never any other falsy placeholder,
    because a falsy value is exactly the off-label residue this writer exists
    to remove and it reads as a duplicate pair that never existed.

    `review_reason` resolution: the caller's value when given; otherwise the
    reason off the TARGET CAPTURE EVENT already in hand inside the lock, so
    nothing has to be cached between the confirm and the undo and a stale
    cache cannot invent a reason; otherwise
    `RESTORE_DEFAULT_REVIEW_REASON`.

    Same guard set as `clear_review_flags` / `flag_duplicate_for_review`: id
    normalization over legacy spellings, loud CommitmentIdError on no match,
    refuses a CLOSED item ({"status": "not_open"} — the caller reopens
    first; see needs_review_queue.undo_done_items), scan→append inside the
    writer lock (R1c).
    """
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path,
                            holder=f"restore_review:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        reason = review_reason
        if reason is None or not str(reason).strip():
            # Substrate-derived: the capture's own reason, read inside the
            # lock off the event this call already resolved.
            reason = _commitment_field(target, "review_reason") or ""
        reason = str(reason).strip() or RESTORE_DEFAULT_REVIEW_REASON
        data: dict = {
            "commitment_id": cid,
            "review_flags_set": True,
            "review_flags_restored": True,
            "pending_review": True,
            "review_reason": reason[:200],
            "unconfirmed_by": restored_by,
            "note": (note or "")[:200],
        }
        # MF-3: restore the capture's OWN duplicate link, or write no key at
        # all. Substrate-derived and never caller-supplied; a falsy value is
        # never written, because the flagset fold re-stamps only a truthy one
        # and a falsy key on disk IS the residue this writer replaces.
        dup_of = _commitment_field(target, "suspected_duplicate_of")
        if isinstance(dup_of, str) and dup_of.strip():
            data["suspected_duplicate_of"] = dup_of.strip()
            dup_score = _commitment_field(target, "suspected_duplicate_score")
            if dup_score is not None:
                data["suspected_duplicate_score"] = dup_score
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "restored", "commitment_id": cid, "event": ev}


# ---------------------------------------------------------------------------
# THE OVERDUE ASK (SPEC OVERDUE1 DD-1) — asked once, then it rests
# ---------------------------------------------------------------------------
#
# M's ruling R-3, on an item that had rendered identically in the evening block
# every night for two weeks: "I would do it for 3-4 days." So after the
# threshold the block asks ONCE — done, new date, or drop — and then stops
# repeating the row until the question is answered.
#
# The mark that remembers the asking is modelled on `watch_gate.park_in_watch`,
# key for key: ONE additive `commitment_updated`, idempotent, id-validated, the
# capture never rewritten, the item never leaving the open set or changing
# status. Two properties are load-bearing and neither is decoration:
#
#   * IT IS NOT MOVEMENT. `commitment_activity._is_bookkeeping_update` excludes
#     it, so asking about a quiet item does not reset the 21-day clock that
#     measures how quiet it has been. Without that exclusion the fatigue rule
#     would launder every stale row into a fresh one on the night it noticed.
#
#   * IT CARRIES NO THREAD. Unlike `close_commitment` / `clear_review_flags`,
#     this writer does NOT stamp `primary_thread_id` from its target — exactly
#     as `park_in_watch` does not. A surface deriving thread activity with
#     `thread_activity.ALL_TYPES` counts every event that names a thread, so a
#     thread-stamped mark would make a silent thread look touched on the night
#     the system talked to itself about it.
#
# `due_at_ask` is what makes the mark answerable rather than permanent: it
# records WHICH deadline was asked about. Re-date the item and the mark no
# longer describes the item's due date, so it stops suppressing anything and
# the clock re-arms from the new date. That is the whole of "a new due date
# re-arms it", and it needs no second event to happen.

ASKED_SURFACE_DEFAULT = "end-of-day"


def asked_mark_of(commitment_event: dict):
    """The live overdue-ask mark on a PROJECTED commitment, or None.

    Reads the read-side fold `cru_match.load_open_commitments` stamps
    (`data.asked`), never the raw event stream — same posture as every other
    projection read in this module."""
    d = (commitment_event or {}).get("data")
    if not isinstance(d, dict):
        return None
    asked = d.get("asked")
    return asked if isinstance(asked, dict) else None


def asked_commitment_marks(workspace_root, events_path=None) -> dict:
    """{commitment id: the live `asked` mark} across the open set.

    The idempotency source for `mark_asked`, mirroring
    `watch_gate.watched_commitment_ids`. Defensive in the same direction:
    any failure yields an EMPTY map, which fails toward asking a second time
    rather than silently suppressing a row nobody ever answered. A duplicate
    question is a redundancy; a row that rests without ever having been asked
    is a disappearance, and those are not the same mistake.
    """
    try:
        from pathlib import Path as _P
        path = events_path or str(_P(workspace_root) / "_hq" / "data" / "events.jsonl")
        rows = load_open_commitments(path, workspace_root=str(workspace_root))
        out = {}
        for ev in rows:
            mark = asked_mark_of(ev)
            if mark is not None:
                out[_commitment_id(ev)] = mark
        return out
    except Exception:  # noqa: BLE001
        return {}


def mark_asked(
    workspace_root,
    commitment_id,
    *,
    due_at_ask,
    source_skill: str,
    surface: str = ASKED_SURFACE_DEFAULT,
    now_iso: Optional[str] = None,
    note: str = "",
    force: bool = False,
    known_asked: Optional[dict] = None,
) -> dict:
    """Record that a surface has ASKED about an overdue item (OVERDUE1 DD-1).

    Appends ONE `commitment_updated` carrying
    `data = {commitment_id, asked_set: True, asked: {surface, asked_at,
    due_at_ask}}`. Nothing else about the item changes: it stays `status:
    "open"`, stays in every count, stays on `my plate` and in the brief's
    needs-attention lane. Only the nightly slipped block reads the mark.

    IDEMPOTENT, and idempotent on the QUESTION rather than on the item: a live
    mark for the SAME `due_at_ask` is a no-op (`{"status": "already_asked"}`)
    and appends nothing, because asking twice about one deadline is one
    question. A mark whose `due_at_ask` differs from the one being written is
    stale — the user re-dated the item — so this writes a fresh mark and the
    fatigue clock re-arms. `force=True` re-asks deliberately; `known_asked`
    lets a batch caller pass the map it already projected instead of
    re-projecting per row.

    REFUSES AN EMPTY ID and refuses a CLOSED item, the two floors every
    id-bearing writer in this module holds. A mark on nothing is a permanent
    line in an append-only log that no projection can ever attach to anything
    (the `park_in_watch` empty-id incident), and a mark on a closed item is a
    question about work that is already finished. It also REFUSES AN EMPTY
    `due_at_ask` unless `force=True` — see the guard's own comment: a mark
    with nothing to go stale against rests its row forever.

    The idempotency projection runs OUTSIDE the writer lock; the reasoning,
    and the TOCTOU it accepts in exchange, are in the comment above the read.

    Returns {"status": "asked"|"already_asked"|"not_open", "commitment_id": …,
             "event": {...}} — `event` only on an actual write.
    """
    cid_raw = str(commitment_id or "").strip()
    if not cid_raw:
        raise CommitmentIdError(
            "mark_asked got an empty commitment id — an overdue ask has to be "
            "about something. The caller's row arrived with no id at the top "
            "level (a rendered pack row keeps its id under `commitment_id`).")
    due_key = str(due_at_ask or "").strip()
    if not due_key and not force:
        # REVIEW OVERDUE1 F-7. `due_at_ask` is what lets a mark go STALE: the
        # row's due date moves, the comparison stops matching, the clock
        # re-arms. An empty one can never stop matching an undated row, so the
        # row would rest forever with `clear_asked` as its only way out. The
        # shipped path cannot reach this (an undated row has no days-overdue
        # and is never asked), which is exactly why a second caller could.
        raise ValueError(
            "mark_asked needs the due date the question was about — a mark "
            "with no `due_at_ask` can never go stale, so the item would rest "
            "until something explicitly un-asks it. Pass the row's effective "
            "due, or force=True if a permanent mark is genuinely intended.")
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    # THE PROJECTION HAPPENS OUTSIDE THE LOCK (REVIEW OVERDUE1 F-5). No other
    # writer in this module reads a whole workspace projection while holding
    # the writer lock — they scan an index and append — and this repo has
    # already lost five mutation suites to writer-lock starvation at exactly
    # the 900s cap. A nightly writer that holds the lock across a
    # workspace-sized read is how that comes back. The cost is the same TOCTOU
    # every other member of this family accepts (`park_in_watch` projects
    # entirely outside any lock): a mark landing between this read and the
    # append yields one duplicate `asked_set`, which the fold resolves
    # latest-wins and which costs nothing but a line of history. Batch callers
    # pass `known_asked` and skip this read entirely.
    live = None
    if not force:
        live = (known_asked if known_asked is not None
                else asked_commitment_marks(workspace_root, events_path))
    with events_writer_lock(events_path, holder=f"mark_asked:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(cid_raw, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        if live is not None:
            # Keyed on the CANONICAL id, which is what the projection uses —
            # so a caller arriving with a legacy spelling still matches its
            # own prior mark.
            prior = live.get(cid)
            if isinstance(prior, dict) and str(
                    prior.get("due_at_ask") or "").strip() == due_key:
                return {"status": "already_asked", "commitment_id": cid}
        data: dict = {
            "commitment_id": cid,
            "asked_set": True,
            "asked": {
                "surface": surface,
                "asked_at": now_iso or _now_iso(),
                # The deadline THIS question was about. Empty string rather
                # than absent for an undated item, so the comparison above has
                # one shape to reason about.
                "due_at_ask": due_key,
            },
        }
        if note:
            data["note"] = note[:200]
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        # NO `primary_thread_id` — see the section note above.
        ev = {
            "type": "commitment_updated",
            "source_skill": source_skill,
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "asked", "commitment_id": cid, "event": ev}


def clear_asked(workspace_root, commitment_id, *, source_skill: str,
                note: str = "") -> dict:
    """Drop the overdue-ask mark WITHOUT resolving the item — the mirror of
    `mark_asked` and the twin of `watch_gate.clear_watch`.

    One `commitment_updated` carrying `data.asked_cleared: true`; the item
    stays exactly as open as it was and returns to the nightly block on the
    next fire. Ordinary answers do not need this: a `push to [date]`, a
    re-wording, a re-owner or a close all clear the mark through the read-side
    fold with no event of their own (DD-2). This exists for the case with no
    such write behind it — an operator or a repair pass un-asking a question.
    """
    cid = str(commitment_id or "").strip()
    if not cid:
        raise CommitmentIdError(
            "clear_asked got an empty commitment id — there is nothing to "
            "un-ask.")
    from pathlib import Path as _Path
    from event_gate import append_event
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    data = {"commitment_id": cid, "asked_cleared": True}
    if note:
        data["note"] = note[:200]
    ev = {"type": "commitment_updated", "source_skill": source_skill,
          "data": data}
    append_event(events_path, [ev], holder=source_skill)
    return {"status": "cleared", "commitment_id": cid, "event": ev}


def mark_partial_received(
    workspace_root,
    commitment_id,
    *,
    received_by: str,
    source_skill: str,
    counterparty_id: Optional[str] = None,
    counterparty_name: Optional[str] = None,
    evidence: str = "",
    source_ref=None,
) -> dict:
    """THE per-person receipt writer (v4.6.0 MC1). A multi-counterparty
    commitment ("send the deck to the board") is fulfilled one counterparty
    at a time; this records that ONE counterparty delivered WITHOUT closing
    the item. Appends a `commitment_partial_received` carrying
    `data.received_counterparty_id` (or free-text `received_counterparty_name`
    when the person has no record); the projector accumulates
    `data.received_from` / `data.received_from_names` and stamps
    `data.all_counterparties_received` when the whole roster is in — the
    PROPOSE-closure signal (this writer NEVER closes; the user closes when
    ready).

    Returns {"status": "received", "commitment_id": <canonical>,
             "propose_closure": bool, "outstanding": [{"id","name"}, ...],
             "event": {...}} — `propose_closure` is True iff this receipt
    completed the roster (surfaces render "everyone's received — close it?").
    A CLOSED item returns {"status": "not_open", ...}; an already-recorded
    receipt for the same counterparty is harmless (the loader unions), so no
    idempotency short-circuit is needed.

    Guards: at least one of counterparty_id / counterparty_name required
    (WHICH recipient delivered?), id normalization over legacy spellings,
    loud CommitmentIdError on no match, scan→append inside the writer lock
    (R1c). No pending_review floor — a receipt is informational, not a
    closure; it never removes the item from the open set.

    PROV1 — a receipt ASSERTS AN EXTERNAL FACT ("they delivered"), which is
    exactly the update class §3.1 puts under the pointer contract even though
    the event never closes anything: it is the evidence a later close will
    stand on (`all_counterparties_received` is the PROPOSE-closure signal), so
    a receipt nobody can trace is a close nobody can trace one hop later.
    Same rule as the closers: absent → `provenance_missing: true`, malformed →
    SourceRefError before the lock.
    """
    if not (counterparty_id or counterparty_name):
        raise ValueError(
            "mark_partial_received needs a counterparty_id or "
            "counterparty_name — a receipt records WHICH recipient of a "
            "multi-counterparty commitment delivered"
        )
    pointer_fields = _close_pointer_fields(source_ref)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"mark_received:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if _currently_closed(index, cid, target.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        data: dict = {
            "commitment_id": cid,
            "received_by": received_by,
        }
        if counterparty_id:
            data["received_counterparty_id"] = counterparty_id
        if counterparty_name and not counterparty_id:
            data["received_counterparty_name"] = counterparty_name
        if isinstance(target.get("seq"), int):
            data["commitment_seq"] = target["seq"]
        if evidence:
            data["evidence"] = clip(evidence)
        data.update(pointer_fields)
        ev = {
            "type": "commitment_partial_received",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)

    # Recompute the roster state from the fresh projection (append invalidated
    # the loader cache) so the caller can PROPOSE closure the moment the last
    # counterparty is in — never auto-closing here.
    from commitment_parties import (
        all_counterparties_received as _all_rcv,
        outstanding_counterparties as _outstanding,
    )
    projected = None
    for c in load_open_commitments(events_path):
        if _commitment_id(c) == cid:
            projected = c
            break
    # F-28: pass the workspace so the roster reader can collapse one person
    # written as an id AND that person's name into ONE counterparty — otherwise
    # the last real receipt never proposes closure and the phantom leg is
    # reported as still outstanding to the caller that renders the chase.
    propose_closure = bool(projected is not None
                           and _all_rcv(projected, workspace_root=workspace_root))
    outstanding = (_outstanding(projected, workspace_root=workspace_root)
                   if projected is not None else [])
    return {
        "status": "received",
        "commitment_id": cid,
        "propose_closure": propose_closure,
        "outstanding": outstanding,
        "event": ev,
    }


def _mint_child_commitments(
    index: dict,
    parent: dict,
    children: list[dict],
    *,
    source_skill: str,
    provenance_fields: dict,
) -> tuple[list[dict], list[str]]:
    """The shared child-minting loop (SUB1 § 3): given an open parent and a
    list of child dicts, mint Stage-D-complete `commitment` events — fresh
    cmt_<ulid> ids, explicit kind, owner/counterparty/source_ref/
    primary_thread_id inherited from the parent unless the child overrides
    them — with `provenance_fields` stamped on every child right after
    `status` (split passes split_from/source_event_seq; add_subitems passes
    parent_id/parent_seq). Returns (child_events, child_ids); the caller
    appends them (children FIRST — crash-safe ordering) inside its own
    writer-lock span. Factored out of split_commitment byte-identically."""
    from event_gate import new_commitment_id
    pdata = parent.get("data") or {}
    parent_kind = effective_kind(index, parent)
    parent_owner = _commitment_field(parent, "owner_id")
    parent_cp = _commitment_field(parent, "counterparty_id")
    parent_ref = pdata.get("source_ref") or parent.get("source_ref")

    child_events: list[dict] = []
    child_ids: list[str] = []
    for ch in children:
        child_id = new_commitment_id()
        child_ids.append(child_id)
        cdata: dict = {
            "id": child_id,
            "title": ch["title"].strip()[:300],
            "kind": ch.get("kind") or parent_kind,
            "status": "open",
        }
        cdata.update(provenance_fields)
        due = ch.get("due")
        if due:
            cdata["due"] = due
        owner = ch.get("owner_id") or parent_owner
        if owner:
            cdata["owner_id"] = owner
        cp = ch.get("counterparty_id") or parent_cp
        if cp:
            cdata["counterparty_id"] = cp
        cp_name = ch.get("counterparty_name") or pdata.get("counterparty_name")
        if cp_name:
            cdata["counterparty_name"] = cp_name
        if isinstance(parent_ref, str) and parent_ref.strip():
            cdata["source_ref"] = parent_ref
        # night 11b trial merge: the lineage stamp the capture chokepoint
        # reads (`source_ref_index.LINEAGE_FIELDS`) - without it a child
        # that inherits a processed meeting's source_ref is refused as a
        # re-run and the split closes the parent with no parts on disk.
        cdata["split_from"] = pdata.get("id") or parent.get("id")
        child_events.append({
            "type": "commitment",
            "source_skill": source_skill,
            "primary_thread_id": parent.get("primary_thread_id") or "",
            "data": cdata,
        })
    return child_events, child_ids


def split_commitment(
    workspace_root,
    commitment_id,
    children,
    *,
    split_by: str,
    source_skill: str,
    user_confirmed: bool = False,
    source_ref=None,
) -> dict:
    """THE split writer (v4.6.0 S4 — M decision 2026-07-09: extraction
    pre-split stays the doctrine; this is the MANUAL correction path for the
    capture that landed as one atomic item but is really N).

    "split that into A / B / C" takes one open commitment → N new commitment
    events, each Stage-D complete (minted cmt_<ulid> id, explicit kind,
    inherited owner/counterparty/source_ref unless the child overrides them,
    `data.source_event_seq` → the original + `data.split_from` provenance),
    then closes the original via `commitment_superseded` with
    `data.split_into` listing the child ids and evidence "split into …".

    Ordering is crash-safe: children land FIRST, the closer second — a
    failure between the two leaves the parent open next to its children
    (recoverable with a merge/close), never a closed parent with no
    children. The whole sequence runs inside the writer lock (R1c). The
    capture-time dedup hook never flags a child against the commitment it
    names as its source (split provenance guard in commitment_dedup).

    Guards mirror supersede_commitment: id normalization, loud
    CommitmentIdError, idempotent when the original is already closed
    ({"status": "already_resolved"}), pending_review floor (splitting
    adjudicates the item — an explicit user action is required for flagged
    items), >= 2 children each with a non-empty title.

    `children`: list of dicts — {"title" (required), "due"?, "owner_id"?,
    "counterparty_id"?, "counterparty_name"?, "kind"?}. Missing kind/owner/
    counterparty inherit the parent's effective values.

    PROV1 — the split CLOSER is a `commitment_superseded`, so it carries the
    close-family pointer contract: `source_ref` names what justified the split
    (the session/receipt of the verb that asked for it), and nothing passed
    lands `provenance_missing: true`. This is a distinct fact from the
    CHILDREN's inherited capture `source_ref`, which keeps pointing at the
    artifact the original promise was captured from.
    """
    children = list(children or [])
    if len(children) < 2:
        raise ValueError(
            "split_commitment needs at least 2 children — splitting into one "
            "item is a wording fix (edit_commitment_wording), not a split"
        )
    for i, ch in enumerate(children):
        if not isinstance(ch, dict) or not (ch.get("title") or "").strip():
            raise ValueError(f"split child {i} has no title — every child "
                             "must be a Stage-D-complete commitment")
    pointer_fields = _close_pointer_fields(source_ref)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"split_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        parent = index["by_id"][cid]
        if _currently_closed(index, cid, parent.get("seq")):
            return {"status": "already_resolved", "commitment_id": cid}
        if _projected_pending_review(index, _commitment_id(parent), parent) and not user_confirmed:
            raise PendingReviewError(
                f"commitment {cid!r} is pending_review — a split adjudicates "
                "the item, so it may only happen on an explicit user action "
                "(pass user_confirmed=True from the split verb / chat phrase)."
            )
        # SUB1 D4 — a decomposed item being "really N unrelated peers" is
        # incoherent: the user already said the parts belong to ONE
        # deliverable. Refuse; the fix is closing/dropping the children first,
        # or `add subitems` for more decomposition.
        live_kids = _live_children(index, cid)
        if live_kids:
            raise ValueError(
                f"commitment {cid!r} has {len(live_kids)} open sub-item(s) — "
                "a split closes the parent, but sub-items say the parts "
                "belong to ONE deliverable. Close or drop the sub-items "
                "first, or use `add subitems` to decompose further."
            )

        from event_gate import append_event
        provenance: dict = {"split_from": cid}
        if isinstance(parent.get("seq"), int):
            provenance["source_event_seq"] = parent["seq"]
        child_events, child_ids = _mint_child_commitments(
            index, parent, children,
            source_skill=source_skill, provenance_fields=provenance,
        )
        # Children FIRST (crash-safe: a parent is never closed without its
        # parts on disk), then the split closer referencing the child ids.
        _written = append_event(events_path, child_events, holder=source_skill)
        _n_written = (len(_written) if isinstance(_written, list)
                      else len(child_events))
        if _n_written < len(child_events):
            # night 11b trial merge (merged-tree review): the chokepoint
            # refused some children - the parent is NOT closed over parts
            # that never landed. Say so; nothing else is written.
            return {
                "ok": False,
                "commitment_id": cid,
                "children": [],
                "n_written": _n_written,
                "n_refused": len(child_events) - _n_written,
                "receipt_line": ("Couldn't split that - some of the new items were "
                                 "refused as already on your plate, so the original "
                                 "stays as it was."),
            }

        closer_data: dict = {
            "commitment_id": cid,
            "superseded_by": child_ids[0],
            "split_into": child_ids,
            "resolved_by": split_by,
            "resolution": "superseded",
            "evidence": f"split into {len(child_ids)} items: "
                        f"{', '.join(child_ids)}"[:200],
        }
        if isinstance(parent.get("seq"), int):
            closer_data["commitment_seq"] = parent["seq"]
        closer_data.update(pointer_fields)
        closer = {
            "type": "commitment_superseded",
            "source_skill": source_skill,
            "primary_thread_id": parent.get("primary_thread_id") or "",
            "data": closer_data,
        }
        append_event(events_path, [closer], holder=source_skill)
    return {
        "status": "split",
        "commitment_id": cid,
        "children": child_ids,
        "event": closer,
    }


# SUB1 D-8 (M ruling 2026-07-16): hard cap on open children per parent — a
# 13-step item is a project, not a commitment; the cap also bounds the
# family-atomic widget page. Loud writer error above it, never a silent trim.
MAX_SUBITEMS_PER_PARENT = 12


def add_subitems(
    workspace_root,
    commitment_id,
    children,
    *,
    added_by: str,
    source_skill: str,
    user_confirmed: bool = False,
) -> dict:
    """THE sub-item writer (SUB1 — M ruling 2026-07-16, all 8 recommendations).

    Decomposition with the parent's SURVIVAL: "break that into A / B / C"
    takes one OPEN commitment → N new child `commitment` events, each
    Stage-D complete (minted cmt_<ulid> id, explicit kind, inherited owner/
    counterparty/source_ref unless the child overrides them) and carrying
    `data.parent_id` (the parent's canonical id VERBATIM) + `data.parent_seq`
    (F3-style seq alias). The parent stays open as the commitment of record —
    this is the sibling of split_commitment (extraction of peers with the
    parent's DEATH), sharing its child-minting loop but writing no closer.

    Children are real commitments: close/defer/drop/undo and the widget wire
    format work on them with zero special-casing. Creation is USER-INITIATED
    only — extraction/sweeps never mint hierarchies (the "extraction
    pre-splits into peers" doctrine, M 2026-07-09/16); no skill may call this
    from a scan path.

    Guards (SUB1 § 5): id normalization over legacy spellings, loud
    CommitmentIdError on no match, refuses a CLOSED parent ({"status":
    "not_open"} — decomposing a tombstone plans nothing), pending_review
    floor (decomposing IS adjudicating the item — requires
    user_confirmed=True from an explicit action, same as split), ONE level
    deep (a parent that is itself a live sub-item refuses — no grandchildren
    in v1), ≥ 1 titled child (unlike split's ≥ 2: one named step is a
    legitimate decomposition), and the D-8 cap — at most
    MAX_SUBITEMS_PER_PARENT (12) OPEN children after the add. Whole sequence
    inside the writer lock (R1c).

    `children`: list of dicts — {"title" (required), "due"?, "owner_id"?,
    "counterparty_id"?, "counterparty_name"?, "kind"?}. Same shape and
    input parsing as split_commitment's (`split into [items]`'s newline/
    semicolon/" / " rule, reused verbatim by the dispatch layer).
    """
    children = list(children or [])
    if len(children) < 1:
        raise ValueError(
            "add_subitems needs at least 1 child — an empty decomposition "
            "changes nothing"
        )
    for i, ch in enumerate(children):
        if not isinstance(ch, dict) or not (ch.get("title") or "").strip():
            raise ValueError(f"sub-item {i} has no title — every child "
                             "must be a Stage-D-complete commitment")
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"add_subitems:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        parent = index["by_id"][cid]
        if _currently_closed(index, cid, parent.get("seq")):
            return {"status": "not_open", "commitment_id": cid}
        if _projected_pending_review(index, _commitment_id(parent), parent) and not user_confirmed:
            raise PendingReviewError(
                f"commitment {cid!r} is pending_review — decomposing "
                "adjudicates the item, so it may only happen on an explicit "
                "user action (pass user_confirmed=True from the add-subitems "
                "verb / chat phrase)."
            )
        # One level deep (SUB1 § 3): no grandchildren in v1 — keeps every
        # fold O(1) and the family widget renderable. "Live" = the parent's
        # own parent_id resolves to a real commitment event (merge re-point
        # honored); a dangling link degrades to top-level, same as the loader.
        own_pid = (parent.get("data") or {}).get("parent_id")
        if isinstance(own_pid, str) and own_pid.strip():
            eff_pid = _resolve_survivor(index["superseded_onto"], own_pid.strip())
            if eff_pid in index["by_id"]:
                raise ValueError(
                    f"commitment {cid!r} is itself a sub-item of {eff_pid!r} "
                    "— sub-items nest one level deep (no grandchildren in "
                    "v1). Add the steps to the top-level parent instead."
                )
        existing_open = _live_children(index, cid)
        if len(existing_open) + len(children) > MAX_SUBITEMS_PER_PARENT:
            raise ValueError(
                f"commitment {cid!r} would carry "
                f"{len(existing_open) + len(children)} open sub-items "
                f"(cap: {MAX_SUBITEMS_PER_PARENT}, currently open: "
                f"{len(existing_open)}) — a {MAX_SUBITEMS_PER_PARENT + 1}+-"
                "step item is a project, not a commitment. Close finished "
                "steps first or track the plan outside the commitment."
            )

        from event_gate import append_event
        provenance: dict = {"parent_id": cid}
        if isinstance(parent.get("seq"), int):
            provenance["parent_seq"] = parent["seq"]
        child_events, child_ids = _mint_child_commitments(
            index, parent, children,
            source_skill=source_skill, provenance_fields=provenance,
        )
        # No closer — the parent STAYS OPEN (the whole point of SUB1).
        append_event(events_path, child_events, holder=source_skill)
    return {
        "status": "subitems_added",
        "commitment_id": cid,
        "children": child_ids,
        "added_by": added_by,
    }


def close_commitments(workspace_root, closures, *, source_skill: str) -> list[dict]:
    """Batch closure for callers that close several commitments in one run
    (reconcile-sent). Same contract as close_commitment per item; a
    CommitmentIdError, PendingReviewError, OpenSubitemsError, SourceRefError,
    or AmbiguousTargetError (CLOSEID2 — this batch shape has no per-row door
    to state, so a session-lane call refuses every row rather than the run)
    on one item is recorded as {"status": "error", ...} and does NOT abort the
    rest (a bad id — or a bad POINTER — in a batch of real closes must not lose
    the real closes; PROV1 refuses the one row, never the run).

    Each row may carry `source_ref` (PROV1): the pointer to the artifact that
    justified THAT row's close. A row without one falls to the module floor and
    is MINTED (PROVMINT1) — with ONE receipt minted for the whole batch, read
    from the clock once here, because a batch IS one gesture: N receipts a
    second apart would read as N separate acts and hand the coverage metric N
    distinct pointers for one decision. (The per-row pointer is still per-row:
    a row that carries its own artifact key wins over the batch receipt.)

    SUB1 D3 — this batch path NEVER cascades (no close_subitems passthrough,
    deliberately): programmatic closers propose, they don't cascade. The
    matchers already downgrade a parent-with-open-children auto_resolve to
    pending_review (cru_match.parent_blocks_auto_resolve); an
    OpenSubitemsError here is the loud defensive floor, not the design path.
    """
    results: list[dict] = []
    # PROVMINT1 — the batch's own instant, read ONCE. See the docstring: one
    # gesture, one receipt.
    batch_mint_iso = _now_iso()
    for c in closures or []:
        try:
            results.append(close_commitment(
                workspace_root,
                c.get("commitment_id"),
                resolved_by=c.get("resolved_by") or "",
                evidence=c.get("evidence") or "",
                source_skill=source_skill,
                resolution=c.get("resolution") or "done",
                primary_thread_id=c.get("primary_thread_id"),
                user_confirmed=bool(c.get("user_confirmed")),
                extra_data=c.get("extra_data"),
                # PROV1 — per-row pointer. A batch is N independent closes and
                # each cites its OWN message; one pointer for the batch would
                # be a plausible-looking lie on N-1 of them.
                source_ref=c.get("source_ref"),
                mint_now_iso=batch_mint_iso,
                # cr1#1308: ATTRIB2's per-row actor. Dropping it here let a
                # machine batch that carries the permission flag and a person
                # id be stamped as the person's act (the review-expiry drain,
                # the sweep's auto tier). Absent, None keeps the writer's own
                # fallback, so a row without one writes what it wrote before.
                actor=c.get("actor"),
            ))
        except (CommitmentIdError, PendingReviewError, OpenSubitemsError,
                SourceRefError, AmbiguousTargetError) as e:
            sys.stderr.write(
                f"[close_commitments] {type(e).__name__} for "
                f"{c.get('commitment_id')!r}: {e}\n"
            )
            results.append({
                "status": "error",
                "commitment_id": c.get("commitment_id"),
                "error": type(e).__name__,
                "detail": str(e),
            })
    return results


def close_commitments_one_write(workspace_root, closures, *, source_skill: str) -> list[dict]:
    """N closes through THE closure path, in ONE locked write (cr1#1608).

    The Hub's Apply closed 18 items as 18 single closes: 18 lock spans, each
    reading the whole log twice (the index here and the gate's own read), so
    one press of Apply on a long book took over a minute. This takes the lock
    once, reads the index once, asks `_close_plan` (the one function that
    decides every close, single or batched) for each row in the order given,
    folds each row's closers into the index before the next row is decided,
    and appends every closer in one append. The rows written are the rows N
    single `close_commitment` calls in the same order write: the same
    decisions (a second close of an item answers `already_resolved`, a
    cascade's children land before their parent), the same events, the same
    order; only the number of appends differs.

    Each closure is a dict of `close_commitment`'s keywords plus
    `commitment_id`. A row that refuses answers `{"status": "error",
    "commitment_id", "error": <the exception's class name>, "detail",
    "exception": <the exception>}` and writes nothing; the other rows still
    land. Answers one result per closure, in order, each shaped as
    `close_commitment` answers (`event` is the row as stamped, `seq`
    included). Nothing is written when every row refuses or is already
    closed."""
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    rows = [c for c in (closures or []) if isinstance(c, dict)]
    results: list[dict] = []
    if not rows:
        return results
    # PROV1 before the lock, per row; PROVMINT1: one gesture, one receipt.
    batch_mint_iso = _now_iso()
    pointers: list = []
    for c in rows:
        try:
            pointers.append(_close_pointer_fields(c.get("source_ref"), c.get("extra_data"),
                                                  mint_for=source_skill, now_iso=batch_mint_iso))
        except Exception as e:  # noqa: BLE001 - this row refuses; the others still land
            pointers.append(e)
    planned: list = []  # (result index, [events]) for the rows that close
    with events_writer_lock(events_path, holder=f"close_commitments_one_write:{source_skill}"):
        index = _scan_commitment_index(events_path)
        at = int(index.get("n_events") or 0)
        for c, pf in zip(rows, pointers):
            cid_in = c.get("commitment_id")
            if isinstance(pf, Exception):
                results.append({"status": "error", "commitment_id": cid_in,
                                "error": type(pf).__name__, "detail": str(pf), "exception": pf})
                continue
            try:
                plan = _close_plan(
                    index, cid_in, resolved_by=c.get("resolved_by") or "",
                    evidence=c.get("evidence") or "", source_skill=source_skill,
                    resolution=c.get("resolution") or "done",
                    primary_thread_id=c.get("primary_thread_id"),
                    user_confirmed=bool(c.get("user_confirmed")),
                    confirmed_by=c.get("confirmed_by"), extra_data=c.get("extra_data"),
                    close_subitems=bool(c.get("close_subitems")),
                    resolved_by_match=c.get("resolved_by_match"),
                    title_candidates=c.get("title_candidates"),
                    title_query=c.get("title_query"), pointer_fields=pf,
                    actor=c.get("actor"), source_ref=c.get("source_ref"))
            except Exception as e:  # noqa: BLE001 - decided before any write: this row refuses
                results.append({"status": "error", "commitment_id": cid_in,
                                "error": type(e).__name__, "detail": str(e), "exception": e})
                continue
            if plan["status"] != "closed":
                results.append(plan)
                continue
            evs = list(plan["children"]) + [plan["event"]]
            for ev in evs:
                # the next row is decided against the book as this one leaves it
                index["closure"].fold(at, ev)
                at += 1
            res = {"status": "closed", "commitment_id": plan["commitment_id"], "event": plan["event"]}
            if plan["closed_subitems"]:
                res["closed_subitems"] = plan["closed_subitems"]
            planned.append((len(results), evs))
            results.append(res)
        if planned:
            from event_gate import append_event
            stamped = append_event(events_path, [ev for _i, evs in planned for ev in evs],
                                   holder=source_skill)
            k = 0
            for i, evs in planned:
                k += len(evs)
                if isinstance(stamped, list) and len(stamped) >= k:
                    results[i]["event"] = stamped[k - 1]
    return results


# -----------------------------------------------------------------------------
# Kind policy layer (Phase 2 Stage D — S4 undo, S5 task aging + promote)
# -----------------------------------------------------------------------------

TASK_STALE_DAYS = 30


def reopen_commitment(
    workspace_root,
    commitment_id,
    *,
    reopened_by: str,
    reason: str,
    source_skill: str,
    source_ref=None,
    mint_now_iso=None,
    actor=None,
    user_confirmed: bool = False,
    extra_data: Optional[dict] = None,
) -> dict:
    """S4 undo: reopen a closed commitment ADDITIVELY — append a
    `commitment_reopened` event; the tombstone stays in history and the
    projector honors whichever came last. Same id normalization + loud
    no-match as close_commitment, and the same scan->append lock span
    (v4.5.2 R1c). A later re-close works normally.

    PROVMINT1 §0-2 — `source_ref` / `mint_now_iso`. A reopen REVERSES a close
    that carries a pointer, so the reversal owed one too and had no parameter
    to take it. Caller ref wins (an undo fired from a surface with a receipt
    should pass that receipt); nothing supplied mints
    `session:<source_skill>:<now>` with `ref_grain: "surface_minted"`.

    ATTRIB2 (2026-09-07) — `actor`. WHO reopened this. A reversal a fire or a
    chat performs on its OWN judgment is the MACHINE'S act and is stamped with
    the rail's own name, never the customer's person id: pass
    `actor=event_types.MACHINE` when the product decided, and the writer does
    it for you whenever `source_skill` is a background source
    (`event_types.is_machine_source`). Omitted, `actor` falls back to
    `reopened_by`, so every call site that was already right stays
    byte-identical. The resolved kind is stamped on `data.actor_kind` so no
    surface has to infer it. THE REGRESSION: the maintenance fire reopened two
    sent-mail closes it judged wrong (seqs 15503/15505, `source_skill:
    "reconcile-sent"`) and both went down as `reopened_by: "person_001"`; the
    morning brief then told M he had reversed them.

    `user_confirmed=True` — THE CUSTOMER'S ESCAPE (fix round 1, reviewer
    F-1/F-2). This writer REWRITES `reopened_by`, so without an escape a
    person's own reopen typed on a surface that also runs unattended work
    (`cleanup`, `session-sweep`, `meeting-notes`) would lose their id
    entirely rather than only be mislabelled. Pass it whenever a human just
    made the gesture; it is the same "explicit user action" flag
    `close_commitment` has always honoured, and it is honoured here only when
    `reopened_by` is a real person id.

    SUB1 D3 — reopening a cascade-closed PARENT reopens the PARENT ONLY;
    each child has its own tombstone and is reopened individually. The
    triage batch-undo already caches every closed id in the batch (the
    cascade's `closed_subitems` return joins that cache), so an undone
    cascade round-trips with zero new undo code.
    """
    pointer_fields = _close_pointer_fields(source_ref, mint_for=source_skill,
                                           now_iso=mint_now_iso)
    # ATTRIB2 — the writer-side fence. A fire cannot write `person_001`.
    from event_types import ACTOR_KIND_KEY as _AKK
    from event_types import resolve_actor as _resolve_actor
    reopened_by, _actor_kind = _resolve_actor(
        reopened_by if actor is None else actor, source_skill=source_skill,
        user_confirmed=user_confirmed)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"reopen_commitment:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if not _currently_closed(index, cid, target.get("seq")):
            return {"status": "already_open", "commitment_id": cid}
        ev = {
            "type": "commitment_reopened",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": {
                # EXIT1 FIX ROUND 2 (review R-4) — `extra_data` FIRST, so a
                # caller can carry its change class, its batch id and what it
                # is reversing, and can never overwrite the four fields that
                # make this a reopen.
                **(extra_data or {}),
                "commitment_id": cid,
                "reopened_by": reopened_by,
                _AKK: _actor_kind,
                "reason": (reason or "")[:200],
                **pointer_fields,
            },
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "reopened", "commitment_id": cid, "event": ev}


def reopen_commitments_one_write(
    workspace_root,
    commitment_ids,
    *,
    reopened_by: str,
    reason: str,
    source_skill: str,
    user_confirmed: bool = False,
    extra_data: Optional[dict] = None,
) -> list:
    """N reopens in ONE locked write (cr1#1706, the reopen twin of cr1#1608's
    `close_commitments_one_write`).

    The "Still yours?" review's Undo of a 200-item project press reopened
    one item per lock span, each reading the whole log, and took over a
    minute on a long book. This takes the lock once, reads the index once and
    decides each id in the order given exactly as `reopen_commitment` decides
    one: an unknown id answers `{"status": "error", "error":
    "CommitmentIdError"}`, an item that is not closed (or was already reopened
    earlier in this same call) answers `already_open`, and every other id gets
    the one `commitment_reopened` row `reopen_commitment` would write, with
    the same fields, actor stamp and pointer. Every row lands in one append.
    Answers one result per id, in order, shaped as `reopen_commitment`
    answers. Nothing is written when no id reopens.

    What it does NOT take that `reopen_commitment` does: `source_ref` and
    `mint_now_iso` (every row gets the pointer minted for `source_skill` now,
    as `reopen_commitment` mints one when none is passed) and `actor` (the
    actor is `reopened_by`, stamped by `resolve_actor` exactly as there). A
    caller that needs any of those per row uses `reopen_commitment`."""
    pointer_fields = _close_pointer_fields(None, mint_for=source_skill, now_iso=None)
    from event_types import ACTOR_KIND_KEY as _AKK
    from event_types import resolve_actor as _resolve_actor
    who, _actor_kind = _resolve_actor(reopened_by, source_skill=source_skill, user_confirmed=user_confirmed)
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    out: list = []
    evs: list = []
    with events_writer_lock(events_path, holder=f"reopen_commitments:{source_skill}"):
        index = _scan_commitment_index(events_path)
        done: set = set()
        for raw in commitment_ids or []:
            try:
                cid = normalize_commitment_id(raw, index)
            except CommitmentIdError as exc:
                out.append({"status": "error", "commitment_id": str(raw), "error": "CommitmentIdError",
                            "detail": str(exc)[:200]})
                continue
            target = index["by_id"][cid]
            if cid in done or not _currently_closed(index, cid, target.get("seq")):
                out.append({"status": "already_open", "commitment_id": cid})
                continue
            done.add(cid)
            ev = {
                "type": "commitment_reopened",
                "source_skill": source_skill,
                "primary_thread_id": target.get("primary_thread_id") or "",
                "data": {
                    **(extra_data or {}),
                    "commitment_id": cid,
                    "reopened_by": who,
                    _AKK: _actor_kind,
                    "reason": (reason or "")[:200],
                    **pointer_fields,
                },
            }
            evs.append(ev)
            out.append({"status": "reopened", "commitment_id": cid, "event": ev})
        if evs:
            from event_gate import append_event
            landed = append_event(events_path, evs, holder=source_skill)
            # the rows as stamped (`seq` included), in the order given
            if isinstance(landed, list) and len(landed) == len(evs):
                it = iter(landed)
                for row in out:
                    if row.get("status") == "reopened":
                        row["event"] = next(it)
    return out


def promote_task_to_commitment(
    workspace_root,
    commitment_id,
    *,
    source_skill: str,
    reason: str = "counterparty appeared — promoted from task",
    new_kind: str = "promise",
) -> dict:
    """S5 one-tap promote: a task gains a counterparty → it becomes a real
    commitment. The flip is a LABEL CHANGE via an additive
    `commitment_reclassified` marker — never delete/recreate (ratified
    condition, §3.1). The projector applies the override read-side; the next
    CRU pass sees it as eligible.
    """
    if new_kind not in KIND_VALUES_SAFE:
        raise ValueError(f"invalid new_kind {new_kind!r} (allowed: {sorted(KIND_VALUES_SAFE)})")
    from pathlib import Path as _Path
    from atomic_write import events_write_section as events_writer_lock  # LEASE3: flock, then lease
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"promote_task:{source_skill}"):
        index = _scan_commitment_index(events_path)
        cid = normalize_commitment_id(commitment_id, index)
        target = index["by_id"][cid]
        if effective_kind(index, target) == new_kind:
            return {"status": "already_" + new_kind, "commitment_id": cid}
        data = {
            "target_id": cid,
            "new_kind": new_kind,
            "reason": (reason or "")[:200],
        }
        if isinstance(target.get("seq"), int):
            data["target_seq"] = target["seq"]
        ev = {
            "type": "commitment_reclassified",
            "source_skill": source_skill,
            "primary_thread_id": target.get("primary_thread_id") or "",
            "data": data,
        }
        from event_gate import append_event
        append_event(events_path, [ev], holder=source_skill)
    return {"status": "reclassified", "commitment_id": cid, "event": ev}


def create_personal_task(workspace_root, *, title, owner_id, source_ref=None,
                         source_event_seq=None, source_skill="apply-choices",
                         now_iso=None, priority=None, source=None, due=None,
                         about_ref=None, primary_thread_id=None) -> dict:
    """CTS1FIX 'Add to My Plate' — mint a fresh owner-me task commitment.
    `due` (an ISO day) dates the task; without it the task carries `no_due`
    (cr1#973: a discuss-later item that names a day still ahead keeps it).
    Writes a `commitment` event with kind=task, owner_id=<me>, status open, which
    surface_split's `personal` partition renders on My Plate. Provenance links back
    to the originating row. Atomic append via the event gate; no in-place mutation.
    Returns status "created" (in the apply-audit OK vocabulary — FS-18a: a missing
    status would audit this write as an error).

    PROVENANCE (FLOOR2 C2, intake BUG_2026-08-06_myplate-synthetic-granola-
    sourceref): this is a USER-INITIATED capture, and it says so in its own
    scheme. A caller's originating ref is kept when it is one — that is the
    provenance — but a synthetic `granola:<not-a-uuid>` ref is replaced by
    `user:my_plate` rather than written as if a connector had produced it. The
    live row `granola:past-meetings-2026-08-04` is what this closes: it made a
    hand-typed task look like a meeting capture to every reader that resolves
    the scheme, `account_scope_gate` included. `data.origin` is stamped for the
    same reason — the scope wall should read the discriminator, not sniff a
    prefix."""
    from pathlib import Path as _Path
    from capture_gate import gate_commitment_data, user_initiated_source_ref
    from event_gate import append_event
    # REVIEW TITLEMINT1 R-1 — the same non-empty-title refusal every OTHER
    # commitment writer already carries (`inbound_capture`, `sent_capture`,
    # `slack_capture`, `meeting_capture`, and `capture_gate`'s observed-item
    # promoter). This one never had it, and `gate_commitment_data` — the block
    # they all share — does not check the title, so this was the one door in
    # the tree through which a TITLELESS commitment could reach the substrate.
    # That shape is what makes TITLEMINT1's refuse-at-the-writer posture
    # dangerous rather than merely strict: the non-title close bases
    # (`REPLY_BASIS`, `DELIVERY_BASIS`) grade a titleless item into the
    # `pending_review` band at score 0.0 by design, and the reconcile rails
    # then hand that empty title to `build_pending_review_event`, which now
    # raises — uncaught, inside a nightly loop. Refusing at capture is what
    # keeps that population empty (measured: 0 titleless of 842 commitments).
    title = (title or "").strip()
    if not title:
        raise ValueError("a My Plate task needs a non-empty title")
    data = {
        "title": title,
        "kind": "task",
        "owner_id": owner_id,
        "status": "open",
        "no_due": True,
        "source": source or "my_plate_capture",
        "origin": "user_stated",
    }
    # cr1#662: the Command Room page's priority to-do (1 high, 2 medium,
    # 3 low); a plain My Plate task carries none.
    if priority is not None:
        data["priority"] = int(priority)
    if due:
        data.pop("no_due", None)
        data["due"] = str(due)[:10]
    data["source_ref"] = user_initiated_source_ref(source_ref)
    if source_event_seq is not None:
        data["source_event_seq"] = source_event_seq
    # cr1#1658: what the task was made from (a mail thread), for context only;
    # the provenance and the replay check stay on `source_ref`
    about = about_pointer(about_ref)
    if about:
        data["about_ref"] = about
    gate_commitment_data(data, subject="add to my plate")
    ev = {"type": "commitment", "source_skill": source_skill,
          "person_ids": [owner_id] if owner_id else [], "data": data}
    # cr1#1658 change 6: a task added on a project's drawer is on that project
    if primary_thread_id:
        ev["primary_thread_id"] = str(primary_thread_id)
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    written = append_event(events_path, [ev], holder=source_skill)
    # cr1#1875: what the book actually wrote (the door may fold a repeat into
    # the held tier, or drop it), so a caller answers from that, not from `ev`
    return {"ok": True, "status": "created", "commitment": ev,
            "written": [w for w in (written or []) if isinstance(w, dict)]}


#: The provenance an owed-to-me item typed in the Waiting On chat carries
#: (WOADD1, cr1#520): the user scheme, like My Plate's, so no reader takes a
#: hand-typed line for a connector read. Each item's pointer is this prefix
#: plus its own id, because the append path refuses a capture whose
#: `(source_ref, title)` is already on disk (CAPTUREONCE1): one shared
#: pointer would silently drop the same thing owed by another person, or
#: owed again after the first was closed.
USER_SOURCE_REF_WAITING_ON = "user:waiting_on"


#: cr1#1658: the most characters `about_ref` keeps, and its one shape: a
#: scheme, a colon and an id, no spaces (a mail thread is `mail:thread:<id>`).
ABOUT_REF_CAP = 200
_ABOUT_RE = re.compile(r"[a-z][a-z0-9_]*:[A-Za-z0-9_.:=@+-]+")


def about_pointer(ref) -> Optional[str]:
    """`ref` as an `about_ref` (cr1#1658): what a hand-made item was made
    from, such as the mail thread a Hub To-do or Waiting on them came from.
    Context only: never a provenance, never a match key. None for anything
    that is not one pointer."""
    s = str(ref or "").strip()
    # review round 1 of #1699: letters, digits and a few marks only; never a
    # path part ("/", "..") a reader could take for a place on disk
    return s if len(s) <= ABOUT_REF_CAP and _ABOUT_RE.fullmatch(s) and ".." not in s else None


def create_owed_to_me_item(workspace_root, *, title, owner_id, user_id,
                           source_skill="commitments", about_ref=None) -> dict:
    """WOADD1 (cr1#520): the owner types "Contact A owes me X" and it is
    saved as something owed TO them.

    The shape is the Waiting On one: a `commitment` of kind `promise` whose
    owner is the OTHER person (they act next) and whose counterparty and
    requester are the owner (`user_id`), open, with no due date. It is not
    `create_personal_task`, which is an owner-owes task.

    The same admission block every capture writer shares
    (`capture_gate.gate_commitment_data`), and then the home rule, exactly as
    `book_scheduling_row` asks it: a row the home rule would hold is written
    held (`commitment_observed`), never dropped and never opened past the
    rule. The answer says which (`held`). Refuses, writing nothing, a blank
    title, a missing owner or user, and an owner who is the user (a person
    cannot owe themself)."""
    from pathlib import Path as _Path
    from capture_gate import (classify_capture, gate_commitment_data,
                              intake_kwargs, observed_from_commitment_event,
                              workspace_capture_context)
    from event_gate import append_event, new_commitment_id

    title = (title or "").strip()
    if not title:
        raise ValueError("an owed-to-me item needs a non-empty title")
    owner_id = str(owner_id or "").strip()
    user_id = str(user_id or "").strip()
    if not owner_id or not user_id:
        raise ValueError("an owed-to-me item needs the person who owes it "
                         "and the user it is owed to")
    if owner_id == user_id:
        raise ValueError("an owed-to-me item is owed by someone else; the "
                         "user's own item is a My Plate task")
    cid = new_commitment_id()
    data = {
        "id": cid,
        "title": title,
        "kind": "promise",
        "owner_id": owner_id,
        "counterparty_id": user_id,
        "requester_id": user_id,
        "status": "open",
        "no_due": True,
        "source": "waiting_on_capture",
        "origin": "user_stated",
        "source_ref": f"{USER_SOURCE_REF_WAITING_ON}:{cid}",
    }
    about = about_pointer(about_ref)
    if about:
        data["about_ref"] = about
    gate_commitment_data(data, subject="owed-to-me item")
    ev = {"type": "commitment", "source_skill": source_skill,
          "person_ids": [owner_id, user_id], "data": data}
    ctx = workspace_capture_context(workspace_root)
    verdict = classify_capture(
        data,
        mode=ctx["mode"],
        user_id=ctx["user_id"],
        user_names=ctx["user_names"],
        team_ids=ctx["team_ids"],
        known_ids=ctx["known_ids"],
        **intake_kwargs(ctx),
    )
    if verdict.get("tier") == "observed":
        ev = observed_from_commitment_event(
            ev, reason=verdict.get("reason") or "")
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    stamped = append_event(events_path, [ev], holder=source_skill)
    if not stamped:
        # Never answer "saved" for a row the append path did not write.
        raise RuntimeError("the owed-to-me item was not written")
    written = stamped[0]
    return {"ok": True, "status": "created", "commitment": written,
            "held": written.get("type") == "commitment_observed"}


def book_scheduling_row(workspace_root, *, title, owner_id,
                        counterparty_id=None, counterparty_name=None,
                        due=None, source_ref=None, source_event_seq=None,
                        primary_thread_id=None, evidence=None,
                        source_skill="calendar-writer") -> dict:
    """SCHEDLINE1 — a scheduling line BOOKS THE ROW as well as drafting the
    invite.

    THE REGRESSION (attended test B3.6, 2026-09-07). "Set up 30 minutes with
    X next week" routed to the calendar writer, which drafted a perfectly good
    invite and wrote NO commitment row and held nothing. So until somebody
    actually sent that invite the workspace had no record that the meeting had
    been promised at all — and if nobody sent it, nothing anywhere would ever
    say so. A spoken intention to schedule is a commitment like any other; the
    draft is how it gets kept, not a substitute for keeping it.

    The row is `kind: scheduling` with the counterparty on it, so
    `surface_split` files it under SCHEDULE rather than as a personal task,
    and the calendar writer's existing CRU leg closes it the moment the event
    is really created (`cru_match.match_calendar_to_commitments`) — so the
    normal path is book, draft, create, close, all inside one turn, with the
    row only outliving the turn when the invite never went.

    Everything goes through the shared admission block
    (`capture_gate.gate_commitment_data`) exactly like every other capture:
    this adds a caller, never a second contract. The home rule then decides
    whether it opens or is held, on the same terms as anything else."""
    from pathlib import Path as _Path
    from capture_gate import (classify_capture, gate_commitment_data,
                              intake_kwargs, observed_from_commitment_event,
                              user_initiated_source_ref,
                              workspace_capture_context)
    from event_gate import append_event

    title = (title or "").strip()
    if not title:
        raise ValueError("a scheduling row needs a non-empty title")
    owner_id = str(owner_id or "").strip()
    if not owner_id:
        raise ValueError(
            "a scheduling row needs an owner — whoever is setting the time up")
    data = {
        "title": title,
        "kind": "scheduling",
        "owner_id": owner_id,
        "status": "open",
        "origin": "user_stated",
        "source_ref": user_initiated_source_ref(source_ref),
    }
    if due:
        data["due"] = str(due).strip()[:10]
    else:
        data["no_due"] = True
    if counterparty_id:
        data["counterparty_id"] = str(counterparty_id).strip()
    elif counterparty_name:
        data["counterparty_name"] = str(counterparty_name).strip()
    if evidence:
        # The shared clipper, never a bare slice — it stops on a word boundary
        # and marks the cut, which is what the evidence census pins.
        from text_clip import clip as _clip
        data["evidence"] = _clip(evidence)
    if source_event_seq is not None:
        data["source_event_seq"] = source_event_seq
    gate_commitment_data(data, subject="scheduling line")
    person_ids = [p for p in (owner_id, data.get("counterparty_id")) if p]
    ev = {"type": "commitment", "source_skill": source_skill,
          "person_ids": person_ids, "data": data}
    if primary_thread_id:
        ev["primary_thread_id"] = primary_thread_id
    # THE HOME RULE JUDGES THIS ROW LIKE ANY OTHER (fix round 1, review F-1).
    # The first cut of this function ran the admission block and then appended
    # straight to the ledger, so the one writer this lane ADDED was the one
    # writer that never asked the door: "set up 30 minutes with someone not
    # yet on file", no date, no project, opened, while the identical payload
    # through any other route was held. The docstring above already said the
    # home rule decided; now it does. A scheduling line WITH a date still
    # opens (the caution rail lifts it over everything), which is the whole of
    # SCHEDLINE1's regression.
    ctx = workspace_capture_context(workspace_root)
    verdict = classify_capture(
        data,
        mode=ctx["mode"],
        user_id=ctx["user_id"],
        user_names=ctx["user_names"],
        team_ids=ctx["team_ids"],
        known_ids=ctx["known_ids"],
        **intake_kwargs(ctx, primary_thread_id=primary_thread_id),
    )
    if verdict.get("tier") == "observed":
        ev = observed_from_commitment_event(
            ev, reason=verdict.get("reason") or "")
    events_path = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    stamped = append_event(events_path, [ev], holder=source_skill)
    written = stamped[0] if stamped else ev
    return {"ok": True, "status": "created", "commitment": written,
            "held": written.get("type") == "commitment_observed"}


def stale_tasks(
    open_commitments: list[dict],
    now_iso: str,
    *,
    days: int = TASK_STALE_DAYS,
    movement: Optional[dict] = None,
) -> list[dict]:
    """S5 task aging policy (code-enforced): open TASK-kind items with no
    activity for ≥ `days`. These are swept into the Friday triage as "still
    on your plate?" — they are NEVER rendered in commitment aging and NEVER
    chased by reconcile-sent/CRU (cru_match.cru_eligible excludes task kind
    at the matcher layer). Pass the PROJECTED open set so reclassification
    markers are already applied.

    v4.6.0 MC2 — pass `movement` (derive_commitment_movement's map) and the
    age keys on days since last MOVEMENT, the same derivation the stuck
    metric uses (capture ts is the movement floor, so a never-touched task
    ages exactly as before; a task updated last week is NOT "still on your
    plate?" noise). Without `movement`, falls back to capture-ts age
    (pre-MC2 behavior).

    SUB1 D6 — a task-kind CHILD ages with its PARENT's movement: the anchor
    is the newer of the child's own movement and the parent's (whose map
    entry already includes bubbled-up child activity), so a step of an
    actively-moving parent never draws a "still on your plate?" nudge."""
    from event_time import event_time
    now = _parse_date(now_iso)
    out: list[dict] = []
    for ev in open_commitments:
        if commitment_kind(ev) != "task":
            continue
        anchor = None
        if movement is not None:
            m = movement.get(_commitment_id(ev))
            if m is not None:
                anchor = m.ts.date()
            pid = (ev.get("data") or {}).get("parent_id")
            if isinstance(pid, str) and pid:
                pm = movement.get(pid)
                if pm is not None and (anchor is None or pm.ts.date() > anchor):
                    anchor = pm.ts.date()
        if anchor is None:
            anchor = _parse_date(event_time(ev))
        if anchor is None or now is None:
            continue
        if (now - anchor).days >= days:
            out.append(ev)
    return out


# Late import guard: KIND_VALUES lives in event_types (the enum home); keep a
# module-local safe alias so promote validation never hard-fails on import
# order.
try:
    from event_types import KIND_VALUES as KIND_VALUES_SAFE
except Exception:  # pragma: no cover
    KIND_VALUES_SAFE = frozenset({"promise", "task", "scheduling", "agenda"})


__all__ = [
    "RECENT_ACTIVITY_WINDOW_DAYS",
    "RECONCILE_STALE_DAYS",
    "KIND_DEFAULT",
    "TASK_STALE_DAYS",
    "VALID_RESOLUTIONS",
    "MAX_SUBITEMS_PER_PARENT",
    "CommitmentIdError",
    "PendingReviewError",
    "OpenSubitemsError",
    "AmbiguousTargetError",
    "RESOLVED_BY_MATCH_VALUES",
    "MATCH_DOOR",
    "SESSION_RESOLVED_SOURCES",
    "MAX_AMBIGUOUS_CANDIDATES",
    "AMBIGUITY_EVIDENCE_SHAPE",
    "resolve_commitment_by_title",
    "propose_ambiguous_close",
    "ambiguous_close_sentence",
    "effective_kind",
    "partition_subitems",
    "add_subitems",
    "supersede_commitment",
    "edit_commitment_wording",
    "reassign_commitment",
    "confirm_commitment_owner",
    "clear_review_flags",
    "flag_duplicate_for_review",
    "restore_review_flags",
    "RESTORE_DEFAULT_REVIEW_REASON",
    "mark_partial_received",
    "ASKED_SURFACE_DEFAULT",
    "asked_mark_of",
    "asked_commitment_marks",
    "mark_asked",
    "clear_asked",
    "split_commitment",
    "reopen_commitment",
    "promote_task_to_commitment",
    "create_personal_task",
    "create_owed_to_me_item",
    "stale_tasks",
    "commitment_kind",
    "load_open_commitments",
    "is_overdue",
    "overdue_days",
    "reconcile_is_stale",
    "HEADLINE_BUCKETS",
    "BUCKET_YOU_OWE",
    "BUCKET_OWED_TO_YOU",
    "BUCKET_UNOWNED",
    "BUCKET_UNCONFIRMED",
    "bucket_of",
    "unconfirmed_slices",
    "UNTITLED_PLACEHOLDER",
    "UNCONFIRMED_SECTION_LABEL",
    "UNCONFIRMED_LANE",
    "count_commitments",
    "commitment_counts",
    "match_commitments_to_meetings",
    "compute_brief_state",
    "compute_and_log_brief_state",
    "cap_needs_attention",
    "attention_age_days",
    "BRIEF_ATTENTION_CAP",
    "BRIEF_ROTATION_AGE_DAYS",
    "latest_brief_state_event",
    "normalize_commitment_id",
    "close_commitment",
    "close_commitments",
    "later_route",
    "parse_later_when",
    "apply_later",
    "undo_later",
    "apply_later_covering_folded", "folded_under", "folded_covered_line",
    "LATER_SNOOZE_VIA",
    # CUT-C item 5 — the date-less Later… refusal
    "LATER_MISSING_STATUS",
    "LATER_MISSING_INPUT_ACK",
    "later_needs_input",
    "later_missing_ack",
]
