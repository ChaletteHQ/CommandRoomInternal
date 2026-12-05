#!/usr/bin/env python3
"""
SPEC EODSPEED1 — the close reconciles; it does not fetch (2026-08-26).

THE MEASUREMENT THIS SPENDS
---------------------------
EODPHASE1's live phase records (six fires, 2026-08-24 → 08-26) put the
instrumented pack build at 7–10 SECONDS while `duration_ms` ran 9–27 minutes.
The other ~99% of wall clock is outside the pack builder: connector fetches
(transcripts, mail), the session's own composition, and redundant re-scans —
one fire skipped 237 stale-evidence rows it still re-walked, and `rerun_of`
fires re-fetch what the prior fire already read. The reconciliation code is
not slow. The close was doing the day's FETCHING at 5 PM.

WHAT THIS MODULE IS
-------------------
The support layer for running the End of Day's capture leg INCREMENTALLY —
during the day, silently, through the exact same canonical writers and gates
the 5 PM close runs (`meeting_capture.route_meeting_captures`,
`build_meeting_event`, `brief_writer`, the CRU passes) — so the close finds
the day's material already on disk and re-verifies instead of fetching.
Three pieces, none of which is a new write path:

  1. THE CAPTURE-PASS RECEIPT. The incremental pass is the `meeting-capture`
     job inside the already-authorized `maintenance` scheduled task
     (`maintenance_dispatcher.MAINTENANCE_JOBS`) — it piggybacks the 6:15 /
     12:15 / 18:15 slots (:45 before cr1#2419) that already exist on every machine and registers
     ZERO new scheduled tasks. `log_capture_pass_receipt` is its receipt
     writer: a `pack_run` under task id `meeting-capture`, which is what the
     dispatcher's due-ness rule reads and what `catchup_window
     ("meeting-capture", ...)` resumes from. It is NEVER a receipt under
     `past-meetings`: a pack_run on that series would arm `skip_render`
     against the real 5 PM close and split the day-close history — the one
     thing EOD2 exists to prevent.

  2. THE CRU WALK LEDGER (the 237-row class). Layer 3 of the circularity
     fence (`cru_match.match_transcript_to_commitments`) drops candidates
     captured after the meeting happened — deterministically, because a
     commitment event's `ts` never changes once appended and the meeting's
     own start never moves. A re-fire therefore re-derives the exact same
     skip verdicts over the exact same rows, after re-fetching the same
     transcript to do it. The ledger records that a transcript was walked
     COMPLETELY (evidence ref + evidence ts + when + how many stale rows it
     refused), and `already_walked` lets the next fire inside the evidence
     window honor that record instead of re-walking. Honoring is SOUND, not
     just cheap: every commitment appended after the recorded walk carries a
     `ts` newer than the walk, and the walk postdates the meeting, so layer 3
     would drop every one of them anyway — a re-walk can only reproduce the
     recorded verdicts plus more stale refusals. Any doubt (a different
     evidence ts, a walk older than the evidence window, an entry that never
     said `complete`) and the answer is None: the fire walks normally.
     NOTHING here relaxes a floor — the matcher is untouched, and a ledger
     miss behaves byte-identically to the pre-EODSPEED1 build.

  3. THE PRIOR-CAPTURE BRIEFS READ. Incremental passes are SILENT — writes
     and receipts only, no chat surface; the close remains the one narrator.
     That makes the close responsible for narrating what the passes captured:
     `prior_briefed_refs` returns the briefs written by the background pass
     since the last day-close, so the close's Meeting briefs section and its
     coverage sentence (via `end_of_day.MEETING_BRIEFED_PRIOR`) can carry
     them. Without this the day's briefs would reach nobody — the pass does
     not post and the close would fold them into a silent
     `already_processed` reduction.

THE FENCES (binding, from the spec)
-----------------------------------
* EQUIVALENCE — the same synthetic day through incremental vs bulk paths
  yields a byte-identical verdict set (closures / slipped / confirm /
  synthesis grounding). Pinned by tests/run_eodspeed1_test.py.
* SILENCE — an incremental pass posts nothing, notifies nothing. Its whole
  output is substrate writes plus its own receipt.
* DEGRADE — a day where incremental passes never ran (machine off) degrades
  to fetch-at-close exactly. The close's own window computation
  (`catchup_window("past-meetings", floor_hours=24)`) is untouched, an empty
  walk ledger changes no verdict, and an absent `meeting-capture` receipt
  narrows nothing. Slower, complete, never a thinner close.
"""
from __future__ import annotations

import datetime as _dt
import json
import sys
from pathlib import Path
from typing import Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))


# The maintenance job id the incremental capture pass runs under, and the
# receipt task id its passes are logged against. A job id, not a scheduled
# task: it rides the already-authorized `maintenance` task and registers
# nothing (MAINT1's whole point).
CAPTURE_JOB_ID = "meeting-capture"

# How long a recorded CRU walk stays honorable. Aligned with the capture
# leg's own 30-day fetch ceiling (catchup.DEFAULT_CAP_DAYS): evidence older
# than the window can no longer be re-walked by any fire, so a record about
# it serves nobody and is pruned.
EVIDENCE_WINDOW_DAYS = 30

