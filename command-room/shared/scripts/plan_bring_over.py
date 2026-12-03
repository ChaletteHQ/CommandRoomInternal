#!/usr/bin/env python3
"""g118 (after cr1#2210): Week plans made the old way, brought over once.

Before cr1#2210 a plan on the Hub's Week was a dated Later: it moved the
item's due date to the planned day (a `commitment_updated` carrying
`plan_at`, `plan_minutes` and the `prior_due` it replaced, under the plan's
`hubplan:` batch) and hid the item until then. Since cr1#2210 a plan only
plans time; the due date stays the source of truth (owner, 2026-11-27).

`bring_over` runs once per workspace, from the Update's save
(`cockpit_helpers.update_save`). For each OPEN item whose standing date move
is such a plan, it:

  1. plans the same time as its own row (`commitment_state.plan_time`), so
     the block stays where the owner put it, when the plan's day is today or
     later (a block on a day gone is not planned);
  2. once that block is planned (or was already), or straight away for a
     plan whose day has passed (Coord's ruling on #2350: a plan never moves a
     due date, so the moved past day is not the owner's date), puts the date
     back to the `prior_due` that move recorded
     (`put_back_date`, one `commitment_updated` of change class
     `plan_over_due`), only while that plan is still the item's newest date
     move (checked again inside the book's lock): nothing newer is erased,
     and a date touched since is left as it is, unnamed. Its Undo
     (`undo_put_back`, the `plan_over_due` reverser) puts the planned day
     and its hide back, refused when anything newer touched the date since.

Both writes share ONE batch per workspace (`BATCH`), so one Put it back
takes every block and every date back. The marker row is written only after
the whole pass, so a pass cut off part way runs again on the next Update and
writes nothing twice (the block answers `already`, the date `already_undone`).
The answer and the marker carry one plain line with the two counts and name
nothing; the Update's light says it once (review of #2350, S1). Coordinator approval 2026-12-02 (g118: both steps; one batch; plain
counts; restore only where nothing newer; marker last).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

BATCH = "hubplanover:once"
MARKER_TYPE = "week_plans_brought_over"
DATE_CLASS = "plan_over_due"
SOURCE_SKILL = "commitment-triage"
LINE = "Your Week plans now keep each item's own date: {blocks} brought over as blocks, {dates} put back to the date it had."


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def done(events) -> bool:
    """Has the bring-over run to the end on this workspace?"""
    return any(isinstance(e, dict) and e.get("type") == MARKER_TYPE for e in events or [])


def old_plans(events, open_ids, today_iso: str) -> List[Dict[str, Any]]:
    """READ. The old-style plans to bring over: for each open item, its
    newest date move, when that move carries a planned time; `past` when its
    day is before today (its date goes back, with no block). Moves this bring-over wrote (its batch) and their
    reversals are not the owner's plans and are passed over. Pure."""
    import commitment_state as cs

    ours = {e.get("seq") for e in events or [] if isinstance(e, dict)
            and str(((e.get("data") or {}).get("brain_batch_id")) or "") == BATCH}
    # a plan this pass already put the date back for is still brought over:
    # its put-back is in the batch, so the plan move stays the newest one
    # here (a pass cut off part way finds it again; both writers answer already)
    newest: Dict[str, Dict[str, Any]] = {}
    for ev in events or []:
        if not isinstance(ev, dict) or ev.get("type") != "commitment_updated":
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if "new_due" not in d and not d.get("due_cleared"):
            continue
        if ev.get("seq") in ours or d.get("reversal_of") in ours:
            continue
        cid = str(d.get("commitment_id") or d.get("target_id") or "")
        if cid:
            newest[cid] = ev
    out: List[Dict[str, Any]] = []
    for cid, ev in newest.items():
        d = ev["data"]
        day = str(d.get("new_due") or "")[:10]
        if cid not in open_ids or "plan_at" not in d or not day:
            continue
        try:
            f = cs.plan_fields({"at": d.get("plan_at"), "minutes": d.get("plan_minutes")})
        except ValueError:
            continue
        out.append({"commitment_id": cid, "day": day, "at": f["plan_at"], "minutes": f["plan_minutes"],
                    "seq": ev.get("seq"), "has_prior": "prior_due" in d, "prior_due": d.get("prior_due"),
                    "past": day < today_iso, "batch": str(d.get("brain_batch_id") or "")})
    out.sort(key=lambda p: (p["day"], p["at"], p["commitment_id"]))
    return out


