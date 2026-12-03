#!/usr/bin/env python3
"""POLICY1-B DD-7 / D7 — the CALENDAR CLOSER for `scheduling` rows.

M's ruling 2 (2026-09-03): scheduling and agenda rows book silently and
are finished later by the calendar closer. This is that closer, as a
maintenance JOB (`calendar-close`, daily, after `review-expiry`).

THE PREDICATE (pure — `commitment_policy.calendar_matches`): an open,
CONFIRMED `kind: scheduling` row closes `done` when a `meeting` event
exists whose time (`data.start_ts`, else `ts`) lies inside
(capture ts, capture ts + CALENDAR_WINDOW_DAYS], at least one party on the
row's other side (`counterparty_id(s)`, or the owner when the other side
owes it; every id on file only when the row names neither) appears in the
meeting's `person_ids`, and the meeting is about the item (cr1#765). The
meeting the row was captured from never counts, and the window opens no
earlier than its start (cr1#765 UAT fail). Never
`data.status` (set on 3 of 428 meetings on the operator's book). Evidence
names the meeting by date, party count and seq — no names in evidence.
Pending rows never close here.

A TASK-CAPTURED ROW THE USER OWES (cr1#765, owner ruling 2026-11-07): its
creator is who asked, not who the meeting is with, so attendance says
nothing. A meeting surely about it takes the path above; a meeting that may
be about it is asked about once on the Review tab
(`commitment_review_proposed`, its pointer in `evidence_ref`, never
`source_ref`, which arms the chip timeout). Book tier only: an observed
guess has no row a proposal could name.

THE OBSERVED TIER IS READ TOO (REVIEW_ATTRIB1B F-10): ATTRIB1-B's aside
rule diverts an UNDATED scheduling row to the observed tier, so a closer
that read the book alone would never see the rows ruling 2 was about. An
observed scheduling row that matches is promoted then closed `done`
through the writer's machine door (`confirmed_by: "calendar"`, never the
human `user_confirmed` flag) with the same evidence — counted separately
on the receipt, and the receipt says plainly that it closed an
UNCONFIRMED guess. Its undo is its OWN reverser
(`commitment_close_from_observed`): the promoted row is NOT reopened (that
would manufacture a pending question that never existed); a
`promotion_reversed` marker returns the observed row to the tier exactly
as it was, and the promoted close stays as history. An undone observed
close is a standing answer on that meeting.

CONFIRM-FIRST, PER ROW (fix F-5 — the SWEEPSCHED1 pattern counted FIRES,
so three empty fires spent the probation and a row could close the first
time it was ever seen): every (row, meeting) pair is OFFERED on
CALENDAR_CLOSE_CONFIRM_FIRST_RUNS proposing receipts before it closes; the
counter is the job's own receipts (`data.offered`, one entry per pair per
fire). A fire may offer some pairs and close others. Closes land on ONE run
batch with a GROUP per meeting (DD-5),
`brain_change_class: commitment_close`, so `undo <group>` reopens one
meeting's closes and `undo <run>` the fire. Every close is narrated ONCE by the CHANGED feed
(`change_feed.changes_since`, the `closed_from_calendar` line, with its
`undo`) and once on the job's own receipt line.

Every full-history read goes through `events_io`.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def _effective_fired_via(explicit):
    """`receipts.effective_fired_via`, behind an import that cannot break."""
    try:
        from receipts import effective_fired_via
    except Exception:  # noqa: BLE001 - a resolver that raises is worse
        return explicit if explicit is not None else "scheduled"
    try:
        return effective_fired_via(explicit)
    except Exception:  # noqa: BLE001
        return explicit if explicit is not None else "scheduled"

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

JOB_ID = "calendar-close"
RECEIPT_TYPE = "pack_run"
SOURCE_SKILL = "calendar-close"

#: SPEC_FLOW1 Lane B route 1 — "a fact on file closed it". This closer is
#: route 1's calendar leg (it sits behind `exit_doors.plan_fact_closes` and
#: its own switch), so every close it writes carries route 1's name.
EXIT_ROUTE = "fact"
BATCH_PREFIX = "cal_"
CALENDAR_WINDOW_DAYS = 45
CALENDAR_CLOSE_CONFIRM_FIRST_RUNS = 3
MODE_PROPOSED = "proposed"
MODE_APPLIED = "applied"


def _events_path(workspace_root) -> Path:
    return Path(workspace_root) / "_hq" / "data" / "events.jsonl"


def _load_all(workspace_root) -> list:
    from events_io import load_events_owner_scoped
    events, _skipped = load_events_owner_scoped(workspace_root)
    return events


def prior_runs(workspace_root) -> int:
    """This job's own proposing / applying receipts (kept for the record and
    the receipt; probation itself is PER ROW — see `offers_so_far`).
    Unreadable → 0."""
    try:
        from receipts import iter_receipts
        seen = 0
        for r in iter_receipts(workspace_root, task_ids=[JOB_ID]):
            raw = r.get("raw") if isinstance(r, dict) else None
            data = raw.get("data") if isinstance(raw, dict) else None
            if isinstance(data, dict) and data.get("mode") in (MODE_PROPOSED, MODE_APPLIED):
                seen += 1
        return seen
    except Exception:
        return 0


def offers_so_far(workspace_root) -> dict:
    """F-5 — {(commitment_id, meeting_seq): n} — how many proposing receipts
    have carried each pair under `data.offered`. Unreadable → {} (every pair
    still on probation, the safe direction)."""
    out: dict = {}
    try:
        from receipts import iter_receipts
        for r in iter_receipts(workspace_root, task_ids=[JOB_ID]):
            raw = r.get("raw") if isinstance(r, dict) else None
            data = raw.get("data") if isinstance(raw, dict) else None
            for o in ((data or {}).get("offered") or []) if isinstance(data, dict) else []:
                if isinstance(o, dict) and o.get("commitment_id"):
                    key = (str(o["commitment_id"]), o.get("meeting_seq"))
                    out[key] = out.get(key, 0) + 1
    except Exception:
        return {}
    return out


def _is_calendar_row(row) -> bool:
    """EXIT1 — is a meeting with the other side what would show this row
    done? `kind: scheduling` (the pre-EXIT1 rule, kept whole) OR the row's
    own proof, so the widening can never narrow the shipped set. An
    unreadable proof module leaves the old rule standing on its own."""
    if str(((row or {}).get("data") or {}).get("kind") or "") == "scheduling":
        return True
    try:
        from exit_doors import PROOF_CALENDAR, stored_proof
        return stored_proof(row) == PROOF_CALENDAR
    except Exception:  # noqa: BLE001 — the old rule is the floor
        return False


def _connector_read(workspace_root, purpose: str = "close"):
    """cr1#667: the declared calendar connector's dials and lists
    (`connector_reads.for_category`), or None when none is declared or the
    reader is not on the tree. Never raises."""
    try:
        from connector_reads import for_category
        return for_category(workspace_root, "calendar", purpose=purpose)
    except Exception:  # noqa: BLE001
        return None


def _on_allowed_calendar(read, meeting) -> bool:
    """cr1#667: a meeting on an excluded calendar is never read. A meeting
    record that names no calendar has nothing to match on and is kept."""
    if not read:
        return True
    data = meeting.get("data") if isinstance(meeting.get("data"), dict) else {}
    names = [data.get(k) for k in ("calendar_id", "calendar", "calendar_name")
             if isinstance(data.get(k), str) and data.get(k).strip()]
    if not names:
        return True
    try:
        from connector_reads import allowed
        return allowed(read, *names)
    except Exception:  # noqa: BLE001
        return True


def plan(workspace_root, *, now_iso=None) -> dict:
    """The candidates, no writes: {book: [...], observed: [...], n_scheduling_open,
    n_scheduling_observed}. Each candidate: {commitment_id, title, meeting_seq,
    meeting_ts, n_parties, primary_thread_id, tier}."""
    import commitment_policy as policy
    from cru_match import _is_pending_review, load_open_commitments
    from primary_user import resolve_primary_user
    events = _load_all(workspace_root)
    ep = _events_path(workspace_root)
    uid = resolve_primary_user(workspace_root) or ""
    opens = [r for r in load_open_commitments(str(ep), events=events, workspace_root=workspace_root)
             if not _is_pending_review(r)]
    read = _connector_read(workspace_root)
    if read and read.get("skip_reason"):
        # cr1#667 review: a calendar whose close dial is off contributes no
        # candidates, to this job and to `exit_doors.plan_fact_closes`.
        return {"book": [], "observed": [], "propose": [], "n_scheduling_open": 0,
                "n_scheduling_observed": 0, "skip_reason": str(read["skip_reason"])}
    meetings = [e for e in events if isinstance(e, dict) and e.get("type") == "meeting"
                and _on_allowed_calendar(read, e)]
    # EXIT1 — WIDENED, and the widening is cited rather than the set being
    # quietly re-sized. Until tonight this closer looked at `kind:
    # scheduling` rows only, so "get on a call with Quinn" captured as a
    # promise could never be finished by the call actually happening. The
    # set is now every row whose PROOF is a meeting with the other side
    # (`exit_doors.stored_proof`), which is a strict SUPERSET: a scheduling
    # row still qualifies on its kind alone, whatever its proof reads, so
    # nothing this job used to see has left its view.
    #
    # The widened rows inherit everything else unchanged — the same
    # predicate, the same per-(row, meeting) probation, the same batch and
    # the same undo. Probation is per PAIR, so a row that arrives through
    # the new door is offered three times before it closes exactly like one
    # that arrived through the old one.
    sched_book = [r for r in opens if _is_calendar_row(r)]
    # cr1#765 - the parties' names on file, so the subject read can set
    # them aside ("a call with Quinn" is about meeting Quinn, not about a
    # word "quinn" the meeting title must carry).
    try:
        from calendar_subject import people_names as _people_names
        names = _people_names(workspace_root)
    except Exception:  # noqa: BLE001
        names = {}
    book = policy.calendar_matches(sched_book, meetings, user_id=uid, now_iso=now_iso,
                                   window_days=CALENDAR_WINDOW_DAYS, people_names=names)
    for b in book:
        b["tier"] = "book"
    observed_rows: list = []
    try:
        from capture_gate import live_observed
        _now = policy._parse_ts(now_iso) if now_iso else None
        observed_rows = [r for r in live_observed(workspace_root, now=_now)
                         if _is_calendar_row(r)]
    except Exception:
        observed_rows = []
    observed = policy.calendar_matches(observed_rows, meetings, user_id=uid, now_iso=now_iso,
                                       window_days=CALENDAR_WINDOW_DAYS, people_names=names)
    for o in observed:
        o["tier"] = "observed"
    # AN UNDONE CALENDAR CLOSE IS A STANDING ANSWER (the `undone_promotions`
    # doctrine): a row the user put back after this closer closed it on a
    # meeting is never closed again on THAT meeting. Read off the ledger —
    # a calendar close reversed by a later reopen.
    undone = _undone_pairs(events)
    book = [c for c in book if (c["commitment_id"], c["meeting_seq"]) not in undone]
    observed = [c for c in observed if (c["commitment_id"], c["meeting_seq"]) not in undone]
    # cr1#765 - a task-captured row a meeting may be about: asked about, once.
    propose = _spent_proposals(events, [
        c for c in policy.calendar_proposals(sched_book, meetings, user_id=uid, now_iso=now_iso,
                                             window_days=CALENDAR_WINDOW_DAYS, people_names=names)
        if (c["commitment_id"], c["meeting_seq"]) not in undone])
    return {"book": book, "observed": observed, "propose": propose,
            "n_scheduling_open": len(sched_book),
            "n_scheduling_observed": len(observed_rows)}


def _meeting_key(c: dict) -> str:
    """The pointer a proposal on this meeting rests on."""
    return str(c.get("meeting_ref") or f"meeting:{c.get('meeting_seq')}")


def _spent_proposals(events, candidates: list) -> list:
    """`candidates` less the pairs already proposed or already answered: one
    meeting asks about one item once."""
    from evidence_answered import answered_evidence, evidence_key
    asked = set(answered_evidence(events=events))
    for ev in events:
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if ev.get("type") == "commitment_review_proposed" and d.get("evidence_ref"):
            asked.add((str(d.get("commitment_id") or ""), evidence_key(d["evidence_ref"])))
    return [c for c in candidates
            if (str(c["commitment_id"]), evidence_key(_meeting_key(c))) not in asked]


def _propose_row(workspace_root, c: dict) -> None:
    """Ask the owner about a task-captured row under To confirm on Commitments."""
    import commitment_policy as policy
    from cru_match import build_pending_review_event
    from event_gate import append_event
    day = str(c.get("meeting_ts") or "")[:10]
    ev = build_pending_review_event(
        commitment_id=c["commitment_id"], primary_thread_id=c.get("primary_thread_id") or "",
        source_skill=SOURCE_SKILL, proposed_resolution="auto_resolve",
        score=policy.MATCH_SCORE_PENDING_REVIEW,
        evidence=f"a meeting on {day} may have been about this", next_seq=None,
        title=c.get("title") or "", evidence_ts=c.get("meeting_ts") or None)
    ev["data"].update({"ttl_days": policy.PROPOSAL_TTL_DAYS, "evidence_ref": _meeting_key(c)})
    append_event(_events_path(workspace_root), [ev], holder=SOURCE_SKILL)


def _propose_tasks(workspace_root, p: dict, out: dict) -> int:
    """cr1#765 - ask about each task-captured row a meeting may be about, and
    count it on `out`. Returns how many were asked."""
    n = 0
    for c in p.get("propose") or []:
        _propose_row(workspace_root, c)
        out["proposed"].append({"commitment_id": c["commitment_id"],
                                "meeting_seq": c.get("meeting_seq")})
        n += 1
    out["n_proposed"] = int(out.get("n_proposed") or 0) + n
    return n


def _undone_pairs(events) -> set:
    """{(commitment_id, meeting_seq)} for every calendar close a later reopen
    reversed. An observed-tier close is keyed on the OBSERVED id too."""
    try:
        from closure_index import closer_target_id, reversed_closer_positions
        reversed_at = reversed_closer_positions(events)
    except Exception:
        return set()
    out = set()
    for pos, ev in enumerate(events):
        d = ev.get("data") or {}
        # the observed-side undo writes no reopen; its marker IS the answer
        if (ev.get("type") == "commitment_updated" and d.get("promotion_reversed") is True
                and d.get("observed_id")):
            out.add((str(d.get("observed_id")), d.get("meeting_seq")))
            continue
        if pos not in reversed_at or ev.get("type") != "commitment_resolved":
            continue
        if d.get("calendar_close") is not True:
            continue
        seq = d.get("meeting_seq")
        out.add((closer_target_id(ev), seq))
        if d.get("observed_id"):
            out.add((str(d.get("observed_id")), seq))
    return out


def _evidence(c: dict) -> str:
    """The evidence sentence STORED on a calendar close — customer text.

    CLOSETRUTH1 3.4 (leak 13). This used to end "(seq 16036)". A stored
    evidence string is read back out onto every surface that explains why a
    row closed, so a raw event number rode the close everywhere the sentence
    went. The anchor is not lost: the same number is stamped on the close's
    own `data.meeting_seq`, where the readers that need it already look
    (`_undone_pairs`, `_close_book_row`). One number, one home, and the home
    is not the sentence a person reads.
    """
    day = str(c.get("meeting_ts") or "")[:10]
    n = int(c.get("n_parties") or 0)
    return f"meeting on {day} with {n} {'party' if n == 1 else 'parties'}"


def _close_book_row(workspace_root, c: dict, *, batch_id: str, now_iso=None) -> dict:
    import commitment_policy as policy
    from commitment_state import (AmbiguousTargetError, CommitmentIdError,
                                  OpenSubitemsError, PendingReviewError,
                                  close_commitment)
    # EXIT1 FIX ROUND 2 (review R-2) — this closer IS route 1's calendar
    # leg, so its closes carry route 1's marker. Without it the counters that
    # classify by route credited every calendar close to "other", and the
    # counter-evidence set (`exit_doors.exit_closed_rows`) could not see the
    # leg that closes the most rows on a real book.
    extra = {"brain_change_class": policy.CLOSE_CHANGE_CLASS,
             "calendar_close": True, "exit_route": EXIT_ROUTE,
             "meeting_seq": c.get("meeting_seq")}
    extra.update(policy.group_stamps(batch_id, f"meeting:{c.get('meeting_seq')}"))
    try:
        res = close_commitment(
            workspace_root, c["commitment_id"], resolved_by=SOURCE_SKILL,
            evidence=_evidence(c), source_skill=SOURCE_SKILL,
            source_ref=c.get("meeting_ref") or None, extra_data=extra,
            mint_now_iso=now_iso)
        return {"commitment_id": c["commitment_id"], "status": res.get("status")}
    except (CommitmentIdError, PendingReviewError, OpenSubitemsError,
            AmbiguousTargetError, ValueError) as exc:
        return {"commitment_id": c["commitment_id"], "status": "refused",
                "error": type(exc).__name__}


OBSERVED_CLOSE_CHANGE_CLASS = "commitment_close_from_observed"


def _close_observed_row(workspace_root, c: dict, *, batch_id: str, now_iso=None) -> dict:
    """Promote then close `done` THROUGH THE MACHINE DOOR (`confirmed_by:
    calendar` — F-1: never `user_confirmed=True`, the human flag). The close
    carries its own change class so `undo` runs the observed-side reverser."""
    import commitment_policy as policy
    from commitment_state import (AmbiguousTargetError, CommitmentIdError,
                                  OpenSubitemsError, PendingReviewError,
                                  close_commitment)
    from needs_review_queue import _promote_for_dispatch
    try:
        from event_types import AUTO_CLOSE_CONFIRMED_BY_CALENDAR as _DOOR
    except Exception:  # pragma: no cover
        _DOOR = "calendar"
    obs_ev = c.get("row")
    ref, _already, err = _promote_for_dispatch(workspace_root, obs_ev, source_skill=SOURCE_SKILL)
    if err:
        return {"commitment_id": c["commitment_id"], "status": "refused",
                "error": str(err.get("status") or "promote_failed")}
    extra = {"brain_change_class": OBSERVED_CLOSE_CHANGE_CLASS,
             "calendar_close": True, "exit_route": EXIT_ROUTE,
             "meeting_seq": c.get("meeting_seq"),
             "from_observed": True, "observed_id": c["commitment_id"]}
    extra.update(policy.group_stamps(batch_id, f"meeting:{c.get('meeting_seq')}"))
    try:
        res = close_commitment(
            workspace_root, ref, resolved_by=SOURCE_SKILL, evidence=_evidence(c),
            source_skill=SOURCE_SKILL,
            source_ref=c.get("meeting_ref") or f"meeting:{c.get('meeting_seq')}",
            confirmed_by=_DOOR, extra_data=extra, mint_now_iso=now_iso)
        return {"commitment_id": ref, "observed_id": c["commitment_id"],
                "status": res.get("status")}
    except (CommitmentIdError, PendingReviewError, OpenSubitemsError,
            AmbiguousTargetError, ValueError) as exc:
        return {"commitment_id": ref, "status": "refused", "error": type(exc).__name__}


def reverse_observed_close(workspace_root, commitment_id, *, observed_id, meeting_seq=None,
                           undone_by: str, source_skill: str) -> dict:
    """THE observed-side reverser (F-1). Does NOT reopen the promoted row —
    that would put a pending question in the queue that never existed
    before the close. Writes ONE `commitment_updated` on the promoted row
    carrying `promotion_reversed: true` + `observed_id` (+ `meeting_seq`),
    which `capture_gate._promoted_ids` reads: the observed row is live on
    its tier again, exactly as it was; the promoted close stays as history
    and the row stays closed. A missing observed id refuses."""
    if not observed_id:
        raise ValueError("reverse_observed_close needs the observed_id the close "
                         "carried — without it nothing can be put back on the tier")
    from pathlib import Path as _Path
    from event_gate import append_event
    ep = _Path(workspace_root) / "_hq" / "data" / "events.jsonl"
    # RV-1 (b) — idempotent: a marker for this (promoted row, observed id)
    # already on the ledger means the guess is already back on its tier.
    # Answer `already_reversed` (the F-9 accounting: counted apart, no
    # second marker, no brain_change_undone).
    for ev0 in _load_all(workspace_root):
        d0 = ev0.get("data") if isinstance(ev0.get("data"), dict) else {}
        if (ev0.get("type") == "commitment_updated" and d0.get("promotion_reversed") is True
                and str(d0.get("commitment_id") or "") == str(commitment_id)
                and str(d0.get("observed_id") or "") == str(observed_id)):
            return {"status": "already_reversed", "commitment_id": str(commitment_id),
                    "observed_id": str(observed_id)}  # RV-1: no second marker
    ev = {"type": "commitment_updated", "source_skill": source_skill,
          "primary_thread_id": "",
          "data": {"commitment_id": str(commitment_id), "promotion_reversed": True,
                   "observed_id": str(observed_id), "meeting_seq": meeting_seq,
                   "reversed_by": undone_by,
                   "reason": "brain undo — the observed guess goes back to its tier"}}
    append_event(ep, [ev], holder=source_skill)
    return {"status": "restored_to_observed", "commitment_id": str(commitment_id),
            "observed_id": str(observed_id), "event": ev}


def offer_line(n_book: int, n_observed: int, n_prior: int = 0, *, min_remaining=None,
               closes_enabled: bool = True) -> str:
    """The offer for the pairs still on probation. `min_remaining` is how
    many more offers the NEAREST pair needs before it closes (F-5: per row).
    With the CALENDAR leg switched off the tail says what actually gates the
    close, never a fire count that will not close it. Since M's ruling of
    2026-09-07 that leg is ON by default, so this branch is reached only on a
    seat where somebody settled it off; there is no customer verb for it yet,
    so the tail names the SETTING in plain words and no key."""
    n = n_book + n_observed
    if not n:
        return ""
    remaining = int(min_remaining if min_remaining is not None
                    else CALENDAR_CLOSE_CONFIRM_FIRST_RUNS - 1 - int(n_prior or 0))
    tail = (f"after {remaining} more fires" if remaining >= 2
            else "after one more fire" if remaining == 1 else "from the next fire")
    if closes_enabled is not True:
        tail = "once closing items on a booked meeting is on again"
    return (f"{n} scheduling item{'' if n == 1 else 's'} look{'s' if n == 1 else ''} booked — "
            f"a meeting with the other side landed after {'it was' if n == 1 else 'they were'} "
            f"captured. I will close {'it' if n == 1 else 'them'} on my own {tail}; "
            f"say `my plate` to see {'it' if n == 1 else 'them'}.")


def proposal_line(n: int) -> str:
    """The line for the items this fire asked about."""
    if not n:
        return ""
    return (f"{n} task{'' if n == 1 else 's'} may be done: a meeting looks related, but I "
            f"am not sure, so {'it is' if n == 1 else 'they are'} on the Hub, in Work, under Commitments, To confirm.")


def propose_line(n: int) -> str:
    """cr1#756 - the line for a calendar set to ask before closing. It
    offers nothing: the items wait on the owner's confirm list."""
    if n <= 0:
        return ""
    return (f"{n} scheduling item{'' if n == 1 else 's'} look{'s' if n == 1 else ''} "
            f"booked and {'is' if n == 1 else 'are'} on your confirm list, since this "
            "calendar is set to ask before closing.")


