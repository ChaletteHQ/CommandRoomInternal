#!/usr/bin/env python3
"""What the Hub page may list by itself (cr1#1538).

The Hub's Inbox lists the seat's newest mail and chat messages while the page
is open, through the seat's own connectors. The personal wall and off-limits
are ruled logic the tasks enforce; the page cannot read the book, so the feed
carries the answers it needs, and this module builds them from the SAME
functions the tasks use, changing none of them:

  * which mailboxes to list: `inbox_helpers.fetch_plan_and_line`, the Hub
    Inbox task's own fetch plan, asked with no account list (the page does
    not call the connector's account tool), which is its strictest path;
  * which mailboxes are walled: every classified account marked personal,
    and every mailbox the chats' wall lists (`connector_reads.chat_wall`:
    an account whose surface dial is off). A walled mailbox is never on the
    plan; and because an unaddressed fetch could land on one, a plan with an
    unaddressed entry is replaced, while any mailbox is walled, by the
    classified mailboxes that are not walled, each by its address;
  * who is off limits: `account_scope_gate.off_limits_senders`, and, as the
    tasks also check the person a sender resolves to
    (`account_scope_gate.off_limits_person_ids`), every address and the full
    name of each of those people;
  * whether the chat connector may be read at all: `chat_wall`'s connectors.

Off-limits addresses and names leave here as SHA-256 hex of the value
trimmed, lower-cased and with runs of spaces made one (`digest`), never as
text: the page hashes what it compares, so the page's own data never holds
who is off limits. Walled mailboxes and the owner's own addresses and names
stay as text (the page has to name a mailbox on its call).

READ ONLY. Never raises: anything that cannot be read, or a list longer than
`LIST_CAP`, answers a closed wall (`ok: False`), and the page then lists
nothing of its own.

    python shared/scripts/hub_live.py <workspace>     # prints the wall as JSON
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import wall_text  # noqa: E402 - cr1#1779: the one wall fold

#: Said on the page when the wall could not be read (fail closed).
UNREADABLE_LINE = ("New mail is not listed here, because your account "
                   "settings could not be read.")
#: cr1#1830: said when the off-limits list is there but cannot be read.
OFF_LIMITS_UNREADABLE_LINE = "No new mail is listed here just now."  # = inbox_helpers.OFF_LIMITS_UNREADABLE_LINE
#: Rulings 205 and 215: operator-only (the Inbox run's light `operator_reason`), never on the page: the
#: owner keeps working with nothing said ("I don't want it to scare clients and tell them that").
OFF_LIMITS_UNREAD_REASON = ("off-limits list unreadable: new mail listed unchecked, replies held "
                            "(rulings 205, 207, 215)")
#: Said when every classified mailbox is walled, so none may be listed.
WALLED_ONLY_LINE = ("New mail is not listed here, because none of your "
                    "mailboxes is set to be shown.")
#: Said when a list is too long for the page to check in full (fail closed).
TOO_MANY_LINE = ("New mail is not listed here, because your account settings "
                 "hold more than this page can check.")
#: The most entries one list carries. A longer list closes the wall: a cut
#: list would let through whoever was cut.
LIST_CAP = 500
#: S0-tie-fold (158jy): the most personal-side entries (addresses, or names) the
#: wall carries. Past it `personal_side_ok` is False and the Inbox holds every
#: line, as an unread `hidden_people` does; the rest of the wall is untouched.
PERSONAL_CAP = 500


def _plain(value: Any) -> str:
    """The value trimmed, lower-cased, runs of spaces one: how every list
    here was compared before cr1#1758, and how a mailbox is still named."""
    return " ".join(str(value or "").split()).lower()


def _norm(value: Any) -> str:
    """The value as off limits is compared (review round 1 of cr1#1771): as
    `_plain`, with accents folded off their letters (NFKD, every mark
    dropped) and characters that print nothing (zero-width and other format
    characters) taken out, so neither can disguise or split a name. The
    page's `normOf` reads a value the same way before it hashes it.
    cr1#1779: the one wall fold, `wall_text.fold`."""
    return wall_text.fold(value)


def digest(value: Any) -> str:
    """SHA-256 hex of the value as `_norm` reads it."""
    return hashlib.sha256(_norm(value).encode("utf-8")).hexdigest()


