#!/usr/bin/env python3
"""connector_jobs_meetings_v1: draft a meetings row from this session's tools
(cr1#1877 slice 3a; decisions 152m and 152n).

WHAT IT DOES
------------
Slice 3a retires the capture's plain `meeting notes` search: a seat with no
meetings row is asked which connector holds its notes (ruling 151i) instead
of loading whatever answers to the name. So that no seat loses capture at
the release, this action drafts a `meetings` row for a seat whose tools
already hold a meetings connector:

  * the tool ids THIS session can see arrive under `detector_context["tools"]`
    (the update bridge passes them, as it does for
    `connector_display_name_repin_v1`);
  * `connector_config.draft_meetings_from_tools` writes
    `{server_id, provider, label, job: {state: draft, origin: migration}}`
    and one `connector_job_drafted` event, ONLY when the record has no
    `meetings` row at all and the tools fingerprint as one meetings provider
    on one server.

Under the second review (155h) the tools are fingerprinted per server among the
manifest's VERIFIED meetings rows, and a row is drafted only when exactly one
server maps. Every run that reaches the record leaves a durable mark,
`connectors._meetings_draft_ran = {at, status}`: until it exists the seat keeps
the plain `meeting notes` search, and the 151i ask shows beside that search
only once it does. A missing or unreadable record is never written.

A migrated draft keeps working (owner ruling 151a), so the capture reads it
on its next pass, and the Hub, the brief and the capture's receipt ask the
owner to confirm it (`connector_config.unconfirmed_jobs_line`).

It is a NEW action, not a change to `connector_jobs_draft_v1`: that one has
already run on seats, and drafts only rows that exist. This one runs on a
seat where v1 ran, and never overwrites a meetings row, whoever set it.

With no `tools` key the action writes nothing and says `no_tools` (an empty
list would read as "this seat has no connectors"). IDEMPOTENT: once a row
exists the helper answers `row_exists` and writes nothing.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_HERE = Path(__file__).resolve().parent.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

MIGRATION_ID = "connector_jobs_meetings_v1"


def _tool_ids(tools) -> List[str]:
    """Tool ids out of whatever the bridge handed in: strings, dicts, or the
    `ToolDescriptor`-shaped objects discovery uses."""
    out: List[str] = []
    for t in tools or []:
        if isinstance(t, str):
            tid = t
        elif isinstance(t, dict):
            tid = t.get("tool_id") or t.get("id") or ""
        else:
            tid = getattr(t, "tool_id", "") or ""
        tid = str(tid).strip()
        if tid:
            out.append(tid)
    return out


def connector_jobs_meetings_v1(events_jsonl_path, workspace_root,
                               detector_context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The action: draft the meetings row once, or do nothing and say why."""
    ctx = dict(detector_context or {})
    base = {"migration_id": MIGRATION_ID}
    if "tools" not in ctx:
        return {"success": True, "ran": False, "context": dict(base, status="no_tools", summary_line=""),
                "error": None, "fallback_prompt": None}
    try:
        from receipts import require_writer_identity

        require_writer_identity(workspace_root=workspace_root)
    except ImportError:
        pass
    import connector_config as cc

    try:
        out = cc.draft_meetings_from_tools(workspace_root, _tool_ids(ctx.get("tools")))
    except Exception as exc:  # noqa: BLE001 - a failed draft leaves the seat as it was
        return {"success": False, "ran": False, "context": base,
                "error": type(exc).__name__, "fallback_prompt": None}
    if out.get("reason") == "entities_unreadable":
        # 155h, S3: a missing or unreadable record is never written, not even the mark;
        # the seat keeps the plain search and the action can run again at the next update
        # 158cd S1: the owner is told, in cr1#1898's own words, once by the update bridge
        return {"success": False, "ran": False,
                "context": dict(base, status="entities_unreadable", summary_line=cc.NO_WORKSPACE_LINE),
                "error": "entities_unreadable", "fallback_prompt": None}
    if out.get("reason") == "connectors_unreadable":
        # 158cd N4: a connectors value that is not a map is left alone; the seat keeps the plain search
        return {"success": False, "ran": False,
                "context": dict(base, status="connectors_unreadable", summary_line=cc.NO_WORKSPACE_LINE),
                "error": "connectors_unreadable", "fallback_prompt": None}
    drafted = bool(out.get("drafted"))
    line = cc.unconfirmed_jobs_line(workspace_root) if drafted else ""
    return {"success": True, "ran": drafted,
            "context": dict(base, status=str(out.get("reason") or ""), provider=out.get("provider"),
                            summary_line=line),
            "error": None, "fallback_prompt": None}
