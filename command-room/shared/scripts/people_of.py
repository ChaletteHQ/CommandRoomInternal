#!/usr/bin/env python3
"""The people contract's readers (S0 5.4, 5.5): one place every Hub object
reads its people from.

This first part is S0-P5, the one address reader (decision 158ab):
`address_index` maps every address on file to every record that holds it.
S0-P6 (`people_context`, `people_of`, `lead_party`) and S0-P7
(`hidden_facts`, `apply_column`, `hidden_verdict`) join it here.

Read only. It lands no document and calls no writer; it imports one pure
keyer (`mail_rules.text_keys`, cr1#1926's one keying for holding an address
and for looking one up, decisions 158ca, 158ct and 158dr) and the strict
people read (`personal_leak.people_records`). Every raw row value is looked
up through `query_keys`, never keyed another way. S0-P7 reads only the
title screen `followup_draft.title_hidden` and the board's title preparation
`plate_view.row_title`.

The privacy contract (S0 5.5, 5.7): "shared" and "none" do not mean "no
hidden holder". `holders()` includes hidden ids so that the hidden rule can
withhold any address a hidden person also holds. `holders`, `holder` and
`why` never go into a feed; only the hidden verdict's output does. A readable
index is never a "safe to name" answer.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

#: Why `why()` answers, in words a caller can test.
WHY_ONE, WHY_NONE, WHY_SHARED, WHY_UNREAD = "one", "none", "shared", "unread"


def query_keys(address: Any) -> set:
    """The keys one looked-up value is found by: `mail_rules.text_keys`, the
    keying the record side files under, so the two sides always meet. A value
    naming two addresses finds both holders, and `addr.`, `Name <addr.>` and
    `mailto:addr.` find the mailbox (S0-P5 fix check, MUST 2 and SHOULD 2).
    These are over-keyed on purpose (fail closed): they decide who might
    hold a value (`holders`, "shared"), never who alone does (`strict_keys`).
    Empty for None or blank text. Anything else that is not text (a list, a
    dict) raises TypeError, as a keyer that cannot be read does: a row value
    is read through `mail_rules.texts_in` first, and a lookup that cannot key
    raises rather than answer "nobody" (review of bd0219b95, S1, ruling 180)."""
    if address is None or (isinstance(address, str) and not address.strip()):
        return set()
    if not isinstance(address, str):
        raise TypeError("people_of: look up text, not %s (read a row value through mail_rules.texts_in)"
                        % type(address).__name__)
    import mail_rules
    return set(mail_rules.text_keys(address))


#: A scheme in front of an address, at the start or just inside <...> (158be).
_MAILTO = re.compile(r"(^|<)\s*mailto:", re.IGNORECASE)
#: The first <...> group: where "Name <addr>" keeps its one address.
_ANGLED = re.compile(r"<([^<>]*)>")
#: What may wrap a lone address in a stored cell, and the marks it may end on (S4, R11).
_WRAP = "<>()[]\"' "
_TAIL = ".,;:"


def _strict_one(part: str) -> str:
    """The one mailbox a part of a text names outright, or "": the list's own
    key (`mail_rules.address_of`) after a leading `mailto:` is dropped, else
    the first <...> group holding one "@" (or the part), its wrappers and a
    trailing mark cut, when it is exactly one "@" with words on both sides and
    no space, lower case. Never a run cut out of a token."""
    import mail_rules
    s = _MAILTO.sub(lambda m: m.group(1), part.strip())
    listed = mail_rules.address_of(s)
    if listed:
        return listed
    group = next((g for g in _ANGLED.findall(s) if g.count("@") == 1), None)
    body = (group if group is not None else s).strip().strip(_WRAP).rstrip(_TAIL).strip(_WRAP).lower()
    if body.count("@") != 1 or re.search(r"\s", body):
        return ""
    local, _, domain = body.partition("@")
    return body if local and domain else ""


def strict_keys(text: Any) -> set:
    """The mailboxes a text names outright (review of bd0219b95, M1, decision
    158la): the positive answer's keys. The text is read through the wall
    fold, cut at `,` and `;`, and a part whose every space-separated word holds
    an "@" is cut at its spaces too; each part gives at most one mailbox
    (`_strict_one`). So `o'brien@...` never gives `brien@...`, `bo stone@...`
    never gives `stone@...`, and a From header whose display name is an
    address on file gives both mailboxes, so it names nobody (`holder`
    needs exactly one). Empty for anything that is not text."""
    if not isinstance(text, str) or not text.strip():
        return set()
    import wall_text
    out: set = set()
    for part in re.split(r"[,;]", wall_text.strip(text)):
        words = part.split()
        pieces = words if len(words) > 1 and all("@" in w for w in words) else [part]
        for piece in pieces:
            k = _strict_one(piece)
            if k:
                out.add(k)
    return out


class Unreadable(Exception):
    """A record whose address fields have a shape no reader can trust."""


def _record_texts(rec: Dict[str, Any]) -> List[str]:
    """The texts in one record's `emails` and `email`, in order. `emails` is a
    list or one string; `email` is a string or absent. Any other shape is
    unreadable (decision 158ab R3), never read as "no address", where
    `mail_rules.record_texts` would read every shape."""
    out: List[str] = []
    emails = rec.get("emails")
    if isinstance(emails, str):
        emails = [emails]
    elif emails is None:
        emails = []
    elif not isinstance(emails, list):
        raise Unreadable("emails")
    single = rec.get("email")
    if single is not None and not isinstance(single, str):
        raise Unreadable("email")
    for a in list(emails) + ([single] if single else []):
        if a is None or a == "":
            continue
        if not isinstance(a, str):
            raise Unreadable("emails entry")
        out.append(a)
    return out


def _record_addresses(rec: Dict[str, Any]) -> set:
    """Every key one record holds, deduped per record: `mail_rules.text_keys`
    of each of its texts (`_record_texts`). For every record this reader
    accepts, these are the keys `mail_rules.record_address_keys` gives, the
    keys off-limits and the follow-up wall's index read (cr1#1926)."""
    import mail_rules
    out: set = set()
    for a in _record_texts(rec):
        out |= mail_rules.text_keys(a)
    return out