def receipt_line(out: dict) -> str:
    n = int(out.get("n_closed") or 0)
    if not n:
        return ""
    n_obs = int(out.get("n_closed_from_observed") or 0)
    line = (f"{n} scheduling item{'' if n == 1 else 's'} closed — the meeting "
            f"{'it' if n == 1 else 'each'} was about happened, with the other side in the "
            f"room; say `undo` to reopen {'it' if n == 1 else 'any of them'}.")
    if n_obs:
        # F-1 — say plainly that a guess nobody confirmed was closed: it was
        # never on the plate, and `undo` puts it back on the set-aside tier,
        # not on the plate.
        one = n_obs == 1
        line += (f" {n_obs} of them {'was a guess' if one else 'were guesses'} you had never "
                 f"confirmed (set aside, not on your plate); the same `undo` puts "
                 f"{'it' if one else 'them'} back where {'it was' if one else 'they were'}.")
    return line


#: How long a NO-OP calendar-close run stands for (FIX3 F3-7). The 2026-09-21
#: prep ran this job four times in eight minutes and wrote four identical
#: receipts, all of them surfacing nothing. The receipt is not free: the
#: closer's probation counts its own receipts, so four no-op rows spent a
#: row's offers without a single offer being made.
#:
#: A run that CLOSED something always appends, whatever the window says.
#: Probation must count real offers, and an identical-looking run that
#: actually did work is not the same event at all.
CALENDAR_CLOSE_RECEIPT_WINDOW = 10 * 60