# Where the walk ledger lives. `.system` is the workspace's own diagnostic
# sidecar home (widgets, briefs audit copies) — this is bookkeeping about
# work already receipted through canonical writers, never substrate.
WALK_LEDGER_RELPATH = "_hq/.system/cru_walk_ledger.json"


# ---------------------------------------------------------------------------
# Time plumbing (kept identical in posture to catchup.py: best-effort,
# machine-agnostic, unparseable input degrades to "no answer", never raises)
# ---------------------------------------------------------------------------

def _parse_utc(value) -> Optional[_dt.datetime]:
    """ISO string / datetime → aware UTC datetime, or None."""
    if isinstance(value, _dt.datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip().replace("Z", "+00:00")
        try:
            dt = _dt.datetime.fromisoformat(raw)
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_dt.timezone.utc)
    return dt.astimezone(_dt.timezone.utc)


def _now_utc(now=None) -> _dt.datetime:
    parsed = _parse_utc(now)
    if parsed is not None:
        return parsed
    return _dt.datetime.now(_dt.timezone.utc)


def _iso(dt: Optional[_dt.datetime]) -> Optional[str]:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


# ---------------------------------------------------------------------------
# The CRU walk ledger (the 237-row class)
# ---------------------------------------------------------------------------

def _ledger_path(workspace_root) -> Path:
    return Path(workspace_root) / WALK_LEDGER_RELPATH


def load_walk_ledger(workspace_root) -> dict:
    """The ledger, `{evidence_ref: entry}` — `{}` on any failure. A corrupt
    or missing ledger degrades to "never walked", which re-walks: the safe
    direction, and byte-identical to the pre-EODSPEED1 build."""
    try:
        raw = _ledger_path(workspace_root).read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def already_walked(workspace_root, *, evidence_ref: str,
                   evidence_ts, now=None) -> Optional[dict]:
    """The recorded walk this fire may honor, or None (walk normally).

    Honored ONLY when every one of these holds — any doubt re-walks:

      * an entry exists for this exact `evidence_ref`;
      * the entry says `complete` — a walk that did not run to its appends
        is not a walk;
      * the stored `evidence_ts` and the caller's normalize to the SAME
        instant (a different evidence window is a different question), and
        BOTH are present — evidence with no time is evidence layer 3 could
        never judge, so there is no skip verdict to honor;
      * the recorded `walked_at` is not older than `EVIDENCE_WINDOW_DAYS`;
      * `walked_at` postdates `evidence_ts` — the soundness condition: it is
        what guarantees every commitment appended since the walk is stale
        under layer 3's strict ordering, so a re-walk could only reproduce
        the record.

    Returns the entry dict (`evidence_ts`, `walked_at`, `n_stale`,
    `n_results`, `complete`) so the caller can carry `n_stale` onto its
    receipt as the honored count.
    """
    ref = str(evidence_ref or "").strip()
    if not ref:
        return None
    entry = load_walk_ledger(workspace_root).get(ref)
    if not _honorable(entry, evidence_ts, now):
        return None
    return dict(entry)


def _honorable(entry, evidence_ts, now=None) -> bool:
    """THE HONOR FENCE — every condition `already_walked` requires, in one
    named function so the mutation suite can remove it whole and prove the
    tests red (`tests/run_eodspeed1_test.py` MUT-LEDGER). Returns True only
    when the recorded walk provably stands for a re-walk of THIS evidence."""
    if not isinstance(entry, dict) or entry.get("complete") is not True:
        return False
    want = _parse_utc(evidence_ts)
    have = _parse_utc(entry.get("evidence_ts"))
    if want is None or have is None or want != have:
        return False
    walked_at = _parse_utc(entry.get("walked_at"))
    if walked_at is None or walked_at < have:
        return False
    if _now_utc(now) - walked_at > _dt.timedelta(days=EVIDENCE_WINDOW_DAYS):
        return False
    return True


def record_walk(workspace_root, *, evidence_ref: str, evidence_ts,
                n_stale: int = 0, n_results: int = 0, now=None) -> dict:
    """Record that one transcript's CRU walk ran TO COMPLETION — call only
    AFTER the walk's own appends landed. Merges, prunes entries older than
    the evidence window, writes atomically. Best-effort: a ledger that
    cannot be written costs a re-walk, never the fire — the return says
    whether it landed (`{"recorded": bool, "n_entries": int}`)."""
    ref = str(evidence_ref or "").strip()
    ev_at = _parse_utc(evidence_ts)
    now_dt = _now_utc(now)
    out = {"recorded": False, "n_entries": 0}
    if not ref or ev_at is None:
        return out  # nothing honorable could ever match this entry
    ledger = load_walk_ledger(workspace_root)
    ledger[ref] = {
        "evidence_ts": _iso(ev_at),
        "walked_at": _iso(now_dt),
        "n_stale": int(n_stale) if isinstance(n_stale, int) else 0,
        "n_results": int(n_results) if isinstance(n_results, int) else 0,
        "complete": True,
    }
    horizon = now_dt - _dt.timedelta(days=EVIDENCE_WINDOW_DAYS)
    pruned = {}
    for key, entry in ledger.items():
        if not isinstance(entry, dict):
            continue
        walked_at = _parse_utc(entry.get("walked_at"))
        if walked_at is None or walked_at < horizon:
            continue
        pruned[key] = entry
    try:
        from atomic_write import atomic_write_json

        path = _ledger_path(workspace_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, pruned)
        out["recorded"] = True
        out["n_entries"] = len(pruned)
    except Exception:  # noqa: BLE001
        pass
    return out