def _record_strict(rec: Dict[str, Any]) -> set:
    """The mailboxes one record names outright: `strict_keys` of each text."""
    out: set = set()
    for a in _record_texts(rec):
        out |= strict_keys(a)
    return out


class AddressIndex:
    """`holders`, `holder`, `why`, `only_mine` over one build's people."""

    def __init__(self, readable: bool, by_key: Optional[Dict[str, Tuple[str, ...]]] = None,
                 n_by_key: Optional[Dict[str, int]] = None,
                 strict_by_key: Optional[Dict[str, Tuple[str, ...]]] = None,
                 strict_n: Optional[Dict[str, int]] = None):
        self.readable = bool(readable)
        self._by_key: Dict[str, Tuple[str, ...]] = dict(by_key or {}) if self.readable else {}
        self._n: Dict[str, int] = dict(n_by_key or {}) if self.readable else {}
        # M1: the strict side, which alone may name one person
        self._sby: Dict[str, Tuple[str, ...]] = dict(strict_by_key or {}) if self.readable else {}
        self._sn: Dict[str, int] = dict(strict_n or {}) if self.readable else {}
        # S2: each looked-up value keyed once per index (values repeat heavily)
        self._memo: Dict[str, Tuple[frozenset, frozenset]] = {}

    def _query(self, address: Any) -> Tuple[frozenset, frozenset]:
        """(`query_keys`, `strict_keys`) of a value, keyed once per index;
        raises as `query_keys` does."""
        if not isinstance(address, str):
            return frozenset(query_keys(address)), frozenset()
        got = self._memo.get(address)
        if got is None:
            got = (frozenset(query_keys(address)), frozenset(strict_keys(address)))
            self._memo[address] = got
        return got

    def _keys(self) -> List[str]:
        """Every key on file, hidden holders' included: for tests only, never a feed."""
        return sorted(self._by_key)

    def _held(self, address: Any) -> Tuple[bool, set, bool]:
        """(held at all, the union of holder ids over every key of the value,
        sole): sole only when every key held is held by records that each
        have an id, one record per id. An id-less holder, or one id on two
        records, makes the value shared, never "one" (fail closed)."""
        held, ids, sole = False, set(), True
        for k in self._query(address)[0]:
            n = self._n.get(k, 0)
            if not n:
                continue
            held = True
            got = self._by_key.get(k, ())
            ids |= set(got)
            if n != len(got):
                sole = False
        return held, ids, sole and len(ids) == 1

    def holders(self, address: Any) -> Tuple[str, ...]:
        """Every holder's id over every key of the value (over-keyed, so a
        doubtful holder is a holder), hidden ones included, sorted; () when
        none or unread. A value that cannot be keyed (not text, or the keyer
        unreadable) raises: the hidden rule's caller reads that as unread
        (review of bd0219b95, N3)."""
        if not self.readable:
            return ()
        return tuple(sorted(self._held(address)[1]))

    def holder(self, address: Any) -> Optional[str]:
        """The id when exactly one record holds the value; else None. Two
        tests (M1): over every key of the value the one id is the only holder,
        and the value names exactly one mailbox outright (`strict_keys`),
        which that one record, and only it, names outright too. A value that
        cannot be keyed names nobody."""
        if not self.readable:
            return None
        try:
            held, ids, sole = self._held(address)
            strict = self._query(address)[1]
        except Exception:  # noqa: BLE001 - nobody is named on a value that cannot be keyed
            return None
        if not (held and sole) or len(strict) != 1:
            return None
        pid, k = next(iter(ids)), next(iter(strict))
        return pid if self._sn.get(k, 0) == 1 and self._sby.get(k) == (pid,) else None

    def why(self, address: Any) -> str:
        """`one` only when `holder` names someone; `shared` when anyone might
        hold the value but nobody alone does; `none`; `unread` for an index
        not read, or a value that cannot be keyed (S1)."""
        if not self.readable:
            return WHY_UNREAD
        try:
            held = self._held(address)[0]
        except Exception:  # noqa: BLE001 - a value that cannot be keyed is unread, never "none"
            return WHY_UNREAD
        return WHY_NONE if not held else WHY_ONE if self.holder(address) else WHY_SHARED

    def only_mine(self, person_id: Any) -> Tuple[str, ...]:
        """The keys no record but this one holds, sorted (an address, or a
        stored text as written, `text_keys`'s floor); () when unread."""
        if not self.readable:
            return ()
        pid = str(person_id or "")
        return tuple(sorted(k for k, ids in self._by_key.items() if ids == (pid,) and self._n.get(k) == 1))


