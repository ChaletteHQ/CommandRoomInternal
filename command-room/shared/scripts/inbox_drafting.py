#!/usr/bin/env python3
"""In-depth replies drafted through the working day (cr1#2209).

The owner described it twice on the 2026-11-25 calls, and ruled it the first
piece after version 1 (2026-12-01): a task of its own runs every hour on
weekdays (8:00 to 17:00, the last run covering up to 6 PM), separate from the
Update, which stays fast. Each run drafts in-depth replies in the owner's
voice for the replies that merit one, AT MOST `DRAFT_CAP` a run and never
padded to it, in this order:

  pinned     what the owner put in the Inbox's Focus ("Yours",
             `config/inbox_focus`), in the order pinned;
  urgent     replies on `feed/urgent`, in its ranked order;
  suggested  the Inbox's Suggested rule (`ibfSuggested` on the page): a reply
             that needs the owner, not pinned,
             a reply or meeting ask first, then newest, up to `SUGGESTED_CAP`;
  other      any other reply that needs the owner, by the run's score, then
             newest.

A thread the owner set aside with Not now is drafted in no bucket until a
newer message or its end date, and a thread held from view is never drafted.
A thread already drafted for its newest inbound message is not drafted again,
so each run carries on down the list; a new pin goes first at the next run.
A mail the owner has already opened can still be drafted (the run's read
takes read mail too). Nothing shows while a draft is being written: the
drafts land in `feed/drafts` when the run finishes, and the page then says
"Draft ready". This module never sends and never saves to the mailbox's
Drafts: the owner's own Send or Draft on the page is the only door to the
mailbox, as for every draft the Hub holds.

`pick_drafts` chooses the run's threads from plain inputs and reads nothing;
`drafts_doc` merges the run's finished drafts into `feed/drafts` as the run
writes it back. Both write nothing.
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Dict, Iterable, List, Optional

#: The most a run drafts (the owner: "up to five", "not five every time").
DRAFT_CAP = 5
#: The Inbox shows five suggestions (`IBF_SHOW` on the page).
SUGGESTED_CAP = 5
#: The order the buckets are taken in (the owner's own order).
BUCKETS = ("pinned", "urgent", "suggested", "other")
#: How long a finished draft is kept on `feed/drafts` without the thread
#: moving; the read the run makes reaches fourteen days back.
KEEP_DAYS = 14
#: The most drafts `feed/drafts` holds; the oldest go first past it.
DOC_CAP = 40
#: The Inbox Focus key for a thread (`ibfKey` on the page).
FOCUS_PREFIX = "F:"
#: A bracketed blank: the inbox feed's own rule (`cockpit_helpers._BLANK_RE`,
#: pinned equal by the suite), so the two never disagree on a draft.
BLANK_RE = re.compile(r"\[[A-Za-z][A-Za-z ,/'-]{0,40}\]")
#: The words the page shows on an item whose draft has landed.
DRAFT_READY_LABEL = "Draft ready"


def _ts(value: Any) -> Optional[_dt.datetime]:
    if not value:
        return None
    try:
        t = _dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def _epoch(value: Any) -> float:
    t = _ts(value)
    return t.timestamp() if t else 0.0


def _stamp(when: _dt.datetime) -> str:
    return when.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now(now_iso: Optional[str]) -> _dt.datetime:
    return _ts(now_iso) or _dt.datetime.now(_dt.timezone.utc)


def _tid(value: Any) -> str:
    return str(value or "").strip()


def eligible(thread: Dict[str, Any]) -> bool:
    """A thread a reply can be drafted on: a reply (not an invitation and not
    noise), whose newest message is not the owner's own, not taken off the
    surface by the read (a sibling already answered it), with ids to key it."""
    if not isinstance(thread, dict) or not _tid(thread.get("thread_id")):
        return False
    if str(thread.get("kind") or "email_reply") != "email_reply":
        return False
    if thread.get("from_me") is True or thread.get("suppressed") or thread.get("cc_only") is True:
        return False
    # review S2 of #2405: a thread held from view (someone on it off limits, or
    # the list unreadable, ruling 215) is never drafted, whatever the read passed
    if thread.get("held") or thread.get("off_limits") is True:
        return False
    return True


def _not_now(focus_doc: Dict[str, Any], key: str, ts: Any, now: _dt.datetime) -> bool:
    """The page's Not now (`ibfStore.notNow`): set aside until `until`, unless
    a newer message in the thread has come since it was pressed."""
    for x in (focus_doc.get("notnow") if isinstance(focus_doc.get("notnow"), list) else []):
        if not isinstance(x, dict) or x.get("key") != key:
            continue
        until = _ts(x.get("until"))
        if not until or until <= now:
            continue
        if ts and x.get("mts") and _epoch(ts) > _epoch(x.get("mts")):
            continue
        return True
    return False


def _drafted_for(drafted: Dict[str, Any], thread: Dict[str, Any]) -> bool:
    """Already drafted for this thread's newest inbound message: the run's own
    earlier draft (`feed/drafts`) or a deep reply the morning run wrote."""
    if thread.get("has_draft") is True or thread.get("draft"):
        return True
    d = drafted.get(_tid(thread.get("thread_id")))
    if not isinstance(d, dict):
        return False
    mid = _tid(thread.get("message_id"))
    return not mid or _tid(d.get("message_id")) == mid


def pick_drafts(threads: Iterable[Dict[str, Any]], *, focus_doc: Optional[Dict[str, Any]] = None,
                urgent_rows: Optional[Iterable[Dict[str, Any]]] = None,
                drafts: Optional[Dict[str, Any]] = None, now_iso: Optional[str] = None,
                cap: int = DRAFT_CAP) -> Dict[str, Any]:
    """COMPUTE. The threads this run drafts, in order, at most `cap`, never padded.

    `threads` is the run's own read, one dict per thread as the inbox read
    fills it (`thread_id`, `message_id`, `ts`, `kind`, `from_me`, `needs`,
    `need` (`reply` or `meeting` when the ask is one), `score`, `suppressed`,
    `has_draft`). `focus_doc` is `config/inbox_focus` as the run read it
    (`items` of `{key: "F:<thread_id>", added_at}` and `notnow`);
    `urgent_rows` is `feed/urgent`'s `rows`; `drafts` is `feed/drafts` as the
    run read it. A pinned thread is drafted whether or not the read judged it
    to need the owner (the owner's pin says it does); every other bucket takes
    only a thread that needs the owner.

    Answers `{picks, n_picked, n_eligible, counts}`: `picks` a list of
    `{thread_id, message_id, bucket}` in drafting order; `counts` how many
    were picked from each bucket."""
    now = _now(now_iso)
    focus_doc = focus_doc if isinstance(focus_doc, dict) else {}
    drafted = (drafts or {}).get("drafts") if isinstance((drafts or {}).get("drafts"), dict) else {}
    cap = max(0, min(int(cap or 0), DRAFT_CAP))
    by_id: Dict[str, Dict[str, Any]] = {}
    for t in threads or []:
        if eligible(t) and _tid(t.get("thread_id")) not in by_id:
            by_id[_tid(t["thread_id"])] = t
    # Coord M30's ruling on review S1 of #2405: Not now holds in every bucket, so
    # the hourly task never drafts mail the owner set aside (adding a pin lifts it)
    open_ = {k: t for k, t in by_id.items() if not _drafted_for(drafted, t)
             and not _not_now(focus_doc, FOCUS_PREFIX + k, t.get("ts"), now)}
    picks: List[Dict[str, Any]] = []
    taken: set = set()

    def take(tid: str, bucket: str) -> None:
        if len(picks) >= cap or tid in taken or tid not in open_:
            return
        taken.add(tid)
        picks.append({"thread_id": tid, "message_id": _tid(open_[tid].get("message_id")) or None, "bucket": bucket})

    pinned = []
    for x in (focus_doc.get("items") if isinstance(focus_doc.get("items"), list) else []):
        key = str((x or {}).get("key") or "") if isinstance(x, dict) else ""
        if key.startswith(FOCUS_PREFIX) and key[len(FOCUS_PREFIX):]:
            pinned.append(key[len(FOCUS_PREFIX):])
    for tid in pinned:
        take(tid, "pinned")
    needs = {k: t for k, t in open_.items() if t.get("needs") is True}
    for r in urgent_rows or []:
        if isinstance(r, dict) and r.get("action") in ("reply", None) and str(r.get("kind") or "email_reply") == "email_reply":
            tid = _tid(r.get("thread_id"))
            if tid in needs:
                take(tid, "urgent")
    pinned_set = set(pinned)
    sug = [t for k, t in by_id.items() if t.get("needs") is True and k not in pinned_set
           and not _not_now(focus_doc, FOCUS_PREFIX + k, t.get("ts"), now)]
    sug.sort(key=lambda t: (0 if str(t.get("need") or "") in ("reply", "meeting") else 1, -_epoch(t.get("ts")), _tid(t.get("thread_id"))))
    for t in sug[:SUGGESTED_CAP]:
        take(_tid(t["thread_id"]), "suggested")
    rest = sorted(needs.values(), key=lambda t: (-float(t.get("score") or 0), -_epoch(t.get("ts")), _tid(t.get("thread_id"))))
    for t in rest:
        take(_tid(t["thread_id"]), "other")
    counts = {b: sum(1 for p in picks if p["bucket"] == b) for b in BUCKETS}
    return {"picks": picks, "n_picked": len(picks), "n_eligible": len(open_), "counts": counts}


_DRAFT_FIELDS = ("message_id", "to", "cc", "subject", "body", "voice_block_sha256", "voice_rules_sha256", "voice_source")


def drafts_doc(previous: Optional[Dict[str, Any]], new_drafts: Iterable[Dict[str, Any]], *,
               threads: Optional[Iterable[Dict[str, Any]]] = None, now_iso: Optional[str] = None,
               run_id: str = "") -> Dict[str, Any]:
    """COMPUTE. `feed/drafts` as the run writes it back.

    `previous` is the document as the run read it; `new_drafts` the run's
    finished drafts, each `{thread_id, message_id, to, cc, subject, body,
    bucket}` with the voice stamps `load_draft_constraints` answered. A draft
    with no body, or one holding a bracketed blank, is not kept. `threads` is
    the run's read: a kept draft whose thread now ends with the owner's own
    message (answered), or has a newer inbound message than the one drafted
    for (the draft is out of date; the thread qualifies again), is dropped.
    Drafts older than `KEEP_DAYS` go, and past `DOC_CAP` the oldest go.

    Answers `{generated_at, run_id, drafts: {thread_id: {...}}, n_drafts,
    n_new, n_dropped}`. Writes nothing."""
    now = _now(now_iso)
    old = (previous or {}).get("drafts") if isinstance((previous or {}).get("drafts"), dict) else {}
    seen = {}
    for t in threads or []:
        if isinstance(t, dict) and _tid(t.get("thread_id")):
            seen[_tid(t["thread_id"])] = t
    kept: Dict[str, Dict[str, Any]] = {}
    dropped = 0
    for tid, d in old.items():
        if not isinstance(d, dict):
            dropped += 1
            continue
        t = seen.get(tid)
        stale = t is not None and (t.get("from_me") is True or (_tid(t.get("message_id")) and _tid(t.get("message_id")) != _tid(d.get("message_id"))))
        # review N1 of #2405: a draft with no date of its own is treated as aged
        when = _ts(d.get("drafted_at"))
        aged = when is None or (now - when).total_seconds() > KEEP_DAYS * 86400
        if stale or aged:
            dropped += 1
            continue
        kept[tid] = d
    n_new = 0
    for d in new_drafts or []:
        if not isinstance(d, dict):
            continue
        tid, body = _tid(d.get("thread_id")), str(d.get("body") or "").strip()
        if not tid or not body or _has_blank(body) or _has_blank(str(d.get("subject") or "")):
            continue
        row = {k: d.get(k) for k in _DRAFT_FIELDS}
        row["to"] = [str(x) for x in (d.get("to") if isinstance(d.get("to"), list) else [d.get("to")] if d.get("to") else [])]
        row["cc"] = [str(x) for x in (d.get("cc") if isinstance(d.get("cc"), list) else [d.get("cc")] if d.get("cc") else [])]
        row["body"] = body
        row["bucket"] = d.get("bucket") if d.get("bucket") in BUCKETS else "other"
        row["drafted_at"] = _stamp(now)
        kept[tid] = row
        n_new += 1
    if len(kept) > DOC_CAP:
        order = sorted(kept, key=lambda k: (_epoch(kept[k].get("drafted_at")), k))
        for k in order[:len(kept) - DOC_CAP]:
            kept.pop(k)
            dropped += 1
    return {"generated_at": _stamp(now), "run_id": str(run_id or ""), "drafts": kept,
            "n_drafts": len(kept), "n_new": n_new, "n_dropped": dropped}


def _has_blank(text: str) -> bool:
    """A bracketed placeholder (`[date]`, `[name]`): the same rule every Hub
    draft holds to, so such a draft is never kept."""
    return bool(BLANK_RE.search(text or ""))


# ---------------------------------------------------------------------------
# cr1#2209 part B: the weekend stand-down. Hub Drafts fires every day
# ("0 8-17 * * *"): a weekday-only cron crosses UTC midnight for every US seat
# west of Central and the scheduler refuses it, and no fixed split survives
# daylight saving. So the run itself stands down on a local Saturday or Sunday,
# first thing, with no read and no write but its one receipt.

#: The one line a weekend fire ends with, and its receipt's counts.
WEEKEND_LINE = "Weekend: no replies drafted."
WEEKEND_COUNTS = {"drafts": {"stood_down": "weekend"}}


def weekend_stand_down(workspace_root, now_iso: Optional[str] = None) -> Dict[str, Any]:
    """READ. Is it Saturday or Sunday where the owner is? `{stand_down, day,
    line, counts}`. Only a day the workspace's own zone says is a weekend
    stands down: a zone that cannot be read drafts as on a weekday (a draft
    never sends; a guess in UTC would stand down on a Friday afternoon in the
    west). Never raises."""
    try:
        from tz import load_workspace_tz, zone_fell_back
        zone = load_workspace_tz(str(workspace_root))
        if zone_fell_back(zone):
            zone = None   # no tz database here: UTC is a guess, not the owner's day
    except Exception:  # noqa: BLE001 - unreadable: draft as on a weekday
        zone = None
    if zone is None:
        return {"stand_down": False, "day": "", "line": "", "counts": {}}
    local = _now(now_iso).astimezone(zone)
    weekend = local.weekday() >= 5
    return {"stand_down": weekend, "day": local.strftime("%A"),
            "line": WEEKEND_LINE if weekend else "",
            "counts": dict(WEEKEND_COUNTS) if weekend else {}}


# ---------------------------------------------------------------------------
# cr1#2209 part B: what Hub Drafts calls through the door. Each screens the
# run's read against the owner's off-limits list and the page's own presses,
# then hands the plain inputs to the functions above. Reads only; writes nothing.

#: The page's own keys for a mail line (`landedClearKey`, `landedLiveKey`).
_PAGE_KEY_PREFIXES = ("T:", "L:mail:")
#: The Inbox presses that settle a thread on the page (`INBOX_VERBS`).
_PAGE_INBOX_VERBS = ("send", "draft", "snooze")


def _addr(value: Any) -> str:
    s = str(value or "").strip().lower()
    m = re.search(r"<([^<>@\s]+@[^<>\s]+)>", s)
    return (m.group(1) if m else s).strip("<> ")


def _addrs(value: Any) -> List[str]:
    vals = value if isinstance(value, list) else [value] if value else []
    return [a for a in (_addr(v) for v in vals) if "@" in a]


def screen_threads(workspace_root, threads: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """READ. Review notes on #2405 for part B: every thread on which the
    sender, or anyone on its To or Cc, is off limits is marked `held`; and
    every thread is held while the off-limits list or the people record cannot
    be read (rulings 205 and 215: an unreadable list is no answer, never
    "nobody"). Answers `{threads, n_held, unreadable}`; the threads are copies."""
    out = [dict(t) for t in threads or [] if isinstance(t, dict)]
    try:
        import account_scope_gate as asg
        unreadable = not asg.off_limits_readable(workspace_root)
        off = asg.off_limits_senders(workspace_root)
        pids = asg.off_limits_person_ids(workspace_root, off) if not unreadable else set()
        if off is getattr(asg, "UNREADABLE", object()) or pids is getattr(asg, "UNREADABLE", object()):
            unreadable = True
    except Exception:  # noqa: BLE001 - held, never "nobody"
        asg, off, pids, unreadable = None, set(), set(), True
    n_held = 0
    for t in out:
        hit = unreadable
        if not hit:
            people = [_addr(t.get("sender_email") or t.get("sender"))] + _addrs(t.get("to")) + _addrs(t.get("cc"))
            hit = any(a in (off or set()) for a in people if a) or (
                bool(t.get("sender_person_id")) and str(t.get("sender_person_id")) in (pids or set()))
        if hit:
            t["held"] = True
            n_held += 1
    return {"threads": out, "n_held": n_held, "unreadable": unreadable}


def page_done(choices: Optional[Iterable[Dict[str, Any]]], now_iso: Optional[str] = None) -> Dict[str, Optional[str]]:
    """COMPUTE. Review notes on #2405 for part B: the threads the owner has
    settled on the page, `{thread_id: the newest message's time the press
    covered, or None}`. A Hub Clear or Later (`hubinbox`, keyed `T:<thread>` or
    `L:mail:<thread>`; a Later only until its `until`) and an Inbox Send, Draft
    or Snooze that the page applied. A press covers the message it was made
    on: mail that came later in the thread is new (`hubState` on the page)."""
    now = _now(now_iso)
    done: Dict[str, Optional[str]] = {}
    for c in choices or []:
        if not isinstance(c, dict) or not c.get("applied"):
            continue
        kind = str(c.get("kind") or "")
        if kind == "hubinbox" and isinstance(c.get("keys"), list):
            if c.get("action") == "later" and not ((_ts(c.get("until")) or now) > now):
                continue
            times = c.get("times") if isinstance(c.get("times"), list) else []
            for i, k in enumerate(c["keys"]):
                k = str(k or "")
                pre = next((p for p in _PAGE_KEY_PREFIXES if k.startswith(p)), None)
                if not pre or not k[len(pre):]:
                    continue
                seen = times[i] if i < len(times) else None
                tid = k[len(pre):]
                if tid not in done or _epoch(seen) > _epoch(done[tid]):
                    done[tid] = seen
        elif kind == "inbox" and c.get("action") in _PAGE_INBOX_VERBS and _tid(c.get("thread_id")):
            tid = _tid(c["thread_id"])
            seen = c.get("applied_at") or c.get("created_at")
            if tid not in done or _epoch(seen) > _epoch(done[tid]):
                done[tid] = seen
    return done


def pick_for_run(workspace_root, threads: Iterable[Dict[str, Any]], *, focus_doc=None, urgent_rows=None,
                 drafts=None, choices=None, now_iso: Optional[str] = None) -> Dict[str, Any]:
    """READ/COMPUTE. Hub Drafts' pick: the read screened (`screen_threads`),
    the threads the page settled taken out (`page_done`, unless a newer message
    came since), then `pick_drafts`. Answers its answer plus `n_held`,
    `n_page_done` and `unreadable`. Writes nothing."""
    sc = screen_threads(workspace_root, threads)
    done = page_done(choices, now_iso)
    kept, n_done = [], 0
    for t in sc["threads"]:
        tid = _tid(t.get("thread_id"))
        if tid in done and (done[tid] is None or not t.get("ts") or _epoch(t.get("ts")) <= _epoch(done[tid])):
            n_done += 1
            continue
        kept.append(t)
    res = pick_drafts(kept, focus_doc=focus_doc, urgent_rows=urgent_rows, drafts=drafts, now_iso=now_iso)
    res.update(n_held=sc["n_held"], n_page_done=n_done, unreadable=sc["unreadable"])
    return res


def keep_for_run(workspace_root, previous, new_drafts, *, threads=None, now_iso: Optional[str] = None,
                 run_id: str = "", started_at: Optional[str] = None,
                 first_landed_at: Optional[str] = None) -> Dict[str, Any]:
    """READ/COMPUTE. Hub Drafts' write-back: `drafts_doc` with every draft to
    someone off limits left out (its To or Cc screened as its thread is), and a
    kept draft whose thread is now held dropped. Answers `drafts_doc`'s answer
    plus `n_screened`. Writes nothing: the run sets it on `feed/drafts`.

    cr1#2191: the run lands its first finished draft early through this same
    call (`new_drafts` holding only it, `previous` as the run read it), so it
    passes the same screens, then lands them all through it at the end, from
    the same `previous`. With `started_at` (when the run began drafting, noted after its pick) and at least one
    new draft kept, it answers `first_draft_at_s`: the seconds to
    `first_landed_at` (when the early draft landed), or to `now_iso` when none
    landed early. Nothing when either time cannot be read."""
    sc = screen_threads(workspace_root, threads)
    held = {_tid(t.get("thread_id")) for t in sc["threads"] if t.get("held")}
    # Review S1 of #2425: the kept drafts are screened by their own To and Cc
    # too, so one whose thread this run did not read (newest 50, 14 days) and
    # whose recipient has since gone off limits, or any while the list cannot
    # be read, is dropped rather than kept for up to 14 days.
    old = (previous or {}).get("drafts") if isinstance((previous or {}).get("drafts"), dict) else {}
    probe = screen_threads(workspace_root, [{"thread_id": _tid(d.get("thread_id")), "to": d.get("to"), "cc": d.get("cc")}
                                            for d in new_drafts or [] if isinstance(d, dict)]
                           + [{"thread_id": _tid(k), "to": v.get("to"), "cc": v.get("cc")}
                              for k, v in old.items() if isinstance(v, dict)])
    held |= {_tid(t.get("thread_id")) for t in probe["threads"] if t.get("held")}
    fresh = [d for d in new_drafts or [] if isinstance(d, dict) and _tid(d.get("thread_id")) not in held]
    prev = dict(previous or {})
    if isinstance(prev.get("drafts"), dict):
        prev["drafts"] = {k: v for k, v in prev["drafts"].items() if k not in held}
    n_screened = (len(new_drafts or []) - len(fresh)) + (len((previous or {}).get("drafts") or {}) - len(prev.get("drafts") or {}))
    out = drafts_doc(prev, fresh, threads=threads, now_iso=now_iso, run_id=run_id)
    out["n_dropped"] += len((previous or {}).get("drafts") or {}) - len(prev.get("drafts") or {})
    out["n_screened"] = n_screened
    if started_at and out.get("n_new"):
        first_s = _seconds_between(started_at, first_landed_at or now_iso)
        if first_s is not None:
            out["first_draft_at_s"] = first_s   # cr1#2191 acceptance 6
    return out


def _seconds_between(start: Any, end: Any) -> Optional[int]:
    """Whole seconds from `start` to `end` (ISO instants), or None when either
    cannot be read or the span is negative."""
    a, b = _ts(start), _ts(end)
    if a is None or b is None or b < a:
        return None
    return int((b - a).total_seconds())