# ---------------------------------------------------------------------------
# The capture-pass receipt (dispatcher due-ness + catchup resume point)
# ---------------------------------------------------------------------------

def _page_from_window(mw: dict, window, marker=None) -> dict:
    """Review F2 (cr1#948): with no maintenance window handed in any form,
    the span the pass actually read (`window`'s start and end) is its page,
    so a pass that read part of the window still leaves a marker at the end
    of what it read instead of a receipt that says the window is done. A
    window with no readable span leaves `mw` as it is.

    cr1#978: the pass reads newest first, so a span that opens after the
    window's own start read the newest days and left the older ones unread.
    That span is a newest-first head page whose backlog is everything
    before it, so the marker holds the window's start and the older days
    are read later, never dropped. A span the plan marked `meeting_order:
    newest_first` is a head page too, even when it opens at the window's
    start (its meetings were taken newest first, so a cap marker inside it
    is no resume point)."""
    from catchup import (ITEM_ORDER_NEWEST_FIRST, PAGE_FIELD,
                         PAGE_ORDER_NEWEST_FIRST, PAGE_PART_HEAD,
                         _parse_iso_local, to_connector_iso)

    win = window if isinstance(window, dict) else {}
    start = _parse_iso_local(win.get("start"))
    end = _parse_iso_local(win.get("end"))
    until = _parse_iso_local(mw.get("until"))
    if start is None or end is None or until is None or end < start:
        return mw
    out = dict(mw)
    out[PAGE_FIELD] = {
        "since": start.isoformat(), "until": end.isoformat(),
        "days": round((end - start).total_seconds() / 86400.0, 6),
        "span_days": round((end - start).total_seconds() / 86400.0, 6),
        # Within a minute of the window's end is the present.
        "last": (until - end).total_seconds() <= 60,
        "after_short": False,
    }
    since = _parse_iso_local(mw.get("since"))
    opens_late = since is not None and (start - since).total_seconds() > 60
    # A marker OLDER than the span read names a resume point the pass did
    # not get from this span; it is the caller's own, kept verbatim as
    # before. One inside the span is a cap over the newest meetings.
    named = _parse_iso_local(marker)
    inside = named is None or named >= start
    if ((opens_late and inside)
            or win.get("meeting_order") == ITEM_ORDER_NEWEST_FIRST):
        out[PAGE_FIELD].update(
            order=PAGE_ORDER_NEWEST_FIRST, part=PAGE_PART_HEAD,
            last=out[PAGE_FIELD]["last"] and not opens_late,
            head_until=to_connector_iso(end),
            backlog_until=to_connector_iso(start) if opens_late else None)
    return out


def _newest_first_head(mw) -> bool:
    """Is `mw`'s page a newest-first head page (cr1#978)?"""
    from catchup import ITEM_ORDER_NEWEST_FIRST, PAGE_FIELD, page_item_order

    page = mw.get(PAGE_FIELD) if isinstance(mw, dict) else None
    return page_item_order(page) == ITEM_ORDER_NEWEST_FIRST


#: cr1#1276: the surface a typed `run maintenance` names in
#: `CR_TRIGGERED_BY` (`maintenance_dispatcher.TYPED_SURFACE`).
TYPED_RUN_SURFACE = "run-maintenance"
#: cr1#1276: a leg longer than this is not a leg of one pass (a start
#: copied from another plan); it is not stamped.
_MAX_LEG_MS = 6 * 60 * 60 * 1000


def _typed_run() -> bool:
    """A typed `run maintenance` (cr1#1276), by the variable its rendered
    lines carry."""
    try:
        from receipts import _triggered_by_env
        return _triggered_by_env() == TYPED_RUN_SURFACE
    except Exception:  # noqa: BLE001
        return False


def _leg_ms(capture_leg_ms, capture_leg_start) -> Optional[int]:
    """cr1#1276: the leg's milliseconds. From the plan's start when one is
    handed (a `catchup.run_start_token` the plan stamped, computed now,
    beside the data; a start that is not one is never stamped); else the
    caller's measured value, except on a typed run, where a chat-supplied
    number is refused."""
    if isinstance(capture_leg_start, str) and capture_leg_start.strip():
        from catchup import run_start_iso
        iso = run_start_iso(capture_leg_start)
        if iso is None:
            return None
        try:
            start = _dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.astimezone()
            ms = (_dt.datetime.now(_dt.timezone.utc)
                  - start).total_seconds() * 1000
        except (TypeError, ValueError):
            return None
        return int(round(ms)) if 0 <= ms <= _MAX_LEG_MS else None
    if _typed_run():
        return None
    return capture_leg_ms


#: cr1#979: what a merged-seat pass that handed no meeting count records.
NO_COUNT_REASON = ("the pass handed no meeting count, so nothing says what "
                   "it read")
#: cr1#979: a merged-seat pass with no meetings connector declared and no
#: proof of a read.
UNDECLARED_REASON = ("nothing confirmed a read of the meeting-notes "
                     "connector")