UNREAD = AddressIndex(False)


def address_index(people: Any) -> AddressIndex:
    """The index over `people`, the book's people list as read once by the
    caller. Every dict record counts as a holder, whatever its id (an id-less
    record makes its addresses shared, never resolves them). Not readable,
    never partial: `people` not a list, a record whose address fields have
    another shape, or any error while building."""
    if not isinstance(people, list):
        return UNREAD
    try:
        ids: Dict[str, set] = {}
        n: Dict[str, int] = {}
        sids: Dict[str, set] = {}
        sn: Dict[str, int] = {}
        for rec in people:
            if not isinstance(rec, dict):
                continue
            pid = str(rec.get("id") or "")
            for k in _record_addresses(rec):
                n[k] = n.get(k, 0) + 1
                if pid:
                    ids.setdefault(k, set()).add(pid)
            for k in _record_strict(rec):
                sn[k] = sn.get(k, 0) + 1
                if pid:
                    sids.setdefault(k, set()).add(pid)
        return AddressIndex(True, {k: tuple(sorted(ids.get(k, ()))) for k in n}, n,
                            {k: tuple(sorted(sids.get(k, ()))) for k in sn}, sn)
    except Exception:  # noqa: BLE001 - fail closed: nobody resolves
        return UNREAD


def address_index_for(workspace_root) -> AddressIndex:
    """The index over the book's people, read once through the strict reader
    (None when unreadable or `people` is not a list: not readable)."""
    try:
        import personal_leak
        people = personal_leak.people_records(Path(str(workspace_root)))
    except Exception:  # noqa: BLE001
        return UNREAD
    if people is None:
        return UNREAD
    return address_index(list(people))


# ==========================================================================
# S0-P6: people_context, people_of, lead_party (S0 5.3, 5.4; decision 158ai)
# ==========================================================================

import json as _json

#: Objects `people_of` reads, by the `type` a book row carries. A row with no
#: `type` must name its `obj` (no default, decision 158ac C6).
OBJ_BY_TYPE = {"commitment": "commitment", "meeting": "meeting", "prep_brief": "meeting",
               "email_received": "mail_in", "email_sent": "mail_out", "email_drafted": "mail_out"}
OBJECTS = frozenset({"commitment", "open_list_row", "meeting", "mail_in", "mail_out", "inbox",
                     "thread", "priority", "followup", "todo"})
#: The merge event a skipped log line may be (C2, narrowed): only such a line closes the lists.
_MERGE_WORD = "person_merged"


def fold_name(text: Any) -> str:
    """S0 5.3's grouping key for a typed name: the wall's one fold (wall_text.fold:
    NFKD, marks and format characters out, spaces folded, lower case), so the
    page and every reader group a name the same way (WALLNORM1's one fold)."""
    if not isinstance(text, str):
        return ""
    import wall_text
    return wall_text.fold(text)


class PeopleContext:
    """One build's people facts (S0 5.4). `unread` True closes every list (P7)."""

    def __init__(self, root: Path):
        self.root = root
        self.people: Optional[list] = None
        self.ids: set = set()
        self.owner: Optional[str] = None
        self.owner_forms: frozenset = frozenset()
        self.name_count: Dict[str, int] = {}
        self.index: AddressIndex = UNREAD
        self.step: Dict[str, list] = {}
        self.hp: Dict[str, Any] = {"unread": True}
        self.hw: Optional[Dict[str, Any]] = None
        self.unread = True
        self.why_unread = "not built"


def _read_book(root: Path):
    """(raw dict, strict people list or None): ONE read of entities.json gives
    both the people and the workspace block (C5)."""
    p = root / "_hq" / "data" / "entities.json"
    if not p.exists():
        return {}, []
    try:
        raw = _json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - unreadable is not "nobody"
        return {}, None
    if not isinstance(raw, dict):
        return {}, None
    body = raw.get("entities") if isinstance(raw.get("entities"), dict) else raw
    people = body.get("people")
    if people is None:
        return raw, []
    return raw, (list(people) if isinstance(people, list) else None)


def _full_forms(rec: Dict[str, Any]) -> set:
    names = [rec.get("canonical_name")] + list(rec.get("aliases") or [])
    return {f for f in (fold_name(n) for n in names) if len(f.split()) >= 2}