def _recent_noop_receipt(workspace_root, out: dict, fired_via: str,
                         now=None) -> bool:
    """True when an identical no-op receipt already landed inside the window.

    Identical on the four things that make a no-op run what it is: how it was
    fired, which mode it ran in, how many rows it planned, and how many it
    held back. Anything else is a different run and gets its own row.
    """
    import datetime as _dt

    # The module's OWN reader, not a second one. `_load_all` is owner-scoped
    # (`load_events_owner_scoped`), which is the read every other leg of this
    # job takes and the shape the personal-firewall sweep requires of a file
    # that is not on its reviewed raw-read list.
    key = (str(fired_via), str(out.get("mode") or ""),
           int(out.get("n_planned") or 0),
           int(out.get("n_close_withheld") or 0))
    now = now or _dt.datetime.now(_dt.timezone.utc)
    try:
        rows = _load_all(workspace_root)
    except Exception:  # noqa: BLE001 - a dedup that raises is worse than none
        return False
    for row in reversed(rows):
        if row.get("type") != RECEIPT_TYPE:
            continue
        data = row.get("data") or {}
        if data.get("task_id") != JOB_ID and data.get("kind") != JOB_ID:
            continue
        # A run that CLOSED something, or that OFFERED something, is not a
        # no-op and never stands for a later one. The offer case is the
        # narrowing this window needs and the spec's four-key rule does not
        # have: the closer's probation is SERVED by repeated offers, so
        # deduping an offer would stop a row ever reaching its close.
        if int(data.get("n_closed") or 0) or int(data.get("n_offered") or 0):
            continue
        if int(data.get("n_planned") or 0):
            continue
        stamp = str(row.get("ts") or "")
        try:
            at = _dt.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.replace(tzinfo=_dt.timezone.utc)
        age = (now - at).total_seconds()
        if age < 0 or age > CALENDAR_CLOSE_RECEIPT_WINDOW:
            break
        if (str(data.get("fired_via") or ""), str(data.get("mode") or ""),
                int(data.get("n_planned") or 0),
                int(data.get("n_close_withheld") or 0)) == key:
            return True
    return False