def _count(value) -> int:
    """A count as a fire hands it through JSON: an int, a whole float or a
    numeric string; anything else is 0."""
    if isinstance(value, bool):
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    return int(number) if number == number and number >= 0 else 0


def typed_run() -> bool:
    """A run a person started in a chat (cr1#979): the door's line carries
    `CR_FIRED_VIA=manual` or a `CR_TRIGGERED_BY` surface. Such a chat runs in
    the desktop app, so a connection attached only there is reachable; the
    reachability skip is a SCHEDULED cloud fire's."""
    import os
    via = (os.environ.get("CR_FIRED_VIA") or "").strip().lower()
    return via == "manual" or bool((os.environ.get("CR_TRIGGERED_BY") or "").strip())


def capture_read_outcome(workspace_root, *, n_meetings=None,
                         connectors_read=None, fetch_blocked=None) -> tuple:
    """`(left_due, blocked, unread)` for one capture pass (cr1#979), the
    meeting leg's answer in the mail legs' words.

    On the merged seat's Maintenance fire the pass wrote `complete` whatever
    it read: nine scheduled receipts over four days said complete while the
    book held no meeting from those days. So, as the mail legs do
    (`connector_reads.read_outcome`, cr1#743), an empty answer is not taken
    on trust there:
      * `fetch_blocked` handed (an errored read): blocked, on any seat;
      * a cloud fire that cannot reach a desktop-only meetings connection
        and read nothing: `left_due` is the reason, and NO receipt lands,
        so the job stays owed for a run that can reach it;
      * zero meetings (or none counted) and no word from the fire that the
        connector answered (`connectors_read`): blocked, naming the
        connection, or `UNDECLARED_REASON` when none is declared;
      * the connector answered but no `n_meetings` was handed at all:
        blocked (`NO_COUNT_REASON`).
    A count above zero is proof on its own. A seat that is not merged is
    unchanged: its fires read the connector in their own process."""
    blocked = str(fetch_blocked or "").strip()
    if blocked:
        return None, blocked, ["meetings"]
    try:
        from maintenance_dispatcher import merged_seat
        if not merged_seat():
            return None, None, []
    except Exception:  # noqa: BLE001 - an unreadable seat is not merged
        return None, None, []
    try:
        from connector_reads import for_category, read_outcome
        read = for_category(workspace_root, "meetings", purpose="open")
    except Exception:  # noqa: BLE001
        return None, None, []
    counted = _count(n_meetings) > 0
    said = connectors_read
    if isinstance(said, str):
        said = [said]
    proved = counted or "meetings" in {str(c).strip() for c in said or ()}
    if read and read.get("skip_kind") == "reachability" and typed_run():
        # A person's chat is in the desktop app: the connection is reachable
        # there, so it is owed a read like any other.
        read = dict(read, skip_kind=None, skip_reason=None)
    if read and read.get("skip_kind") == "reachability" and not proved:
        why = (read.get("skip_reason")
               or "the meetings connection cannot be reached here")
        return why, None, ["meetings"]
    if read is None:
        # Nothing declared (a seat from before cr1#667): the phases find the
        # meeting-notes connector themselves, and the proof is the same.
        if not proved:
            return None, UNDECLARED_REASON, ["meetings"]
        return None, (NO_COUNT_REASON if n_meetings is None else None), []
    reason, unread, _unsure = read_outcome(
        workspace_root, CAPTURE_JOB_ID, [read],
        seen={"meetings"} if counted else set(), connectors_read=connectors_read)
    if not reason and n_meetings is None:
        return None, NO_COUNT_REASON, ["meetings"]
    return None, (reason or None), unread


#: Rule R2 of #1814: the rules a write-up's follow-up is decided by (`hub_meetplan.resolve`).
FOLLOWUP_RULES = ("ref", "none", "bound-unrelated", "bound-one", "held")


def followup_rule_counts(value: object) -> dict:
    """Only the five rule words, each a whole number of 0 or more; anything else is dropped. Pure."""
    out: dict = {}
    if isinstance(value, dict):
        for k in FOLLOWUP_RULES:
            v = value.get(k)
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                out[k] = v
    return out