def _firm_owner(raw: dict, people: list, step: dict) -> Optional[str]:
    """The owner only from a firm answer (C3): the pointer (a pointer to a
    record no longer on file follows the merge map; None if it leads to no
    record), else one legacy flag, else a first name exactly one record
    matches. Anything else is None."""
    try:
        from primary_user import POINTER_KEYS, _workspace_settings
        from render_person_history import follow_merge
        ws = _workspace_settings(raw) if raw else {}
    except Exception:  # noqa: BLE001
        return None
    recs = [r for r in people if isinstance(r, dict) and r.get("id")]
    ids = {str(r["id"]) for r in recs}
    for key in POINTER_KEYS:
        ptr = str(ws.get(key) or "")
        if ptr:
            if ptr in ids:
                return ptr
            now, _ = follow_merge(step, ptr, None)
            return now if now in ids else None
    from primary_user import person_flagged
    flagged = [str(r["id"]) for r in recs if person_flagged(r)]
    if flagged:
        return flagged[0] if len(set(flagged)) == 1 else None
    first = fold_name(ws.get("user_first_name") or "")
    if not first:
        return None
    hits = {str(r["id"]) for r in recs
            if fold_name(r.get("canonical_name")) == first or fold_name(r.get("canonical_name")).split(" ")[:1] == [first]}
    return next(iter(hits)) if len(hits) == 1 else None


def people_context(workspace_root, events: Optional[list] = None, *, skipped: Optional[list] = None,
                   now_iso: Optional[str] = None, hidden: bool = True) -> PeopleContext:
    """Once a build (S0 5.4): the people, the firm owner, the address index,
    the merge map from the OWNER-scoped log (C1), and the hidden sets for P7.
    `events`: the Update's decoded owner-scoped rows; None reads them once.
    A caller passing `events` MUST pass the loader's `skipped` list too: a
    skipped line that may be a merge closes the lists either way (C2).
    `now_iso` is accepted for S1's call shape and not read. Any failure gives an
    unread context (fail closed).

    `hidden=False` (158hw S3) builds no hidden sets, for a caller that never
    reads them (the person index): `hub_work.hidden_people` and
    `followup_draft.hidden_words` each load the log again, about 1.9 s of
    2.3 s on the 26,000-line book. Such a context keeps `hp` unread and `hw`
    None, so anything that does read them (P7's verdict) still finds it
    unread and closes: it is never a "nobody hidden" answer."""
    root = Path(str(workspace_root))
    ctx = PeopleContext(root)
    try:
        raw, people = _read_book(root)
        if events is None:
            from events_io import load_events_owner_scoped
            events, skipped = load_events_owner_scoped(root)
        if any(_MERGE_WORD in str((s or {}).get("value") or "") for s in skipped or []):
            ctx.why_unread = "a skipped log line may be a merge"
            return ctx
        from render_person_history import merged_into
        ctx.step = merged_into(list(events or []))
        if people is None:
            ctx.why_unread = "people unreadable"
            return ctx
        ctx.people = people
        recs = [r for r in people if isinstance(r, dict)]
        ctx.ids = {str(r["id"]) for r in recs if r.get("id")}
        for r in recs:
            for f in _full_forms(r):
                ctx.name_count[f] = ctx.name_count.get(f, 0) + 1
        ctx.index = address_index(people)
        ctx.owner = _firm_owner(raw, people, ctx.step)
        own = next((r for r in recs if str(r.get("id") or "") == ctx.owner), None)
        ctx.owner_forms = frozenset(_full_forms(own)) if own else frozenset()
        if not hidden:
            if not ctx.index.readable:
                ctx.why_unread = "index unreadable"
                return ctx
            ctx.unread, ctx.why_unread = False, ""
            return ctx
        import followup_draft
        import hub_work
        ctx.hp = hub_work.hidden_people(root)
        ctx.hw = followup_draft.hidden_words(root)
        if not ctx.index.readable or ctx.hp.get("unread") or ctx.hw is None:
            ctx.why_unread = "hidden sets or index unreadable"
            return ctx
        ctx.unread, ctx.why_unread = False, ""
        return ctx
    except Exception as e:  # noqa: BLE001 - fail closed: the whole build is unread
        ctx.unread, ctx.why_unread = True, f"error: {type(e).__name__}"
        return ctx


def _row_seq(row: Dict[str, Any]) -> Optional[int]:
    from event_seq import coerce_seq
    raw = row.get("seq")
    if raw is None and isinstance(row.get("source"), dict):
        raw = row["source"].get("seq")
    return coerce_seq(raw)