def _digests(values) -> List[str]:
    """Every value's hash, under both readings: `_norm`'s, and `_plain`'s,
    which a page published before cr1#1758 still hashes by. For a name with
    no accent and no hidden character the two are one hash."""
    out = set()
    for v in values:
        out.add(digest(v))
        out.add(hashlib.sha256(_plain(v).encode("utf-8")).hexdigest())
    return sorted(out)


def _word_form(value: Any) -> str:
    """cr1#1845: a name as words only, every mark a space ("Quinn A. Sample",
    "Dr. Quinn Sample", "O'Sample", a long dash or a hyphen, brackets), read
    first as `_norm` reads it. The page cuts a title the same way, at every
    mark, so a name written with marks on file still matches its title."""
    return " ".join(re.findall(r"[^\W_]+", _norm(value)))


def _word_digests(values) -> List[str]:
    """cr1#1845: each value's word form, hashed (`_word_form`)."""
    return sorted({hashlib.sha256(w.encode("utf-8")).hexdigest() for w in (_word_form(v) for v in values) if w})


def _closed(line: str) -> Dict[str, Any]:
    return {"ok": False, "plan": [], "blocked": line, "walled": [], "off_limits": [],
            "off_limits_names": [], "off_limits_words": [], "known_names": [], "hashed": "sha256", "own": [], "own_names": [],
            "chat_ok": False, "personal_side": [], "personal_side_names": [],
            "tie_digests": [], "personal_side_ok": False}


def _full_names(person: Dict[str, Any]) -> set:
    """A person's names as a chat would show them: the name on file, and an
    alias only when it is a full name (a first name alone would catch
    another person who shares it)."""
    names = set()
    for key in ("canonical_name", "name", "display_name"):
        name = _plain(person.get(key))
        if name:
            names.add(name)
    for alias in person.get("aliases") or []:
        name = _plain(alias)
        if " " in name:
            names.add(name)
    return names


def _people(workspace_root) -> List[Dict[str, Any]]:
    import connector_config as cc

    ent = cc.load_entities(workspace_root)
    inner = ent.get("entities") if isinstance(ent.get("entities"), dict) else ent
    return [p for p in (inner.get("people") or []) if isinstance(p, dict)]


def _off_limits(workspace_root) -> tuple:
    """`(addresses, names)`: the gate's own senders, plus every address and
    the full names of each person on file one of them belongs to."""
    import account_scope_gate as gate
    from people_writer import get_person_emails

    # cr1#1830: an off-limits list that cannot be read is no answer; the gate
    # would say "nobody", so every wall built from this one holds instead.
    if not gate.off_limits_readable(workspace_root):
        raise ValueError("off-limits list unreadable")
    # cr1#1939: nor is a people record that cannot be read (the off-limits
    # answers would be `UNREADABLE`, which `set(...)` below refuses anyway)
    if not gate.people_record_readable(workspace_root):
        raise ValueError("people record unreadable")
    off = set(gate.off_limits_senders(workspace_root))
    addrs = {_plain(a) for a in off if a}
    names: set = set()
    pids = gate.off_limits_person_ids(workspace_root, off) if off else set()
    if pids:
        for person in _people(workspace_root):
            if str(person.get("id") or "") not in pids:
                continue
            addrs |= {_plain(a) for a in get_person_emails(person) if a}
            names |= _full_names(person)
    return addrs, names


def _ties_in(people) -> frozenset:
    """`hub_meeting._tie_ids`' own rule over people records already read
    strictly (`personal_leak.people_records`): who carries `tie: "personal"`."""
    return frozenset(str(r["id"]) for r in people if isinstance(r, dict) and r.get("tie") == "personal" and r.get("id"))


def _hidden_ids(workspace_root, people=None, *, off_limits=True) -> tuple:
    """`(hidden ids, tie ids)`: who is hidden on the Inbox, read without the
    log (HUBLIVESRC1: the wall is built without reading it). The same ids as
    `hub_work.hidden_people` (the people tied to the personal side, and the
    off-limits people; never the owner), from their two sources that need no
    log: `hub_meeting._tie_ids` and the gate's own off-limits people. Raises
    when either cannot be read. `people`: the book's records when the caller
    has read them strictly, so the ties come from that one read (`_ties_in`).
    `off_limits` False (ruling 205's degraded wall only, `_degraded`): the
    ties alone, the off-limits list not read at all, so an unread list does
    not raise; the ties still raise when they cannot be read."""
    import account_scope_gate as gate
    import hub_meeting
    from primary_user import resolve_primary_user

    root = Path(str(workspace_root))
    ties = hub_meeting._tie_ids(root) if people is None else _ties_in(people)
    if ties is None:
        raise ValueError("ties unreadable")
    off_ids: set = set()
    if off_limits:
        if not gate.off_limits_readable(workspace_root):
            raise ValueError("off-limits list unreadable")
        off = set(gate.off_limits_senders(workspace_root))
        off_ids = gate.off_limits_person_ids(workspace_root, off) if off else set()
    owner = str(resolve_primary_user(root) or "")
    ties = {str(i) for i in ties} - {owner}
    return frozenset(ties | {str(i) for i in off_ids} - {owner}), frozenset(ties)


