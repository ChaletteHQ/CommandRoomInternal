#!/usr/bin/env python3
"""hub_meeting.py: a meeting's live prep page on the Hub, saved (cr1#1632
slice 1, design E1).

WHY THIS EXISTS
The owner goes through a meeting's brief on the Hub while the meeting runs:
he picks an option on each decision, ticks the questions he asked and types
what was said, and ticks the points he covered. All of that stays in the
page's own store until he presses "Meeting done, save this". That press is
one choice (`kind` `meeting`, `action` `save`); Apply writes it here, through
the writers that already own each record, and one Undo (`action` `undo`)
takes the whole save back.

  * a picked decision:   a `decision` row in decision-log's own shape
                         (`meeting_capture.build_decision_event`, source
                         `decision-log`), through the one append path;
  * a question answered: one fact on the person the meeting is with
                         (`people_writer.record_person_fact`, the owner's
                         own word, sourced to the press), as the Hub's Add
                         context on a person does;
  * a point covered:     kept on the save's own row; it closes nothing;
  * what is left:        the decisions not picked, the questions not
                         answered and the points not covered, kept on the
                         save's own row as `carried`, which the next brief
                         with that person reads (`carried_points`).

Each save appends ONE `hub_meeting_saved` row naming what it wrote. The
Undo is judged against that row: each fact it wrote is retracted through the
registered reverser (`brain_undo.REVERSERS["entity_fact_structured"]`), what
it carried no longer carries, and a second `hub_meeting_saved` row records
the Undo. The decisions it recorded STAY: a decision has no reverser, and
marking one `decision_superseded` with nothing in its place is forbidden
(meeting-notes, the 2026-09-07 rule; brain_undo LEDGERFENCE1), so the Undo's
line names them as kept. A save already applied answers from its first row.

The off-limits wall holds: a person the owner put off limits is never named
on a decision, never given a fact, and never carries a point; the save says
so in general words and names nobody.

Nothing here sends anything. stdlib only.
"""
from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

EVENT = "hub_meeting_saved"
SOURCE_SKILL = "cockpit"
DECISION_SOURCE = "decision-log"
REF = "user:hub_meeting"
FACT_CATEGORY = "other"
FACT_UNDO_REASON = "Meeting save taken back on the Command Room Hub"
#: The caps on what one save carries (the page sends no more; a longer list is cut).
LIST_CAP = 30
TEXT_CAP = 300
TITLE_CAP = 200

SAVED_LINE = "Saved {what}. {carry}"
NOTHING_LINE = "Nothing was picked, ticked or answered, so nothing was saved."
CARRY_LINE = "{n} carried to the next brief."
NO_CARRY_LINE = "Nothing is left to carry."
NO_PERSON_LINE = ("The answers stay with the meeting: it is not clear which one person said them, "
                  "so none was added to a person.")
#: cr1#1874: a personal tie on the meeting walls it as an off-limits attendee does (decision 68, 147n).
WALLED_LINE = ("Someone on this meeting is off limits or on your personal side, so the answers and what is left "
               "were not saved; your decisions were.")
WALL_UNREAD_LINE = "The answers and what is left were not saved just now; your decisions were."
#: cr1#1858: an answer whose words name someone who cannot be named here (or whose words could not be checked)
ANSWER_HELD_LINE = ("{n} named someone who cannot be named here, or could not be checked, so {it} saved as asked, "
                    "without the answer.")
PERSONAL_LINE = "A meeting on your personal calendar is not saved from the Hub; nothing was written."
#: cr1#1866 (decision 147u): notes whose words name someone who cannot be named here are not saved; the rest are
HELD_LINE = "{n} named someone who cannot be named here, or could not be checked, so {it} not saved."
#: cr1#1866: every note named someone hidden, or who is hidden could not be read: nothing is written, and the
#: page keeps what was typed, so the save can be pressed again
ALL_HELD_LINE = "Every note named someone who cannot be named here, or could not be checked, so nothing was saved."
SCREEN_UNREAD_LINE = "Nothing was saved just now. Try again after the next Update."
GONE_LINE = "That save is not on your book; nothing was written."
UNDONE_LINE = "That save was already taken back; nothing was written."
UNDO_LINE = "Took back the save for {title}."
DECISIONS_KEPT_LINE = ("The {n} you picked {stay} on your book: a decision gives way only to a newer one, "
                       "so record the new one to change it.")
UNDO_FAILED_LINE = "The save for {title} could not be taken back in full; say undo in a chat."
SAVE_FAILED_LINE = ("The save for {title} did not finish; what it wrote before it stopped stays on your book. "
                    "Say undo in a chat to take it back.")
ALREADY_LINE = ("This meeting is already saved; nothing more was written. "
                "Take that save back first to save it again.")
NOBODY_CARRY_LINE = "Nothing carries: nobody on this meeting is on file, so no next brief would read it."
NO_MEETING_LINE = "That press names no meeting; nothing was written."
UNKNOWN_LINE = "That is not something the meeting page saves; nothing was written."


def _events_path(root: Path) -> Path:
    return root / "_hq" / "data" / "events.jsonl"


def _events(root: Path) -> List[dict]:
    from events_io import load_events_owner_scoped
    return list(load_events_owner_scoped(str(root))[0])


def _clean(value: Any, cap: int = TEXT_CAP) -> str:
    return " ".join(str(value or "").split())[:cap]


def _list(value: Any, cap: int = LIST_CAP) -> List[Any]:
    return list(value)[:cap] if isinstance(value, list) else []


def _saves(evs: List[dict]) -> List[dict]:
    return [e for e in evs if isinstance(e, dict) and e.get("type") == EVENT and isinstance(e.get("data"), dict)]


#: cr1#1694, review: the failed-Undo wording as rows written before the
#: `failed` marker carry it, frozen so a later change to UNDO_FAILED_LINE
#: never makes an older failed row read as a take-back that held.
_OLD_UNDO_FAILED = "The save for {title} could not be taken back in full;"


def _said_title(root: Path, title: str) -> str:
    """cr1#1867 (owner ruling 149a): a meeting's title as a line read back from the book may say it: "the
    meeting" when it names someone hidden now (the drafts' screen in title mode) or when that cannot be
    told. A title saved before someone was put off limits is judged as it is read, not as it was written."""
    try:
        import followup_draft as fd

        hw = fd.hidden_words(root)
        return "the meeting" if fd.title_hidden(title, hw) else title
    except Exception:  # noqa: BLE001 - fail closed
        return "the meeting"


def _undo_failed(d: dict) -> bool:
    """cr1#1694: an Undo row whose take-back failed (a fact could not be
    removed). Marked `failed` since; an older row is known by its line."""
    if d.get("failed") is True:
        return True
    title = str(d.get("title") or "the meeting")
    return str(d.get("line") or "").startswith(_OLD_UNDO_FAILED.format(title=title))


def _retracted(events: List[dict]) -> set:
    """The fact seqs a retraction row takes back (`entity_fact_retracted`)."""
    out = set()
    for e in events or []:
        if isinstance(e, dict) and e.get("type") == "entity_fact_retracted":
            try:
                out.add(int((e.get("data") or {}).get("retracts_seq")))
            except (TypeError, ValueError):
                continue
    return out


def _undone(saves: List[dict], retracted: Optional[set] = None) -> set:
    """The saves taken back. cr1#1694: one whose Undo failed still stands
    (its facts may still be on the person), so a fresh save answers already
    and the feed keeps it, with the failure, until a take-back holds: a
    retry from the page, or every fact the save wrote retracted since (an
    undo in a chat writes the retractions, never a Hub Undo row)."""
    gone = retracted or set()
    seqs = {str(e["data"].get("hub_choice")): e["data"].get("fact_seqs") or []
            for e in saves if not e["data"].get("undoes_choice")}

    def _held(d: dict) -> bool:
        if not _undo_failed(d):
            return True
        try:
            return all(int(q) in gone for q in seqs.get(str(d.get("undoes_choice")), []))
        except (TypeError, ValueError):
            return False
    return {str(e["data"].get("undoes_choice")) for e in saves
            if e["data"].get("undoes_choice") and _held(e["data"])}


def _failed_undo(saves: List[dict], press_id: str) -> Optional[dict]:
    """The newest failed Undo of `press_id`, or None."""
    return next((e["data"] for e in reversed(saves) if str(e["data"].get("undoes_choice") or "") == press_id
                 and _undo_failed(e["data"])), None)


def _off_limits(root: Path) -> Optional[set]:
    try:
        from account_scope_gate import off_limits_person_ids, off_limits_readable
        # cr1#1830: an unreadable off-limits list is unknown, never "nobody"
        if not off_limits_readable(str(root)):
            return None
        # cr1#1939: `UNREADABLE` (the people record cannot be read) also
        # raises in the comprehension below; said here, not relied on
        from account_scope_gate import UNREADABLE
        got = off_limits_person_ids(str(root))
        if got is UNREADABLE:
            return None
        return {str(i) for i in got}
    except Exception:  # noqa: BLE001 - unknown: fail closed
        return None


_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _ws_tz(root: Any):
    """The workspace's zone (entities.json `workspace.user_timezone`), or None."""
    try:
        from tz import load_workspace_tz
        return load_workspace_tz(str(root))
    except Exception:  # noqa: BLE001 - no zone: starts are read as written
        return None


def _when(t: str, tz: Any):
    """A start as a moment: an offset-less one is read in the workspace's zone
    (review round 3), else in UTC; None when it does not parse."""
    try:
        d = _dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo is not None else d.replace(tzinfo=tz or _dt.timezone.utc)


def _day(t: str, tz: Any) -> str:
    """A start's calendar day in the workspace's zone (the feed sends an
    all-day start as its local midnight in UTC, which east of UTC is the day
    before); as written when there is no zone or it does not parse."""
    if _DATE_ONLY.match(t):
        return t
    d = _when(t, tz)
    return d.astimezone(tz).date().isoformat() if d is not None and tz is not None else t[:10]


def _same_start(a: Any, b: Any, tz: Any = None) -> bool:
    """Two starts name the same moment (to the minute), however spelled. A
    date-only start (an all-day meeting) matches on its day, the other start's
    day read in the workspace's zone `tz`."""
    sa, sb = str(a or "").strip(), str(b or "").strip()
    if not sa or not sb:
        return False
    if _DATE_ONLY.match(sa) or _DATE_ONLY.match(sb):
        return _day(sa, tz) == _day(sb, tz)

    def norm(t):
        d = _when(t, tz)
        return d.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M") if d is not None else t[:16]
    return norm(sa) == norm(sb)