def _ids(value: Any) -> List[str]:
    if isinstance(value, str):
        value = [value]
    return [str(v).strip() for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


class _Parties:
    def __init__(self, ctx: PeopleContext, seq: Optional[int]):
        self.ctx, self.seq, self.out, self._seen = ctx, seq, [], set()

    def _owner_typed(self, name: str, address: str) -> bool:
        """The owner, for a typed party, only from a name alone (M1 of S0-P7's
        review). An address the owner alone holds outright never gets here:
        `add_typed` turns it into the owner's {id} first. Any other address,
        however the owner's name is written beside it, is never the owner's:
        the union's over-keying (`x&owner@...`) must not make a foreign
        address the owner (review of bd0219b95, M1; new1's N1)."""
        c = self.ctx
        if not c.owner or address:
            return False
        f = fold_name(name)
        return bool(f and f in c.owner_forms and c.name_count.get(f, 0) == 1)

    def add_id(self, role: str, pid: Any) -> None:
        from render_person_history import follow_merge
        pid = str(pid or "").strip()
        if not pid:
            return
        now, _ = follow_merge(self.ctx.step, pid, self.seq)
        if (role, "id", now) in self._seen:
            return
        self._seen.add((role, "id", now))
        party: Dict[str, Any] = {"role": role, "id": now}
        if now != pid:
            party["was"] = pid
        if self.ctx.owner and now == self.ctx.owner:
            party["owner"] = True
        self.out.append(party)

    def add_typed(self, role: str, name: Any = None, address: Any = None) -> None:
        name = " ".join(name.split()) if isinstance(name, str) else ""
        text = address.strip() if isinstance(address, str) else ""
        # the index keys the raw value itself (P5): `holder` names one person only for the one mailbox the
        # value names outright, and nobody for a value that cannot be keyed (new1's S2: never "none" for it)
        holder = self.ctx.index.holder(text) if text else None
        if holder:                       # rule 7: a sole holder's address is that person
            self.add_id(role, holder)
            return
        key = _party_address(text)
        if not name and not key:
            return
        mark = (role, "typed", fold_name(name) or key)
        if mark in self._seen:
            return
        self._seen.add(mark)
        party: Dict[str, Any] = {"role": role}
        if name:
            party["name"] = name
        if key:
            party["address"] = key
        if self._owner_typed(name, key):
            party["owner"] = True
        self.out.append(party)


def _party_address(text: str) -> str:
    """A typed party's `address`: the one mailbox the text names outright
    (`strict_keys`), else the text itself, lower case, so the hidden rule
    still looks it up (the index's union over-keys it)."""
    if not text:
        return ""
    ks = strict_keys(text)
    return next(iter(ks)) if len(ks) == 1 else " ".join(text.split()).lower()


def _row_addresses(value: Any) -> List[str]:
    """The addresses one row field holds (S5): every text in it
    (`mail_rules.texts_in`: a string, a list, a dict, at any depth), each cut
    into the mailboxes it names outright (`strict_keys`, as the index does);
    a text holding an "@" that names none outright is kept whole, so the
    hidden rule still reads it (the index's lookups over-key it)."""
    import mail_rules
    out: List[str] = []
    for text in mail_rules.texts_in(value):
        if "@" not in text:
            continue
        low = text.lower()
        # in the order the field writes them (a key the fold changed goes last, in key order)
        ks = sorted(strict_keys(text), key=lambda k: (low.find(k) if k in low else len(low), k))
        for one in ks or [text]:
            if one not in out:
                out.append(one)
    return out


def people_of(row: Dict[str, Any], ctx: PeopleContext, obj: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every party of one row, one way (S0 5.3, 5.4): merges followed by the
    row's log position (carrying `was`), once per role, the owner flagged only
    from a firm answer. Kind is never read (D18); the hidden rule runs on the
    output (P7)."""
    if not isinstance(row, dict):
        return []
    obj = obj or OBJ_BY_TYPE.get(str(row.get("type") or ""))
    if obj not in OBJECTS:
        raise ValueError("people_of: name the object (obj=...) for a row of type %r" % (row.get("type"),))
    d = row if obj == "open_list_row" else (row.get("data") if isinstance(row.get("data"), dict) else {})
    ps = _Parties(ctx, _row_seq(row))
    if obj in ("commitment", "open_list_row"):
        if obj == "commitment":
            # M1: the open list's own reader (data then the top level; owner_id, owner_person_id, owner)
            from cru_match import _commitment_field
            holder = _commitment_field(row, "owner_id")
            typed = next((v for v in (d.get("owner_external"), row.get("owner_external"),
                                      d.get("owner_name"), row.get("owner_name")) if v not in (None, "")), None)
        else:
            holder, typed = d.get("owner_id"), d.get("owner_external") or d.get("owner_name")
        if isinstance(holder, str) and holder.strip():
            ps.add_id("holder", holder)
        else:
            ps.add_typed("holder", typed)
        import commitment_parties as cpp
        if obj == "open_list_row":
            # 158hw S2: `unresolved_names` is the row's dict of name lists; the record route counts its
            # `counterparty_names` (commitment_parties.counterparty_names), so the row route reads that list
            names = d.get("unresolved_names")
            src: Dict[str, Any] = {"data": {"counterparty_ids": d.get("counterparty_ids"),
                                            "counterparty_name": d.get("counterparty_name"),
                                            "counterparty_names": (names.get("counterparty_names")
                                                                   if isinstance(names, dict) else names)}}
        else:
            src = row
        for c in cpp.counterparties(src, workspace_root=ctx.root):
            if c.get("id"):
                ps.add_id("counterparty", c["id"])
            else:
                ps.add_typed("counterparty", c.get("name"))
        ref = str(d.get("about_ref") or "")
        if ref.startswith("person:"):
            ps.add_id("about", ref.split(":", 1)[1])
    elif obj == "meeting":
        from event_refs import _listed
        for pid in _ids(row.get("person_ids")) + _ids(d.get("person_ids")) + _ids(d.get("attendee_person_ids")):
            ps.add_id("attendee", pid)
        for k in ("attendees", "attendee_emails", "invitees"):
            for a in _listed(d.get(k)):   # one bare text is one entry, never its characters (158fj)
                if isinstance(a, str) and a.strip().startswith("person_"):
                    ps.add_id("attendee", a.strip())   # S6: the legacy shape persons_of folds
                else:
                    for one in _row_addresses(a):
                        ps.add_typed("attendee", None, one)
        for n in _listed(d.get("attendees_external")):
            ps.add_typed("attendee", n)
    elif obj == "mail_in":
        ids = _ids(row.get("person_ids")) + _ids(d.get("person_ids"))
        for pid in ids:
            ps.add_id("sender", pid)
        if not ids:
            senders = _row_addresses(d.get("sender") or d.get("from"))
            for one in senders or [None]:
                ps.add_typed("sender", d.get("sender_name") if len(senders) <= 1 else None, one)
    elif obj == "mail_out":
        ids = _ids(row.get("person_ids")) + _ids(d.get("person_ids"))
        for pid in ids:
            ps.add_id("recipient", pid)
        for k in ("recipient", "to", "cc"):
            for a in _row_addresses(d.get(k)):
                ps.add_typed("recipient", None, a)
    elif obj == "inbox":
        senders = _row_addresses(row.get("sender") or row.get("from"))
        for one in senders or [None]:
            ps.add_typed("sender", (row.get("sender_name") or row.get("from_name")) if len(senders) <= 1 else None, one)
        draft = row.get("draft") if isinstance(row.get("draft"), dict) else {}
        for k in ("to", "cc"):
            for a in _row_addresses(draft.get(k)):
                ps.add_typed("recipient", None, a)
    elif obj == "thread":
        ps.add_id("holder", d.get("owner_person_id") or row.get("owner_person_id"))
        for pid in _ids(d.get("stakeholder_person_ids") or row.get("stakeholder_person_ids")):
            ps.add_id("counterparty", pid)
        ps.add_id("about", d.get("key_contact_id") or row.get("key_contact_id"))
    else:  # priority, followup, todo
        holder = d.get("owner_person_id") or row.get("owner_person_id")
        ps.add_id("holder", holder if holder or obj != "todo" else ctx.owner)
        for pid in _ids(d.get("to_person_ids") or row.get("to_person_ids")):
            ps.add_id("recipient", pid)
        ref = str(d.get("about_ref") or row.get("about_ref") or "")
        if ref.startswith("person:"):
            ps.add_id("about", ref.split(":", 1)[1])
    return ps.out


def lead_party(parties: List[Dict[str, Any]], direction: Optional[str]) -> List[Dict[str, Any]]:
    """The other side (S0 5.4 rule 4, C4): never a party flagged as the owner.
    owed_to_you: the holder; you_owe: the counterparties; unowned: the
    counterparties, else the typed holder; None (owner unknown): every holder
    and counterparty. P7 screens the answer (a withheld lead is never
    replaced)."""
    def of(role):
        return [p for p in parties if p.get("role") == role and not p.get("owner")]
    if direction == "owed_to_you":
        return of("holder")
    if direction == "you_owe":
        return of("counterparty")
    if direction == "unowned":
        return of("counterparty") or [p for p in of("holder") if "id" not in p]
    return of("holder") + of("counterparty")


# ==========================================================================
# S0-P7: hidden_facts, apply_column, hidden_verdict (S0 5.4, 5.7; decisions 158v, 158w)
# ==========================================================================
#
# P7 relies on exactly this much of S0-P6, so P6's rework cannot change it
# silently (HIDVERD1's "[P6 interface]" checks pin it):
#   - `PeopleContext`: `.unread`, `.hp` (hub_work.hidden_people), `.hw`
#     (followup_draft.hidden_words), `.step` (render_person_history.merged_into),
#     `.index` (`AddressIndex.holders`);
#   - `people_of`'s party shape: `{role, id, was?, owner?}` or
#     `{role, name?, address?, owner?}`;
#   - `lead_party(parties, direction)`, on the unscreened parties.
# From main: `followup_draft.title_hidden` and `plate_view.row_title`.

#: The five surfaces of S0 5.7's column table, by their exact keys.
SURFACES = ("list", "all_open", "chase_wait", "piles", "people_tab")
#: The cuts a title is judged at besides its whole words (P7-c): `read_list`'s
#: 240 (open_list.py) and S3's list `t`, 200 of those 240.
TITLE_CUTS = (240, 200)
#: The free-text fields the facts can blank (P7-d): context and origin are the documents'.
BLANKABLE = ("park_reason", "title")
_REASONS = ("id", "typed", "text", "unread")


def _unread_facts() -> Dict[str, Any]:
    """Every column closed (S0 5.7 check 1; P7-e, P7-h). A fresh dict each time."""
    return {"why": "unread", "reasons": ["unread"], "person_held": True, "title_held": True,
            "parties": [], "lead": [], "blank": list(BLANKABLE)}


def _ctx_unread(ctx: Any) -> bool:
    if not isinstance(ctx, PeopleContext) or ctx.unread:
        return True
    hp = ctx.hp if isinstance(ctx.hp, dict) else {"unread": True}
    return bool(hp.get("unread")) or ctx.hw is None


def _chain_ids(party: Dict[str, Any], ctx: PeopleContext) -> set:
    """Every id of one id party's merge chain (P7-a): the id the row wrote
    (`was`), each hop on the way, and the id it ends on. The hops are walked
    from `was` without the row's position, stopping at the end id, so a
    reused id's later merges may add ids: stricter, never looser."""
    end = str(party.get("id") or "")
    start = str(party.get("was") or end)
    out, todo = {start, end}, [start]
    while todo:
        cur = todo.pop()
        if cur == end:
            continue
        for hop in ctx.step.get(cur) or []:
            nxt = str((hop or {}).get("into") or "")
            if nxt and nxt not in out:
                out.add(nxt)
                todo.append(nxt)
    out.discard("")
    return out


def _id_hit(party: Dict[str, Any], ctx: PeopleContext) -> bool:
    """Check 2: any id of the chain is hidden. Judged by id only, never by name (P7-f)."""
    hidden = {str(i) for i in ctx.hp.get("ids") or ()}
    return bool(_chain_ids(party, ctx) & hidden)


def _owner_skip(party: Dict[str, Any]) -> bool:
    """Hidden means off limits or tied, less the owner: only the owner's own
    record (an id party flagged `owner`) is never judged. P6 flags a typed
    party as owner only from a name with no address (its rework, on M1); a
    typed owner party is still judged here all the same (review M1, 158gt)."""
    return "id" in party and bool(party.get("owner"))


def _typed_hit(party: Dict[str, Any], ctx: PeopleContext) -> bool:
    """Check 3: a typed party's name (full, first, alias, last under rule L)
    or address names someone hidden, or the address is one a hidden person
    also holds (the index's `holders` keep hidden ids for exactly this). A
    typed party flagged `owner` is judged by its address only: its name is
    the owner's."""
    import followup_draft
    name, address = party.get("name"), party.get("address")
    if name and not party.get("owner") and followup_draft.title_hidden(name, ctx.hw):
        return True
    if address:
        if followup_draft.title_hidden(address, ctx.hw):
            return True
        hidden = {str(i) for i in ctx.hp.get("ids") or ()}
        if set(ctx.index.holders(address)) & hidden:
            return True
    return False


def _title_cuts(texts: Dict[str, Any]) -> List[str]:
    """The title as `read_list` prepares it (`row_title(title, summary)`), whole
    and at each cut (P7-c). The caller passes the whole words, never a cut."""
    from plate_view import row_title
    whole = row_title(texts.get("title"), texts.get("summary"))
    return [whole] + [whole[:n] for n in TITLE_CUTS]


def _judges_title(texts: Dict[str, Any]) -> bool:
    """The title is judged always: `row_title` shows the summary when the title
    is empty, and its placeholder when both are (review S1, 158gt)."""
    return True


def _text_blanks(texts: Dict[str, Any], ctx: PeopleContext) -> List[str]:
    """Check 4: the fields that name someone hidden (the shown title, whatever
    `row_title` picks, at every cut; the park reason)."""
    import followup_draft
    out = []
    # each distinct cut once: a title shorter than every cut is one string, judged once, not three times
    if _judges_title(texts) and any(followup_draft.title_hidden(t, ctx.hw) for t in dict.fromkeys(_title_cuts(texts))):
        out.append("title")
    reason = texts.get("park_reason")
    if isinstance(reason, str) and reason.strip() and followup_draft.title_hidden(reason, ctx.hw):
        out.append("park_reason")
    return sorted(out)


def _shown(party: Dict[str, Any]) -> Dict[str, Any]:
    """A party as the facts carry it: `was` stripped (P7-a)."""
    return {k: v for k, v in party.items() if k != "was"}


def _screen_lead(lead: List[Dict[str, Any]], withheld: List[int]) -> List[Dict[str, Any]]:
    """The lead less its withheld members, never replaced by another role (P7-b)."""
    return [_shown(p) for p in lead if id(p) not in withheld]


def hidden_facts(parties: Any, texts: Any, ctx: Any, direction: Optional[str] = None) -> Dict[str, Any]:
    """One row's hidden facts (S0 5.4, 5.7; the fold stores them as `rows[].hide`).

    `parties`: P6's `people_of` output, unscreened, every role. `texts`:
    `{"title": <the projected record's whole title>, "park_reason": <text>}`.
    `direction`: open_list's, or None when the owner is unknown (158w). The
    only function that reads `ctx.hp` and `ctx.hw`. The answer carries no
    hidden id, name form, address or `was`. Any error gives the unread facts
    (P7-h); an unread context gives them to every row."""
    try:
        if _ctx_unread(ctx):
            return _unread_facts()
        parties = [p for p in (parties or []) if isinstance(p, dict)]
        texts = texts if isinstance(texts, dict) else {}
        reasons, withheld = set(), []
        for p in parties:
            if _owner_skip(p):
                continue                 # hidden means off limits or tied, less the owner
            if "id" in p:
                if _id_hit(p, ctx):
                    reasons.add("id")
                    withheld.append(id(p))
            elif _typed_hit(p, ctx):
                reasons.add("typed")
                withheld.append(id(p))
        blank = _text_blanks(texts, ctx)
        if blank:
            reasons.add("text")
        lead = _screen_lead(lead_party(parties, direction), withheld)
        why = "tied" if reasons & {"id", "typed"} else "title" if blank else None
        return {"why": why, "reasons": sorted(reasons), "person_held": bool(withheld),
                "title_held": bool(blank),
                "parties": [_shown(p) for p in parties if id(p) not in withheld],
                "lead": lead, "blank": blank}
    except Exception:  # noqa: BLE001 - fail closed: this row is unread (P7-h)
        return _unread_facts()


def _facts_ok(facts: Any) -> bool:
    """Facts `apply_column` may trust (review M2, 158gt): every field of the
    right type, and `why`, the flags and `blank` agreeing. `hide` is read back
    from a stored document, so anything else (another release's shape, a hand
    repair, a partial write) reads as unread, never as "nothing held"."""
    if not isinstance(facts, dict):
        return False
    why, person, title = facts.get("why"), facts.get("person_held"), facts.get("title_held")
    reasons, blank = facts.get("reasons"), facts.get("blank")
    if why not in ("unread", "tied", "title", None) or type(person) is not bool or type(title) is not bool:
        return False
    if not (isinstance(reasons, list) and set(reasons) <= set(_REASONS)
            and isinstance(blank, list) and set(blank) <= set(BLANKABLE)
            and isinstance(facts.get("parties"), list) and isinstance(facts.get("lead"), list)):
        return False
    if title != bool(blank):
        return False
    # fix check S1 (PB13, 158hr): `reasons` agrees with `why` and the flags, as
    # hidden_facts writes them: "unread" only on an unread row; otherwise an id
    # or typed reason exactly when a person is held, and "text" exactly when the
    # title is (so why None carries no reason at all)
    rs = set(reasons)
    if ("unread" in rs) != (why == "unread"):
        return False
    if why != "unread" and (bool(rs & {"id", "typed"}) != person or ("text" in rs) != title):
        return False
    if why == "tied":
        return person
    if why == "title":
        return title and not person
    if why is None:
        return not person and not title
    return True                          # unread: closed whatever the rest says


def apply_column(facts: Any, surface: str) -> Dict[str, Any]:
    """One surface's verdict from a row's facts (S0 5.7's column table). Pure:
    no reads. Facts of any other shape are read as unread. An unknown surface
    is a caller's bug and raises ValueError."""
    if surface not in SURFACES:
        raise ValueError("apply_column: unknown surface %r (one of %s)" % (surface, ", ".join(SURFACES)))
    if not _facts_ok(facts):
        facts = _unread_facts()
    unread = facts.get("why") == "unread"
    if unread:
        return {"drop": surface != "list", "parties": [], "lead": [], "person_held": True,
                "title_held": True, "blank": list(BLANKABLE), "no_acts": True, "unread": True,
                "chase_held": surface == "chase_wait", "count": "live_off"}
    person_held, title_held = bool(facts.get("person_held")), bool(facts.get("title_held"))
    drop = False
    if person_held:                      # tied: kept on the list, dropped everywhere else
        drop = drop or surface != "list"
    if title_held:                       # title held: kept on list and All open (plan_1867)
        drop = drop or surface not in ("list", "all_open")
    return {"drop": drop, "parties": [dict(p) for p in facts["parties"]],
            "lead": [dict(p) for p in facts["lead"]], "person_held": person_held,
            "title_held": title_held, "blank": sorted(facts["blank"]),
            "no_acts": person_held or title_held, "unread": False, "chase_held": False,
            "count": "in"}


def hidden_verdict(parties: Any, texts: Any, surface: str, ctx: Any,
                   direction: Optional[str] = None) -> Dict[str, Any]:
    """S0 5.4's entry point: `apply_column(hidden_facts(...), surface)`."""
    return apply_column(hidden_facts(parties, texts, ctx, direction=direction), surface)