def _log_receipt(workspace_root, out: dict, *, fired_via: str,
                 receipt_if_empty: bool = True) -> None:
    # FIX3 F3-7. A run that closed nothing, fired the same way, in
    # the same mode, over the same row counts, inside the window is
    # the SAME no-op as the one already on the ledger. Appending it
    # again says four things happened when one did, and spends the
    # probation counter that these receipts ARE.
    _noop = (not int(out.get("n_closed") or 0)
             and not int(out.get("n_planned") or 0)
             and not (out.get("offered") or [])
             and not int(out.get("n_proposed") or 0))
    if _noop and _recent_noop_receipt(workspace_root, out, fired_via):
        out["deduped"] = True
        return
    out["deduped"] = False
    # cr1#2387: a run the owner's lookup started ("who is <name>") that did
    # nothing at all - nothing closed, planned, offered or proposed - writes
    # no receipt: a question leaves the folder as it found it. A run that
    # offered something still writes, since its receipt IS the probation
    # counter that offer spends.
    if _noop and not receipt_if_empty:
        out["receipt_skipped"] = "empty"
        return
    try:
        from receipts import log_receipt
        extra = {}
        if out.get("status") == "skipped":
            # cr1#667: the honest skip, on the receipt in the chat leg's shape.
            extra = {"status": "skipped", "skip_reason": out.get("skip_reason")}
        log_receipt(
            workspace_root, JOB_ID, receipt_type=RECEIPT_TYPE, fired_via=fired_via,
            status=out.get("status") or "complete",
            surfaced=int(out.get("n_planned") or 0) if out.get("mode") == MODE_PROPOSED
            else int(out.get("n_closed") or 0),
            extra_data={
                **extra,
                "mode": out.get("mode"),
                "n_planned": out.get("n_planned"), "n_closed": out.get("n_closed"),
                "n_closed_from_observed": out.get("n_closed_from_observed"),
                "n_refused": out.get("n_refused"),
                "n_scheduling_open": out.get("n_scheduling_open"),
                "n_scheduling_observed": out.get("n_scheduling_observed"),
                "batch_id": out.get("batch_id"),
                "receipt_line": out.get("receipt_line"),
                "yield": out.get("yield"),
                # F-5 — the per-row probation counter: every pair this fire
                # OFFERED (not closed). `offers_so_far` reads these back.
                "offered": out.get("offered") or [],
                "n_offered": len(out.get("offered") or []),
                # cr1#765 - what this fire asked about instead of closing:
                # the dial's book rows (cr1#756) and the task-captured items.
                "proposed": out.get("proposed") or [],
                # CUT-A — the switch's state on this fire and the pairs it
                # held back from a close (offered again instead).
                "closes_enabled": out.get("closes_enabled"),
                "n_close_withheld": int(out.get("n_close_withheld") or 0),
                # cr1#756 - the dial this fire ran under and what it sent
                # to the confirm list instead of closing.
                "close_mode": out.get("close_mode"),
                "n_proposed": int(out.get("n_proposed") or 0),
                **({"n_observed_held": int(out["n_observed_held"])}
                   if out.get("n_observed_held") else {}),
            })
    except Exception:
        pass


