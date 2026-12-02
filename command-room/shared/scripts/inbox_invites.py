"""Old invitations filed closed (cr1 S5-A8a; S5_Inbox.md 5.14).

READ/COMPUTE only: this module reads nothing, writes nothing and imports no
Command Room module. The page carries a twin of every function here, in the
block `// ---- invite closed (S5-A8a)` of `cockpit.html`, and INVITE1
(`tests/run_inbox_invites_test.py`) holds the two equal on fixed cases and
2,000 generated ones.

An invitation line (`kind == "calendar_invite"`) is closed when, first match
winning:

1. past: its `event_start` is known and `<= now` (Urgent's boundary);
2. answered: (a) `feed/today` shows his answer for the same event, or for
   every listed instance of the same series; (b) `answered_by_owner is True`;
   (c) `owner_newest is True` (a named seam with no writer yet, cr1#2020);
   (d) the provider's own `response` (or `rsvp`) is in `INVITE_ANSWERED`;
3. stale: mailed at least `INVITE_STALE_DAYS` ago, and the start unknown or
   more than `INVITE_NEAR_HOURS` away.

Otherwise it is open (`None`): a meeting within 48 hours stays open however
old the mail. Every comparison is in UTC milliseconds. Timestamps are parsed
by hand from one ASCII-only shape (never `datetime.fromisoformat`, never the
page's `Date.parse`), ids are compared exactly, and `response` is normalised
by an ASCII-only map, stricter than `hub_urgent.py`'s on purpose, so the two
sides can never read one value two ways (paper reviews M1, second review M1).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

INVITE_STALE_DAYS = 5
INVITE_NEAR_HOURS = 48
DAY_MS = 86_400_000
HOUR_MS = 3_600_000

#: A provider RSVP that is not yet an answer. Copied from
#: `hub_urgent.INVITE_PENDING` and held equal to it by INVITE1; A8 proper
#: makes Urgent read it from here.
INVITE_PENDING = frozenset({"", "needsaction", "needs_action", "pending", "none", "noresponse",
                            "no_response", "notresponded", "not_responded"})
#: A provider RSVP that IS his answer (second paper review, S1: an allowlist).
#: Anything in neither set closes nothing.
INVITE_ANSWERED = frozenset({"accepted", "declined", "tentative", "tentativelyaccepted", "organizer"})
#: `feed/today`'s own answers (`cockpit_helpers.MEETING_ANSWERS` less "none").
MEETING_ANSWERED = frozenset({"accepted", "declined", "tentative"})

CLOSED_WORDS = {
    "past": "This meeting has passed.",
    "answered": "You already answered this.",
    "stale": "An older invitation.",
}

# One shape only, ASCII digits, matched whole (fullmatch: Python's `$` would
# also match before a trailing newline, the page's does not).
_INSTANT = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2})"
                      r"(?::([0-9]{2})(?:\.([0-9]{1,9}))?)?(Z|([+-])([0-9]{2}):([0-9]{2}))", re.ASCII)
_MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
_UPPER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _leap(y: int) -> bool:
    return (y % 4 == 0 and y % 100 != 0) or y % 400 == 0


def _days_from_civil(y: int, m: int, d: int) -> int:
    """Days since 1970-01-01 for a Gregorian date, by integer arithmetic only."""
    y -= 1 if m <= 2 else 0
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def parse_instant(value: Any) -> Optional[int]:
    """UTC milliseconds of one ISO 8601 date-time, or None when it is not
    exactly `YYYY-MM-DDTHH:MM[:SS[.f{1,9}]](Z|+HH:MM|-HH:MM)` with a real date
    and time (year 1 to 9999, day within its month, hour 0 to 23, minute and
    second 0 to 59, offset hours 0 to 23 and minutes 0 to 59). The fraction is
    cut to milliseconds, never rounded."""
    if not isinstance(value, str):
        return None
    m = _INSTANT.fullmatch(value)
    if m is None:
        return None
    y, mo, d, hh, mi = (int(m.group(i)) for i in range(1, 6))
    ss = int(m.group(6)) if m.group(6) is not None else 0
    frac = int(((m.group(7) or "") + "000")[:3])
    if not (1 <= y <= 9999 and 1 <= mo <= 12 and 0 <= hh <= 23 and 0 <= mi <= 59 and 0 <= ss <= 59):
        return None
    last = 29 if (mo == 2 and _leap(y)) else _MONTH_DAYS[mo - 1]
    if not 1 <= d <= last:
        return None
    off = 0
    if m.group(8) != "Z":
        oh, om = int(m.group(10)), int(m.group(11))
        if not (0 <= oh <= 23 and 0 <= om <= 59):
            return None
        off = (oh * 60 + om) * 60_000 * (1 if m.group(9) == "+" else -1)
    return ((_days_from_civil(y, mo, d) * 24 + hh) * 60 + mi) * 60_000 + ss * 1000 + frac - off


def norm_response(value: Any) -> str:
    """A provider RSVP as one word: ASCII space, tab and hyphen taken out,
    A to Z lower-cased, nothing else touched. Not a string reads as ""."""
    if not isinstance(value, str):
        return ""
    return value.replace(" ", "").replace("\t", "").replace("-", "").translate(_UPPER)


def _is_obj(v: Any) -> bool:
    return isinstance(v, dict)


def _id(v: Any) -> str:
    return v if isinstance(v, str) else ""


def invite_answered(line: Any, meetings: Any) -> bool:
    """Sources (a) to (d): he has answered this invitation."""
    if not _is_obj(line):
        return False
    if line.get("answered_by_owner") is True or line.get("owner_newest") is True:
        return True
    resp = line.get("response")
    if not (isinstance(resp, str) and resp):
        resp = line.get("rsvp")
    if norm_response(resp) in INVITE_ANSWERED:
        return True
    rows: List[Dict[str, Any]] = [m for m in meetings if _is_obj(m)] if isinstance(meetings, list) else []
    eid = _id(line.get("event_id"))
    if eid and any(_id(m.get("event_id")) == eid and _id(m.get("answer")) in MEETING_ANSWERED for m in rows):
        return True
    sk = _id(line.get("series_key"))
    if sk:
        # second paper review, S2: one instance's answer never closes a series; every listed one must be answered
        same = [m for m in rows if _id(m.get("sk")) == sk]
        if same and all(_id(m.get("answer")) in MEETING_ANSWERED for m in same):
            return True
    return False


def invite_closed(line: Any, meetings: Any, now_ms: Any) -> Optional[Dict[str, str]]:
    """`{need: "closed", why, synth}` for an invitation that no longer needs
    him, else None (open, or not an invitation, or no readable `now_ms`)."""
    if not _is_obj(line) or line.get("kind") != "calendar_invite":
        return None
    if isinstance(now_ms, bool) or not isinstance(now_ms, int):
        return None
    start = parse_instant(line.get("event_start"))
    why = None
    if start is not None and start <= now_ms:
        why = "past"
    elif invite_answered(line, meetings):
        why = "answered"
    else:
        sent = parse_instant(line.get("message_ts"))
        if (sent is not None and now_ms - sent >= INVITE_STALE_DAYS * DAY_MS
                and (start is None or start - now_ms > INVITE_NEAR_HOURS * HOUR_MS)):
            why = "stale"
    return None if why is None else {"need": "closed", "why": why, "synth": CLOSED_WORDS[why]}


__all__ = ["INVITE_STALE_DAYS", "INVITE_NEAR_HOURS", "INVITE_PENDING", "INVITE_ANSWERED", "MEETING_ANSWERED",
           "CLOSED_WORDS", "parse_instant", "norm_response", "invite_answered", "invite_closed"]