def _receipt(evs: List[dict], meeting_id: str, start: Any = "", tz: Any = None) -> dict:
    """The meeting's newest `prep_brief` receipt for THIS occurrence (the
    calendar id is shared across a recurring series, so its `meeting_start`
    must match when both are known); else the newest for the id."""
    best, any_ = {}, {}
    for e in evs:
        d = e.get("data") if isinstance(e, dict) and isinstance(e.get("data"), dict) else {}
        if e.get("type") != "prep_brief" or str(d.get("meeting_id") or "") != meeting_id:
            continue
        any_ = d
        if not start or not d.get("meeting_start") or _same_start(d.get("meeting_start"), start, tz):
            best = d
    return best or ({} if start and any_.get("meeting_start") else any_)


def _attendees(evs: List[dict], meeting_id: str, start: Any = "", owner: str = "", tz: Any = None) -> List[str]:
    """The people the occurrence's brief was written for, the owner never
    among them (he is on every meeting; a fact or a carried point of his own
    would follow him into every other brief)."""
    d = _receipt(evs, meeting_id, start, tz)
    return [str(p) for p in d.get("attendee_person_ids") or [] if str(p).strip() and str(p) != str(owner or "")]


def _names(root: Path, ids: List[str]) -> Dict[str, str]:
    try:
        from entities_io import entities_collection, read_entities_json
        people = entities_collection(read_entities_json(root / "_hq" / "data" / "entities.json"), "people")
    except Exception:  # noqa: BLE001 - no names: nobody is matched by name
        return {}
    want = set(ids)
    return {str(p.get("id")): str(p.get("canonical_name") or "") for p in people
            if isinstance(p, dict) and str(p.get("id")) in want}


_ARROW = re.compile(r"^\s*(?:\u2192|->)\s*([^:]{1,80}):\s*")


def _who_said(q: str, people: List[str], names: Dict[str, str], sole: bool = True) -> str:
    """The one person an answer is about: the question's own "-> Name:" when
    it names exactly one of them, else the only person on the meeting (only
    when `sole`: nobody else is on it, on file or not); "" when it is not
    clear."""
    m = _ARROW.match(q or "")
    if m:
        key = m.group(1).strip().lower()
        hits = [p for p in people if names.get(p) and (names[p].lower() == key or names[p].lower().split()[0] == key)]
        return hits[0] if len(hits) == 1 else ""
    return people[0] if sole and len(people) == 1 else ""


def _append(root: Path, ev: dict) -> dict:
    from event_gate import append_event
    landed = append_event(_events_path(root), ev, holder="cockpit_helpers")
    return (landed[0] if isinstance(landed, list) and landed else {}) or {}


def apply_one(workspace_root, c: Dict[str, Any], actor: str) -> Dict[str, Any]:
    """WRITE. One meeting-page press as `plan_apply` planned it (`kind`
    `meeting`; `action` `save` or `undo`). Answers `{outcome, line, ...}`."""
    root = Path(str(workspace_root))
    verb = str(c.get("action") or "").strip().lower()
    choice_id = str(c.get("id") or "").strip()
    inp = c.get("input") if isinstance(c.get("input"), dict) else {}
    evs = _events(root)
    saves = _saves(evs)
    done = next((e for e in saves if str(e["data"].get("hub_choice")) == choice_id), None)
    if done is None:
        done = next((e for e in evs if isinstance(e, dict) and e.get("type") in (WRAP_EVENT, APPLY_EVENT)
                     and str((e.get("data") or {}).get("hub_choice")) == choice_id), None)
    if done is not None:
        # cr1#1694, review: the same failed Undo press again answers as it did
        # the first time (error), so the page never reads it as a take-back
        failed = bool(done["data"].get("undoes_choice")) and _undo_failed(done["data"])
        # cr1#1787 part D: an Apply that could not make every choice answers as it did the first time
        failed = failed or (done.get("type") == APPLY_EVENT and bool(done["data"].get("not_done")))
        again = {"outcome": "error" if failed else "applied", "line": str(done["data"].get("line") or ""),
                 "replayed": True, "seq": done.get("seq")}
        # part D review (A, i): a replayed partial Apply carries the stored `not_done`, so the page
        # re-chooses those choices instead of showing only the line; and says it partly landed
        nd = done["data"].get("not_done") if done.get("type") == APPLY_EVENT else None
        if isinstance(nd, list) and nd:
            again["not_done"] = nd
            again["light_line"] = light_line(again["line"])
            if done["data"].get("wrote") or done["data"].get("wrong"):
                again["partial"] = True
        return again
    if verb == "save":
        return _save(root, c, inp, choice_id, actor, evs)
    if verb == "undo":
        return _undo(root, str(inp.get("press") or "").strip(), choice_id, actor, saves)
    if verb == "wrap":
        return _wrap(root, c, inp, choice_id, actor, evs)
    if verb == "done":
        # cr1#1787 part D: files the meeting away only; `wrap` stays for released pages
        return _wrap(root, c, inp, choice_id, actor, evs, files_only=True)
    if verb == "meetapply":
        return _meetapply(root, c, inp, choice_id, actor, evs)
    if verb == "unwrap":
        return _unwrap(root, str(inp.get("press") or "").strip(), choice_id, actor, evs)
    if verb in ("skipdraft", "unskipdraft"):
        # cr1#1745: "Don't draft for meetings like this" and its Undo
        import followup_draft

        res = followup_draft.apply_skip(root, action="skip" if verb == "skipdraft" else "unskip",
                                        meeting_id=str(c.get("n") or inp.get("meeting_id") or ""),
                                        title=str(c.get("title") or inp.get("title") or ""),
                                        recurring=inp.get("recurring") is True,
                                        # cr1#2078: the skip names its press; its Undo names what it was drawn from
                                        choice_id=choice_id, back_of=str(inp.get("back_of") or ""),
                                        back_at=str(inp.get("back_at") or ""))
        return {"outcome": res["outcome"], "line": res["line"]}
    return {"outcome": "refused", "line": UNKNOWN_LINE}


def _save(root: Path, c: dict, inp: dict, choice_id: str, actor: str, evs: List[dict]) -> Dict[str, Any]:
    meeting_id = _clean(c.get("n"), 512)
    if not meeting_id:
        return {"outcome": "refused", "line": NO_MEETING_LINE}
    if str(inp.get("calendar") or "") == "personal":
        return {"outcome": "refused", "line": PERSONAL_LINE}
    title = _clean(inp.get("title") or c.get("title"), TITLE_CAP) or "the meeting"
    start = _clean(inp.get("start"), 40)
    # review round 2, must 1: a second press (a double click, a second tab)
    # while this occurrence's save stands writes nothing; Undo it to save again.
    tz = _ws_tz(root)
    standing = saved_for(evs, meeting_id, start, tz)
    if standing:
        return {"outcome": "already", "line": ALREADY_LINE, "press": standing["press"], "meeting_id": meeting_id}
    # cr1#1866 (decision 147u): every field's own words are judged by the drafts' screen in title mode (these are
    # short labels, not sentences: an ordinary-word last name holds at any position). One that names someone
    # hidden is not saved and the rest are; when who is hidden cannot be read, nothing is.
    import followup_draft as fd

    hw = fd.hidden_words(root)
    if hw is None:
        return {"outcome": "refused", "line": SCREEN_UNREAD_LINE}

    def _hid(*texts: Any) -> bool:
        return any(fd.title_hidden(t, hw) for t in texts)

    held = 0
    title_held = _hid(title)
    if title_held:
        held += 1
        title = "a meeting"   # the words built from it say no more; the row keeps no title
    # cr1#1874: the fence is the Hub's personal fence too (decision 68, 147n): off limits or a personal tie.
    # Either list unreadable is unknown, never "nobody": walled.
    off, ties = _off_limits(root), _tie_ids(root)
    hidden = None if off is None or ties is None else off | {str(t) for t in ties}
    # the people come from the occurrence's own brief, never from the page
    on_it = _attendees(evs, meeting_id, start, owner=str(actor or ""), tz=tz)
    people = [p for p in on_it if hidden is not None and p not in hidden]
    walled = hidden is None or len(people) < len(on_it)
    picks = [{"q": _clean(d.get("q")), "pick": _clean(d.get("pick"), 120)}
             for d in _list(inp.get("decide")) if isinstance(d, dict) and _clean(d.get("q")) and _clean(d.get("pick"))]
    n_picks = len(picks)
    picks = [d for d in picks if not _hid(d["q"], d["pick"])]
    held += n_picks - len(picks)
    answers = [] if walled else [{"q": _clean(a.get("q")), "said": _clean(a.get("said"))}
                                 for a in _list(inp.get("answers"))
                                 if isinstance(a, dict) and _clean(a.get("q")) and _clean(a.get("said"))]
    asked_only = [_clean(q) for q in _list(inp.get("asked")) if _clean(q)]
    # cr1#1858: the writer judges every answer's own words (the page checks full names and addresses; a first
    # name alone is caught here). One that names someone hidden, or any when who is hidden cannot be read, is
    # not kept: its question is saved as asked
    held_answers = 0
    if answers:
        # cr1#1866: in title mode, each of the question and the answer on its own ("Brown signs it")
        clear = [a for a in answers if not _hid(a["q"], a["said"])]
        for a in answers:
            if a in clear:
                continue
            if _hid(a["q"]):
                held += 1   # its own question is held too: one held note, nothing of it saved
            else:
                held_answers += 1   # the answer is held; its question is saved as asked
                if a["q"] not in asked_only:
                    asked_only.append(a["q"])
        answers = clear
    covered = [_clean(x) for x in _list(inp.get("covered")) if _clean(x)]
    asked_carry = [_clean(x) for x in _list(inp.get("carried")) if _clean(x)]
    # cr1#1866: asked (a held answer's question included), covered and carried, item by item
    lists = (asked_only, covered, asked_carry)
    kept_lists = [[x for x in lst if not _hid(x)] for lst in lists]
    held += sum(len(a) - len(b) for a, b in zip(lists, kept_lists))
    asked_only, covered, asked_carry = kept_lists
    # review round 2, should 4: with nobody on file no next brief reads a carry
    nobody = not walled and not people
    carried = [] if walled or nobody else asked_carry
    if not (picks or answers or asked_only or covered or carried):
        # a held title alone is not a note: with nothing else ticked, nothing was picked
        notes_held = held - (1 if title_held else 0)
        return {"outcome": "refused", "line": ALL_HELD_LINE if (notes_held or held_answers) else NOTHING_LINE}
    ref = f"{REF}:{choice_id}"
    # G30: a stored source_ref is compared by its identity key, never raw
    from connector_adapters.provenance import dedup_key_of

    ref_key = dedup_key_of(ref)

    def _mine(stored: Any) -> bool:
        return bool(ref_key) and dedup_key_of(str(stored or "")) == ref_key

    rec = _receipt(evs, meeting_id, start, tz)
    thread = str(rec.get("thread_id") or "") or None
    # Save, Undo, Save: a decision this occurrence's earlier save already wrote
    # (the Undo keeps decisions) is not written again; nor is one a retry of
    # this very press wrote before its row landed.
    before = {str(dd.get("text") or "") for e in _saves(evs)
              if str(e["data"].get("meeting_id")) == meeting_id and _same_start(e["data"].get("start"), start, tz)
              for dd in e["data"].get("decisions") or []}
    before |= {_clean((e.get("data") or {}).get("summary")) for e in evs
               if isinstance(e, dict) and e.get("type") == "decision" and _mine((e.get("data") or {}).get("source_ref"))}
    decisions: List[Dict[str, Any]] = []
    from meeting_capture import build_decision_event

    for d in picks:
        text = f"{d['q']}: {d['pick']}"
        if text in before:
            continue
        ev = build_decision_event(text, source_ref=ref, source_skill=DECISION_SOURCE, person_ids=people,
                                  made_by=str(actor or ""), evidence=f"Picked on the Hub during {title}",
                                  primary_thread_id=thread, project_id=thread, workspace_root=str(root))
        landed = _append(root, ev)
        decisions.append({"id": str(((landed.get("data") or {}).get("id")) or ""), "seq": landed.get("seq"),
                          "text": text})
    names = _names(root, people) if answers else {}
    # a meeting with more people on it than are on file: no answer goes to the one who is
    others = inp.get("others")
    sole = not (isinstance(others, int) and not isinstance(others, bool) and others > len(on_it))
    kept: List[Dict[str, Any]] = []
    on_person: Dict[str, List[str]] = {}
    for a in answers:
        who = _who_said(a["q"], people, names, sole)
        if who:
            on_person.setdefault(who, []).append(_clean(f"In {title}: asked {a['q']} They said: {a['said']}"))
        else:
            kept.append(a)
    facts: List[int] = []
    fact_person: Dict[str, str] = {}
    if on_person:
        import people_writer as pw

        written = {(str((e.get("data") or {}).get("person_id")), _clean((e.get("data") or {}).get("fact")))
                   for e in evs if isinstance(e, dict) and e.get("type") == "person_fact_observed"
                   and _mine((e.get("data") or {}).get("source_ref"))}
        for who, lines in on_person.items():
            for fact in lines:
                if (who, fact) in written:
                    continue  # a retry of this press: written once
                try:
                    pw.record_person_fact(root, who, fact, ref, category=FACT_CATEGORY, confidence="high",
                                          source_skill=SOURCE_SKILL)
                except (KeyError, ValueError):
                    kept.append({"q": fact, "said": ""})
        for e in _events(root):
            dd = e.get("data") or {}
            if e.get("type") == "person_fact_observed" and isinstance(e.get("seq"), int) \
                    and _mine(dd.get("source_ref")):
                facts.append(int(e["seq"]))
                fact_person[str(e["seq"])] = str(dd.get("person_id") or "")
    n_answers = len(answers)
    what = ", ".join(x for x in (
        _n(len(decisions), "decision", "decisions"), _n(n_answers, "answer", "answers"),
        _n(len(covered), "point covered", "points covered")) if x) or "what was ticked"
    line = SAVED_LINE.format(what=what, carry=CARRY_LINE.format(n=len(carried)) if carried
                             else (NOBODY_CARRY_LINE if nobody and asked_carry else NO_CARRY_LINE))
    if kept:
        line += " " + NO_PERSON_LINE
    if held_answers:
        line += " " + ANSWER_HELD_LINE.format(n=_n(held_answers, "answer", "answers"),
                                              it="its question was" if held_answers == 1 else "their questions were")
    if held:
        line += " " + HELD_LINE.format(n=_n(held, "note", "notes"), it="it was" if held == 1 else "they were")
    if hidden is None:
        line += " " + WALL_UNREAD_LINE
    elif walled:
        line += " " + WALLED_LINE
    row = _append(root, {"type": EVENT, "source_skill": SOURCE_SKILL, "person_ids": people, "data": {
        "hub_choice": choice_id, "meeting_id": meeting_id, "title": "" if title_held else title, "start": start,
        "person_ids": people, **({"held": held} if held else {}),
        "decisions": decisions, "fact_seqs": facts, "fact_person": ",".join(sorted(set(fact_person.values()))),
        "answers": kept, "asked": asked_only, "covered": covered, "carried": carried, "line": line}})
    if not row:
        return {"outcome": "error", "line": SAVE_FAILED_LINE.format(title=title)}
    return {"outcome": "applied", "line": line, "seq": row.get("seq"), "meeting_id": meeting_id}