def run_calendar_close_job(workspace_root, *, apply: bool = False, now_iso=None,
                           fired_via=None, batch_id=None,
                           receipt_if_empty: bool = True) -> dict:
    """The job. `apply=False` plans only (no receipt). Confirm-first PER
    ROW (F-5): a (row, meeting) pair closes only after it has been offered on
    CALENDAR_CLOSE_CONFIRM_FIRST_RUNS proposing receipts; until then the
    fire offers it (the offer line names it, the receipt records it under
    `offered`). Closes land on one run batch with a group per meeting. The
    receipt carries the honest YIELD: matched / open scheduling rows, on the
    book and on the observed tier."""
    # FIX3 F3-6: a literal default IS an explicit value by the time the
    # resolver sees it (the FIX2 M-3 lesson), so this signature says
    # nothing and the seat answers. A legacy or local seat still reads
    # `scheduled`, byte for byte; a merged seat with nothing forwarded
    # reads `manual`, which is what a typed brief actually is.
    fired_via = _effective_fired_via(fired_via)
    # cr1#667: the dial first. A calendar the owner turned off for closes
    # is skipped honestly: nothing planned, nothing offered, and a receipt
    # that says why, so the skip never reads as a sweep that found nothing.
    read = _connector_read(workspace_root)
    if read and read.get("skip_reason"):
        out = {"ran": False, "status": "skipped", "skip_reason": str(read["skip_reason"]),
               "applied": False, "mode": None, "n_prior_runs": prior_runs(workspace_root),
               "n_planned": 0, "n_planned_book": 0, "n_planned_observed": 0,
               "n_closed": 0, "n_closed_from_observed": 0, "n_refused": 0,
               "batch_id": None, "closed": [], "refused": [], "offered": [],
               "proposed": [], "n_proposed": 0,
               "receipt_line": "", "n_scheduling_open": 0, "n_scheduling_observed": 0,
               "yield": {"book": "0/0", "observed": "0/0"}}
        if apply:
            _log_receipt(workspace_root, out, fired_via=fired_via,
                     receipt_if_empty=receipt_if_empty)
        return out
    import commitment_policy as policy
    p = plan(workspace_root, now_iso=now_iso)
    n_book, n_obs = len(p["book"]), len(p["observed"])
    n_prior = prior_runs(workspace_root)
    offers = offers_so_far(workspace_root)
    out = {"ran": True, "applied": False, "mode": None, "n_prior_runs": n_prior,
           "n_planned": n_book + n_obs, "n_planned_book": n_book,
           "n_planned_observed": n_obs, "n_closed": 0,
           "n_closed_from_observed": 0, "n_refused": 0, "batch_id": None,
           "closed": [], "refused": [], "offered": [], "proposed": [], "n_proposed": 0,
           "receipt_line": "",
           "n_scheduling_open": p["n_scheduling_open"],
           "n_scheduling_observed": p["n_scheduling_observed"],
           "yield": {"book": f"{n_book}/{p['n_scheduling_open']}",
                     "observed": f"{n_obs}/{p['n_scheduling_observed']}"}}
    # cr1#756 - the calendar connector's close mode. Under `propose` every
    # matched book row goes to the confirm list, once, and nothing is offered
    # on probation or closed: the owner confirms. An observed row is not on
    # the book, so the proposal gate refuses its id and promoting it would add
    # a row to the owner's plate only to ask about closing it: it is held,
    # counted, and still closes through the ordinary path if the dial changes.
    close_mode = str(((read or {}).get("dials") or {}).get("close_mode") or "").strip().lower()
    out["close_mode"] = close_mode or None
    out["n_proposed"] = 0
    out["proposed"] = []
    if not apply:
        return out
    if close_mode == "propose":
        try:
            from close_mode_dial import propose_closes
            res = propose_closes(
                workspace_root,
                [{"commitment_id": c["commitment_id"], "title": c.get("title") or "",
                  "primary_thread_id": c.get("primary_thread_id") or "",
                  "score": 1.0, "evidence": _evidence(c),
                  "evidence_ts": c.get("meeting_ts"),
                  "source_ref": c.get("meeting_ref") or f"meeting:{c.get('meeting_seq')}"}
                 for c in p["book"]],
                source_skill=SOURCE_SKILL,
                reason="this calendar is set to ask before closing",
                extra={"calendar_close": True, "exit_route": EXIT_ROUTE})
            out["n_proposed"] = int(res.get("n_proposed") or 0)
            out["proposed"] = list(res.get("proposed") or [])
            out["refused"].extend(res.get("refused") or [])
        except Exception as exc:  # noqa: BLE001 - a refused proposal never takes the job down
            out["refused"].append({"leg": "propose", "error": type(exc).__name__})
        out["n_refused"] = len(out["refused"])
        out["n_observed_held"] = n_obs
        out["mode"] = MODE_PROPOSED
        n_tasks = _propose_tasks(workspace_root, p, out)
        out["receipt_line"] = " ".join(x for x in (
            propose_line(out["n_proposed"] - n_tasks), proposal_line(n_tasks)) if x)
        _log_receipt(workspace_root, out, fired_via=fired_via,
                     receipt_if_empty=receipt_if_empty)
        return out
    # F-5 — split every pair by ITS OWN offer count
    ready, to_offer = [], []
    for tier in ("book", "observed"):
        for c in p[tier]:
            n_off = offers.get((str(c["commitment_id"]), c.get("meeting_seq")), 0)
            (ready if n_off >= CALENDAR_CLOSE_CONFIRM_FIRST_RUNS else to_offer).append((tier, c, n_off))
    # M'S RULING 1 OF THE TEN (2026-09-07) — THE CALENDAR LEG IS ON.
    #
    # CUT-A put this closer behind the transcript pass's switch because both
    # shipped the same week (ruling R-A(ii), the coordinator's call, not M's).
    # M ruled them apart: a meeting with the other side, after the row was
    # captured, is a FACT — nobody's words have to be read for it to be true —
    # and a fact-proved kept promise closes wherever the product notices it,
    # with a receipt and an `undo`, never as an offer. So this leg now reads
    # its OWN key (`commitment_policy.calendar_closes_enabled`, default ON,
    # fail-to-ON); the transcript leg is untouched and stays OFF.
    #
    # Everything else about the fire is unchanged: the per-row probation, the
    # offers, the batch shape, the undo, the observed tier's own reverser.
    from commitment_policy import calendar_closes_enabled
    closes_on = calendar_closes_enabled(workspace_root)
    out["closes_enabled"] = closes_on
    out["n_close_withheld"] = 0
    if ready and not closes_on:  # CUT-A switch: the calendar closer never closes while OFF
        out["n_close_withheld"] = len(ready)
        to_offer.extend(ready)
        ready = []
    for tier, c, n_off in to_offer:
        out["offered"].append({"commitment_id": c["commitment_id"], "meeting_seq": c.get("meeting_seq"),
                               "tier": tier, "n_offers_before": n_off})
    if ready:
        batch_id = batch_id or (BATCH_PREFIX + policy.mint_fire_batch_id(now_iso).split("_", 1)[1])
        out["batch_id"] = batch_id
        for tier, c, _n in ready:
            r = (_close_book_row if tier == "book" else _close_observed_row)(
                workspace_root, c, batch_id=batch_id, now_iso=now_iso)
            if r.get("status") == "closed":
                out["n_closed"] += 1
                if tier == "observed":
                    out["n_closed_from_observed"] += 1
                out["closed"].append(r)
            else:
                out["n_refused"] += 1
                out["refused"].append(r)
    _propose_tasks(workspace_root, p, out)
    out["applied"] = out["n_closed"] > 0
    out["mode"] = MODE_APPLIED if out["n_closed"] else MODE_PROPOSED
    lines = []
    if out["n_closed"]:
        lines.append(receipt_line(out))
    if to_offer:
        nearest = min(CALENDAR_CLOSE_CONFIRM_FIRST_RUNS - 1 - n for _t, _c, n in to_offer)
        lines.append(offer_line(sum(1 for t, _c, _n in to_offer if t == "book"),
                                sum(1 for t, _c, _n in to_offer if t == "observed"),
                                min_remaining=max(0, nearest),
                                closes_enabled=closes_on))
    lines.append(proposal_line(out["n_proposed"]))
    out["receipt_line"] = " ".join(x for x in lines if x)
    _log_receipt(workspace_root, out, fired_via=fired_via,
                     receipt_if_empty=receipt_if_empty)
    return out