def log_capture_pass_receipt(workspace_root, *,
                             # SPEC_NIGHTM3_LANES §5 P-2, fix pass 1 (review
                             # H-2): NOT `"scheduled"`. A literal default is
                             # an explicit value by the time the resolver sees
                             # it, so a typed brief's meeting-capture job on a
                             # merged seat recorded a scheduled fire nobody
                             # claimed. `receipts.effective_fired_via(None)`
                             # answers `scheduled` on every non-VM seat — the
                             # un-merged fleet is byte-identical.
                             fired_via: Optional[str] = None,
                             duration_ms: Optional[int] = None,
                             capture_leg_ms: Optional[int] = None,
                             window: Optional[dict] = None,
                             n_meetings: Optional[int] = None,
                             n_processed: int = 0,
                             n_skipped: int = 0,
                             window_incomplete_before: Optional[str] = None,
                             extra_data: Optional[dict] = None,
                             maintenance_window: Optional[dict] = None,
                             read_complete=None,
                             capture_leg_start: Optional[str] = None,
                             connectors_read=None,
                             fetch_blocked: Optional[str] = None,
                             followup_rules: Optional[dict] = None,
                             now=None) -> dict:
    """THE receipt for one incremental capture pass. A `pack_run` under task
    id `meeting-capture` — never under `past-meetings` (see the module
    docstring for why that would break `skip_render` and split the
    day-close series).

    cr1#663: the receipt names the job's maintenance window under
    `catchup.MAINTENANCE_WINDOW_FIELD`: the dict the plan handed in
    (`maintenance_window`), else the helper's own answer computed here,
    BEFORE this receipt lands, so the basis is the previous pass. `now` is
    the plan's instant for that computation (tests pin it; production reads
    the clock). Additive: no existing field changes shape.

    Carries the same window vocabulary the close's own receipt carries —
    `window_start` / `window_end` / `window_incomplete_before`
    (`catchup.WINDOW_INCOMPLETE_FIELD`, the ONE spelling) — so
    `catchup_window("meeting-capture", ...)` resumes from exactly where this
    pass reached, including a batch-capped pass that left meetings owed.
    Counts only, never a title: the standard receipt discipline.

    cr1#948: when the plan's `maintenance_window` carries a page
    (`catchup.paged_window`, which `eod_helpers.catchup_window` hands this
    job), the page decides the marker through `catchup.page_receipt_fields`:
    the batch-cap or fence marker (`window_incomplete_before`) when the
    phases left meetings unhandled, else the page's start when the meetings
    read stopped short (`read_complete` false), else the page's end while
    the window has not reached the present. The receipt then says the pass
    was partial (`read_partial`, `partial_line`) and carries the page
    (`window_page`), and the next pass opens where this one stopped. A
    window with no page is unchanged. cr1#978: the page is newest first
    (the newest days, then the older ones a page at a time), and the same
    call moves only the part the pass read, the marker staying at the oldest
    point still owed.

    SPEC EODLEG1 — `capture_leg_ms`, OPTIONAL and additive. The module
    docstring's part 1 is the reason this is honest rather than redundant:
    "the job executes those phases VERBATIM" — same canonical writers, same
    gates as the 5 PM close's own Phase D — so this pass's wall time IS a
    capture leg in the same sense the close's `PHASE_CAPTURE` is, and it is
    stamped under the SAME vocabulary constant (`end_of_day.PHASE_CAPTURE`)
    rather than a second name invented for this surface. A reader joining
    `phase_durations_ms` across the `meeting-capture` and `past-meetings`
    receipt series then sees one leg measured twice a day, not two
    dialects of it. Omit it and this receipt's shape is unchanged from
    before this spec — never omitted silently by this function, only by a
    caller that has not passed it, matching BRIEFFIX1 Item C: a caller
    whose OWN duration measurement failed still gets its receipt, just
    without the phase fields.

    cr1#1276: `capture_leg_start`, the plan's own (`eod_helpers.
    catchup_window` stamps it), times the leg here, from that start to this
    call, so no caller supplies a duration. On a typed run
    (`CR_TRIGGERED_BY` `run-maintenance`) a `capture_leg_ms` handed in is
    refused and never stamped: a chat cannot time a leg, so any number it
    passes is one it chose. Elsewhere a measured `capture_leg_ms` is read
    as before when no start is handed.
    """
    from catchup import WINDOW_INCOMPLETE_FIELD
    from receipts import effective_fired_via, log_receipt

    # cr1#1801 (B4 review of #2466): Hub Work's one-meeting write-up
    # (`cockpit_helpers.work_writeup_window`) marks its window
    # `no_capture_receipt`. It must never move the capture's cursor: the
    # next capture reads from its own last receipt, so a write-up's receipt
    # would hide every meeting before it. Refused here, in code.
    if any(isinstance(w, dict) and w.get("no_capture_receipt") for w in (window, maintenance_window)):
        return {"written": False, "refused": "no_capture_receipt",
                "line": "A one-meeting write-up never writes the capture's receipt."}

    left_due, blocked, unread = capture_read_outcome(
        workspace_root, n_meetings=n_meetings, connectors_read=connectors_read,
        fetch_blocked=fetch_blocked)
    if left_due:
        return {"written": False, "left_due": True, "reason": left_due,
                "connectors_unreachable": ["meetings"],
                "line": (f"Meetings were not read on this run: {left_due}. "
                         "The job stays due for a run that can reach it.")}
    data: dict = {
        "surface": "incremental-capture",
        "n_meetings": _count(n_meetings),
        "n_processed": int(n_processed or 0),
        "n_skipped": int(n_skipped or 0),
    }
    # rule R2 of #1814: how many write-ups each rule decided this pass, numbers only, so one real
    # morning shows whether the capture's binding keys and Today's keys meet
    rules = followup_rule_counts(followup_rules)
    if rules:
        data["followup_rules"] = rules
    if isinstance(window, dict):
        if window.get("start") is not None:
            data["window_start"] = window.get("start")
        if window.get("end") is not None:
            data["window_end"] = window.get("end")
    if window_incomplete_before:
        data[WINDOW_INCOMPLETE_FIELD] = window_incomplete_before
    capture_leg_ms = _leg_ms(capture_leg_ms, capture_leg_start)
    if isinstance(capture_leg_ms, (int, float)) \
            and not isinstance(capture_leg_ms, bool) \
            and capture_leg_ms == capture_leg_ms and capture_leg_ms >= 0:
        # NEVER an invented name — the constant is imported, not spelled,
        # so a rename of PHASE_CAPTURE moves both receipt series together.
        try:
            from end_of_day import PHASE_CAPTURE
            data["phase_durations_ms"] = {PHASE_CAPTURE: int(round(capture_leg_ms))}
            data["phase_order"] = [PHASE_CAPTURE]
        except Exception:  # noqa: BLE001 — instrumentation never costs this
            # pass its receipt (BRIEFFIX1 Item C, extended to this surface).
            pass
    for k, v in (extra_data or {}).items():
        data.setdefault(k, v)
    try:
        from catchup import MAINTENANCE_WINDOW_FIELD
        from catchup import maintenance_window as _maintenance_window

        # Review F2 (cr1#948): a caller that dropped `maintenance_window`
        # still handed the plan's `window`, which carries the same dict, page
        # and all. Use it, so a pass that read one page never lands an
        # unpaged, no-marker receipt that reads as "the whole window done".
        handed = (maintenance_window if isinstance(maintenance_window, dict)
                  else (window or {}).get(MAINTENANCE_WINDOW_FIELD)
                  if isinstance(window, dict) else None)
        if not isinstance(handed, dict):
            handed = _maintenance_window(workspace_root, CAPTURE_JOB_ID, now=now)
            paged = _page_from_window(handed, window,
                                      marker=window_incomplete_before)
            if not window_incomplete_before or _newest_first_head(paged):
                # A caller that names its own marker keeps it verbatim, as
                # before; only a marker-less receipt needs the page's end.
                # cr1#978 review: except on a newest page, where a marker
                # names a meeting inside today's span and taken verbatim
                # would open the next window past every older day unread.
                # The page holds the window's start instead.
                handed = paged
        data[MAINTENANCE_WINDOW_FIELD] = handed
    except Exception:  # noqa: BLE001, the window never costs the receipt
        pass
    try:
        from catchup import PAGE_FIELD, page_receipt_fields

        mw = data.get(MAINTENANCE_WINDOW_FIELD)
        if isinstance(mw, dict) and isinstance(mw.get(PAGE_FIELD), dict):
            paged = page_receipt_fields(
                mw, read_complete=read_complete,
                oldest_unhandled=window_incomplete_before)
            data.pop(WINDOW_INCOMPLETE_FIELD, None)
            data.update(paged)
    except Exception:  # noqa: BLE001, the page never costs the receipt
        pass
    try:
        # cr1#1877 slice 3a (decision 152n): a job still a draft is named on
        # this receipt, in code, so the owner is asked to confirm it.
        import connector_config as _cc
        unconfirmed = _cc.unconfirmed_jobs_line(workspace_root)
        if unconfirmed:
            data["unconfirmed_jobs_line"] = unconfirmed
    except Exception:  # noqa: BLE001 - the line never costs the receipt
        pass
    status = "complete"
    if blocked:
        status = "blocked"
        data["blocked_reason"] = blocked
        if unread:
            data["connectors_unreachable"] = list(unread)
        data["summary"] = (f"Meetings were not read: {str(blocked).rstrip('.')}. Nothing was "
                           "captured; the same window is read next time.")
    return log_receipt(workspace_root, CAPTURE_JOB_ID,
                       receipt_type="pack_run",
                       status=status,
                       # P-2 (review H-2): the seat decides when the caller
                       # did not; an explicit value always wins. `triggered_by`
                       # rides log_receipt's own `CR_TRIGGERED_BY` rule.
                       fired_via=effective_fired_via(fired_via),
                       duration_ms=duration_ms,
                       extra_data=data)


