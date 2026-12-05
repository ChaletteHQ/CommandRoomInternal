"""Suggested work streams (cr1#2212; ruling 2026-11-09: suggest, never create).

READ ONLY. When open items with no work stream gather around one company that
has no live work stream, Command Room suggests one for the owner to confirm.
Nothing here writes: Confirm and Not now are `stream_edit` presses the book
applies (`cockpit_helpers._apply_stream_suggestion`, cr1#2212 1b). Not now is a
`chat_dismissal` on the suggestion's id, quiet for `NOT_NOW_QUIET_DAYS`;
Confirm reads the suggestion again here and makes the stream only while it is
still offered.

The two numbers the owner is asked about are one constant each, so his answer
is a one-line change:

  SUGGEST_MIN_ITEMS    how many open items with no home, from one company,
                       make a suggestion (the owner's answer on the card: 3)
  SUGGEST_WINDOW_DAYS  how far back those items may have been opened (30)
  NOT_NOW_QUIET_DAYS   how long Not now keeps a suggestion away (30)

Fails closed on people: when who is hidden cannot be read, nothing is
suggested; an item naming anyone on the hidden list (off limits or tied to
the personal side, read by id) is left out, and a company with anyone hidden
on file is never suggested. An item's own words are not read here, so a page
that shows the items draws them through its feed/list rows. A company the
book marks personal, and the owner's own company, are never suggested. Names
come from the company record by id; no item's words are used.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

#: How many open items with no work stream, from one company, make a suggestion.
SUGGEST_MIN_ITEMS = 3
#: How many days back those items may have been opened.
SUGGEST_WINDOW_DAYS = 30
#: How long Not now keeps a suggestion away (the dismissal's snooze_until).
NOT_NOW_QUIET_DAYS = 30
#: At most this many suggestions at once, largest first.
SUGGEST_MAX = 3
#: The id a suggestion carries, and the target its Not now mutes.
SUGGESTION_PREFIX = "stream_suggestion:"
#: What the page shows under a suggestion's name; {n} the item count.
WHY_LINE = "{n} open items with no work stream in the last {days} days"
#: Confirm on a suggestion the book no longer offers; nothing is written.
SUGGESTION_GONE_LINE = "That suggestion has changed since the page showed it, so nothing was written."
#: Not now, written.
NOT_NOW_LINE = "Not now. That suggestion stays away for {days} days."
#: After "Started the work stream X": how many of its items were moved there,
#: all of them (MOVED_ALL_LINE), some (MOVED_LINE) or none (NONE_MOVED_LINE).
MOVED_ALL_LINE = " and moved its {n} open items there."
MOVED_LINE = " and moved {n} of its {total} open items there."
NONE_MOVED_LINE = ", but none of its items could be moved."
#: Confirm on a suggestion whose work stream is already there (a Confirm
#: stopped part way, or new items since): the items move into it.
MOVED_INTO_LINE = "Moved {what} to the work stream {name}."
#: ... and none could be moved; nothing was written.
NONE_INTO_LINE = "None of its items could be moved to the work stream {name}; nothing was written."


def _person_org(p: Dict[str, Any]) -> str:
    # people_view.company_of's rule: the canonical field, then the deprecated one
    for key in ("primary_org_id", "org_id"):
        v = str(p.get(key) or "").strip()
        if v:
            return v
    return ""


def _personal_org(o: Dict[str, Any]) -> bool:
    return str(o.get("relationship_type") or "").strip().lower() == "personal" or o.get("personal") is True


def suggested_streams(workspace_root, now_iso: Optional[str] = None) -> List[Dict[str, Any]]:
    """The work streams Command Room suggests, largest first, at most
    `SUGGEST_MAX`. Each is `{id, org_id, name, ids, n, into, why}`; `ids` are
    the open items it would take in, `into` the id of the work stream of that
    name already there ("" when Confirm would start one). Writes nothing; never raises past the
    caller's own fence (an unreadable part answers no suggestions)."""
    import hub_work
    import loose_ends as le
    import thread_cards as tc
    from entities_io import entities_collection, read_entities_json
    from events_io import load_events_owner_scoped
    from mute_ledger import live_mutes
    from thread_writer import UNAFFILIATED_ORG_ID
    from cockpit_helpers import _stream_for_name

    root = Path(str(workspace_root))
    hidden = hub_work.hidden_people(root)
    if hidden.get("unread"):
        return []   # fail closed: who is hidden cannot be read, so nobody's company is offered
    hid = set(hidden.get("ids") or ())
    try:
        ent = read_entities_json(root / "_hq" / "data" / "entities.json")
    except (FileNotFoundError, ValueError, OSError):
        return []
    if not isinstance(ent, dict):
        return []
    people = [p for p in entities_collection(ent, "people") if isinstance(p, dict) and p.get("id")]
    orgs = {str(o["id"]): o for o in entities_collection(ent, "orgs") if isinstance(o, dict) and o.get("id")}
    org_of = {str(p["id"]): _person_org(p) for p in people}
    _threads, _names, org_names, owner = tc._book(root)
    owner = str(owner or "")
    # a company with anyone hidden on file is never offered
    walled = {org_of.get(pid, "") for pid in hid} - {""}
    # the owner's own company is not a work stream to suggest
    walled.add(org_of.get(owner, ""))
    walled |= {oid for oid, o in orgs.items() if str(o.get("relationship_type") or "").strip().lower() == "self"}
    walled.discard("")
    # a company that already has a live thread or work stream needs none
    threads = [t for t in entities_collection(ent, "threads") if isinstance(t, dict) and t.get("id")]
    housed = {str(t.get("org_id") or t.get("affiliation_id") or "") for t in threads if tc._live(t)} - {""}

    view = le.loose_ends_view(root, now_iso, kind=le.KIND_UNFILED)
    groups: Dict[str, List[str]] = {}
    for r in view.get("rows") or []:
        age = r.get("age_days")
        if not isinstance(age, int) or age < 0 or age > SUGGEST_WINDOW_DAYS:
            continue
        cid = str(r.get("id") or "")
        parties = {str(x) for x in [r.get("owner_id")] + list(r.get("counterparty_ids") or []) if x} - {owner}
        if not cid or not parties or parties & hid:
            continue
        companies = {org_of.get(p, "") for p in parties} - {"", UNAFFILIATED_ORG_ID}
        if len(companies) != 1:
            continue   # no company, or more than one: not clearly one company's work
        groups.setdefault(companies.pop(), []).append(cid)

    now = now_iso
    if not now:
        import datetime as _dt
        now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    muted: set = set()
    evs: list = []
    if (root / "_hq" / "data" / "events.jsonl").exists():
        evs = load_events_owner_scoped(str(root))[0]
        muted = {str(m.get("target_id") or "") for m in live_mutes(evs, now)}

    picks = []
    for oid, ids in groups.items():
        org = orgs.get(oid)
        name = str(org_names.get(oid) or "").strip()   # the company's name as the cards say it
        if (len(ids) < SUGGEST_MIN_ITEMS or not org or not name or oid in walled or oid in housed
                or _personal_org(org) or (SUGGESTION_PREFIX + oid) in muted):
            continue
        # review of #2458: what the company's name means on the book. A work stream
        # is made with the owner's company on it, so one a Confirm made is found by
        # name: still offered while items are left, its Confirm moving them into
        # that stream ("into"), never a second one; a stream a Confirm left half
        # made is finished by the next. A name a plain, archived or closed thread
        # holds is not offered: its Confirm could only be refused.
        how, found = _stream_for_name(root, name, evs)
        if how not in ("new", "existing", "resume"):
            continue
        picks.append((len(ids), name, oid, sorted(ids), str(found or "") if how == "existing" else ""))
    picks.sort(key=lambda x: (-x[0], x[1].lower(), x[2]))
    return [{"id": SUGGESTION_PREFIX + oid, "org_id": oid, "name": name[:120], "ids": ids, "n": n,
             "into": into, "why": WHY_LINE.format(n=n, days=SUGGEST_WINDOW_DAYS)}
            for n, name, oid, ids, into in picks[:SUGGEST_MAX]]
