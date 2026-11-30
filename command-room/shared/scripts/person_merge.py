#!/usr/bin/env python3
"""person_merge.py: the one way a person merge is made (S0-P1, D12.1; decision 158z).

A merge folds a duplicate person record into the record that is kept. The
record write is `people_writer.merge_person_into`; a merge also has to move
everything else that names the duplicate's id, each through its own writer, in
this order (S0 5.2 "Order"):

  1. the owner pointer (`workspace.user_id`), BEFORE the record write, through
     `workspace_settings.set_workspace_settings`, and only in the two cases
     S0 names: the duplicate was the owner, or the kept was the owner through
     `is_primary_user` alone (the record write strips that flag);
  2. the record write;
  3. the alias rows, through `people_writer.repoint_alias_rows`;
  4. the stars, through `people_view.star` / `unstar` (the kept first);
  5. the threads' person fields, one `thread_writer.update_thread` call each.

Steps 3 to 5 are idempotent, and `finish_merges` runs them again for every
merged-away id still named anywhere, so a merge whose follow-up failed is put
right by the next merge (or by a re-run of the same pair). A failed follow-up
gives one plain line and leaves the merge in place. This module writes no file
itself. Lines never name a person.

A MergeRefused means nothing of the pair was written (`finish_merges`, which
runs first, may have tidied an earlier merge). `merge_person_into` is called
only from here (a guard pins it); the click path
(apply-choices, the chat action widget), the people CLI and the rename
proposal's fold all call `merge_people`. The identity reconciler never does.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

#: Lines a merge answers with. None names a person.
MERGED_LINE = "The two records are one now."
ALREADY_LINE = "Those two records were already one, so only the loose ends were tidied."
HIDDEN_NOW_LINE = ("The merged record is now off limits, because one of the two was, "
                   "so it stays hidden from your business views.")
OWNER_MOVED_LINE = "Your own record is the merged one now."
OWNER_FIRST_NAME_LINE = ("Your own record was found by first name only, so who you are "
                         "was left as it was; set it in set-up if it is wrong.")
STAR_FAILED_LINE = "The star couldn't be moved to the merged record yet; it is tried again with the next merge."
ALIAS_FAILED_LINE = "Some other names couldn't be moved to the merged record yet; they are tried again with the next merge."
THREAD_FAILED_LINE = "A project or thread still names the old record; it is tried again with the next merge."
POINTER_FAILED_LINE = "Who you are couldn't be moved to the merged record yet; it is tried again with the next merge."
OWNER_POINTER_UNSURE_LINE = ("Who you are names a record that was merged into one whose number was "
                             "given to someone else since, so it was left as it is; set it in set-up.")
REUSED_ID_LINE = ("An older record number was used twice before, so what still names it was left "
                  "as it is; check those people by hand.")
UNREADABLE_LINE = "Nothing was merged, because your people records could not be read just now."
OWNER_CHANGE_LINE = ("Nothing was merged, because it would change which record is you. "
                     "Set who you are first, then merge.")
SELF_LINE = "Nothing was merged, because both choices are the same record."
#: cr1#1925's refusal from the settings writer, matched by its reason.
NO_WORKSPACE_REASON = "no_workspace_to_write_into"
NOT_ON_FILE_LINE = "Nothing was merged, because one of the two records is not on file."


class MergeRefused(ValueError):
    """A merge refused before anything was written. `reason` is a short code,
    `line` the plain sentence for the owner."""

    def __init__(self, reason: str, line: str):
        self.reason = reason
        self.line = line
        super().__init__(line)


# ---------- reading ----------

def _entities_raw(ws: Path) -> dict:
    """The book, or MergeRefused("unreadable"). Read here so the pointer write
    (whose writer would replace an unreadable book, #1925) never runs on one."""
    import people_writer as pw
    try:
        data = pw._load_entities(ws)
    except Exception as exc:
        raise MergeRefused("unreadable", UNREADABLE_LINE) from exc
    if not isinstance(data, dict):
        raise MergeRefused("unreadable", UNREADABLE_LINE)
    return data


def _ids_on_file(data: dict) -> set:
    from entities_io import entities_collection
    return {str(p.get("id")) for p in entities_collection(data, "people") if isinstance(p, dict)}


#: The merge row's type, as the log spells it: a skipped line holding it may
#: be a merge the map would miss (S0-P6's rule C2).
MERGE_ROW_WORD = "person_merged"


def _merge_map(ws: Path) -> dict:
    """{merged-away id: [hops]} from every log, owner-scoped (no mask).
    Raises when a line the reader skipped may be a merge row (train/r3a-1,
    N5's S1 on 97748527e): a map with a hop silently missing would leave a
    merge's leftovers on the old id and refuse a re-merge as not on file, so
    `merge_people` refuses as unreadable instead."""
    from events_io import load_events_owner_scoped
    from render_person_history import merged_into
    events, skipped = load_events_owner_scoped(ws)
    if any(MERGE_ROW_WORD in str((s or {}).get("value") or "") for s in skipped or []):
        raise ValueError("a skipped log line may be a person merge")
    return merged_into(events)


def _now_of(ws: Path, step: dict, pid: str) -> str:
    from render_person_history import follow_merge
    return follow_merge(step, pid)[0]


def _targets(step: dict, pid: str) -> set:
    return {h.get("into") for h in step.get(pid) or [] if isinstance(h, dict)}


def _walk(step: dict, pid: str, on_file) -> Optional[str]:
    """Where a merged-away id went, following each id's LATEST merge, and
    stopping at the first id on file (decision 158br): an id on file is never
    walked through, because its number may have been given to someone else.
    None for a loop."""
    cur, seen = pid, {pid}
    while True:
        if cur in on_file:
            break
        hops = [h for h in step.get(cur) or [] if isinstance(h, dict)]
        if not hops:
            break
        nxt = hops[-1].get("into")
        if not nxt or nxt in seen:
            return None
        cur = nxt
        seen.add(cur)
    return cur


def _latest_of(step: dict, pid: str, on_file=frozenset()) -> Optional[str]:
    """Where an id's LATEST merge went (decision 158ap S1), walked as `_walk`
    walks: on a book that reissued an id before S0-P1, its first merge is
    another person's."""
    return _walk(step, pid, on_file)


def _hop_unsure(step: dict, old: str, on_file) -> bool:
    """True when the record a merged-away id leads to is on file but left the
    file once itself: its number may belong to someone else now, so the owner
    pointer must not follow it (decision 158br MUST 3)."""
    dest = _walk(step, old, on_file)
    return bool(dest) and dest in on_file and dest in step


def _still_named(ws: Path, data: dict, old: str) -> bool:
    """Whether anything still names a merged-away id: an owner pointer
    spelling, a live star, an alias row or a thread field (158br S2). True
    when it cannot be told."""
    try:
        import json as _json
        import people_view as pv
        import thread_writer as tw
        from alias_index import alias_rows
        from primary_user import pointer_keys_naming
        if pointer_keys_naming(data, old):
            return True
        if old in pv.starred_ids(pv._load_for_write(ws)):   # raises when unreadable (158ce NIT 2)
            return True
        apath = ws / "_hq" / "data" / "aliases.json"
        if apath.exists():
            doc = _json.loads(apath.read_text(encoding="utf-8"))
            if any(str(r.get("canonical_id")) == old for r in alias_rows(doc)):
                return True
        return any(isinstance(t, dict) and _thread_changes(t, old, old + "~") for t in tw._threads(data))
    except Exception:  # noqa: BLE001 - cannot tell: say so
        return True


# ---------- the owner (section 4; decision 158ap M2, S6) ----------

def _owner_plan(data: dict, keep_id: str, duplicate_id: str, people_after: list):
    """(changes, line, owner_moved): the pointer spellings to write before the
    record write, the owner line, and whether the owner moves to the kept.
    Every read is the resolver's own (`primary_user`'s merged workspace block
    and people list). Raises MergeRefused when the merge would leave the owner
    anywhere S0 does not allow."""
    import copy
    from entities_io import entities_collection
    from primary_user import (CANONICAL_POINTER_KEY, owner_rung, pointer_keys_naming,
                              resolve_primary_user_from_entities)
    from connector_config import setting_home  # cr1#1903 (#1935): the block each key's reader looks in

    before, rung = owner_rung(data)
    real_before = resolve_primary_user_from_entities(data)
    changes: Dict[str, Any] = {}
    keys = pointer_keys_naming(data, duplicate_id)
    if keys:
        changes = {k: keep_id for k in keys}          # each spelling in place (M1)
    elif before == duplicate_id or (before == keep_id and rung == "is_primary_user"):
        changes = {CANONICAL_POINTER_KEY: keep_id}    # a flag answered: no pointer yet

    # The book as it would be: the pointer written as the settings writer
    # writes it, and the merged people.
    after = copy.deepcopy(data)
    entities_collection(after, "people")[:] = copy.deepcopy(people_after)
    for k, v in changes.items():
        setting_home(after, k)[k] = v   # as set_workspace_settings writes it since #1935
    got = resolve_primary_user_from_entities(after)
    if rung is not None:
        allowed = {keep_id} if real_before in (keep_id, duplicate_id) else {real_before}
    else:
        allowed = {keep_id, real_before}   # first-name or nobody: the kept or no change (S6)
    if got not in allowed:
        raise MergeRefused("owner_change", OWNER_CHANGE_LINE)
    moved = bool(changes) and real_before == duplicate_id
    if moved:
        return changes, OWNER_MOVED_LINE, True, got
    if rung is None and real_before in (keep_id, duplicate_id):
        return changes, OWNER_FIRST_NAME_LINE, False, got
    return changes, None, False, got


# ---------- would_hide ----------

def would_hide(workspace_root, keep_id: str, duplicate_id: str) -> bool:
    """Read-only: would the kept record be hidden (off limits, or personal)
    after the merge when it is not now? True when it cannot be told, so a
    confirm that shows it errs towards the warning. Names nobody."""
    try:
        ws = Path(workspace_root)
        from account_scope_gate import off_limits_person_ids
        from entities_io import entities_collection
        data = _entities_raw(ws)
        people = {str(p.get("id")): p for p in entities_collection(data, "people") if isinstance(p, dict)}
        if keep_id not in people or duplicate_id not in people:
            return True
        off = {str(i) for i in off_limits_person_ids(str(ws))}
        hidden_dup = duplicate_id in off or people[duplicate_id].get("tie") == "personal"
        hidden_keep = keep_id in off or people[keep_id].get("tie") == "personal"
        return bool(hidden_dup and not hidden_keep)
    except Exception:  # noqa: BLE001 - cannot tell: say it may
        return True


# ---------- follow-ups ----------

def _repoint_stars(ws: Path, old: str, new: str, choice_id: Optional[str]) -> bool:
    """The kept is starred when the old id had a live star; then the old star
    is closed. True when nothing is left to do."""
    import people_view as pv
    try:
        store = pv._load_for_write(ws)   # raises on an unreadable store (158ap S2)
    except ValueError:
        return False
    live = old in pv.starred_ids(store)
    if not live:
        return True
    r1 = pv.star(ws, new, choice_id=choice_id)
    if not isinstance(r1, dict) or r1.get("outcome") in ("error", "refused"):
        return False
    r2 = pv.unstar(ws, old, choice_id=choice_id)
    return isinstance(r2, dict) and r2.get("outcome") not in ("error", "refused")


def _swap(v, old: str, new: str):
    return new if v == old else v


def _swap_list(vals, old: str, new: str) -> list:
    out = []
    for v in vals or []:
        v = _swap(v, old, new)
        if v not in out:
            out.append(v)
    return out


def _thread_changes(t: dict, old: str, new: str) -> dict:
    """The person fields of thread `t` that name `old`, re-pointed to `new`."""
    import copy
    ch: Dict[str, Any] = {}
    for f in ("owner_person_id", "key_contact_id"):
        if t.get(f) == old:
            ch[f] = new
    if old in (t.get("stakeholder_person_ids") or []):
        ch["stakeholder_person_ids"] = _swap_list(t["stakeholder_person_ids"], old, new)
    ro = t.get("roster_overrides")
    if isinstance(ro, dict) and (old in (ro.get("pin") or []) or old in (ro.get("suppress") or [])):
        ro = copy.deepcopy(ro)
        sup = _swap_list(ro.get("suppress"), old, new)
        pin = [p for p in _swap_list(ro.get("pin"), old, new) if p not in sup]  # suppress wins
        if "suppress" in ro or sup:
            ro["suppress"] = sup
        if "pin" in ro or pin:
            ro["pin"] = pin
        ch["roster_overrides"] = ro
    coh = t.get("cohort")
    if isinstance(coh, dict):
        c2 = copy.deepcopy(coh)
        changed = False
        members = c2.get("members")
        if isinstance(members, list):
            has_new = any(isinstance(m, dict) and m.get("person_id") == new for m in members)
            out = []
            for m in members:
                if isinstance(m, dict) and m.get("person_id") == old:
                    changed = True
                    if has_new:
                        continue  # one seat per person: the kept already holds one
                    m = dict(m, person_id=new)
                    has_new = True
                if isinstance(m, dict) and isinstance(m.get("billing_target"), dict) \
                        and m["billing_target"].get("kind") == "person" and m["billing_target"].get("id") == old:
                    m = dict(m, billing_target=dict(m["billing_target"], id=new))
                    changed = True
                out.append(m)
            c2["members"] = out
        bill = c2.get("billing")
        if isinstance(bill, dict) and isinstance(bill.get("payer"), dict) \
                and bill["payer"].get("kind") == "person" and bill["payer"].get("id") == old:
            bill["payer"] = dict(bill["payer"], id=new)
            changed = True
        if changed:
            ch["cohort"] = c2
    obj = t.get("objective")
    if isinstance(obj, dict) and isinstance(obj.get("binding"), dict) \
            and old in (obj["binding"].get("series_people") or []):
        o2 = copy.deepcopy(obj)
        o2["binding"]["series_people"] = _swap_list(o2["binding"]["series_people"], old, new)
        ch["objective"] = o2
    return ch


def _repoint_threads(ws: Path, old: str, new: str, source_skill: str) -> bool:
    import thread_writer as tw
    data = _entities_raw(ws)
    ok = True
    for t in tw._threads(data):
        if not isinstance(t, dict) or not t.get("id"):
            continue
        ch = _thread_changes(t, old, new)
        if not ch:
            continue
        try:
            tw.update_thread(ws, t["id"], source_skill=source_skill, **ch)
        except Exception:  # noqa: BLE001 - one line, tried again by finish_merges
            ok = False
    return ok


def _repoint_pointer(ws: Path, data: dict, old: str, new: str, source_skill: str,
                     step: Optional[dict] = None, on_file=frozenset()) -> str:
    """Each pointer spelling still naming a merged-away id moves to where it
    went, the same spelling in place (decision 158ap M1), read from the
    resolver's merged workspace block (M2). A live pointer under another
    spelling is never outranked. Never through a record number that left the
    file once (158br MUST 3). Answers "none" (no spelling names it), "wrote",
    "unsure" or "failed"."""
    from primary_user import pointer_keys_naming
    keys = pointer_keys_naming(data, old)
    if not keys:
        return "none"
    if _hop_unsure(step or {}, old, on_file):
        return "unsure"
    try:
        from workspace_settings import set_workspace_settings
        set_workspace_settings(ws, {k: new for k in keys}, source_skill=source_skill,
                               triggered_by=f"person_merge:{old}->{new}")
        return "wrote"
    except Exception:  # noqa: BLE001
        return "failed"


def _follow_ups(ws: Path, old: str, new: str, *, source_skill: str,
                choice_id: Optional[str]) -> List[str]:
    """Steps 3 to 5 for one merged-away id; the lines of any that failed."""
    import people_writer as pw
    lines: List[str] = []
    try:
        pw.repoint_alias_rows(ws, old, new, source_skill=source_skill)
    except Exception:  # noqa: BLE001
        lines.append(ALIAS_FAILED_LINE)
    try:
        if not _repoint_stars(ws, old, new, choice_id):
            lines.append(STAR_FAILED_LINE)
    except Exception:  # noqa: BLE001
        lines.append(STAR_FAILED_LINE)
    try:
        if not _repoint_threads(ws, old, new, source_skill):
            lines.append(THREAD_FAILED_LINE)
    except Exception:  # noqa: BLE001
        lines.append(THREAD_FAILED_LINE)
    return lines


def finish_merges(workspace_root, *, source_skill: str = "person_merge",
                  choice_id: Optional[str] = None) -> List[str]:
    """For every id a past merge took away that is not on file, move what
    still names it (alias rows, stars, thread fields, the owner pointer) to the
    record it went into. Idempotent; answers the lines of what still failed.
    An id on file is never followed (a book that reused an id before S0-P1),
    and an id merged away twice into different records is left alone with a
    line, because its leftovers could be either person's (decision 158ap S1)."""
    ws = Path(workspace_root)
    data = _entities_raw(ws)
    on_file = _ids_on_file(data)
    step = _merge_map(ws)
    lines: List[str] = []
    for old in sorted(step):
        if old in on_file:
            continue
        if len(_targets(step, old)) > 1:
            if REUSED_ID_LINE not in lines and _still_named(ws, data, old):
                lines.append(REUSED_ID_LINE)
            continue
        new = _walk(step, old, on_file)
        if not new or new == old or new not in on_file:
            continue
        if _hop_unsure(step, old, on_file):
            # The record it leads to left the file once, so its number may be
            # someone else's now: move nothing, the leftovers as well as the
            # owner pointer (decision 158ce SHOULD 1, option a).
            from primary_user import pointer_keys_naming
            if pointer_keys_naming(data, old) and OWNER_POINTER_UNSURE_LINE not in lines:
                lines.append(OWNER_POINTER_UNSURE_LINE)
            if REUSED_ID_LINE not in lines and _still_named(ws, data, old):
                lines.append(REUSED_ID_LINE)
            continue
        got = _repoint_pointer(ws, data, old, new, source_skill, step, on_file)
        if got == "wrote":
            data = _entities_raw(ws)   # re-read only after a write (158br)
        elif got == "failed" and POINTER_FAILED_LINE not in lines:
            lines.append(POINTER_FAILED_LINE)
        elif got == "unsure" and OWNER_POINTER_UNSURE_LINE not in lines:
            lines.append(OWNER_POINTER_UNSURE_LINE)
        for ln in _follow_ups(ws, old, new, source_skill=source_skill, choice_id=choice_id):
            if ln not in lines:
                lines.append(ln)
    return lines


# ---------- the one entry ----------

def merge_people(workspace_root, keep_id: str, duplicate_id: str, *,
                 source_skill: str = "person_merge",
                 choice_id: Optional[str] = None) -> Dict[str, Any]:
    """Merge `duplicate_id` into `keep_id` with every follow-up (module doc).

    Answers `{"ok": True, "person": <kept record>, "already": bool,
    "lines": [...]}`. Raises MergeRefused (with `.line`) when nothing of this
    pair was written: a self-merge, an id not on file, an unreadable book or
    log, a merged record that would not validate, or an owner change S0 does
    not allow. (`finish_merges` runs first and may already have tidied an
    earlier merge's leftovers.)"""
    import people_writer as pw

    ws = Path(workspace_root)
    keep_id = str(keep_id or "").strip()
    duplicate_id = str(duplicate_id or "").strip()
    if not keep_id or not duplicate_id or keep_id == duplicate_id:
        raise MergeRefused("self_merge", SELF_LINE)

    data = _entities_raw(ws)
    on_file = _ids_on_file(data)
    try:
        step = _merge_map(ws)
    except Exception as exc:
        raise MergeRefused("unreadable", UNREADABLE_LINE) from exc

    lines: List[str] = []
    # 1. Anything an earlier merge left behind.
    for ln in finish_merges(ws, source_skill=source_skill, choice_id=choice_id):
        if ln not in lines:
            lines.append(ln)

    # 2. A pair merged already: its follow-ups only.
    if keep_id in on_file and duplicate_id not in on_file \
            and duplicate_id in step and _latest_of(step, duplicate_id, on_file) == keep_id:
        for ln in _follow_ups(ws, duplicate_id, keep_id, source_skill=source_skill, choice_id=choice_id):
            if ln not in lines:
                lines.append(ln)
        kept = next((p for p in pw.entities_collection(_entities_raw(ws), "people") if p.get("id") == keep_id), {})
        return {"ok": True, "person": kept, "already": True, "lines": [ALREADY_LINE] + lines}
    if keep_id not in on_file or duplicate_id not in on_file:
        raise MergeRefused("not_on_file", NOT_ON_FILE_LINE)

    # 3. Every check before anything is written.
    data = _entities_raw(ws)
    try:
        pw._person_mark(ws, data)
    except pw.PersonIdMarkUnreadable as exc:
        raise MergeRefused("unreadable", UNREADABLE_LINE) from exc
    owner_id = pw._owner_before(data)[0]
    try:
        people_after, _kept, _bk, _bd = pw.merged_people(
            data, keep_id=keep_id, duplicate_id=duplicate_id, owner_before=owner_id)
    except pw.PersonMergeRefused as exc:
        raise MergeRefused(exc.reason, SELF_LINE) from exc
    except KeyError as exc:
        raise MergeRefused("not_on_file", NOT_ON_FILE_LINE) from exc
    except ValueError as exc:
        raise MergeRefused("invalid", "Nothing was merged, because the merged record would not be valid.") from exc
    changes, owner_line, owner_moved, owner_after = _owner_plan(data, keep_id, duplicate_id, people_after)
    # The owner is never hidden, so the hidden line is false whenever the kept
    # is the owner afterwards (158ap NIT, 158br NIT 1).
    hides = would_hide(ws, keep_id, duplicate_id) and owner_after != keep_id

    # 4. The owner pointer, then the record write.
    receipt = None
    if changes:
        from workspace_settings import set_workspace_settings
        try:
            receipt = set_workspace_settings(
                ws, changes, source_skill=source_skill,
                triggered_by=f"person_merge:{duplicate_id}->{keep_id}")
        except Exception as exc:
            # cr1#1925: the settings writer refuses a book that broke between
            # our read and its write; nothing of this pair was written.
            if getattr(exc, "cr_refusal_reason", None) == NO_WORKSPACE_REASON:
                raise MergeRefused("unreadable", UNREADABLE_LINE) from exc
            raise
    try:
        kept = pw.merge_person_into(ws, keep_id=keep_id, duplicate_id=duplicate_id,
                                    source_skill=source_skill, owner_before=owner_id)
    except Exception as write_err:
        # The record saves before the log row is appended, so a raise does not
        # say whether it landed: read the book again.
        reread_failed = False
        try:
            on_file_now = _ids_on_file(_entities_raw(ws))
        except MergeRefused:
            on_file_now = {duplicate_id}
            reread_failed = True
        # Landed only when the duplicate is gone AND the kept is on file (158br S5).
        if duplicate_id in on_file_now or keep_id not in on_file_now:
            changed = (receipt or {}).get("changed") or {}
            if changed:
                from workspace_settings import set_workspace_settings
                from primary_user import pointer_values
                # What the resolver read before the write, never the inner
                # block's raw old value (158br MUST 1).
                prior = pointer_values(data, list(changed))
                try:
                    set_workspace_settings(
                        ws, {k: prior.get(k) for k in changed},
                        source_skill=source_skill,
                        triggered_by=f"person_merge_undone:{duplicate_id}->{keep_id}")
                except Exception:  # noqa: BLE001 - the record write's error is the one raised
                    pass
            if reread_failed:
                # The book can't be read now, so nothing of this pair landed (158ce NIT 6).
                raise MergeRefused("unreadable", UNREADABLE_LINE) from write_err
            raise
        kept = next((p for p in pw.entities_collection(_entities_raw(ws), "people")
                     if p.get("id") == keep_id), {})
        lines.append("The merge was saved, but its note in the activity log may be missing.")

    # 5. Aliases, stars, threads.
    for ln in _follow_ups(ws, duplicate_id, keep_id, source_skill=source_skill, choice_id=choice_id):
        if ln not in lines:
            lines.append(ln)
    head = [MERGED_LINE]
    if owner_line:
        head.append(owner_line)
    if hides:
        head.append(HIDDEN_NOW_LINE)
    return {"ok": True, "person": kept, "already": False, "lines": head + lines}


__all__ = ["merge_people", "finish_merges", "would_hide", "MergeRefused"]