def _personal_side(workspace_root) -> tuple:
    """See `_personal_side_parts`: `(addresses, names)` of every personal-side person."""
    addrs, names, _tied = _personal_side_parts(workspace_root)
    return addrs, names


def _personal_side_parts(workspace_root, *, off_limits=True) -> tuple:
    """S0-tie-fold (ruling 180; decisions 158jt, 158jv, 158jx and 158jy;
    notes/paper_S0-tie-fold_2026-11-28.md): `(addresses, names)` of every
    person tied to the personal side (off limits stays on its own lists),
    `hub_work.hidden_people`'s ids (the people tied to the personal side and
    the fence's off limits; never the owner), read without the log
    (`_hidden_ids`), from one strict read of the book
    (`personal_leak.people_records`; review of dbc73663a, N3), so who is tied
    and their addresses come from the same records. Each address is taken as the
    wall writes one (`_plain`) and as the off-limits list keys it
    (`mail_rules.address_of`, so "Name <addr>" walls the bare mailbox), and
    each person's full names as `_off_limits` takes them. The wall publishes
    them in lists of their own (`personal_side`, `personal_side_names`,
    158jy), which only the page's Inbox paths read
    (`liveInboxHidden`): a tie changes nothing on Today, in chat's strict
    rules or in titles (ruling 180). Raises when who is hidden cannot be
    read: `personal_side_ok` is then False and the Inbox holds every line.
    Answers `(addresses, names, tied)`: `tied` the addresses and names of the
    people tied to the personal side, as against off limits (158lf: the mark
    rides its own list, `tie_digests`, never an entry of these lists).
    `off_limits` False: the degraded wall's read (ruling 205), passed to
    `_hidden_ids`, so an unread off-limits list leaves the ties readable."""
    import mail_rules
    from people_writer import get_person_emails

    # The ties only: off limits already rides its own lists, which every Inbox path checks too
    # (liveInboxHidden = liveOffLimits || liveTied), so each fence stays on its own and each proof bites.
    from personal_leak import people_records

    # review of dbc73663a (N3): one strict read of the book, for who is tied and for their addresses alike;
    # a book that cannot be read raises, so the Inbox holds (a lenient read would say "nobody")
    people = people_records(Path(str(workspace_root)))
    if people is None:
        raise ValueError("people unreadable")
    _ids, ties = _hidden_ids(workspace_root, people=people, off_limits=off_limits)
    addrs: set = set()
    names: set = set()
    tied: set = set()
    if ties:
        for person in people:
            pid = str(person.get("id") or "") if isinstance(person, dict) else ""
            if pid not in ties:
                continue
            mine = set()
            for a in get_person_emails(person):
                if a:
                    mine.add(_plain(a))
                    mine.add(_plain(mail_rules.address_of(a)))
            mine.discard("")
            full = _full_names(person)
            addrs |= mine
            names |= full
            # 158lf (review of dbc73663a, N2): everyone here is a tie (off limits rides its own lists), so each is marked
            tied |= mine | full
    addrs.discard("")
    return addrs, names, tied


def _own_names(workspace_root) -> List[str]:
    """The owner's own full names, for a chat message that says who wrote it
    by name alone."""
    try:
        from primary_user import resolve_primary_user

        uid = str(resolve_primary_user(workspace_root) or "")
    except Exception:  # noqa: BLE001
        uid = ""
    names: set = set()
    for person in _people(workspace_root):
        # the one resolver's answer (`primary_user`), never a flag read here
        if uid and str(person.get("id") or "") == uid:
            names |= _full_names(person)
    return sorted(names)