def _date_moves(events, cid: str) -> list:
    """The item's date moves in book order, as the loader folds them."""
    out = []
    for ev in events:
        if not isinstance(ev, dict) or ev.get("type") != "commitment_updated":
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if str(d.get("commitment_id") or d.get("target_id") or "") != cid:
            continue
        if d.get("new_due") or d.get("due") or d.get("due_date") or d.get("due_cleared") is True or "new_due" in d:
            out.append(ev)
    return out


def _plan_put_back(events, cid: str, old_batch: str) -> bool:
    """g112: was the old plan `old_batch` put back on this item since the
    bring-over? Its brought-over block (`plan_of` the old batch) carries an
    undo marker under the old plan's batch."""
    import commitment_state as cs
    blocks = {f"seq:{e.get('seq')}" for e in events if e.get("type") == cs.TIME_PLANNED_TYPE
              and (e.get("data") or {}).get("plan_of") == old_batch
              and str((e.get("data") or {}).get("plan_commitment_id") or "") == cid}
    label = f"brain_batch:{old_batch}"
    return any(e.get("type") == "brain_change_undone" and (e.get("data") or {}).get("change_ref") in blocks
               and (e.get("data") or {}).get("batch_ref") == label for e in events)


def put_back_date(workspace_root, plan: Dict[str, Any], *, actor_id: str) -> Dict[str, Any]:
    """WRITE. One old plan's date put back to the `prior_due` it recorded, in
    the pass's batch, as ONE `commitment_updated` (class `plan_over_due`).
    Inside the book's lock, and only while that plan's move is still the
    item's newest date move: `put_back` (written), `already` (this pass put
    it back before), `left` (anything else: a newer date, or no date on
    record). The put-back carries no hide, so the item is back on the lists."""
    from atomic_write import events_write_section as events_writer_lock  # LEASE3
    from event_gate import append_event
    from events_io import load_all

    root = Path(str(workspace_root))
    events_path = root / "_hq" / "data" / "events.jsonl"
    cid = str(plan["commitment_id"])
    with events_writer_lock(events_path, holder=f"plan_bring_over:{SOURCE_SKILL}"):
        moves = _date_moves([e for e in load_all(str(root)) if isinstance(e, dict)], cid)
        if any((m.get("data") or {}).get("brain_change_class") == DATE_CLASS
               and (m.get("data") or {}).get("over_of") == plan["seq"] for m in moves):
            return {"status": "already"}
        if not moves or moves[-1].get("seq") != plan["seq"] or not plan.get("has_prior"):
            return {"status": "left"}
        prior = plan.get("prior_due")
        data = {"commitment_id": cid, "new_due": str(prior)[:10] if prior else None,
                "prior_due": plan["day"], "over_of": plan["seq"], "restored_by": actor_id,
                "reason": "Week plans now keep the item's own date",
                "brain_batch_id": BATCH, "brain_change_class": DATE_CLASS}
        if not prior:
            data["due_cleared"] = True
        append_event(events_path, [{"type": "commitment_updated", "source_skill": SOURCE_SKILL, "data": data}],
                     holder=SOURCE_SKILL)
    return {"status": "put_back"}