def last_capture_pass(workspace_root, *, now=None) -> dict:
    """When the incremental capture pass last ran — the close's before/after
    instrument. `{"last_pass": iso|None, "ran_today": bool}`, where "today"
    is the machine-local calendar day (the clock the scheduler fires in).
    Read-only, never raises."""
    out = {"last_pass": None, "ran_today": False}
    try:
        from receipts import iter_receipts

        newest = None
        for r in iter_receipts(workspace_root, task_ids=[CAPTURE_JOB_ID]):
            dt = r.get("dt")
            if dt is None:
                continue
            if newest is None or dt > newest:
                newest = dt
    except Exception:  # noqa: BLE001
        return out
    if newest is None:
        return out
    local = newest.astimezone() if newest.tzinfo else newest
    out["last_pass"] = newest.isoformat()
    ref = _now_utc(now).astimezone()
    out["ran_today"] = local.date() == ref.date()
    return out


# ---------------------------------------------------------------------------
# The prior-capture briefs read (the close narrates what the passes wrote)
# ---------------------------------------------------------------------------

def last_close_receipt(workspace_root) -> Optional[dict]:
    """The newest past-meetings/end-of-day `pack_run` receipt — THE last
    day-close, by construction (SPEC MORNCAP1 item 1). A named, reusable
    entry point onto the exact receipt `prior_briefed_refs` bounds itself
    against, so a second reader (the morning brief, reading the same
    receipt's `window_incomplete_before` for the deferral marker) does not
    re-derive "which receipt is the last close" independently and risk
    disagreeing with the first — the two would silently drift apart on any
    day with more than one candidate receipt (a `rerun` tier, a catch-up
    fire). Returns the `receipts.iter_receipts` row (`dt` aware, `raw` the
    original event) or None when no close is on record. Never raises."""
    try:
        from receipts import iter_receipts
    except Exception:  # noqa: BLE001
        return None
    newest = None
    try:
        for r in iter_receipts(workspace_root, task_ids=["past-meetings", "end-of-day"]):
            if r.get("type") != "pack_run":
                continue
            dt = r.get("dt")
            if dt is None:
                continue
            dt = dt if dt.tzinfo else dt.replace(tzinfo=_dt.timezone.utc)
            if newest is None or dt > newest["dt"]:
                row = dict(r)
                row["dt"] = dt
                newest = row
    except Exception:  # noqa: BLE001
        return None
    return newest


