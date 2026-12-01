"""The take-back's run side (S1 P13a; S1 5.8; the build paper
`paper_P13a_2026-11-28.md`, revision 2.2, decisions 158cz, 158dw, 158dy).

A take-back is the Undo the Hub page writes once a press can no longer be
deleted (it was claimed, it has `progress`, or the page was not quiet):

    {kind: <the original's kind>, action: "takeback", back_of: <press id>,
     created_at, view}

The run settles the original first, reverses exactly what that press wrote,
once and only while it still stands, writes one book row naming both, and
answers in one fixed line that names no person (S1 line 347).

This module holds the pure parts: the book lookup by press id
(`press_writes`), the planner's checks (`plan_takebacks`), and the settle
cases (`settle_case`). `cockpit_helpers` routes, claims and writes.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Tuple

from hub_tidy import TIDY_BACK as _TIDY_BACK, TIDY_VERBS as _TIDY_VERBS

#: the page's verb for a take-back
TAKEBACK_VERB = "takeback"
#: at most this many take-backs are claimed by one run (the page store's
#: `in` limit, db.d.ts; under S1 5.6's cap of 50 on a read; 158dw Q9)
TAKEBACK_MAX = 30
#: the take-back's own audit surface (a `cockpit` surface, so `_apply_trouble`
#: reads it; review S9)
TAKEBACK_SURFACE = "cockpit-takeback"
#: on a take-back's book entry: this take-back marked its original taken back
#: although its reversal was refused or failed (case D; review of 3a95752c4
#: M1), so the named-original fence holds the original as it holds a
#: settled one, and no later run writes or resumes it (paper case 8)
FENCE_KEY = "fence"
#: the action on a take-back's put-back entries: undo-shaped, so
#: `page_snapshot.applied_ids_since` takes the item out again (review M7)
TAKEBACK_ACTION = "undo takeback"
#: P13a's stamp on every claim it writes, so the page offers a take-back only
#: on a press a P13a run claimed (158dw Q5 (b))
CLAIM_STAMP_KEY = "tb"
#: the feed flag every P13a rebuild writes in `feed/counts` (158dw Q5 (a))
FEED_FLAG_KEY = "takes_takeback"

# ---- the fixed, person-free lines (review M8; paper 3.6) ----
LINE_BEFORE_SAVED = "Taken back before it was saved; nothing was written."
LINE_NOT_SAVED = "That change was not saved, so there was nothing to take back."
LINE_UNCONFIRMED = ("That change could not be confirmed, so nothing was put back; "
                    "the item shows whether it changed.")
LINE_NOT_FOUND = "That change could not be found on your book, so nothing was put back."
LINE_CANNOT = "That one cannot be taken back once it is saved."
LINE_PUT_BACK = "Put back."
LINE_PUT_BACK_N = "Put back: {n} items."
LINE_PUT_BACK_PART = "Put back: {n}; {m} had changed since, so they were left."
LINE_CHANGED_SINCE = "That had changed since, so it was left as it is; nothing was written."
LINE_NEWER_DATE = "That has a newer date now, so it was left as it is; nothing was written."
LINE_OTHER_WORK = "That has other work on it now, so it stays; nothing was written."
LINE_NO_SEQ = "That one could not be matched to the change it made; nothing was written."
LINE_ONLY_PART = "Only part of that went back; check the item."
LINE_MISMATCH = "That Undo does not match a change that can be taken back; nothing was written."
LINE_REPEAT = "That was already taken back; nothing was written."

#: every line a take-back may answer: a guard holds the module to it
TAKEBACK_LINES = (LINE_BEFORE_SAVED, LINE_NOT_SAVED, LINE_UNCONFIRMED, LINE_NOT_FOUND, LINE_CANNOT,
                  LINE_PUT_BACK, LINE_PUT_BACK_N, LINE_PUT_BACK_PART, LINE_CHANGED_SINCE, LINE_NEWER_DATE,
                  LINE_OTHER_WORK, LINE_NO_SEQ, LINE_ONLY_PART, LINE_MISMATCH, LINE_REPEAT)


PRESS_ID_MAX = 160


def _verb(c: Dict[str, Any]) -> str:
    return str(c.get("action") or "").strip().lower()


def is_takeback(c: Any) -> bool:
    """True for a take-back press as the page writes it. Pure."""
    return isinstance(c, dict) and _verb(c) == TAKEBACK_VERB


def _seq(ev: Dict[str, Any]) -> Optional[int]:
    s = ev.get("seq")
    return s if isinstance(s, int) and not isinstance(s, bool) else None


# ---------------------------------------------------------------------------
# the book lookup by press id (paper 3.3; 158dw Q3)
# ---------------------------------------------------------------------------

def press_writes(events: Iterable[Dict[str, Any]], press_id: str) -> Dict[str, Any]:
    """READ ONLY. What the book says one press wrote, by its id:

      * `landed_reverse`: what a take-back reverses: an audit entry whose
        `id` is this press and whose `said` is `applied`, and a Hub row the
        press stamped (`hub_choice`, a to-do's `source_ref`, a draft's
        `press_id`, a page record's `page_choice_id`), each `{n, seq?, undo?,
        type, surface?, action?}`;
      * `landed_repeat`: S4-11's [C2] repeat set: applied OR already, so a
        resume never writes twice. Never the take-back's reverse set;
      * `taken_back`: a SETTLED take-back row names this press (an entry on
        the take-back surface with `back_of` this press and `said: applied`);
        a refused take-back fences nothing (review RC M2). A case-D entry
        with `fence: true` (its reversal refused or errored) is NOT
        `taken_back` here, though `settled_takebacks` fences its original.
        That is meant (PB13's N1 on a15315ed6): a second Undo then settles
        again as D and may put back what the first could not, while the
        fence still keeps the original from ever being written;
      * `named`: some row names the press at all.

    An entry answered `already`, `refused`, `error` or `waiting` is never in
    `landed_reverse` (review M3)."""
    pid = str(press_id or "").strip()
    out: Dict[str, Any] = {"landed_reverse": [], "landed_repeat": [], "taken_back": False, "named": False,
                           "taken_back_by": ""}
    if not pid:
        return out
    from connector_adapters.provenance import dedup_key_of
    from cockpit_helpers import TODO_REF_SCHEME  # noqa: WPS433 - the one spelling of the to-do's ref

    todo_ref = dedup_key_of(TODO_REF_SCHEME + ":" + pid)  # G30: as `_todo_id` compares it
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        typ = str(ev.get("type") or "")
        if typ == "apply_choices_applied":
            surface = str(d.get("surface") or "")
            for a in d.get("actions") or []:
                if not isinstance(a, dict):
                    continue
                said = str(a.get("said") or "")
                if surface == TAKEBACK_SURFACE:
                    if str(a.get("back_of") or "") == pid:
                        out["named"] = True
                        if said == "applied":
                            out["taken_back"] = True
                            out["taken_back_by"] = out["taken_back_by"] or str(a.get("id") or "")
                    continue
                if str(a.get("id") or "") != pid:
                    continue
                out["named"] = True
                item = {"n": a.get("n"), "type": typ, "surface": surface, "action": a.get("action")}
                if isinstance(a.get("seq"), int) and not isinstance(a.get("seq"), bool):
                    item["seq"] = a["seq"]
                if isinstance(a.get("undo"), dict):
                    item["undo"] = dict(a["undo"])
                if said == "applied":
                    out["landed_reverse"].append(item)
                    out["landed_repeat"].append(item)
                elif said == "already":
                    out["landed_repeat"].append(item)
            continue
        stamped = (str(d.get("hub_choice") or "") == pid or dedup_key_of(d.get("source_ref")) == todo_ref
                   or str(d.get("press_id") or "") == pid or str(d.get("page_choice_id") or "") == pid)
        if not stamped:
            continue
        out["named"] = True
        item = {"n": d.get("id") or d.get("commitment_id") or d.get("reminder_id") or d.get("target_id"),
                "type": typ}
        if _seq(ev) is not None:
            item["seq"] = _seq(ev)
        out["landed_reverse"].append(item)
        out["landed_repeat"].append(item)
    return out


def feed_counts_fields() -> Dict[str, Any]:
    """The fields a P13a run adds to `feed/counts` (158dw Q5 (a)): the page
    sends take-backs only while the newest feed carries `takes_takeback:
    true`. `feed/counts` has no writer yet: it is PA3's (R3a; S3 5.3), and
    PA3's builder merges these fields into the document it builds, so the
    flag is written by the same run that can settle a take-back. Pure."""
    return {FEED_FLAG_KEY: True}


def stamp_press_id(entry: Dict[str, Any], press_id: Any) -> Dict[str, Any]:
    """NAMED STUB, held for S4-11 (decision 158dw Q8; paper 3.3). S4-11 adds
    the press id (`id`) to the audit entries of the appliers S4-4 touches
    first; P13a then adds it to the rest, with `seq`, a bounded `undo` and
    `back_of`, and merges onto S4-11. S4-11 is on the offline MacBook, so
    this writes nothing yet and has no caller: until it lands, `press_writes`
    finds a press through the Hub rows it stamps (`hub_choice`, a to-do's
    `source_ref`, `press_id`, `page_choice_id`) and the audit entries that
    already carry `id` (tidy, the take-back's own row). Pure."""
    return entry


def settled_takebacks(events: Iterable[Dict[str, Any]]) -> Dict[str, str]:
    """READ ONLY. `{original press id: take-back id}` for every take-back the
    book records as SETTLED (`said: applied` on the take-back surface), and
    every case-D take-back that marked its original over a refused or failed
    reversal (`fence: true`; review of 3a95752c4 M1, paper case 8). The
    named-original fence reads it: a take-back refused at planning, or as F,
    fences nothing (review RC M2)."""
    out: Dict[str, str] = {}
    for ev in events or []:
        if not isinstance(ev, dict) or ev.get("type") != "apply_choices_applied":
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if str(d.get("surface") or "") != TAKEBACK_SURFACE:
            continue
        for a in d.get("actions") or []:
            if isinstance(a, dict) and a.get("back_of") and (str(a.get("said") or "") == "applied"
                                                             or a.get(FENCE_KEY) is True):
                out.setdefault(str(a["back_of"]), str(a.get("id") or ""))
    return out


# ---------------------------------------------------------------------------
# planning (paper 3.1)
# ---------------------------------------------------------------------------

def originals_query(waiting: Iterable[Any]) -> Optional[Dict[str, Any]]:
    """READ 9 (paper 3.2; S1 5.6 by its dated line): the page read a run makes
    at T8 when it holds take-backs, for the presses they name that are not in
    its own waiting read. `{collection, query: {where, limit}}` for the page
    store's `query`, or None when no take-back needs one. The `in` list takes
    at most `TAKEBACK_MAX` ids (the store's limit of 30, db.d.ts). The device's
    `claim` answer prints it, so the run never types an id. Pure."""
    rows = []
    for raw in waiting or []:
        if not isinstance(raw, dict):
            continue
        c = dict(raw["data"]) if isinstance(raw.get("data"), dict) else dict(raw)
        c.setdefault("id", raw.get("doc_id") or raw.get("id"))
        rows.append(c)
    have = {str(c.get("id") or "") for c in rows}
    want: List[str] = []
    for c in rows:
        if is_takeback(c):
            back = str(c.get("back_of") or "").strip()
            if back and back not in have and back not in want and len(back) <= PRESS_ID_MAX:
                want.append(back)
    if not want:
        return None
    want = sorted(want)[:TAKEBACK_MAX]
    return {"collection": "choices", "query": {"where": [["id", "in", want]], "limit": len(want)}}


def takeback_shape_line(tb: Dict[str, Any], original: Optional[Dict[str, Any]]) -> str:
    """The refusal line for a take-back that cannot be taken at planning, or
    "" when it is well formed: it names a press, not itself, not another
    take-back, and its kind is the original's (when the original was read).
    An undo-shaped original (a `reopen`, a Focus `undo`, ...) is not refused
    here: its key has no reverser in `TAKEBACK_REVERSERS`, so it settles as
    F (review S5), decided per key, never per verb (`remove` is a real
    Focus verb and an Undo on mail). Pure."""
    back = str(tb.get("back_of") or "").strip()
    tid = str(tb.get("id") or "").strip()
    if not back or len(back) > PRESS_ID_MAX or back == tid:
        return LINE_MISMATCH
    if isinstance(original, dict):
        if is_takeback(original):
            return LINE_MISMATCH
        if str(original.get("kind") or "").strip().lower() != str(tb.get("kind") or "").strip().lower():
            return LINE_MISMATCH
    return ""


def group_takebacks(takebacks: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(the take-backs to settle, the repeats): grouped by `back_of`, the
    oldest by `created_at` (then id) settles and the rest answer the repeat
    line (review RC S4). Pure."""
    first: Dict[str, Dict[str, Any]] = {}
    repeats: List[Dict[str, Any]] = []
    for tb in sorted(takebacks, key=lambda c: (str(c.get("created_at") or ""), str(c.get("id") or ""))):
        back = str(tb.get("back_of") or "").strip()
        if back in first:
            repeats.append(tb)
        else:
            first[back] = tb
    return list(first.values()), repeats


# ---------------------------------------------------------------------------
# reversers (paper section 4)
# ---------------------------------------------------------------------------

#: How a key's write is taken back: the undo press the run builds and sends
#: through that kind's own writer, with every check the writer already makes.
#: `seq`: the verb with `back_of` and `back_seq` (never without a seq, review
#: M4); `press`: the verb with `input` naming the press (`input.press` for the
#: Hub's own kinds); `back_of`: the verb with `back_of`; `tokens`: the verb
#: with the press's own `undo` tokens. A key not here has no reverser: F.
#: `direct`: a reverser the store offers by press id, called by the settle
#: step itself (people's `undo_star_for_choice`). PB9's round (paper
#: section 4): `review_seq` reopens the close a review Confirm wrote, by the
#: seq its result keeps; `tidy` is the tidy press's own Undo row, built as the
#: page builds it (`tdBackRow`); `reminder_add` deletes the reminder the press
#: made; `reminder_done` puts a cleared reminder back with a restore push,
#: only while nothing newer names it; `reminder_delete` restores a deleted
#: one through the delete reverser's own writer; `todo` drops a to-do or a
#: waiting the press made, refused when other work is on it since (158dw Q4),
#: then takes back its Focus pick.
#: `later` (paper 3.7) takes a Later or a Check back back whole: the press's
#: own undo batch (`press_batch`, kept on its result as `batch`), each leg
#: judged read-only first, then one `undo_batch`. A press with no batch (a
#: pile's or a plan's row, which share their pile's batch, or one saved
#: before P13a) is refused with the no-seq line.
TAKEBACK_REVERSERS: Dict[str, Tuple[str, str]] = {
    "commitment:snooze": ("undo_batch", "later"),
    "review:confirm": ("reopen", "review_seq"),
    **{"week:tidy:" + v: (_TIDY_BACK[v], "tidy") for v in _TIDY_VERBS.values()},
    "hub:reminder:add": ("delete", "reminder_add"),
    "hub:reminder:done": ("push", "reminder_done"),
    "hub:reminder:delete": ("restore", "reminder_delete"),
    "hub:todo:add": ("drop", "todo"),
    "hub:waiting:add": ("drop", "todo"),
    **{"commitment:" + v: ("reopen", "seq") for v in ("done", "confirm", "drop", "notwork")},
    "commitment:park": ("unpark", "seq"),
    # review RC M4: the store's own exact reverser, called directly
    "people:star": ("undo_star", "direct"),
    "people:unstar": ("undo_star", "direct"),
    **{"commitment:" + v: ("unassign", "commit_press") for v in ("assign", "newstream", "rehome")},
    **{"focus:" + v: ("undo", "back_of") for v in ("add", "remove", "order")},
    **{"meetplan:" + v: ("undo", "back_of") for v in ("add", "remove", "kind")},
    **{"prepedit:" + v: ("undo", "back_of") for v in ("agenda", "goal", "add", "remove")},
    **{"stillyours:" + v: ("undo", "tokens") for v in ("keep", "done", "drop", "drop_project")},
    "hub:meeting:save": ("undo", "press"),
    "hub:meeting:wrap": ("unwrap", "press"),
    "hub:meeting:done": ("unwrap", "press"),
    # each edit kind's own verbs (`cockpit_helpers._edit_verbs`), less its undo
    **{"hub:stream_edit:" + v: ("undo", "press") for v in ("add", "context", "rename", "set", "update")},
    **{"hub:person_edit:" + v: ("undo", "press") for v in ("add", "context", "rename", "set")},
    **{"hub:priority_edit:" + v: ("undo", "press") for v in ("add", "order", "rename", "set", "star")},
    **{"hub:commitment_edit:" + v: ("undo", "press") for v in ("context", "rename")},
    "hub:meeting_edit:attach": ("undo", "press"),
}


def original_key(doc: Dict[str, Any]) -> str:
    """The press-space key of a page press (as `update_press_key` names the
    lists `plan_apply` sorts it into), from the document itself. Pure."""
    from cockpit_helpers import INBOX_RULE_VERBS, PAGE_DRAFT_KIND, update_press_key

    kind = str(doc.get("kind") or "").strip().lower()
    verb = _verb(doc)
    if kind == "person":
        return "people:" + verb
    if kind == "mailrule" or (kind == "inbox" and verb in INBOX_RULE_VERBS):
        return "mail:" + verb
    if kind == "tidy":
        return "week:tidy:" + verb
    if kind in ("commitment", "inbox", "review", "week", "settings", "stillyours", "meetplan", "prepedit",
                "focus", PAGE_DRAFT_KIND):
        lst = kind
        return update_press_key(lst, doc)
    return update_press_key("hub", doc)


def reverser_of(doc: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """The reverser for a press, or None (F). Pure."""
    return TAKEBACK_REVERSERS.get(original_key(doc))


# ---------------------------------------------------------------------------
# the settle cases (paper 3.4; review RC M3, RC S1, RC S7)
# ---------------------------------------------------------------------------

def _claim_held_by(doc: Dict[str, Any], run_id: str, live) -> str:
    """"mine", "other" (another live claim) or "" (no live claim)."""
    if not doc.get("claimed_by") or not live(doc):
        return ""
    return "mine" if str(doc.get("claimed_by")) == str(run_id) else "other"


def settle_case(original: Optional[Dict[str, Any]], pw: Dict[str, Any], *, run_id: str,
                originals_read: bool, live) -> str:
    """The case one take-back settles as, checked in the order A, B, F, D,
    C, U, E, except that U for A's facts over another run's earlier claim
    comes before F (decision 158ku, review of 3a95752c4 M3): a held send
    another run claimed before answers "could not be confirmed" and is
    marked, never sent; the first that fits decides. `original` is the press as this
    run read it (its waiting read, or read 9), `pw` its `press_writes`,
    `originals_read` whether read 9 came back, `live(doc)` the claim test.
    Pure.

      A  this run holds both claims, the original is unapplied, nothing in
         the book names it, and it has no `progress`, no `partial: true`, no
         `result` (RC M3) and no earlier claim by another run (RC S7)
      B  waits: another live claim holds the original, this run does not
         hold its claim, or read 9 did not come back
      F  no reverser for its key
      D  something landed: `landed_reverse`, a `result` that says applied,
         `partial: true` or `progress`
      C  its `result` is refused or already, nothing landed
      U  could not be confirmed: an `error` result with nothing landed, A's
         facts over another run's earlier claim, or nothing else fits
      E  no original was found and the book names nothing"""
    if original is None:
        if not originals_read:
            return "B"
        return "D" if pw.get("landed_reverse") else ("U" if pw.get("named") else "E")
    res = original.get("result") if isinstance(original.get("result"), dict) else {}
    out = str(res.get("outcome") or "")
    unapplied = original.get("applied") is not True and not original.get("applied_at")
    holder = _claim_held_by(original, run_id, live)
    if unapplied:
        if holder == "other":
            return "B"
        if holder != "mine":
            return "B"
    clean = not (pw.get("named") or original.get("progress") or res.get("partial") is True or res)
    if unapplied and clean and not original.get("claimed_before"):
        return "A"
    if unapplied and clean:
        return "U"  # 158ku (M3): before F, so a taken-back send never goes out
    if reverser_of(original) is None:
        return "F"
    if pw.get("landed_reverse") or out == "applied" or res.get("partial") is True or original.get("progress"):
        return "D"
    if out in ("refused", "already"):
        return "C"
    return "U"


CASE_LINES = {"A": LINE_BEFORE_SAVED, "C": LINE_NOT_SAVED, "U": LINE_UNCONFIRMED, "E": LINE_NOT_FOUND,
              "F": LINE_CANNOT}


def _is_int(x: Any) -> bool:
    return isinstance(x, int) and not isinstance(x, bool)


def _landed(pw: Dict[str, Any], types: Tuple[str, ...]) -> Tuple[str, Optional[int]]:
    """(the item, its seq) of the newest landed Hub row of these types."""
    n, seq = "", None
    for i in pw.get("landed_reverse") or []:
        if i.get("type") in types and i.get("n"):
            n, seq = str(i["n"]), i.get("seq") if _is_int(i.get("seq")) else None
    return n, seq


def _written_since(events: Optional[Iterable[Dict[str, Any]]], seq: Optional[int], names, mine: str) -> bool:
    """True when a book row after `seq` names the item (`names(type, data)`),
    other than one this take-back itself wrote (stamped `mine` in its
    `hub_choice` or `cockpit_batch`), so a retried take-back reads its own
    write as done (review S2), never as a change since. With no book read,
    False: the writer's own checks still hold."""
    if events is None or not _is_int(seq):
        return False
    for ev in events:
        if not isinstance(ev, dict) or not _is_int(ev.get("seq")) or ev["seq"] <= seq:
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if mine and mine in (str(d.get("hub_choice") or ""), str(d.get("cockpit_batch") or "")):
            continue
        if names(str(ev.get("type") or ""), d):
            return True
    return False


def reminder_back_line(events: Optional[Iterable[Dict[str, Any]]], done_press: str, reminder_id: str,
                       mine: str = "") -> str:
    """READ ONLY. undo-exact (paper_undo-exact 3.2): whether the Hub's Undo of
    a cleared reminder still takes back exactly the clear its own Done press
    (`done_press`) made. "" when it does: that press's newest landed clear
    names this reminder, and no book row after it names the reminder, other
    than this Undo's own (stamped `mine`). Otherwise the fixed line it answers,
    writing nothing: `LINE_NO_SEQ` when that clear is not in the book (or the
    book was not read), `LINE_CHANGED_SINCE` when the reminder was written
    since. The take-back makes the same check (`reversal_presses`, mode
    `reminder_done`)."""
    rid = str(reminder_id or "").strip()
    if events is None or not str(done_press or "").strip() or not rid:
        return LINE_NO_SEQ
    evs = list(events)
    n, seq = _landed(press_writes(evs, str(done_press)), ("reminder_cleared",))
    if n != rid or not _is_int(seq):
        return LINE_NO_SEQ

    def _names(typ: str, d: Dict[str, Any]) -> bool:
        return str(d.get("reminder_id") or "") == rid or (typ == "reminder" and str(d.get("id") or "") == rid)
    return LINE_CHANGED_SINCE if _written_since(evs, seq, _names, str(mine or "")) else ""


def _created_seq(events: Optional[Iterable[Dict[str, Any]]], cid: str) -> Optional[int]:
    """The seq of the row that made commitment `cid`, or None."""
    for ev in events or []:
        d = ev.get("data") if isinstance(ev, dict) and isinstance(ev.get("data"), dict) else {}
        if ev.get("type") == "commitment" and str(d.get("id") or "") == cid and _is_int(ev.get("seq")):
            return ev["seq"]
    return None


#: the mark a take-back's own close carries (`cockpit_batch`), so a retry
#: knows the close is its own
def takeback_label(tid: str) -> str:
    return "takeback:" + str(tid or "")[:160]


#: a press id longer than this is hashed in its batch name (paper 3.7)
PRESS_BATCH_KEY_MAX = 64


def press_batch(label: str, press_id: Any) -> str:
    """Paper 3.7 (review S4): a Hub Later's own undo batch, one per press,
    for its line, its folded copies and a "waiting on" snooze: `<the run's
    label>:<the press id>`, the id hashed to 16 characters when longer than
    `PRESS_BATCH_KEY_MAX`. With no press id, the run's label as before. Pure."""
    import hashlib

    pid = str(press_id or "").strip()
    if not pid:
        return str(label or "")
    key = pid if len(pid) <= PRESS_BATCH_KEY_MAX else hashlib.sha256(pid.encode("utf-8")).hexdigest()[:16]
    return f"{label}:{key}"


def reversal_presses(tb: Dict[str, Any], original: Dict[str, Any], pw: Dict[str, Any], *,
                     run_id: str, events: Optional[List[Dict[str, Any]]] = None,
                     today: str = "") -> Tuple[List[Dict[str, Any]], str]:
    """(the undo presses that take one original back, a refusal line). Each
    undo press is a page-shaped document claimed by this run, with an id of
    its own (`<take-back id>:<n>`), sent through `plan_apply` and its kind's
    writer like any press. "" for the line when there are presses. `events`
    is the book as this run read it, for the checks that ask what changed
    since (a cleared reminder, a to-do with other work on it); `today` the
    workspace's day, for a cleared reminder's restore day. Pure."""
    rev = reverser_of(original)
    if rev is None:
        return [], LINE_CANNOT
    verb, mode = rev
    tid = str(tb.get("id") or "")
    oid = str(original.get("id") or tb.get("back_of") or "")
    res = original.get("result") if isinstance(original.get("result"), dict) else {}
    own = {"claimed_by": run_id, "created_at": str(tb.get("created_at") or "")}
    if mode == "later":
        # paper 3.7: whole, by the press's own batch, or not at all
        bid = str(res.get("batch") or "").strip()
        if not bid or original.get("pile"):
            return [], LINE_NO_SEQ
        return [{"id": tid + ":1", "_direct": "later_batch", "batch": bid[:240], "takeback_id": tid}], ""
    if mode == "review_seq":
        # the close a review Confirm wrote, reopened by its seq (the result keeps both)
        cid = str(res.get("commitment_id") or original.get("commitment_id") or "")[:80]
        seq = res.get("seq")
        if not cid or not _is_int(seq):
            return [], LINE_NO_SEQ
        return [dict(own, id=tid + ":1", kind="commitment", n=cid, action="reopen", back_of=oid,
                     back_seq=seq)], ""
    if mode == "tidy":
        # the tidy press's own Undo row, as the page's `tdBackRow` builds it
        row = dict(own, id=tid + ":1", kind="tidy", action=verb, back_of=oid)
        if verb in ("unmerge notes", "untidy clutter", "put back"):
            if not str(res.get("bucket") or "").strip():
                return [], LINE_NO_SEQ
            return [dict(row, n=str(res["bucket"])[:200])], ""
        n = res.get("thread_id") if _verb(original) == "make project" else original.get("n")
        seq = res.get("seq")
        if not _is_int(seq):
            seq = next((i["seq"] for i in reversed(pw.get("landed_reverse") or []) if _is_int(i.get("seq"))), None)
        if not n or not _is_int(seq):
            return [], LINE_NO_SEQ
        return [dict(row, n=str(n)[:200], back_seq=seq)], ""
    if mode in ("reminder_add", "reminder_done", "reminder_delete"):
        types = {"reminder_add": ("reminder",), "reminder_done": ("reminder_cleared",),
                 "reminder_delete": ("reminder_deleted",)}[mode]
        rid, seq = _landed(pw, types)
        rid = str(res.get("reminder_id") or rid) if mode == "reminder_add" else str(original.get("n") or rid)
        if not rid or (mode != "reminder_add" and not _is_int(seq)):
            return [], LINE_NO_SEQ
        undo_id = tid + ":1"

        def _names(typ: str, d: Dict[str, Any]) -> bool:
            return str(d.get("reminder_id") or "") == rid or (typ == "reminder" and str(d.get("id") or "") == rid)
        if mode != "reminder_add" and _written_since(events, seq, _names, undo_id):
            return [], LINE_CHANGED_SINCE
        if mode == "reminder_add":
            return [dict(own, id=undo_id, kind="reminder", n=rid[:120], action="delete")], ""
        if mode == "reminder_done":
            inp = original.get("input") if isinstance(original.get("input"), dict) else {}
            occ = str(inp.get("occurrence") or "")[:10]
            day = occ if occ and today and occ > today else str(today or "")[:10]
            if not day:
                return [], LINE_NO_SEQ
            return [dict(own, id=undo_id, kind="reminder", n=rid[:120], action="push",
                         input={"when": day, "restore": True})], ""
        return [{"id": undo_id, "_direct": "reminder_restore", "reminder_id": rid[:120], "takeback_id": tid}], ""
    if mode == "todo":
        # a to-do or a waiting the press made: dropped, then its Focus pick
        # taken back; refused when other work is on it since (158dw Q4)
        n_l, seq_l = _landed(pw, ("commitment",))
        # only an item THIS press made: a to-do names the press (`source_ref`);
        # a waiting has only its result's `applied`. An `already` names an
        # item another press made, and is never dropped.
        cid = (n_l or (str(res.get("commitment_id") or "") if str(res.get("outcome") or "") == "applied"
                       and not res.get("replayed") else ""))[:80]
        if not cid:
            return [], LINE_NO_SEQ
        made = _created_seq(events, cid)
        if made is None:
            made = seq_l
        if events is not None and made is None:
            return [], LINE_NO_SEQ

        def _names_c(typ: str, d: Dict[str, Any]) -> bool:
            return str(d.get("commitment_id") or "") == cid or (typ == "commitment" and str(d.get("id") or "") == cid)
        if _written_since(events, made, _names_c, takeback_label(tid)):
            return [], LINE_OTHER_WORK
        return [{"id": tid + ":1", "_direct": "todo_drop", "commitment_id": cid, "takeback_id": tid},
                {"id": tid + ":2", "_direct": "focus_undo", "back_of": (oid + ":focus")[:160], "takeback_id": tid}], ""
    base = {k: v for k, v in original.items()
            if k not in ("id", "_version", "result", "applied", "applied_at", "claimed_by", "claimed_at",
                         "progress", "taken_back", "taken_back_by", "undo", "back_seq", "input")}
    base.update({"action": verb, "claimed_by": run_id, "created_at": str(tb.get("created_at") or "")})
    if isinstance(original.get("input"), dict):
        base["input"] = dict(original["input"])
    if mode == "seq":
        seqs = [i["seq"] for i in pw.get("landed_reverse") or [] if isinstance(i.get("seq"), int)]
        seq = seqs[-1] if seqs else res.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            return [], LINE_NO_SEQ
        return [dict(base, id=tid + ":1", back_of=oid, back_seq=seq)], ""
    if mode == "commit_press":
        return [dict(base, id=tid + ":1", input=oid)], ""
    if mode == "press":
        return [dict(base, id=tid + ":1", input={"press": oid})], ""
    if mode == "back_of":
        return [dict(base, id=tid + ":1", back_of=oid)], ""
    if mode == "direct":
        return [{"id": tid + ":1", "_direct": verb, "person_id": str(original.get("n") or "")[:80],
                 "choice_id": oid, "takeback_id": tid}], ""
    if mode == "tokens":
        progress = original.get("progress") if isinstance(original.get("progress"), dict) else {}
        toks = [t for t in (res.get("undo") or []) + (progress.get("undo") or []) if isinstance(t, dict)]
        if not toks:
            return [], LINE_NO_SEQ
        return [dict(base, id=tid + ":1", undo=toks)], ""
    return [], LINE_CANNOT


def _undo_answer_kind(r: Dict[str, Any]) -> str:
    """One undo press's answer, read by its reason (review RC S2): "ok",
    "changed" or "error"."""
    from cockpit_helpers import BACK_MOVED_LINE, REMINDER_GONE_LINE, UNASSIGN_MOVED_LINE

    out = str(r.get("outcome") or "")
    line = str(r.get("line") or "")
    if out == "skip":
        return "skip"  # a step with nothing of this press's to take back (a to-do never picked)
    if out == "error":
        return "error"
    if out == "applied":
        return "ok"
    if out == "already":
        # a reminder no longer on the list was cleared or deleted since
        return "changed" if line in (BACK_MOVED_LINE, UNASSIGN_MOVED_LINE, REMINDER_GONE_LINE) else "ok"
    return "changed"


def reversal_answer(answers: List[Dict[str, Any]], refusal: str = "") -> Dict[str, Any]:
    """The take-back's own answer from its undo presses' answers: `{said,
    line, partial}`, from the fixed lines only (review M8). Never "nothing
    was written" over a part that went back (review M5, RC S3). Pure."""
    if refusal:
        return {"said": "refused", "line": refusal, "partial": False}
    kinds = [k for k in (_undo_answer_kind(a) for a in answers) if k != "skip"]
    n_ok = kinds.count("ok")
    n_changed = kinds.count("changed")
    if "error" in kinds or not kinds:
        return {"said": "error", "line": LINE_ONLY_PART, "partial": True}
    if n_ok and not n_changed:
        return {"said": "applied", "line": LINE_PUT_BACK if n_ok == 1 else LINE_PUT_BACK_N.format(n=n_ok),
                "partial": False}
    if n_ok:
        return {"said": "applied", "line": LINE_PUT_BACK_PART.format(n=n_ok, m=n_changed), "partial": True}
    # a reverser that judged the whole press first names its own fixed line
    # (a Later: "a newer date"); any other words never ride (review M8)
    own = next((str(a.get("takeback_line")) for a in answers if a.get("takeback_line") in TAKEBACK_LINES), "")
    return {"said": "refused", "line": own or LINE_CHANGED_SINCE, "partial": False}


__all__ = ["TAKEBACK_VERB", "TAKEBACK_MAX", "TAKEBACK_SURFACE", "TAKEBACK_ACTION", "CLAIM_STAMP_KEY",
           "FEED_FLAG_KEY", "FENCE_KEY", "TAKEBACK_LINES", "is_takeback", "press_writes", "settled_takebacks",
           "takeback_shape_line", "group_takebacks", "originals_query", "TAKEBACK_REVERSERS", "original_key", "reverser_of",
           "settle_case", "CASE_LINES", "reversal_presses", "reversal_answer", "takeback_label",
           "PRESS_BATCH_KEY_MAX", "press_batch", "feed_counts_fields", "stamp_press_id", "reminder_back_line"]