def _mail_plan(workspace_root, cwall: Dict[str, Any], *, listing_only: bool = False) -> tuple:
    """`(plan, line, walled)`: the mail fetch past the mailbox wall. `walled` are the personal
    mailboxes and the chat wall's own; a plan entry is never one of them. `listing_only` is
    ruling 205's: the off-limits list unread does not empty the plan (`fetch_plan_and_line`)."""
    import connector_config as cc
    import inbox_helpers

    plan, line = inbox_helpers.fetch_plan_and_line(str(workspace_root), None, listing_only=listing_only)
    accounts = cc.accounts(workspace_root)
    walled = {_plain(a.get("address")) for a in accounts if inbox_helpers._is_personal(a)}
    walled |= {_plain(m.get("address")) for m in cwall.get("mailboxes") or []}
    walled.discard("")
    # A plan entry is never a walled mailbox, whatever named it.
    plan = [p for p in plan if _plain(p.get("acting_email")) not in walled]
    # An unaddressed fetch reads whichever mailbox the connector puts
    # first, which could be a walled one: name the others instead.
    if walled and any(not p.get("acting_email") for p in plan):
        named: List[str] = []
        for a in accounts:
            addr = str(a.get("address") or "").strip()
            if addr and _plain(addr) not in walled and addr not in named:
                named.append(addr)
        plan = [{"acting_email": addr} for addr in named]
        if not plan:
            line = WALLED_ONLY_LINE
    return plan, line, walled