def undo_put_back(workspace_root, seq, *, undone_by: str, source_skill: str) -> Dict[str, Any]:
    """WRITE. The `plan_over_due` reverser's writer: the planned day put back
    on the item, with the hide the old plan carried, only while this
    put-back is still the item's newest date move. `undone`, `already_undone`,
    or `undo_refused` (why `newer_date` or `not_found`), nothing written."""
    from atomic_write import events_write_section as events_writer_lock  # LEASE3
    from event_gate import append_event
    from events_io import load_all

    root = Path(str(workspace_root))
    events_path = root / "_hq" / "data" / "events.jsonl"
    with events_writer_lock(events_path, holder=f"plan_bring_over_undo:{source_skill}"):
        events = [e for e in load_all(str(root)) if isinstance(e, dict)]
        row = next((e for e in events if e.get("seq") == seq and e.get("type") == "commitment_updated"
                    and (e.get("data") or {}).get("brain_change_class") == DATE_CLASS), None)
        if row is None:
            return {"status": "undo_refused", "why": "not_found"}
        cid = str(row["data"].get("commitment_id") or "")
        moves = _date_moves(events, cid)
        if any((m.get("data") or {}).get("reversal_of") == seq for m in moves):
            return {"status": "already_undone", "commitment_id": cid}
        if not moves or moves[-1].get("seq") != seq:
            return {"status": "undo_refused", "why": "newer_date", "commitment_id": cid}
        old = next((e for e in events if e.get("seq") == row["data"].get("over_of")), None)
        # g112: the old plan was put back since (its brought-over block taken
        # back under the old plan's batch), so its day is not the owner's any more
        old_batch = str(((old or {}).get("data") or {}).get("brain_batch_id") or "")
        if old_batch and _plan_put_back(events, cid, old_batch):
            return {"status": "undo_refused", "why": "plan_put_back", "commitment_id": cid}
        data = {"commitment_id": cid, "new_due": row["data"].get("prior_due"), "prior_due": row["data"].get("new_due"),
                "reversal_of": seq, "restored_by": undone_by, "reason": "brain undo - the Week plan's day put back"}
        hide = ((old or {}).get("data") or {}).get("hidden_until")
        if hide:
            data["hidden_until"] = hide
        append_event(events_path, [{"type": "commitment_updated", "source_skill": source_skill, "data": data}],
                     holder=source_skill)
    return {"status": "undone", "commitment_id": cid}


def bring_over(workspace_root, *, actor_id: str, now_iso=None) -> Dict[str, Any]:
    """WRITE. The one-time pass (see the module). Answers `{status, blocks,
    dates, line}`: `already` when it ran to the end before (nothing
    written), `brought_over` otherwise (the marker written last)."""
    import commitment_state as cs
    from cru_match import _commitment_id, load_open_commitments
    from event_gate import append_event
    from events_io import load_all

    root = Path(str(workspace_root))
    events_path = root / "_hq" / "data" / "events.jsonl"
    events = [e for e in load_all(str(root)) if isinstance(e, dict)] if events_path.exists() else []
    if done(events):
        return {"status": "already", "blocks": 0, "dates": 0, "line": ""}
    today = cs._now_calendar_day(now_iso or cs._now_iso(), workspace_path=str(root))
    open_ids = {str(_commitment_id(e)) for e in load_open_commitments(events_path)} if events_path.exists() else set()
    blocks = dates = 0
    for p in old_plans(events, open_ids, today.isoformat() if today else ""):
        if p["past"]:
            # a day gone: no block, the date only (Coord's ruling on #2350)
            if put_back_date(str(root), p, actor_id=actor_id).get("status") in ("put_back", "already"):
                dates += 1
            continue
        got = cs.plan_time(str(root), p["commitment_id"], day=p["day"],
                           plan={"at": p["at"], "minutes": p["minutes"]}, actor_id=actor_id,
                           source_skill=SOURCE_SKILL, brain_batch_id=BATCH,
                           plan_of=p.get("batch") or "")   # g112: the old plan's Put it back takes it too
        if got.get("status") not in ("planned", "already"):
            continue   # review of #2350 (S2): no block, so the plan keeps its date
        blocks += 1
        back = put_back_date(str(root), p, actor_id=actor_id)
        if back.get("status") in ("put_back", "already"):
            dates += 1
    line = (LINE.format(blocks=_plural(blocks, "plan", "plans"), dates=_plural(dates, "date", "dates"))
            if blocks or dates else "")
    append_event(events_path, [{"type": MARKER_TYPE, "source_skill": SOURCE_SKILL,
                                "data": {"brain_batch_ref": BATCH, "blocks": blocks, "dates": dates, "line": line,
                                         "source_ref": "user:week_plans_brought_over"}}], holder=SOURCE_SKILL)
    return {"status": "brought_over", "blocks": blocks, "dates": dates, "line": line}