def _n(n: int, one: str, many: str) -> str:
    return "" if not n else f"{n} {one if n == 1 else many}"


def _undo(root: Path, press_id: str, undo_id: str, actor: str, saves: List[dict]) -> Dict[str, Any]:
    press = next((e for e in saves if press_id and str(e["data"].get("hub_choice")) == press_id
                  and not e["data"].get("undoes_choice")), None)
    if press is None:
        return {"outcome": "refused", "line": GONE_LINE}
    evs = _events(root)
    gone = _retracted(evs)
    if press_id in _undone(saves, gone):
        return {"outcome": "already", "line": UNDONE_LINE}
    d = press["data"]
    title = _said_title(root, str(d.get("title") or "the meeting"))   # cr1#1867: as it is read now
    failed = False
    kept = len(d.get("decisions") or [])
    by_seq = {int(e["seq"]): str((e.get("data") or {}).get("person_id") or "") for e in evs
              if isinstance(e, dict) and e.get("type") == "person_fact_observed" and isinstance(e.get("seq"), int)}
    for seq in d.get("fact_seqs") or []:
        # cr1#1694, review: a retry after a failed Undo skips the facts an
        # earlier pass (or a chat undo) already took back
        try:
            if int(seq) in gone:
                continue
        except (TypeError, ValueError):
            pass
        try:
            import brain_undo as bu
            bu.REVERSERS["entity_fact_structured"]["reverse"](
                str(root), {"person_id": by_seq.get(int(seq), ""), "change_ref": f"seq:{seq}", "reason": FACT_UNDO_REASON},
                undone_by=actor, source_skill=SOURCE_SKILL)
        except Exception:  # noqa: BLE001
            failed = True
    line = (UNDO_FAILED_LINE if failed else UNDO_LINE).format(title=title)
    if kept:
        line += " " + DECISIONS_KEPT_LINE.format(n="decision" if kept == 1 else f"{kept} decisions",
                                                 stay="stays" if kept == 1 else "stay")
    data = {"hub_choice": undo_id, "meeting_id": str(d.get("meeting_id") or ""), "title": title,
            "undoes_choice": press_id, "line": line}
    if failed:
        data["failed"] = True   # cr1#1694: the save still stands
    row = _append(root, {"type": EVENT, "source_skill": SOURCE_SKILL, "data": data})
    return {"outcome": "error" if failed else "applied", "line": line, "seq": row.get("seq")}


def saved_for(events: List[dict], meeting_id: str, start: Any = "", tz: Any = None) -> Optional[Dict[str, Any]]:
    """READ. The occurrence's standing save, `{press, line, at}`, or None. A
    recurring meeting shares one calendar id, so the start must match too.
    cr1#1694: a save whose Undo failed still stands and carries
    `undo_failed`, that Undo's line, so the page says so after a Refresh."""
    saves = _saves(events)
    undone = _undone(saves, _retracted(events))
    for e in reversed(saves):
        d = e["data"]
        if str(d.get("meeting_id")) == str(meeting_id) and not d.get("undoes_choice") \
                and str(d.get("hub_choice")) not in undone and (not start or _same_start(d.get("start"), start, tz)):
            out = {"press": str(d.get("hub_choice") or ""), "line": str(d.get("line") or ""), "at": e.get("ts")}
            bad = _failed_undo(saves, out["press"])
            if bad:
                out["undo_failed"] = str(bad.get("line") or "")
            return out
    return None


#: How many carried points the next brief reads, newest first.
CARRIED_CAP = 12


_FROM = re.compile(r"\s*\(from [^)]*\)\s*$")


def _point(text: Any) -> str:
    return " ".join(_FROM.sub("", str(text or "")).lower().split())