def prior_briefed_refs(workspace_root, *, now=None) -> list:
    """Briefs the background pass wrote since the last day-close, so the
    close can render them (`end_of_day.MEETING_BRIEFED_PRIOR`).

    Rows: `[{"source_ref", "brief_path", "title", "processed_at",
    "meeting_ts"}]`, oldest first. `meeting_ts` is the meeting event's own
    `ts` (the meeting's start time, per `meeting_capture.build_meeting_event`
    — "backdate to meeting time, not processing time") when the meeting event
    carries one, else None — added for SPEC MORNCAP1's deferred-then-
    recovered join (§0 Ruling 2), additive and never read by the close. A row
    qualifies when ALL hold:

      * a `meeting_processed` event with `source_skill == "past-meetings"`
        landed AFTER the newest `past-meetings` pack_run receipt (the last
        close; `end-of-day` receipts bridge via TASK_PREDECESSORS). The
        skill filter is the seam that keeps the manual `process the call`
        path out: that path posts its own surface at the time, so re-linking
        it here would double-narrate. A background pass writes under
        `past-meetings` because it executes the close's own Phase D
        verbatim, and its silence is exactly what makes the close owe the
        link.
      * the matching `meeting` event carries a non-empty `data.brief_path`.

    No prior close on record (fresh install) bounds the read at 24 hours —
    the close's own nominal window. Everything is additionally capped at
    `EVIDENCE_WINDOW_DAYS`. Empty on any failure and empty on a machine-off
    day (no pass ran, nothing was written) — which is what keeps the
    no-incremental day byte-identical to today's close.
    """
    now_dt = _now_utc(now)
    floor = now_dt - _dt.timedelta(days=EVIDENCE_WINDOW_DAYS)
    close_receipt = last_close_receipt(workspace_root)
    last_close = close_receipt["dt"] if close_receipt else None
    if last_close is not None:
        bound = max(last_close, floor)
    else:
        bound = max(now_dt - _dt.timedelta(hours=24), floor)

    rows: list = []
    briefs: dict = {}
    # cr1#2418: every past-meetings `meeting` event per derived ref, with or
    # without a brief_path, for the title a receipt did not carry.
    metas: dict = {}
    try:
        import events_io
        from connector_adapters.provenance import dedup_key_of
        from event_time import event_dt

        for ev in events_io.iter_events(workspace_root):
            if not isinstance(ev, dict):
                continue
            etype = ev.get("type")
            data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            if etype == "meeting":
                ref = str(data.get("source_ref") or "").strip()
                path = str(data.get("brief_path") or "").strip()
                if ref:
                    metas.setdefault(dedup_key_of(ref) or ref, []).append({
                        "brief_path": path,
                        "title": str(data.get("title") or "").strip(),
                        "calendar_title": str(data.get("calendar_title") or "").strip(),
                        "calendar": str(data.get("calendar") or "").strip().lower(),
                        "person_ids": [str(p) for p in (ev.get("person_ids") or []) if p],
                        "attendees": [str(a) for a in (data.get("attendees") or []) if a],
                        "working_session": data.get("working_session") is True})
                if ref and path:
                    # G30: stored refs join by DERIVED identity, never raw —
                    # a legacy lowercased row and a case-preserved one are
                    # one meeting.
                    briefs[dedup_key_of(ref) or ref] = {
                        "brief_path": path,
                        "title": str(data.get("title") or ""),
                        # MORNCAP1 — the meeting's OWN start time (never the
                        # append time; see meeting_capture.build_meeting_event
                        # / meeting-notes SKILL.md's "backdate to meeting
                        # time"), read straight off the event's own `ts`, not
                        # `event_dt` — a meeting event's `ts` IS its start
                        # time by contract, so no fallback-to-append-time
                        # applies here the way it does for a receipt.
                        "meeting_ts": ev.get("ts")}
            elif etype == "meeting_processed":
                if ev.get("source_skill") != "past-meetings":
                    continue
                dt = event_dt(ev)
                if dt is None:
                    continue
                dt = dt if dt.tzinfo else dt.replace(tzinfo=_dt.timezone.utc)
                if dt <= bound:
                    continue
                ref = str(data.get("source_ref")
                          or data.get("meeting_id") or "").strip()
                if not ref:
                    continue
                row = {"source_ref": ref, "processed_at": dt.isoformat()}
                # The receipt may carry its own brief_path (the builder
                # stamps one when handed it); prefer it, fall back to the
                # meeting event's.
                path = str(data.get("brief_path") or "").strip()
                if path:
                    row["brief_path"] = path
                    row["title"] = str(data.get("title") or "")
                rows.append(row)
    except Exception:  # noqa: BLE001
        return []
    try:
        from connector_adapters.provenance import dedup_key_of
    except Exception:  # noqa: BLE001
        return []
    out = []
    seen = set()
    for row in sorted(rows, key=lambda r: r["processed_at"]):
        ref = row["source_ref"]
        # G30: dedup and the briefs join both run on the DERIVED identity —
        # never a raw stored-ref comparison across the PROV2 boundary.
        key = dedup_key_of(ref) or ref
        if key in seen:
            continue
        info = ({"brief_path": row["brief_path"],
                 "title": row.get("title") or ""}
                if row.get("brief_path") else briefs.get(key))
        if not info:
            continue  # no brief on record → nothing to link (never a guess)
        seen.add(key)
        meta = _pick_meta(metas.get(key) or [], info["brief_path"])
        # cr1#2418: the receipt's title (the skills pass one from now on) or,
        # without one, the meeting event's; screened whichever it is (review
        # M1 of #2445), so a personal or off-limits meeting is never named
        title = info.get("title") or _fallback_title(meta)
        info = dict(info, title=_screened_title(workspace_root, meta, title))
        # meeting_ts always comes off the `meeting` event (the only writer
        # that carries the meeting's own start time) — even when brief_path
        # was read off the meeting_processed row instead.
        out.append({"source_ref": ref,
                    "brief_path": info["brief_path"],
                    "title": info.get("title") or "",
                    "processed_at": row["processed_at"],
                    "meeting_ts": (briefs.get(key) or {}).get("meeting_ts")})
        if meta and meta.get("working_session"):
            out[-1]["working_session"] = True   # cr1#2418: a dictation, for its label
    return out