def main(argv: Optional[list] = None) -> int:
    import argparse
    import json as _json
    parser = argparse.ArgumentParser(description="Command Room calendar-close job (POLICY1-B DD-7)")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--now", default=None)
    parser.add_argument("--fired-via", default=None,
                        help="the seat decides when nothing is said (receipts.effective_fired_via); a literal default here IS an explicit value by the time the resolver sees it")
    parser.add_argument("--triggered-by", default=None,
                        help="the surface that asked for this run")
    args = parser.parse_args(argv)
    # FIX3 F3-6: export what this run was asked by, so every composer
    # below reads it from one place instead of being threaded through
    # a dozen signatures.
    if getattr(args, "triggered_by", None):
        os.environ["CR_TRIGGERED_BY"] = str(args.triggered_by)
    print(_json.dumps(run_calendar_close_job(args.workspace, apply=args.apply, now_iso=args.now,
                                             fired_via=args.fired_via), indent=2, default=str))
    return 0


__all__ = ["JOB_ID", "RECEIPT_TYPE", "SOURCE_SKILL", "EXIT_ROUTE",
           "CALENDAR_WINDOW_DAYS",
           "CALENDAR_CLOSE_CONFIRM_FIRST_RUNS", "OBSERVED_CLOSE_CHANGE_CLASS",
           "plan", "prior_runs", "offers_so_far", "run_calendar_close_job", "offer_line",
           "receipt_line", "reverse_observed_close"]

if __name__ == "__main__":
    sys.exit(main())