def carried_points(workspace_root, person_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """READ. What the owner's meeting saves left for the next brief with any
    of `person_ids`: the decisions not made, the questions not answered and
    the points not covered, newest save first, as lines `{text, from, day}`.
    A save taken back carries nothing; a point a LATER save with those people
    covered (ticked on the page) is done and carries no more. Never writes.
    call-prep passes the lines to `prep_pipeline.assemble_prep_sections(carried=...)`."""
    root = Path(str(workspace_root))
    want = {str(p) for p in person_ids or [] if str(p).strip()}
    if not want:
        return {"lines": [], "n": 0}
    try:
        evs = _events(root)
        saves = _saves(evs)
    except Exception:  # noqa: BLE001 - an unread book carries nothing
        return {"lines": [], "n": 0}
    # review round 2, should 5: the wall as it stands now. A person put off
    # limits since a save carries nothing of it; an unread wall carries nothing.
    # cr1#1874: a personal tie is fenced the same way; either list unread carries nothing
    off, ties = _off_limits(root), _tie_ids(root)
    if off is None or ties is None:
        return {"lines": [], "n": 0}
    off = off | {str(t) for t in ties}
    want -= off
    # cr1#1867 (owner ruling 149a): what was carried is judged as it is read, by the drafts' screen in title
    # mode: a point that names someone hidden now carries nothing, and a title that does is not named as where
    # it came from; when that cannot be told, nothing is carried
    try:
        import followup_draft as fd

        hw = fd.hidden_words(root)
    except Exception:  # noqa: BLE001
        hw = None
    if hw is None:
        return {"lines": [], "n": 0}
    undone = _undone(saves, _retracted(evs))
    live = [e for e in saves if not e["data"].get("undoes_choice") and str(e["data"].get("hub_choice")) not in undone
            and want & {str(p) for p in e["data"].get("person_ids") or []}
            and not off & {str(p) for p in e["data"].get("person_ids") or []}]
    per_save: List[List[Dict[str, Any]]] = []
    for i, e in enumerate(live):
        d = e["data"]
        later_done = {_point(x) for f in live[i + 1:] for x in (f["data"].get("covered") or [])}
        day = str(d.get("start") or e.get("ts") or "")[:10]
        said_from = "" if fd.title_hidden(str(d.get("title") or ""), hw) else str(d.get("title") or "")
        per_save.append([{"text": str(text), "from": said_from, "day": day}
                         for text in d.get("carried") or [] if _point(text) not in later_done
                         and not fd.title_hidden(str(text), hw)])
    # newest save first, each save's points in its own order
    out = [ln for lines in reversed(per_save) for ln in lines]
    return {"lines": out[:CARRIED_CAP], "n": len(out)}


# ---------------------------------------------------------------------------
# The wrap-up page (cr1#1632 slice 3, design E2)
# ---------------------------------------------------------------------------
#
# A past meeting Command Room processed has, on the book, the decisions and
# the promises captured from it (each row's `source_ref` is the processed
# meeting's own). The wrap-up page lists them; the owner places each of his
# own promises (Today / This week / Not mine), ticks theirs to track, marks a
# decision "Not right" (a correction, the decision row stands: a decision
# gives way only to a newer one), says what happens to the follow-up, and
# presses "Wrapped up". Apply writes that one `meeting` `wrap` choice here,
# each part through its own writer, and "Put it back" (`unwrap`) takes each
# write back through that writer's own undo.

WRAP_EVENT = "hub_meeting_wrapped"
#: cr1#1787 part D: the meeting page's Apply (ruling 125g): Ignore and the star on
#: heard commitments, one press (`meetapply`), one row naming what it wrote
APPLY_EVENT = "hub_meeting_applied"
#: Done (part D): the meeting is filed away; nothing is sent and nothing applied
DONE_LINE = "{title} is filed away. Nothing was sent or changed."
APPLY_LINE = "Applied on {title}: {what}."
APPLY_NOTHING_LINE = "Nothing to apply on {title}."
APPLY_NO_REF_LINE = "That meeting's write-up is not on your book, so nothing was changed."
APPLY_HELD_LINE = ("I could not check the commitments from {title} just now, so nothing was changed. "
                   "Try again after the next update.")
#: the press's row would be refused by the book: checked before anything changes, so nothing did
APPLY_UNWRITABLE_LINE = ("Your choices on {title} could not be recorded, so nothing was changed. "
                         "Try again after the next update.")
#: a step failed after the check (the rest landed); the row and the line name it
# what happened and that the rest is still chosen, never an instruction to press (HUBUPDATE1); the page's own
# words for this case match (Office 4, part D)
APPLY_PART_LINE = "{n} of your choices could not be made. They are still chosen below, and Apply tries them again."
APPLY_PART_ONE_LINE = "1 of your choices could not be made. It is still chosen below, and Apply tries it again."
#: eighth check of #1814: the lights (the Update light, the Apply run's line) have nothing "below"
APPLY_PART_LIGHT_LINE = "{n} of your choices could not be made."
APPLY_PART_ONE_LIGHT_LINE = "1 of your choices could not be made."


def light_line(line: Any) -> str:
    """A meeting-page answer's line as the lights say it: the partial part in its short form. Pure."""
    s = str(line or "")
    m = re.search(r"(\d+) of your choices could not be made\. (?:They are|It is) still chosen below, and Apply tries "
                  r"(?:them|it) again\.", s)
    if not m:
        return s
    n = int(m.group(1))
    short = APPLY_PART_ONE_LIGHT_LINE if n == 1 else APPLY_PART_LIGHT_LINE.format(n=n)
    return (s[:m.start()] + short + s[m.end():]).strip()
#: the row could not be written after the changes landed: said, with what landed
APPLY_UNRECORDED_LINE = ("On {title}, {what} went through, but the record of it could not be written. "
                         "Nothing else was changed.")
#: a star on a heard commitment when Focus is not on this seat yet (cr1#1785)
APPLY_NO_FOCUS_LINE = "Focus is not on this Hub yet, so it was tracked but not added to Focus."
#: what an Ignore closes with (a reason; nothing is deleted)
IGNORE_REASON = "Ignored on the meeting page"
APPLY_ACTS = ("ignore", "star")
FOLLOW_CHOICES = ("sent", "drafts", "none")
PLACE_CHOICES = ("today", "week", "notmine")
WRAP_CAP = 30
WRAPPED_LINE = "Wrapped up {title}. {what}"
WRAP_NOTHING = "Nothing was placed, tracked or corrected."
UNWRAP_LINE = "Put {title} back in the queue: each change it made is taken back."
UNWRAP_NONE_LINE = "Put {title} back in the queue. The wrap-up changed nothing, so nothing needed taking back."
UNWRAP_PART_LINE = "Put {title} back in the queue; {n} could not be taken back, because they changed again since."
UNWRAP_ONE_LINE = "Put {title} back in the queue; 1 change could not be taken back, because it changed again since."
WRAP_GONE_LINE = "That wrap-up is not on your book; nothing was written."
WRAP_UNDONE_LINE = "That wrap-up was already put back; nothing was written."
WRAP_HELD_LINE = ("I could not check the promises from {title} just now, so it was not wrapped up and nothing was written. "
                  "Try again after the next refresh.")
CORRECTION_LINE = "You said this was not right."


def _norm(text: Any) -> str:
    return " ".join("".join(ch.lower() if ch.isalnum() else " " for ch in str(text or "")).split())


def _moment(value: Any) -> Optional[_dt.datetime]:
    """An aware moment from an ISO string (UTC when it names no zone), or None."""
    t = str(value or "").strip()
    if not t or _DATE_ONLY.match(t):
        return None
    try:
        d = _dt.datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo is not None else d.replace(tzinfo=_dt.timezone.utc)


def _in_occurrence(e: dict, meeting: Dict[str, Any]) -> bool:
    """A row belongs to this occurrence: written on or after the meeting's day
    (at or after its start, when both read as moments), and before the
    series' next occurrence when the feed names one (`next_start`)."""
    ts = str(e.get("ts") or "")
    start = str(meeting.get("start") or "")
    at, st = _moment(ts), _moment(start)
    if at is not None and st is not None:
        if at < st:
            return False
    elif ts[:10] < start[:10]:
        return False
    nxt = _moment(meeting.get("next_start"))
    return not (at is not None and nxt is not None and at >= nxt)


def _processed_ref(evs: List[dict], meeting: Dict[str, Any]) -> str:
    """The processed meeting's `source_ref` for a calendar meeting, written
    for this occurrence (cr1#1668, `_in_occurrence`): its `meeting_processed`
    receipt whose capture recorded this meeting's calendar event
    (`calendar_binding.event_id`, on the receipt or the pointer's `meeting`
    row; cr1#1921), else one whose pointer ends in the meeting's id, else one
    with the same title or the same calendar title (`data.calendar_title`).
    "" when the meeting was not processed."""
    mid = str(meeting.get("meeting_id") or "")
    title = _norm(meeting.get("title"))
    bound = _bound_event_ids(evs)
    cal_titles = _calendar_titles(evs)
    by_id = by_title = ""
    for e in evs:
        if not isinstance(e, dict) or e.get("type") != "meeting_processed":
            continue
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        ref = str(d.get("source_ref") or e.get("source_ref") or "")
        if not ref or not _in_occurrence(e, meeting):
            continue
        if mid and mid in bound.get(_ref_key(ref), ()):
            return ref
        if mid and ref.rsplit(":", 1)[-1] == mid:
            by_id = by_id or ref
        if title and (_norm(d.get("title")) == title or title in cal_titles.get(_ref_key(ref), ())):
            by_title = ref or by_title
    return by_id or by_title


# how far a meeting row's time may sit from the calendar's start and still be that occurrence
OCCURRENCE_SLACK_S = 12 * 3600


def _meeting_times(evs: List[dict]) -> Dict[str, _dt.datetime]:
    """The meeting's own time per pointer: the capture's `meeting` row
    (meeting_capture.build_meeting_event) carries it in `ts`."""
    out: Dict[str, _dt.datetime] = {}
    for e in evs:
        if isinstance(e, dict) and e.get("type") == "meeting" and isinstance(e.get("data"), dict):
            at = _moment(e.get("ts"))
            k = _ref_key(e["data"].get("source_ref"))
            if at is not None and k and k not in out:
                out[k] = at
    return out


def _bound_event_ids(evs: List[dict]) -> Dict[str, set]:
    """The calendar event each capture recorded (`calendar_binding.event_id`, cr1#1838) per pointer. Pure."""
    out: Dict[str, set] = {}
    for e in evs:
        if isinstance(e, dict) and e.get("type") in ("meeting", "meeting_processed") and isinstance(e.get("data"), dict):
            b = e["data"].get("calendar_binding")
            k = _ref_key(e["data"].get("source_ref"))
            if k and isinstance(b, dict) and str(b.get("event_id") or "").strip():
                out.setdefault(k, set()).add(str(b["event_id"]).strip())
    return out


def _calendar_titles(evs: List[dict]) -> Dict[str, set]:
    """The calendar event's own title each capture recorded (`data.calendar_title`, cr1#1921), normalised, per
    pointer, from any `meeting` or `meeting_processed` row for it. A write-up renamed by meeting-notes still
    names its calendar meeting this way when it carries no binding. Pure."""
    out: Dict[str, set] = {}
    for e in evs:
        if isinstance(e, dict) and e.get("type") in ("meeting", "meeting_processed") and isinstance(e.get("data"), dict):
            k = _ref_key(e["data"].get("source_ref"))
            t = _norm(e["data"].get("calendar_title"))
            if k and t:
                out.setdefault(k, set()).add(t)
    return out


def claim_receipts(evs: List[dict], meetings: List[Dict[str, Any]]) -> Dict[int, str]:
    """READ. Which listed meeting each `meeting_processed` receipt is for
    (review of #1669, items 3 and 4): `{index in meetings: source_ref}`. A
    receipt names a meeting by the pointer's id or by the same title; of the
    meetings it can name, a receipt whose capture wrote its `meeting` row is
    placed by that row's time: the free meeting starting nearest it (within
    OCCURRENCE_SLACK_S), however late the notes were written (round 3, item
    5). Without one: of the meetings that started before it was written, an
    id match wins, else the nearest free one, receipts taken newest first.
    The same notes written again (the same pointer) keep the meeting they
    first claimed. A same-titled meeting days earlier is never claimed by a
    later one's notes. Pass only the meetings that get a wrap-up.

    cr1#1921: a receipt whose capture recorded a listed ordinary meeting's
    calendar event (`calendar_binding.event_id`) names that meeting first,
    whatever either title says; then the pointer's id; then the title (or the
    calendar's own title, `data.calendar_title`); then a held entry's id
    (decision 147d, the eighth check of #1814: last, so a meeting's notes are
    never given to a walled sibling while the meeting itself can take them).
    Placement by start holds for each, so a series sharing one event id gives
    each write-up its own occurrence."""
    cands = []
    held_ids: Dict[int, str] = {}   # decision 147d: an entry sent held (no title) is matched by id and start
    for i, m in enumerate(meetings):
        st = _moment(m.get("start"))
        if st is not None:
            cands.append((i, st, str(m.get("meeting_id") or ""), _norm(m.get("title"))))
            if m.get("held") is True and str(m.get("meeting_id") or ""):
                held_ids[i] = str(m.get("meeting_id"))
    # cr1#1921: read for every entry, not only when one is held (an ordinary meeting's binding was ignored)
    bound_ids = _bound_event_ids(evs)
    cal_titles = _calendar_titles(evs)

    def _bound_named(i: int, mid: str, key: str) -> bool:
        """cr1#1921: an ordinary entry is named by the calendar event its capture recorded; tried first."""
        return i not in held_ids and bool(mid) and mid in bound_ids.get(key, ())

    def _titled(t: str, title: str, key: str) -> bool:
        """The receipt's title, or the calendar's own title its capture recorded (cr1#1921), is the entry's."""
        return bool(t) and (t == title or t in cal_titles.get(key, ()))

    def _held_named(i: int, key: str) -> bool:
        """An entry sent held (decision 147d) is named by the calendar event its capture recorded. Tried
        only after the pointer's id and the title (eighth check of #1814), so a meeting's notes are never
        given to a walled sibling while the meeting itself can take them; the start is weighed by the caller."""
        return i in held_ids and held_ids[i] in bound_ids.get(key, ())

    def _nearest(fit: List[tuple]) -> Optional[int]:
        """The nearest of `(distance in seconds, index)` fits, when within OCCURRENCE_SLACK_S."""
        return fit[0][1] if fit and fit[0][0] <= OCCURRENCE_SLACK_S else None
    # round 3, item 5: the capture's own `meeting` row carries the meeting's
    # time; a receipt with one is placed by it, nearest start first
    held_at = _meeting_times(evs)
    first: Dict[str, tuple] = {}   # a pointer written again keeps its first receipt's time
    for e in evs:
        if not isinstance(e, dict) or e.get("type") != "meeting_processed":
            continue
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        ref = str(d.get("source_ref") or e.get("source_ref") or "")
        at = _moment(e.get("ts"))
        if ref and at is not None:
            key = _ref_key(ref)
            if key not in first or at < first[key][0]:
                first[key] = (at, ref, _norm(d.get("title")))
    out: Dict[int, str] = {}
    timed = [r for r in first.values() if held_at.get(_ref_key(r[1])) is not None]
    placed: set = set()
    for at, ref, title in sorted(timed, key=lambda r: r[0]):
        when = held_at[_ref_key(ref)]
        rid = ref.rsplit(":", 1)[-1]
        rk = _ref_key(ref)
        pick = _nearest(sorted((abs((st - when).total_seconds()), i) for i, st, mid, _t in cands
                               if i not in out and _bound_named(i, mid, rk)))
        if pick is None:
            pick = _nearest(sorted((abs((st - when).total_seconds()), i) for i, st, mid, t in cands
                                   if i not in out and ((mid and rid == mid) or _titled(t, title, rk))))
        if pick is None:
            pick = _nearest(sorted((abs((st - when).total_seconds()), i) for i, st, _mid, _t in cands
                                   if i not in out and _held_named(i, _ref_key(ref))))
        if pick is not None:
            out[pick] = ref
            placed.add(_ref_key(ref))
    # the rest (no meeting row, or one far from every listed occurrence,
    # round 4 item 4): newest first, each by the nearest earlier free meeting
    for at, ref, title in sorted((r for r in first.values() if _ref_key(r[1]) not in placed), key=lambda r: r[0], reverse=True):
        rid = ref.rsplit(":", 1)[-1]
        rk = _ref_key(ref)
        by_bound = sorted(((st, i) for i, st, mid, _t in cands if st <= at and _bound_named(i, mid, rk)), reverse=True)
        by_id = sorted(((st, i) for i, st, mid, _t in cands if st <= at and mid and rid == mid), reverse=True)
        by_title = sorted(((st, i) for i, st, _mid, t in cands if st <= at and _titled(t, title, rk)), reverse=True)
        by_held = sorted(((st, i) for i, st, _mid, _t in cands if st <= at and _held_named(i, _ref_key(ref))),
                         reverse=True)
        for fit in (by_bound, by_id, by_title, by_held):
            free = [i for _st, i in fit if i not in out]
            if free:
                out[free[0]] = ref
                break
    return out


def unclaimed_today(evs: List[dict], meetings: List[Dict[str, Any]], today: _dt.date, tz) -> int:
    """READ. cr1#2081: how many of today's write-ups no listed meeting claims:
    the pointers whose first `meeting_processed` receipt was written today, on
    the workspace's calendar (`tz`), that `claim_receipts` over `meetings`
    gives to none. One per pointer, so a write-up run again counts once; a
    pointer first written on an earlier day is not today's. Counts only, never
    a title or a name (an unclaimed write-up may be a held one). Pure."""
    claimed = {_ref_key(v) for v in claim_receipts(evs, meetings).values()}
    first: Dict[str, _dt.datetime] = {}
    for e in evs:
        if not isinstance(e, dict) or e.get("type") != "meeting_processed":
            continue
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        key = _ref_key(d.get("source_ref") or e.get("source_ref"))
        at = _moment(e.get("ts"))
        if key and at is not None and (key not in first or at < first[key]):
            first[key] = at
    return sum(1 for k, at in first.items() if k not in claimed and at.astimezone(tz).date() == today)


def open_projection(workspace_root, evs: Optional[List[dict]] = None) -> Optional[Dict[str, dict]]:
    """READ. The open list as projected, `{commitment id: its projected
    event}` (review of #1669, items 1 and 10: read once per feed, and every
    field the wrap-up shows comes from here, never from the capture row).
    None when the list cannot be read."""
    root = Path(str(workspace_root))
    try:
        from cru_match import load_open_commitments

        rows = load_open_commitments(_events_path(root), events=evs) if evs is not None \
            else load_open_commitments(_events_path(root))
    except Exception:  # noqa: BLE001 - unread: None, and the wrap-up holds (round 3, item 2)
        return None
    out: Dict[str, dict] = {}
    for ev in rows or []:
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        cid = str(d.get("id") or ev.get("id") or "")
        if cid:
            out[cid] = ev
    return out


def _ref_key(stored: Any) -> str:
    """G30: a stored source_ref by its identity key, never raw. "" for none."""
    from connector_adapters.provenance import dedup_key_of

    return dedup_key_of(str(stored or "")) if stored else ""


def index_by_ref(evs: List[dict]) -> Dict[str, List[dict]]:
    """READ. The book's rows by their pointer's identity key, built once per
    feed (review of #1669, note 9): `wrap_for` and `_followed_up` read a
    meeting's rows from here instead of scanning the whole book per meeting.
    `followup_pack_drafted` rows are kept under "" too, for the ones that
    name the meeting only by `meeting_event_seq`."""
    out: Dict[str, List[dict]] = {}
    for e in evs:
        if not isinstance(e, dict):
            continue
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        k = _ref_key(d.get("source_ref"))
        if k:
            out.setdefault(k, []).append(e)
        if e.get("type") == "followup_pack_drafted":
            out.setdefault("", []).append(e)
    return out


def _tie_ids(root: Path) -> Optional[frozenset]:
    """The people with a personal tie (entities.json `tie: "personal"`).
    None when the file is there and cannot be read (review of #1669 round 3,
    item 4: `personal_tie_ids` answers an empty set then, which fails open);
    None too when there is no file (cr1#1939, ruling 158ds 5.3 c: a missing
    record is "could not be read"). None too when the file parses but its
    `people` is there and not a list (cr1#1682): read as "nobody" that would
    fail open."""
    try:
        from personal_leak import people_records

        people = people_records(root)   # strict (cr1#1685): None when unreadable or `people` is not a list
    except Exception:  # noqa: BLE001
        return None
    if people is None:
        return None
    return frozenset(str(r["id"]) for r in people if isinstance(r, dict) and r.get("tie") == "personal" and r.get("id"))


def personal_fence(workspace_root) -> Optional[Dict[str, Any]]:
    """READ. The wrap-up's whole fence, read once per feed: `{ids, off, tie,
    is_personal}` -- the commitments on the personal lane and the people off
    limits, exactly as `hub_work.fence` reads them (it answers None on an
    unreadable chat wall, mail-rules store or lane); the people with a
    personal tie; and `is_personal` itself. No thread register is passed, so
    a tie-touching row is always held back (the safe direction). None when
    any of them cannot be told:
    the wrap-up then lists no promise and no decision, and the meeting is
    held, never done (rulings 66 and round 3, items 1, 4, 7)."""
    root = Path(str(workspace_root))
    try:
        import hub_work
        from personal_leak import is_personal

        fence = hub_work.fence(root)
        tie = _tie_ids(root)
    except Exception:  # noqa: BLE001
        return None
    if fence is None or tie is None:
        return None
    # part D review (SHOULD, privacy): every way an off-limits person is written, for a row's own words;
    # None when it cannot be read (`wrap_for` then lists nothing and holds the meeting)
    return {"ids": {str(i) for i in fence["personal"]}, "off": {str(i) for i in fence["off"]},
            "tie": set(tie), "is_personal": is_personal, "words": _off_words(root, fence["off"])}


def _off_words(root: Path, off: Any) -> Optional[Dict[str, Any]]:
    """Every way the people off limits (`off`, ids) are written, in the shape
    `followup_draft.names_hidden` reads (`{names, shown, emails}`): their names,
    first names and aliases, the whole names of everyone else on file (set
    aside first), and their addresses. Off limits only: a personal-tie person
    stays listed on the wrap-up by its own rule (ruling 68). None when the
    people on file cannot be read."""
    try:
        import followup_draft as fd
        import hub_work
        from personal_leak import people_records
        from people_writer import get_person_emails

        people = people_records(root)
        if people is None:
            return None
        from account_scope_gate import off_limits_readable, off_limits_senders

        # eighth check of #1814: an off-limits rule on an address with no person on file is screened too
        if not off_limits_readable(root):
            return None
        rule_mails = {fd._plain(m).strip().casefold() for m in off_limits_senders(root) if str(m).strip()}
        ids = {str(i) for i in off or ()}
        names: set = set()
        full: set = set()
        shown: set = set()
        mails: set = set()
        for rec in people:
            if not isinstance(rec, dict):
                continue
            if str(rec.get("id") or "") in ids:
                names |= set(hub_work._name_forms(rec))
                full |= set(hub_work._full_forms(rec))
                mails |= {fd._plain(m).strip().casefold() for m in get_person_emails(rec) if str(m).strip()}
            else:
                shown |= set(hub_work._full_forms(rec))
        # combined review of train/meeting-f (MUST): rule L of cr1#1846, the screen the drafts use, so a
        # promise naming an off-limits person by last name alone ("Send Walbridge the notes") is held too
        rule = fd.last_name_rule([r for r in people if isinstance(r, dict)], ids, fd._owner(root))
    except Exception:  # noqa: BLE001 - unread: fail closed
        return None
    return {"names": {f for f in (fd._flat(n) for n in names) if f} | rule["last"],
            # cr1#1873: two words or more only, as the drafts' own `shown`
            "shown": fd._whole_shown(shown - full), "emails": mails | rule_mails,
            "cased": rule["cased"], "whole": rule["whole"], "own": rule["own"], "shared": rule["shared"]}


def _names_off(texts: List[Any], words: Dict[str, Any]) -> bool:
    """A row's own words name someone off limits (`followup_draft.names_hidden`); True when that cannot be
    told (fail closed)."""
    try:
        import followup_draft

        return bool(followup_draft.names_hidden(texts, words))
    except Exception:  # noqa: BLE001
        return True


def _followed_up(evs: List[dict], ref: str, index: Optional[Dict[str, List[dict]]] = None) -> bool:
    """A follow-up was drafted for the processed meeting: a
    `followup_pack_drafted` row naming its `source_ref`, or pointing
    (`meeting_event_seq`) at a row that does."""
    if not ref:
        return False
    key = _ref_key(ref)
    index = index if index is not None else index_by_ref(evs)
    mine = index.get(key) or []
    seqs = {e.get("seq") for e in mine if isinstance(e.get("seq"), int)}
    ids: set = set()
    for e in mine + (index.get("") or []):
        if e.get("type") != "followup_pack_drafted":
            continue
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        hit = _ref_key(d.get("source_ref")) == key
        if not hit:
            try:
                hit = int(d.get("meeting_event_seq")) in seqs
            except (TypeError, ValueError):
                hit = False
        if not hit:
            continue
        # review of #1814: a mark naming one draft (a v6.12 press) marks that
        # email only; the meeting is followed up once every email is
        if str(d.get("draft_id") or ""):
            ids.add(str(d["draft_id"]))
            continue
        return True
    if not ids:
        return False
    try:
        import followup_draft

        mine_drafts = [(eid, dd) for (k, eid), dd in followup_draft.drafts_by_key(evs).items() if k == key]
        done = followup_draft.sent_emails(evs, index)
    except Exception:  # noqa: BLE001 - the drafts unread: as before, the mark counts
        return True
    return bool(mine_drafts) and all((key, eid) in done for eid, _dd in mine_drafts)


# cr1#1668: a past meeting's state on the list, in the order the list sorts by
STATES = ("unwritten", "follow_up", "promises", "held", "done")


def wrap_state(view: Dict[str, Any]) -> str:
    """Where a past meeting stands, from its `wrap_for` view: done when
    wrapped up; not written up while its notes are not captured; a
    follow-up to send while none was drafted; promises open while the
    owner's own are open; else done."""
    if view.get("wrapped"):
        return "done"
    if not view.get("processed"):
        return "unwritten"
    # ruling 66: its promises could not be checked, so it never reads done
    if view.get("held"):
        return "held"
    if not view.get("followed"):
        return "follow_up"
    if view.get("mine"):
        return "promises"
    return "done"


def _people_of(ev: dict) -> set:
    """Everyone a projected promise is about: its owner, its counterparties
    and the row's own person ids (review of #1669, item 5, as hub_work's
    fence reads an open-list row)."""
    from cru_match import _commitment_field

    d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
    people = {str(_commitment_field(ev, "owner_id") or "")}
    for k in ("counterparty_ids", "counterparty_id", "requester_id"):
        v = d.get(k, ev.get(k))
        people |= {str(p) for p in (v if isinstance(v, list) else [v]) if p}
    people |= {str(p) for p in ev.get("person_ids") or []}
    return people - {""}


def _personal(ev: dict, fence: Dict[str, Any]) -> bool:
    """A row on the personal lane, by the fence's own `is_personal` and its
    personal-tie people."""
    try:
        return bool(fence["is_personal"](ev, personal_ids=fence["tie"] or None))
    except Exception:  # noqa: BLE001 - a row that cannot be told is left out (fail closed)
        return True


def wrap_for(workspace_root, meeting: Dict[str, Any], evs: Optional[List[dict]] = None,
             owner_id: str = "", off: Optional[set] = None, *, ref: Optional[str] = None,
             open_rows: Optional[Dict[str, dict]] = None, tz: Any = None,
             personal: Any = False, index: Optional[Dict[str, List[dict]]] = None,
             extras: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """READ. What the wrap-up page shows for one past meeting: `{processed,
    decided[{id, text}], mine[{id, title, due}], theirs[{id, title,
    pending}], wrapped, followed, state}`. `ref` is the processed meeting's
    pointer when the caller claimed the receipts (`claim_receipts`), else it
    is looked up for this meeting alone. Only open promises, every field read
    from the projected open list (`open_rows`, else read here), never from
    the capture row: a promise handed to someone else is not his, a
    confirmed one is not pending. An item whose owner, counterparty or
    person is off limits, or in the personal lane, is left out (fail closed:
    an unread wall leaves every promise and decision out). Never writes.

    cr1#1787 part D (ruling 128b, add-only): with `extras` (the feed's, read
    once: `names` {person id: name}, `serves` {item id: priority title},
    `soon` the people on a meeting in the next SOON_HOURS, None unread), each
    promise row also carries `who_id` and `who` (the other side: whom the
    owner owes, or who owes the owner; a person on file only, "" when there
    is none), `priority` (the first priority it serves, "" for none),
    `waiting` (the owner owes it to someone on file) and `soon` (that person
    is on a meeting in the next SOON_HOURS). A meeting whose title names
    someone off limits (`title_off`) gets none of them."""
    root = Path(str(workspace_root))
    evs = evs if evs is not None else _events(root)
    if ref is None:
        ref = _processed_ref(evs, meeting)
    out: Dict[str, Any] = {"processed": bool(ref), "decided": [], "mine": [], "theirs": []}
    if tz is None:
        tz = _ws_tz(root)
    w = wrapped_for(evs, str(meeting.get("meeting_id") or ""), meeting.get("start"), tz)
    if w:
        out["wrapped"] = w
    if not ref:
        out["state"] = wrap_state(out)
        return out
    out["ref"] = ref
    index = index if index is not None else index_by_ref(evs)
    out["followed"] = _followed_up(evs, ref, index)
    # cr1#1745: a follow-up drafted after the meeting waits for the owner's press;
    # only the mark rides here, its words are in feed/followups
    # review round 1, item 4: a "don't draft for meetings like this" rule on
    # this meeting rides as `nodraft` (the page's Undo), and takes the mark away
    if not out["followed"]:
        try:
            import followup_draft

            skipped = followup_draft.is_skipped(root, meeting.get("meeting_id"), meeting.get("title"))
            if skipped is True:
                out["nodraft"] = True
                # cr1#2078: the rule's own time, so the page's Undo takes back this rule only
                at = followup_draft.skipped_at(root, meeting.get("meeting_id"), meeting.get("title"))
                if at:
                    out["nodraft_at"] = at
            elif skipped is False and _ref_key(ref) in followup_draft.waiting_refs(evs):
                out["draft"] = True
        except Exception:  # noqa: BLE001 - no mark: the page shows the chat link as before
            pass
    if personal is False:
        personal = personal_fence(root)
    if off is None and personal is not None:
        off = personal["off"]
    if open_rows is None:
        open_rows = open_projection(root)
    # part D review (SHOULD, privacy): the words screen; a fence made by hand without it reads it here
    words = None
    if personal is not None and off is not None:
        words = personal.get("words") if "words" in personal and off == personal.get("off") else _off_words(root, off)
    if personal is None or off is None or open_rows is None or words is None:
        # the wall, the personal lane or the open list cannot be read: list
        # nothing, and say so: held, never "done" (ruling 66; round 3, items 1, 2)
        out["held"] = True
        out["state"] = wrap_state(out)
        return out
    from cru_match import _commitment_field

    seen: set = set()
    for e in index.get(_ref_key(ref)) or []:
        if e.get("type") not in ("decision", "commitment"):
            continue
        d = e.get("data") if isinstance(e.get("data"), dict) else {}
        if set(str(p) for p in e.get("person_ids") or []) & off:
            continue
        if e.get("type") == "decision":
            # a decision keeps the tie check: hub_work.fence lists promises only (ruling 68)
            if _personal(e, personal):
                continue
            text = _clean(d.get("summary") or d.get("decision"))
            # a decision whose own words name someone off limits is left out, as one naming them by id is
            if _names_off([text, d.get("evidence")], words):
                continue
            if text:
                out["decided"].append({"id": str(d.get("id") or e.get("seq") or ""), "text": text})
            continue
        cid = str(d.get("id") or "")
        now = open_rows.get(cid)
        if not cid or cid in seen or now is None or _people_of(now) & off \
                or cid in personal["ids"]:   # the lane exactly as the plate reads it (ruling 68)
            continue
        # part D review (SHOULD, privacy): a promise whose own words name someone off limits ("Send <name>
        # the notes", with no person id) is left out, as one naming them by id is
        if _names_off([_commitment_field(now, "title"), d.get("title"), d.get("summary")], words):
            continue
        seen.add(cid)
        nd = now.get("data") if isinstance(now.get("data"), dict) else {}
        whose = str(_commitment_field(now, "owner_id") or "")
        if not whose:
            continue   # a "whose is this" row (one he disowned): neither his nor theirs to track (item 5)
        row = {"id": cid, "title": _clean(_commitment_field(now, "title")),
               "due": str(_commitment_field(now, "due") or "")[:10] or None}
        if isinstance(extras, dict) and not meeting.get("title_off"):
            row.update(_wrap_extras(now, cid, bool(owner_id and whose == owner_id), whose, owner_id, off, extras))
        if owner_id and whose == owner_id:
            out["mine"].append(row)
        else:
            row["pending"] = bool(nd.get("pending_review", now.get("pending_review")))
            out["theirs"].append(row)
    for k in ("decided", "mine", "theirs"):
        out[k] = out[k][:WRAP_CAP]
    out["state"] = wrap_state(out)
    return out


#: cr1#1787 part D (128b): "tied to a meeting in the next 48 hours".
SOON_HOURS = 48


def _wrap_extras(ev: dict, cid: str, mine: bool, whose: str, owner_id: str, off: set,
                 extras: Dict[str, Any]) -> Dict[str, Any]:
    """The five add-only fields of one wrap row (`wrap_for`). The other side
    is a person on file by id only (never a typed name), and never the owner
    or anyone off limits. Pure."""
    from cru_match import _commitment_field

    if mine:
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        many = d.get("counterparty_ids", ev.get("counterparty_ids"))
        other = str(_commitment_field(ev, "counterparty_id")
                    or next((p for p in (many if isinstance(many, list) else []) if p), "") or "")
    else:
        other = whose
    if not other or other == owner_id or other in off:
        other = ""
    names = extras.get("names") or {}
    soon = extras.get("soon")
    return {"who_id": other, "who": str(names.get(other) or "")[:120] if other else "",
            "priority": str((extras.get("serves") or {}).get(cid) or "")[:200],
            "waiting": bool(mine and other),
            "soon": bool(other and isinstance(soon, (set, frozenset)) and other in soon)}


def wrapped_for(events: List[dict], meeting_id: str, start: Any = "", tz: Any = None) -> Optional[Dict[str, Any]]:
    """READ. The meeting's standing wrap-up, `{press, line, at}`, or None.
    With `start`, only that occurrence's (cr1#1668: a recurring meeting's
    occurrences share one id); a wrap row with no start counts for any."""
    rows = [e for e in events if isinstance(e, dict) and e.get("type") == WRAP_EVENT and isinstance(e.get("data"), dict)]
    undone = {str(e["data"].get("undoes_choice")) for e in rows if e["data"].get("undoes_choice")}
    for e in reversed(rows):
        d = e["data"]
        if str(d.get("meeting_id")) == str(meeting_id) and not d.get("undoes_choice") \
                and str(d.get("hub_choice")) not in undone \
                and (not start or not d.get("start") or _same_start(d.get("start"), start, tz)):
            return {"press": str(d.get("hub_choice") or ""), "line": str(d.get("line") or ""), "at": e.get("ts")}
    return None


def _week_end(today: _dt.date) -> _dt.date:
    """This week's last working day: Friday, or Sunday when the day is past it."""
    wd = today.weekday()
    return today + _dt.timedelta(days=(4 - wd) if wd <= 4 else (6 - wd))


def _ref_of_occurrence(evs: List[dict], receipt: dict, stored: str, inp: dict, meeting_id: str) -> bool:
    """The receipt is for the occurrence the press names (round 3, item 6):
    its capture's meeting row is within OCCURRENCE_SLACK_S of the press's
    start. With no meeting row: a pointer naming this meeting's own id, or
    notes written within this occurrence, at or after its start and before
    the series' next one (round 4, item 1)."""
    st = _moment(inp.get("start"))
    when = _meeting_times(evs).get(_ref_key(stored))
    if when is not None:
        return st is not None and abs((when - st).total_seconds()) <= OCCURRENCE_SLACK_S
    if meeting_id and stored.rsplit(":", 1)[-1] == meeting_id:
        return True
    return st is not None and _in_occurrence(receipt, {"start": inp.get("start"), "next_start": inp.get("next_start")})


# what the page can send (round 8): the listed rows (PAST_MEETINGS_CAP 40), the hidden ones
# (PAST_HIDDEN_CAP 200) and today's list, with room; the claim over 300 entries costs nothing
OCC_CAP = 300


def _claimed_for(evs: List[dict], stored: str, inp: dict, meeting_id: str, title: str) -> bool:
    """One rule on both sides (round 5, item 1): the page sends the listed past
    occurrences sharing this meeting's id or title (`occ`), and the pointer
    stands only when `claim_receipts` over them gives it to this start, as
    the feed's claim did."""
    occ = []
    for o in inp.get("occ")[:OCC_CAP]:
        if isinstance(o, dict) and _moment(o.get("start")) is not None:
            # decision 147d as amended (part D review, MUST 3): a sibling whose title names someone off
            # limits comes as {meeting_id, start, held: true}, with no title, so no off-limits title rides in
            # the press; `claim_receipts` matches it by id and start. Every other entry keeps its title and
            # the title-based claim, exactly as before (presses already on the page keep working).
            ent = {"meeting_id": _clean(o.get("meeting_id"), 512), "title": _clean(o.get("title"), TITLE_CAP),
                   "start": _clean(o.get("start"), 40)}
            if o.get("held") is True:
                ent.update(title="", held=True)
            occ.append(ent)
    me = [i for i, o in enumerate(occ) if o["meeting_id"] == meeting_id and _same_start(o["start"], inp.get("start"))]
    if not me:
        occ.append({"meeting_id": meeting_id, "title": title, "start": _clean(inp.get("start"), 40)})
        me = [len(occ) - 1]
    # this meeting's own entry carries the press's title, never one the list renamed it to (round 6);
    # an empty press title leaves the entry's own (rounds 7, 8)
    if title:
        occ[me[0]]["title"] = title
    got = claim_receipts(evs, occ).get(me[0])
    return bool(got) and _ref_key(got) == _ref_key(stored)


def _wrap(root: Path, c: dict, inp: dict, choice_id: str, actor: str, evs: List[dict],
          files_only: bool = False) -> Dict[str, Any]:
    """`wrap` files the meeting away and applies what the page chose; `done`
    (`files_only`, cr1#1787 part D) only files it: nothing placed, tracked,
    corrected or carried, nothing sent."""
    import commitment_state as cs
    import due_set

    meeting_id = _clean(c.get("n"), 512)
    if not meeting_id:
        return {"outcome": "refused", "line": NO_MEETING_LINE}
    # round 8: titles match on the press's own title, which may be empty; "the meeting" is only words
    raw_title = _clean(inp.get("title") or c.get("title"), TITLE_CAP)
    title = raw_title or "the meeting"
    # the one fence, read once for this press (ruling 69); unread: no one is
    # named on the wrap row, and a held meeting is not wrapped up at all
    fence = personal_fence(root)
    if fence is None:   # ruling 74: the fence unread, no wrap press writes anything, pointer or not
        return {"outcome": "refused", "line": WRAP_HELD_LINE.format(title=title)}
    off = fence["off"]
    # the pointer the page showed, when it is a processed meeting on the book
    # (the feed claimed it among the listed meetings, review of #1669 item 3)
    # it stands only when its receipt names THIS meeting: the pointer's id
    # is the meeting's, or its title is (review of #1669 round 2, item 1)
    shown, ok = _clean(inp.get("ref"), 512), None
    for e in evs:
        if shown and isinstance(e, dict) and e.get("type") == "meeting_processed":
            d = e.get("data") if isinstance(e.get("data"), dict) else {}
            stored = str(d.get("source_ref") or e.get("source_ref") or "")
            if _ref_key(stored) == _ref_key(shown) and (
                    stored.rsplit(":", 1)[-1] == meeting_id or (_norm(d.get("title")) and _norm(d.get("title")) == _norm(raw_title))) \
                    and (_claimed_for(evs, stored, inp, meeting_id, raw_title) if isinstance(inp.get("occ"), list)
                         else _ref_of_occurrence(evs, e, stored, inp, meeting_id)):
                ok = stored
                break
    # a pointer the page showed and that does not stand for this occurrence
    # is no pointer: never look again by title (round 3, item 6)
    view = wrap_for(root, {"meeting_id": meeting_id, "title": raw_title, "start": inp.get("start"),
                           "next_start": inp.get("next_start")}, evs, owner_id=str(actor or ""), off=off,
                    ref=ok if ok or not shown else "", personal=fence)
    if view.get("held"):   # ruling 69: refused, nothing written
        return {"outcome": "refused", "line": WRAP_HELD_LINE.format(title=title)}
    mine = {r["id"]: r for r in view["mine"]}
    theirs = {r["id"]: r for r in view["theirs"]}
    # the workspace's own day, as every Hub date press reads it (CLOCK1)
    today = cs._now_calendar_day(cs._now_iso(), workspace_path=str(root)) or _dt.date.today()
    wrote: List[Dict[str, Any]] = []
    placed = tracked = 0
    place = inp.get("place") if isinstance(inp.get("place"), dict) and not files_only else {}
    for cid, how in list(place.items())[:WRAP_CAP]:
        cid, how = str(cid), str(how or "")
        if cid not in mine or how not in PLACE_CHOICES:
            continue
        try:
            if how == "notmine":
                res = cs.disown_commitment(str(root), cid, disowned_by=str(actor or ""), source_skill=SOURCE_SKILL,
                                           reason="Not mine, said on the Hub's wrap-up")
                # only a disown that wrote is taken back by Put it back (review of #1669, item 2)
                if str((res or {}).get("status") or "") == "disowned":
                    wrote.append({"kind": "notmine", "id": cid})
                    placed += 1
            else:
                if how == "today":
                    day = today
                else:   # the Hub's one "this week" (cockpit_helpers.week_end, cr1#1657), never today
                    from cockpit_helpers import week_end
                    day = week_end(today)
                res = due_set.set_due(str(root), cid, when_iso=day.isoformat(), actor_id=str(actor or ""),
                                      source_skill=SOURCE_SKILL, reason="Placed on the Hub's wrap-up")
                seq = ((res or {}).get("event") or {}).get("seq")
                if str((res or {}).get("status") or "") == "set" and isinstance(seq, int):
                    wrote.append({"kind": "due", "id": cid, "seq": seq})
                    placed += 1
        except Exception:  # noqa: BLE001 - this one is not placed; the rest still are
            continue
    for cid in ([] if files_only else [str(x) for x in _list(inp.get("track"))]):
        row = theirs.get(cid)
        if row is None:
            continue
        if not row.get("pending"):
            continue   # already tracked: nothing to write, nothing to count
        from needs_review_queue import confirm_items
        try:
            res = confirm_items(str(root), [cid], source_skill=SOURCE_SKILL, confirm_weak_ids=[cid])
        except Exception:  # noqa: BLE001
            continue
        # one id per call, so its own count says whether it was confirmed
        if int((res or {}).get("n_confirmed") or 0) == 1:
            wrote.append({"kind": "track", "id": cid})
            tracked += 1
    decided = {r["id"]: r for r in view["decided"]}
    wrong = [] if files_only else [{"id": str(x), "text": decided[str(x)]["text"], "note": CORRECTION_LINE}
                                   for x in _list(inp.get("wrong")) if str(x) in decided]
    follow = "" if files_only else str(inp.get("follow") or "")
    follow = follow if follow in FOLLOW_CHOICES else ""
    carried = [] if files_only else [_clean(x) for x in _list(inp.get("carried")) if _clean(x)]
    what = ", ".join(x for x in (
        _n(placed, "promise placed", "promises placed"), _n(tracked, "of theirs tracked", "of theirs tracked"),
        _n(len(wrong), "decision marked not right", "decisions marked not right"),
        _n(len(carried), "point carried", "points carried")) if x)
    line = (DONE_LINE.format(title=title) if files_only
            else WRAPPED_LINE.format(title=title, what=(what[0].upper() + what[1:] + ".") if what else WRAP_NOTHING))
    people = [p for p in _attendees(evs, meeting_id) if off is not None and p not in off] if off is not None else []
    row = _append(root, {"type": WRAP_EVENT, "source_skill": SOURCE_SKILL, "person_ids": people, "data": {
        "hub_choice": choice_id, "meeting_id": meeting_id, "title": title, "start": _clean(inp.get("start"), 40),
        "person_ids": people, "wrote": wrote, "wrong": wrong, "follow": follow, "carried": carried, "line": line,
        **({"done": True} if files_only else {})}})
    if not row:
        return {"outcome": "error", "line": UNDO_FAILED_LINE.format(title=title)}
    return {"outcome": "applied", "line": line, "seq": row.get("seq"), "meeting_id": meeting_id}


def _wrong_said(evs: List[dict], stored: str, meeting_id: str) -> set:
    """The decisions already marked not right for this write-up: on an Apply
    row naming its ref, or on a standing wrap-up row of this meeting (one put
    back does not count). Pure."""
    rows = [e for e in evs if isinstance(e, dict) and isinstance(e.get("data"), dict)
            and e.get("type") in (WRAP_EVENT, APPLY_EVENT)]
    undone = {str(e["data"].get("undoes_choice")) for e in rows if e["data"].get("undoes_choice")}
    out: set = set()
    for e in rows:
        d = e["data"]
        if d.get("undoes_choice") or str(d.get("hub_choice")) in undone:
            continue
        mine = (_ref_key(str(d.get("ref") or "")) == _ref_key(stored)) if e["type"] == APPLY_EVENT \
            else str(d.get("meeting_id")) == str(meeting_id)
        if mine:
            out |= {str(w.get("id")) for w in d.get("wrong") or [] if isinstance(w, dict) and w.get("id")}
    return out


def _meetapply(root: Path, c: dict, inp: dict, choice_id: str, actor: str, evs: List[dict]) -> Dict[str, Any]:
    """cr1#1787 part D: the meeting page's Apply (ruling 125g). Only what the
    owner changed rides it: Ignore (closed with a reason, nothing deleted),
    the star (tracked first, then added to Focus, in that order, 128j) and
    "Not right" on a decision (`wrong`: a correction only, as `_wrap`
    records it; the decision row stands; one already recorded for this
    write-up is not recorded again). Track is already true: the write-up
    tracks heard commitments itself (130b). Never sends anything. The press
    names the write-up's ref, checked against the book; only that
    write-up's own heard commitments and decisions are touched, under the
    fence (a held meeting changes nothing).

    All or nothing, in order: the row this press writes is checked against
    the book's gate BEFORE anything is closed or tracked, so an unwritable
    row changes nothing. A step that fails after that is named on the row
    (`not_done`) and in the answer's line, never a silent half."""
    import commitment_state as cs
    from event_gate import gate_events

    meeting_id = _clean(c.get("n"), 512)
    if not meeting_id:
        return {"outcome": "refused", "line": NO_MEETING_LINE}
    if str(inp.get("calendar") or "") == "personal":
        return {"outcome": "refused", "line": PERSONAL_LINE}
    raw_title = _clean(inp.get("title") or c.get("title"), TITLE_CAP)
    title = raw_title or "the meeting"
    fence = personal_fence(root)
    if fence is None:
        return {"outcome": "refused", "line": APPLY_HELD_LINE.format(title=title)}
    shown, stored = _clean(inp.get("ref"), 512), ""
    for e in evs:
        if shown and isinstance(e, dict) and e.get("type") == "meeting_processed":
            d = e.get("data") if isinstance(e.get("data"), dict) else {}
            ref = str(d.get("source_ref") or e.get("source_ref") or "")
            if _ref_key(ref) == _ref_key(shown):
                stored = ref
                break
    if not stored:
        return {"outcome": "refused", "line": APPLY_NO_REF_LINE}
    view = wrap_for(root, {"meeting_id": meeting_id, "title": raw_title, "start": inp.get("start")}, evs,
                    owner_id=str(actor or ""), off=fence["off"], ref=stored, personal=fence)
    if view.get("held"):
        return {"outcome": "refused", "line": APPLY_HELD_LINE.format(title=title)}
    heard = {r["id"]: r for r in view["mine"]}
    heard.update({r["id"]: r for r in view["theirs"]})
    # what this press will do, worked out before anything is written: only this write-up's own
    # heard commitments and only the two changes, each once
    steps: List[tuple] = []
    for it in [x for x in _list(inp.get("items")) if isinstance(x, dict)][:WRAP_CAP]:
        cid, act = str(it.get("id") or ""), str(it.get("act") or "")
        if cid in heard and act in APPLY_ACTS and (cid, act) not in steps:
            steps.append((cid, act))
    decided = {r["id"]: r for r in view["decided"]}
    said = _wrong_said(evs, stored, meeting_id)
    wrong: List[Dict[str, Any]] = []
    for x in _list(inp.get("wrong"))[:WRAP_CAP]:
        x = str(x)
        if x in decided and x not in said and all(w["id"] != x for w in wrong):
            wrong.append({"id": x, "text": decided[x]["text"], "note": CORRECTION_LINE})

    def row_of(wrote, not_done, line):
        return {"type": APPLY_EVENT, "source_skill": SOURCE_SKILL, "person_ids": [], "data": {
            "hub_choice": choice_id, "meeting_id": meeting_id, "ref": stored, "title": title, "wrote": wrote,
            "wrong": wrong, "not_done": not_done, "line": line}}

    # the gate, first: a row the book would refuse means nothing is changed at all
    try:
        gate_events([row_of([], [], APPLY_NOTHING_LINE.format(title=title))], holder="cockpit_helpers",
                    events_jsonl_path=_events_path(root))
    except Exception:  # noqa: BLE001 - nothing closed, nothing tracked, nothing written
        return {"outcome": "refused", "line": APPLY_UNWRITABLE_LINE.format(title=title)}
    wrote: List[Dict[str, Any]] = []
    not_done: List[Dict[str, Any]] = []
    ignored = starred = 0
    no_focus = False
    for cid, act in steps:
        if act == "ignore":
            try:
                # PROV1: the close points at the write-up it was ignored from (the meeting's own notes)
                res = cs.close_commitment(str(root), cid, resolved_by=str(actor or ""), evidence=IGNORE_REASON,
                                          source_skill=SOURCE_SKILL, resolution="dropped", user_confirmed=True,
                                          source_ref=stored)
            except Exception:  # noqa: BLE001 - named below; the rest still are tried
                res = None
            if str((res or {}).get("status") or "") == "closed":
                wrote.append({"kind": "ignore", "id": cid})
                ignored += 1
            else:
                not_done.append({"id": cid, "act": "ignore"})
            continue
        # the star (128j): tracked first, then into Focus, in that order (Focus refuses an item not yet open)
        if heard[cid].get("pending"):
            from needs_review_queue import confirm_items
            try:
                res = confirm_items(str(root), [cid], source_skill=SOURCE_SKILL, confirm_weak_ids=[cid])
            except Exception:  # noqa: BLE001
                res = None
            if int((res or {}).get("n_confirmed") or 0) != 1:
                not_done.append({"id": cid, "act": "star"})
                continue
            wrote.append({"kind": "track", "id": cid})
        try:
            import hub_focus
        except ImportError:
            no_focus = True
            continue
        try:
            got = hub_focus.add(str(root), cid, choice_id=f"{choice_id}:{cid}")
        except Exception:  # noqa: BLE001
            got = None
        if str((got or {}).get("outcome") or "") in ("applied", "already"):
            wrote.append({"kind": "focus", "id": cid})
            starred += 1
        else:
            not_done.append({"id": cid, "act": "star"})
    what = ", ".join(x for x in (_n(ignored, "ignored", "ignored"), _n(starred, "added to Focus", "added to Focus"),
                                 _n(len(wrong), "decision marked not right", "decisions marked not right")) if x)
    line = APPLY_LINE.format(title=title, what=what) if what else APPLY_NOTHING_LINE.format(title=title)
    if no_focus:
        line = (line + " " + APPLY_NO_FOCUS_LINE).strip()
    if not_done:
        line = (line + " " + (APPLY_PART_ONE_LINE if len(not_done) == 1
                              else APPLY_PART_LINE.format(n=len(not_done)))).strip()
    try:
        row = _append(root, row_of(wrote, not_done, line))
    except Exception:  # noqa: BLE001 - checked above; said, never silent
        row = {}
    if not row:
        return {"outcome": "error", "line": APPLY_UNRECORDED_LINE.format(title=title, what=what or "nothing"),
                "wrote": wrote, "not_done": not_done}
    out = {"outcome": "error" if not_done else "applied", "line": line, "seq": row.get("seq"), "meeting_id": meeting_id}
    if not_done:
        out["not_done"] = not_done
        if wrote or wrong:
            # part D review (A, ii): some of it landed, so the Update counts it saved and says the line,
            # never "1 of your 1 changes" could not be saved
            out["partial"] = True
        out["light_line"] = light_line(line)
    return out


def _unwrap(root: Path, press_id: str, undo_id: str, actor: str, evs: List[dict]) -> Dict[str, Any]:
    import commitment_state as cs
    import due_set

    rows = [e for e in evs if isinstance(e, dict) and e.get("type") == WRAP_EVENT and isinstance(e.get("data"), dict)]
    press = next((e for e in rows if press_id and str(e["data"].get("hub_choice")) == press_id
                  and not e["data"].get("undoes_choice")), None)
    if press is None:
        return {"outcome": "refused", "line": WRAP_GONE_LINE}
    if any(str(e["data"].get("undoes_choice")) == press_id for e in rows):
        return {"outcome": "already", "line": WRAP_UNDONE_LINE}
    d = press["data"]
    title = _said_title(root, str(d.get("title") or "the meeting"))   # cr1#1867: as it is read now
    kept = 0
    for w in reversed(d.get("wrote") or []):
        try:
            if w.get("kind") == "due":
                res = due_set.undo_set_due(str(root), int(w["seq"]), undone_by=str(actor or ""), source_skill=SOURCE_SKILL)
                # refused when the item changed again since (the date stays, and the line says so)
                kept += 1 if str((res or {}).get("status") or "") in (due_set.STATUS_UNDO_REFUSED, due_set.STATUS_NOT_RECORDED) else 0
            elif w.get("kind") == "notmine":
                res = cs.undo_disown(str(root), str(w["id"]), undone_by=str(actor or ""), source_skill=SOURCE_SKILL)
                kept += 0 if (res or {}).get("reversed") is True else 1
            elif w.get("kind") == "track":
                res = cs.restore_review_flags(str(root), str(w["id"]), restored_by=str(actor or ""), source_skill=SOURCE_SKILL)
                kept += 0 if str((res or {}).get("status") or "") == "restored" else 1
        except Exception:  # noqa: BLE001 - this one stays, and the line says so
            kept += 1
    line = (UNWRAP_ONE_LINE.format(title=title) if kept == 1 else UNWRAP_PART_LINE.format(title=title, n=kept) if kept
            else UNWRAP_LINE.format(title=title) if d.get("wrote") else UNWRAP_NONE_LINE.format(title=title))
    row = _append(root, {"type": WRAP_EVENT, "source_skill": SOURCE_SKILL, "data": {
        "hub_choice": undo_id, "meeting_id": str(d.get("meeting_id") or ""), "title": title,
        "undoes_choice": press_id, "line": line}})
    return {"outcome": "applied", "line": line, "seq": row.get("seq")}