def _pick_meta(metas: list, brief_path: str) -> Optional[dict]:
    """cr1#2418: of the `meeting` events on one ref, the one the row's brief
    came from (same brief_path), else the newest, so a title and its link are
    one meeting."""
    same = [m for m in metas if brief_path and m.get("brief_path") == brief_path]
    return (same or metas)[-1] if metas else None


def _fallback_title(meta: Optional[dict]) -> str:
    """cr1#2418: the title for a briefed meeting whose receipt carried none
    (the skills never passed one, so every such row read "Untitled
    meeting"): the chosen `meeting` event's own `title`, else its
    `calendar_title`. Unscreened: `_screened_title` judges it."""
    if not meta:
        return ""
    return meta.get("title") or meta.get("calendar_title") or ""


def _screened_title(workspace_root, meta: Optional[dict], title: str) -> str:
    """cr1#2418 (review M1 of #2445): a briefed meeting's title, whatever its
    source, or "" (the row then reads "Untitled meeting", or "Working
    session" for a dictation). Nothing for a meeting on the personal
    calendar, or with anyone off limits on it (by person or address), or
    while the off-limits list cannot be read, or a title that names anyone
    hidden (the drafts' held-words screen in title mode,
    `followup_draft.title_hidden`, which holds when who is hidden cannot be
    read), or on any error. With no meeting event on record, the list and the
    held words still judge it."""
    title = str(title or "").strip()
    if not title:
        return ""
    meta = meta or {}
    if meta.get("calendar") == "personal":
        return ""
    try:
        import account_scope_gate as asg
        if not asg.off_limits_readable(workspace_root):
            return ""
        off_addrs = {str(a).strip().lower() for a in asg.off_limits_senders(workspace_root) or ()}
        off_ids = {str(p) for p in asg.off_limits_person_ids(workspace_root) or ()}
    except Exception:  # noqa: BLE001 - fail closed: no title
        return ""
    if off_ids & set(meta.get("person_ids") or []):
        return ""
    for a in meta.get("attendees") or []:
        addr = a.strip().lower()
        if "<" in addr and addr.endswith(">"):
            addr = addr[addr.rindex("<") + 1:-1].strip()
        if addr in off_addrs:
            return ""
    try:
        import followup_draft
        if followup_draft.title_hidden(title, followup_draft.hidden_words(workspace_root)):
            return ""
    except Exception:  # noqa: BLE001 - fail closed: no title
        return ""
    return title


def briefed_since_last_close(workspace_root, *, now=None) -> list:
    """SPEC MORNCAP1 §0 Ruling 4 — the morning's own entry point onto the
    SAME reader the close uses. `prior_briefed_refs` already computes
    exactly what the morning needs (briefs written since the last
    past-meetings/end-of-day close, deduped, joined to brief_path / title /
    meeting_ts) — this generalizes that reader beyond "the close's own
    read" (its docstring and its name both say `prior_briefed`, a promise of
    one caller) into a name a second surface can call without reaching past
    it. No new computation, no widened window of its own: same bound
    (`last_close_receipt`), same dedup, same join. If the render map either
    caller joins on ever changes, BOTH move together because both resolve
    through the one producer above — never re-derived here."""
    return prior_briefed_refs(workspace_root, now=now)


__all__ = [
    "CAPTURE_JOB_ID", "EVIDENCE_WINDOW_DAYS", "WALK_LEDGER_RELPATH",
    "load_walk_ledger", "already_walked", "record_walk",
    "log_capture_pass_receipt", "last_capture_pass",
    "last_close_receipt", "prior_briefed_refs", "briefed_since_last_close",
]