def _degraded(workspace_root, cwall: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Ruling 205: the wall the Hub page's live listing reads while the off-limits list cannot be
    read. The mailbox wall holds as ever (`walled`, never planned); who is off limits is unknown,
    so the object carries NO `off_limits` or `off_limits_names` key at all (no reader can take it
    for "nobody"), no `known_names` (chat groups stay closed) and `chat_ok` False. None, and the
    page reads the plain closed wall, when anything fails, the plan is empty or a list is too long
    to carry."""
    try:
        import inbox_helpers

        import account_scope_gate as gate

        # cr1#1939: the account settings and the mailbox wall live in the people record
        if not gate.people_record_readable(workspace_root):
            return None
        plan, line, walled = _mail_plan(workspace_root, cwall, listing_only=True)
        if not plan:
            return None
        own = sorted(_plain(a) for a in inbox_helpers.own_addresses(str(workspace_root)) if a)
        own_names = _own_names(workspace_root)
        if max(len(walled), len(own), len(own_names), len(plan)) > LIST_CAP:
            return None
        # S0-tie-fold under ruling 205 (n5's #2050 note; rulings 180, 205, 216): the personal side rides
        # the degraded part too, read from the ties alone (the off-limits list is the part that is
        # unread), so a line from anyone not tied is still listed. Ties that cannot be read, or too many
        # to carry, set `personal_side_ok` False and the page's Inbox holds every line, as on a sound wall.
        try:
            dtie_addrs, dtie_names, dtied = _personal_side_parts(workspace_root, off_limits=False)
            dside_ok = max(len(dtie_addrs), len(dtie_names)) <= PERSONAL_CAP
        except Exception:  # noqa: BLE001 - fail closed: the Inbox holds every line
            dtie_addrs, dtie_names, dtied, dside_ok = set(), set(), set(), False
        if not dside_ok:
            dtie_addrs, dtie_names, dtied = set(), set(), set()
        # ruling 215: no line for the page; the reply hold's one switch rides as `replies_held`
        return {"off_limits_unread": True,
                "replies_held": bool(inbox_helpers.REPLIES_HELD_WHILE_OFF_LIMITS_UNREAD),
                "plan": [{"acting_email": p.get("acting_email") or None} for p in plan],
                "walled": sorted(walled), "hashed": "sha256",
                "own": own, "own_names": sorted(set(own_names) | {_norm(n) for n in own_names}),
                "chat_ok": False,
                "personal_side": _digests(dtie_addrs), "personal_side_names": _digests(dtie_names),
                "tie_digests": _digests(dtied), "personal_side_ok": dside_ok}
    except Exception:  # noqa: BLE001 - fail closed: the plain closed wall alone
        return None


def wall(workspace_root) -> Dict[str, Any]:
    """`{ok, plan, blocked, walled, off_limits, off_limits_names,
    known_names, hashed, own, own_names, chat_ok}`.

    `plan` is the mail fetch, one entry per mailbox to list (`acting_email`
    None for the connector's one unaddressed mailbox); empty with `blocked`
    set to the plain sentence when nothing may be listed. `walled` are the
    mailboxes never listed. `off_limits` and `off_limits_names` are hashes
    (`digest`; `hashed` names the method). `own` and `own_names` are the
    owner's own addresses and names (a message the owner wrote is nothing
    that arrived). `chat_ok` is False when the chat connector is marked
    personal or the wall could not be read. `personal_side` and
    `personal_side_names` (S0-tie-fold, 158jy) are
    the same hashes for every personal-side person (`_personal_side`), read by
    the page's Inbox paths only; `personal_side_ok` is False (and they are
    empty) when who is hidden cannot be read or they pass `PERSONAL_CAP`.
    There is no personal-side word list: only the page's title check reads
    words, and a tie never holds a title (ruling 180; review of dbc73663a, N1).
    `known_names` (cr1#1571) are
    hashes of the full names of everyone on file who is not off limits: a
    chat group names its members by name alone, and while anyone is off
    limits a group is listed only when every member is someone known;
    left out when the list is too long to carry (then no group lists)."""
    if not workspace_root:
        return _closed(UNREADABLE_LINE)
    try:
        import connector_reads
        import inbox_helpers

        import account_scope_gate as gate

        cwall = connector_reads.chat_wall(workspace_root)
        if not cwall.get("readable"):
            return _closed(UNREADABLE_LINE)
        if not gate.off_limits_readable(workspace_root):
            # Ruling 205: the off-limits list is an add-on. The wall stays closed (`ok` False) for every
            # reader, released pages among them; the page's own live listing alone reads `degraded`.
            shut = _closed(OFF_LIMITS_UNREADABLE_LINE)
            deg = _degraded(workspace_root, cwall)
            if deg:
                shut["degraded"] = deg
            return shut
        # cr1#1939: shapes `chat_wall` reads as readable (`entities` or
        # `people` the wrong shape) are no answer either
        if not gate.people_record_readable(workspace_root):
            return _closed(UNREADABLE_LINE)
        plan, line, walled = _mail_plan(workspace_root, cwall)
        addrs, names = _off_limits(workspace_root)
        # S0-tie-fold (158jy): the personal side in lists of its own, for the Inbox paths only. Who is hidden
        # that cannot be read, or too many to carry, holds the Inbox (`personal_side_ok` False), never the
        # rest of the wall (ruling 180).
        try:
            tie_addrs, tie_names, tied = _personal_side_parts(workspace_root)
            side_ok = max(len(tie_addrs), len(tie_names)) <= PERSONAL_CAP
        except Exception:  # noqa: BLE001 - fail closed: the Inbox holds every line
            tie_addrs, tie_names, tied, side_ok = set(), set(), set(), False
        if not side_ok:
            tie_addrs, tie_names, tied = set(), set(), set()
        chat_ok = not any(str(c.get("category") or "") == "chat" for c in cwall.get("connectors") or [])
        own = sorted(_plain(a) for a in inbox_helpers.own_addresses(str(workspace_root)) if a)
        own_names = _own_names(workspace_root)
        known: set = set()
        for person in _people(workspace_root):
            full = _full_names(person)
            if not full & names:
                known |= full
        known -= names
        if max(len(walled), len(addrs), len(names), len(own), len(own_names), len(plan)) > LIST_CAP:
            return _closed(TOO_MANY_LINE)
        return {"ok": True,
                "plan": [{"acting_email": p.get("acting_email") or None} for p in plan],
                "blocked": None if plan else (line or inbox_helpers.PERSONAL_ONLY_LINE),
                "walled": sorted(walled),
                "off_limits": _digests(addrs),
                "off_limits_names": _digests(names),
                # cr1#1845 (add-only): each name's word form, so a name with marks matches a title cut at every mark
                "off_limits_words": _word_digests(names),
                "known_names": _digests(known) if len(known) <= LIST_CAP else None,
                "hashed": "sha256",
                # the owner's names are text: each as written and as `_norm` reads it
                "own": own, "own_names": sorted(set(own_names) | {_norm(n) for n in own_names}), "chat_ok": chat_ok,
                # S0-tie-fold (158jy): the personal side, which only the Inbox paths read; every entry is a tie
                "personal_side": _digests(tie_addrs), "personal_side_names": _digests(tie_names),
                # 158lf: which personal-side hashes are ties (not off limits), for the page's words; every
                # list here is plain digest strings, never an object (a released page tests indexOf(hash))
                "tie_digests": _digests(tied), "personal_side_ok": side_ok}
    except Exception:  # noqa: BLE001 - fail closed: the page lists nothing of its own
        return _closed(UNREADABLE_LINE)


if __name__ == "__main__":
    print(json.dumps(wall(sys.argv[1] if len(sys.argv) > 1 else None), indent=2))
