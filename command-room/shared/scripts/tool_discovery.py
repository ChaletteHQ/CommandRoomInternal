#!/usr/bin/env python3
"""
Centralized MCP tool discovery — single source of truth for which tools each
orchestrator action uses, with namespace rules enforced.

Per shared/CONTRACT.md Rule 8 (Calendar HARD SCOPE): calendar NEVER goes
through Zapier. All calendar operations use native `mcp__*google_calendar_*`.

Per shared/CONTRACT.md Rule 9: orchestrators do NOT pick namespaces themselves.
They call the helpers in this module, which return matched tool IDs (or
None + reason) so the orchestrator can degrade gracefully with a plain-English
note instead of silently using the wrong tool.

USAGE (from an orchestrator's Phase 2 setup):

    from tool_discovery import (
        discover_calendar_tool,
        discover_mail_search_tool,
        discover_zapier_send_tool,
    )

    cal = discover_calendar_tool(available_tool_ids)
    if cal.tool_id is None:
        # surface plain English: "(Native Calendar MCP not available — ...)"
        ...

    zap = discover_zapier_send_tool(available_tools)  # tools w/ name + description
    if zap.tool_id:
        # use Zapier-threaded path on N send
        ...

The helpers return a `DiscoveryResult` dataclass with:
  - tool_id: matched tool ID (str) or None
  - reason: plain-English explanation if no match (str) or empty if matched
  - candidates_considered: count of tools scanned (int) — for diagnostics
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, List, Optional, Tuple


@dataclass
class ToolDescriptor:
    """Describes one available MCP tool. Orchestrator pulls these from the
    session's own tool registry at fire time.
    """
    tool_id: str  # e.g. "mcp__abc123__google_calendar_find_events"
    name: str = ""  # human-friendly name from the MCP manifest
    description: str = ""  # human-friendly description from the manifest


def _is_refused(declared) -> bool:
    """cr1#1877: a declared row the job record refuses (`connector_config.
    is_refused`). Asked BEFORE every `declared.get("server_id")` guard, so a
    refusal is never read as "nothing declared" and never falls back to name
    matching or fingerprints."""
    return isinstance(declared, dict) and declared.get("refused") is True


def _refused_result(declared, candidates: int):
    return DiscoveryResult(tool_id=None, reason=str(declared.get("line") or "This connector is refused."),
                           candidates_considered=candidates)

def _mail_ask_line() -> str:
    """cr1#1877 slice 2: what an undeclared mail seat is told, owned by
    `provenance.mail_ask_line` (the 151i ask once the panel can choose work
    mail, the line naming today's phrase until then: decision 158bp)."""
    try:
        from connector_adapters.provenance import mail_ask_line
        return mail_ask_line()
    except Exception:  # noqa: BLE001
        return "Your work mail connector is not chosen yet. Say which one to use for email."


def _chat_ask_line() -> str:
    """cr1#1877 slice 2: what an undeclared chat seat is told, owned by
    `connector_adapters.chat.chat_ask_line` (the 151i ask once the panel can
    choose chat, the informing line until then: decision 158aw)."""
    try:
        from connector_adapters.chat import chat_ask_line
        return chat_ask_line()
    except Exception:  # noqa: BLE001
        return "Chat is read from the connector found for now; choosing it comes in a later update."



@dataclass
class DiscoveryResult:
    """Outcome of a discovery call. tool_id present = matched; None = no match
    + plain-English reason.

    `platform` (v2.14.2+) names the stack that matched — `"gmail"` /
    `"outlook"` / `"granola"` / `"fireflies"` / `"google_drive"` / `"onedrive"`
    / `"m365_sharepoint"` / `"google_calendar"` / `"outlook_calendar"`. Lets
    orchestrators branch on platform without re-parsing the tool_id. None when
    no match.

    `mail_ambiguous` (MAILSEAM2, v5.14.0+) is the receipt-side half of the
    two-connector case: the sorted list of DISTINCT mail platforms the seam
    detected when nothing was declared, set on the hit AND on the miss so a
    fire can log which inbox it read and which one it walked past. None on
    every unambiguous result, and never set on the declared path — a declared
    backend is the deliberate answer to this question.
    """
    tool_id: Optional[str] = None
    reason: str = ""
    candidates_considered: int = 0
    platform: Optional[str] = None
    mail_ambiguous: Optional[List[str]] = None
    #: cr1#1877 slice 2 (decision 155r): the chat job's own line, set when an
    #: UNDECLARED chat seat kept today's source (151a, 152m) and a chat
    #: connector is visible. Said beside the source, never instead of it, and
    #: only by the morning brief (`morning_brief_helpers.chat_job_line`), so
    #: once per brief run. None everywhere else.
    job_line: Optional[str] = None
    # cr1#1877 slice 3a (155p, F1): a meetings read on a seat with no meetings row
    # names the plain search to use (`query`), and the line to say beside the answer
    # once the release action has run (`ask_line`); None on every other result
    query: Optional[str] = None
    ask_line: Optional[str] = None


def _as_tool_descriptors(tools) -> List[ToolDescriptor]:
    """The tool list a mail or calendar entry point was handed, as
    `ToolDescriptor`s (cr1#453).

    A chat calls the seams with the tool names it can see, which is a list of
    plain strings, and every seam read `t.tool_id` off each item: the first
    call died with `AttributeError: 'str' object has no attribute 'tool_id'`
    and the chat had to read this file before its second call worked. The
    seam now takes the shapes a caller has in hand:

      * a `ToolDescriptor`, or anything else carrying a `tool_id`: passed
        through untouched (the same object, so every existing caller gets
        exactly the answer it got before);
      * a plain string: the tool id;
      * a dict: `tool_id` first, else `name`, which is the host registry's key
        for the id (the shape `inbox_helpers.mail_seams` receives);
      * one bare string or dict in place of the list: one tool, never a list
        of characters or keys.

    Anything else is a `TypeError` that names these shapes, so a wrong call
    says what to pass instead of sending the chat into the source.
    """
    from collections.abc import Mapping as _Mapping

    if isinstance(tools, (str, _Mapping)):
        tools = [tools]
    out: List[ToolDescriptor] = []
    for t in tools:
        if isinstance(t, str):
            out.append(ToolDescriptor(tool_id=t))
            continue
        if isinstance(t, _Mapping):
            tid = t.get("tool_id") or t.get("name")
            if isinstance(tid, str) and tid:
                if t.get("tool_id"):
                    name = t.get("name") or t.get("display") or ""
                else:
                    name = t.get("display") or t.get("name") or ""
                out.append(ToolDescriptor(
                    tool_id=tid, name=str(name),
                    description=str(t.get("description") or "")))
                continue
        elif hasattr(t, "tool_id"):
            out.append(t)
            continue
        raise TypeError(
            "tool_discovery: each tool must be a ToolDescriptor, a tool-id "
            "string such as 'mcp__<server>__<operation>', or a dict with a "
            f"'tool_id' (or 'name') key; got {type(t).__name__}: {t!r}"
        )
    return out


import re as _re

# tool_id shape: mcp__<server-id>__<operation>
_TOOL_ID_RE = _re.compile(r"^mcp__(?P<server>.+?)__(?P<op>.+)$")

# Zapier signature operations. A UUID-namespaced Zapier leg carries no
# `mcp__zapier_` prefix (R12/H-H) — its tool names (`gmail_send_email`) mis-match
# as native Gmail. `get_configuration_url` is the Zapier "configure this Zap"
# tool and is a strong signature; a server exposing it is treated as Zapier even
# when it isn't pinned by server-id in the manifest.
_ZAPIER_SIGNATURE_OPS = frozenset({"get_configuration_url"})


def _server_id_of(tool_id: str):
    """Extract the MCP server-id from a fully-qualified tool id, or None."""
    m = _TOOL_ID_RE.match((tool_id or "").strip())
    return m.group("server") if m else None


def _op_segment_of(tool_id: str) -> str:
    """The OPERATION segment of a tool id — everything after the server segment.

    DISC1 (gap analysis §6.3, ruling §0.30). In the UUID era the server segment
    could not spell an operation, so matching an operation keyword against the
    WHOLE id was safe. In the merged app the server segment is the connector's
    DISPLAY NAME — human words the customer types in Settings → Connectors —
    and a display name that spells a verb mis-binds: `Superhuman Send Mail`
    would resolve `list_threads` as the mail SEND tool, `Google Drive Search`
    would resolve `trash_file` as the drive SEARCH tool. An operation keyword
    is a claim about what a TOOL does, so it is compared against the operation
    segment alone. PLATFORM and product-name hints keep matching the whole id —
    that is where the product name legitimately lives.

    Monotone for old ids: a prefixed operation segment (`gmail_search_threads`)
    still contains its keyword. An id that does not parse falls back to the
    whole string rather than resolving nothing.
    """
    m = _TOOL_ID_RE.match((tool_id or "").strip())
    return m.group("op") if m else (tool_id or "")


def zapier_servers(tools, pinned_ids=None) -> set:
    """Server-ids that are the Zapier dispatch leg. Union of (a) ids pinned in
    the manifest (`workspace.connectors._zapier_server_ids`, authoritative —
    passed as `pinned_ids`) and (b) heuristic detection: any server exposing a
    Zapier signature op (`get_configuration_url`). This closes the H-H trap in
    BOTH the declared-backend path (pinned) and the empty-map fallback path
    (heuristic) — a UUID server with `gmail_*` tools resolves as Zapier, never
    native (R12)."""
    ids = set(pinned_ids or [])
    by_server = {}
    for t in tools:
        tid = getattr(t, "tool_id", t if isinstance(t, str) else "")
        sid = _server_id_of(tid)
        if not sid:
            continue
        op = tid.split("__")[-1].lower()
        by_server.setdefault(sid, set()).add(op)
    for sid, ops in by_server.items():
        if ops & _ZAPIER_SIGNATURE_OPS:
            ids.add(sid)
    return ids


def _is_zapier(tool_id: str, zapier_ids=None) -> bool:
    """True if this tool belongs to a Zapier server. Legacy `mcp__zapier_`
    prefix OR membership of the tool's server-id in `zapier_ids` (the R12 fix —
    UUID-namespaced Zapier legs have no prefix).

    DISC1: the prefix test is CASE-INSENSITIVE. In the merged app the server
    segment is the connector's display name with its capitals kept, so the leg
    ships as `mcp__Zapier__gmail_send_email` — which the old case-sensitive
    test missed, leaving a Zapier tool to be matched as a native Gmail one
    (exactly the R12/H-H trap the pinned-id path exists to close)."""
    if "mcp__zapier_" in (tool_id or "").lower():
        return True
    if zapier_ids:
        return _server_id_of(tool_id) in zapier_ids
    return False


# ============================================================================
# Cross-stack hint sets (v2.14.2+ — connector parity per CONTRACT.md Rule 21)
#
# Every native connector is addressable through abstracted helpers below.
# Same code paths work for both Google + Microsoft / alt stacks. Whatever's
# a native connector should work the same.
# ============================================================================

# Mail (send / reply / draft / search) — Gmail OR Outlook OR Superhuman.
#
# These hints only ever fire on a tool id that SPELLS the product
# (`mcp__abc__gmail_send_message`). A real UUID-namespaced connector does not:
# native Gmail ships `mcp__f12657a1__search_threads`, Superhuman ships
# `mcp__ec5e0bd5__create_or_update_draft`, and neither carries a product token
# anywhere in the id. Every mail helper below therefore falls back to the
# capability manifest's FINGERPRINTS — the provider is identified by the set of
# operations its server exposes, which is the only thing a UUID env leaves to
# match on (MAILSEAM item 2).
_MAIL_PLATFORM_HINTS = {
    "gmail": ("gmail", "google_mail"),
    "outlook": ("outlook", "microsoft_outlook", "ms_outlook", "office365_mail",
                "ms_graph_mail", "graph_mail"),
    "superhuman": ("superhuman",),
}

# Drive / file storage — Google Drive OR OneDrive OR Microsoft 365 / SharePoint
#
# BUG-8538 (bug_received seq 8538): the Microsoft 365 connector's file surface
# spells "sharepoint" in its OPERATION name, not "onedrive" — the real captured
# connector (2026-07-11 connector-agnostic audit) ships
# `mcp__<uuid>__sharepoint_search`. The pre-v5.11.1 map matched only
# `google_drive/…` and `onedrive/…`, so a workspace on the M365/SharePoint
# stack could never resolve a web link for its briefs: the session-scoped
# branch fell through to the `computer://` form, a guaranteed dead link on a
# cloud-mounted workspace.
_DRIVE_PLATFORM_HINTS = {
    "google_drive": ("google_drive", "googledrive", "gdrive"),
    "onedrive": ("onedrive", "one_drive", "ms_onedrive"),
    # Tokens are FILE-SCOPED on purpose (review of PR #51, finding 1):
    # server-level tokens like `m365`/`microsoft365` were proposed in the
    # spec but failed verification — on a server whose id spells them, they
    # mis-bind NON-drive tools (`mcp__m365__outlook_email_search`) as the
    # drive tool, and only `sharepoint` is backed by the captured real
    # connector (`sharepoint_search`). `ms_files`/`graph_files` stay: they
    # contain the file token, so they cannot match a mail/calendar/chat op.
    "m365_sharepoint": ("sharepoint", "share_point", "ms_files",
                        "graph_files"),
}

# The Microsoft cloud-drive spellings are ONE family: a workspace synced
# through "OneDrive - <org>" is served by the same Microsoft 365 connector
# whose tool spells "sharepoint". Preference matching (below) compares
# families, never raw platform keys, so an inferred `onedrive` host prefers a
# `m365_sharepoint` tool and vice versa.
_DRIVE_PLATFORM_FAMILIES = {
    "google_drive": "google",
    "onedrive": "microsoft",
    "m365_sharepoint": "microsoft",
}


def _drive_family(platform: Optional[str]) -> Optional[str]:
    return _DRIVE_PLATFORM_FAMILIES.get(platform or "")

# Calendar — Google Calendar OR Outlook Calendar (Graph)
_CALENDAR_PLATFORM_HINTS = {
    "google_calendar": ("google_calendar", "googlecalendar"),
    "outlook_calendar": ("outlook_calendar", "microsoft_calendar", "ms_calendar",
                         "graph_calendar", "office365_calendar"),
}

# Team chat — Slack OR Microsoft Teams (CHATSCAN1 took the parity slot MC3
# left open, without touching a single call site, exactly as intended).
#
# Same caveat as the mail hints above: these substrings only ever fire on a
# tool id that SPELLS the product, and a real UUID-namespaced connector does
# not. The Microsoft 365 connector ships `mcp__<uuid>__teams_list_chats` and
# `mcp__<uuid>__chat_message_search` — no product token anywhere — so Teams is
# identified by the capability manifest's FINGERPRINTS, via
# `discover_chat_tool` below. Leaving it hint-only would have meant a Teams
# workspace silently having no chat backend at all.
_CHAT_PLATFORM_HINTS = {
    "slack": ("slack",),
    "ms365_teams": ("msteams", "ms_teams", "microsoft_teams", "teams_"),
}


def _match_platform(tool_id: str, platform_hints: dict) -> Optional[str]:
    """Returns the platform name (e.g. 'gmail', 'outlook') if the tool_id
    matches any of that platform's hint substrings. None if no match.
    """
    tid = (tool_id or "").lower()
    for platform_name, hints in platform_hints.items():
        for hint in hints:
            if hint in tid:
                return platform_name
    return None


def _capability_manifest():
    """The capability manifest module, or None when it can't be imported —
    discovery then keeps hint-only behavior rather than failing."""
    try:
        from connector_adapters import capabilities
        return capabilities
    except ImportError:
        try:
            from pathlib import Path as _P
            import sys as _sys
            _sys.path.insert(0, str(_P(__file__).resolve().parent))
            from connector_adapters import capabilities
            return capabilities
        except Exception:
            return None
    except Exception:
        return None


def _fingerprint_platforms(tools, category: str = "email") -> dict:
    """`server-id → provider`, resolved from the capability manifest's
    fingerprints (MAILSEAM item 2).

    The UUID-env answer to `_match_platform`: a server whose tool ids spell no
    product name is identified by WHICH OPERATIONS it exposes — the same
    fingerprint data `repair_backend` already re-pairs on, so there is one
    source of provider identity, not two. Only rows in `category` are eligible
    and Zapier rows never are: the dispatch leg's tool names contain 'gmail'
    but it is not a native mail backend (R12/H-H).

    {} when the manifest is unreadable — the caller keeps hint-only behavior.
    """
    cap = _capability_manifest()
    if cap is None:
        return {}
    by_server: dict = {}
    for t in tools:
        tid = getattr(t, "tool_id", t if isinstance(t, str) else "")
        sid = _server_id_of(tid)
        if sid:
            by_server.setdefault(sid, []).append(tid)
    out: dict = {}
    try:
        rows = cap.providers()
    except Exception:
        return {}
    for sid, ids in by_server.items():
        try:
            ranked = cap.match_fingerprint(ids)
        except Exception:
            continue
        for provider, _hits in ranked:
            row = rows.get(provider) or {}
            if row.get("is_zapier"):
                continue
            # DISC1: a provider may front MORE THAN ONE category — Superhuman
            # is the workspace's mail connector AND its calendar connector. The
            # single-`category` test dropped the Superhuman row from every
            # calendar fingerprint, which is why the calendar seam could never
            # see it. `categories` is the multi-category truth; `category`
            # stays as the back-compatible floor for rows that declare one.
            if category not in (row.get("categories")
                                or [row.get("category") or ""]):
                continue
            out[sid] = provider
            break
    return out


# ============================================================================
# Calendar — native only, never Zapier (Google Calendar OR Outlook Calendar)
# ============================================================================


def discover_calendar_tool(
    tools: Iterable[ToolDescriptor],
    operation: str = "find_events",
    *,
    declared: Optional[dict] = None,
    zapier_ids=None,
) -> DiscoveryResult:
    """Discover the native Calendar tool for the given operation — Google
    Calendar, Outlook Calendar, or the mail connector that fronts calendar too
    (Superhuman).

    `operation` is one of the vocabulary's names (`find_events`,
    `create_event`, `update_event`, `respond_to_event`, `availability`) or a
    provider tool name spelled outright, which still matches as it always did.

    Order, mirroring the mail and chat seams (DISC1; CONTRACT Rule 21):
      1. DECLARED backend, server-id first (`discover_for_category`), with the
         declared PROVIDER's own calendar vocabulary ahead of the blind floor.
         Its result is returned UNCONDITIONALLY — a declared backend that
         cannot serve this operation is a capability gap, never a licence to
         reach for another product's calendar (the G36 no-fallthrough rule).
      2. Undeclared: platform by product-name hint OR by capability
         FINGERPRINT. The fingerprint half is what mail got at `_platform_of`
         and chat at `discover_chat_tool`; the calendar seam never had it,
         which is why even a UUID Google Calendar resolved None here.
      3. EVERY candidate is gated on `_has_calendar_operation`, and a soft
         match must be of the same read/write class as the operation asked
         for. Without the gate, a connector that fronts both mail and calendar
         donates its first tool — `list_threads` — to every calendar call.

    Per CONTRACT.md Rule 8 — calendar NEVER through Zapier. If only Zapier
    calendar tools are exposed, returns no match with a plain-English reason.

    `tools` may be descriptors, plain tool-id strings or registry dicts
    (`_as_tool_descriptors`, cr1#453).
    """
    tools_list = _as_tool_descriptors(tools)

    refused = _refused_result(declared, len(tools_list)) if _is_refused(declared) else None
    if refused is not None:
        return refused
    if declared and declared.get("server_id"):
        # The same unconditional `return` the mail and chat seams carry: on a
        # miss the caller gets the declared backend's own refusal, not another
        # product's calendar.
        return discover_for_category(
            "calendar", operation, tools_list,
            declared=declared, zapier_ids=zapier_ids,
            op_candidates=_calendar_op_candidates(
                declared.get("provider"), operation),
        )

    zap = zapier_servers(tools_list, zapier_ids)
    eligible = [t for t in tools_list if not _is_zapier(t.tool_id, zap)]
    fp_platforms = _fingerprint_platforms(eligible, "calendar")
    candidates = len(tools_list)
    want_class = _CALENDAR_OPERATION_CLASS.get(operation)

    def _platform_of(t) -> Optional[str]:
        return (_match_platform(t.tool_id, _CALENDAR_PLATFORM_HINTS)
                or fp_platforms.get(_server_id_of(t.tool_id)))

    # Keyword-outer, exactly as the mail loop: the precise spelling beats
    # registry order, so which tool answers stops depending on how the
    # connector happened to list them.
    pairs = []
    for t in eligible:
        platform = _platform_of(t)
        if not platform:
            continue
        if not _has_calendar_operation(t.tool_id):
            continue          # the op gate (probe hazard 1)
        pairs.append((t, platform))

    by_platform_ops: dict = {}
    for _t, platform in pairs:
        if platform not in by_platform_ops:
            ops = _calendar_op_candidates(platform, operation) or [operation]
            by_platform_ops[platform] = [_norm_op(o) for o in ops]

    ordered_ops = []
    for _t, platform in pairs:
        for o in by_platform_ops[platform]:
            if o not in ordered_ops:
                ordered_ops.append(o)

    for op_norm in ordered_ops:
        for t, platform in pairs:
            if op_norm not in by_platform_ops[platform]:
                continue
            # DISC1 site 1 of 8 — the operation is compared against the
            # operation SEGMENT; the platform match above reads the whole id.
            if op_norm in _norm_op_segment(t.tool_id):
                return DiscoveryResult(
                    tool_id=t.tool_id,
                    candidates_considered=candidates,
                    platform=platform,
                )

    for t, platform in pairs:
        # A soft match is allowed only within the operation's own class: a READ
        # never lands on a WRITE tool.
        if want_class is not None and _calendar_operation_class(t.tool_id) == want_class:
            return DiscoveryResult(
                tool_id=t.tool_id,
                reason=(f"matched native Calendar tool but operation hint "
                        f"{operation!r} not in tool ID"),
                candidates_considered=candidates,
                platform=platform,
            )

    if pairs and want_class is None:
        # R-D1. The operation is one this seam has never been taught, so there
        # is no way to know whether it reads the calendar or writes it — and a
        # soft match would then hand back whichever calendar-shaped tool the
        # connector happened to list first. On one registry order that is the
        # event reader; on another it is the tool that WRITES events. A refusal
        # is a sentence on a screen; a wrong write on someone's calendar is a
        # phone call. So the seam refuses and names the gap, exactly as the
        # declared path does when a backend cannot serve an operation.
        return DiscoveryResult(
            tool_id=None,
            reason=(f"a calendar is connected, but Command Room has no "
                    f"calendar operation named {operation!r} — capability "
                    "absent; degrade per RELIABILITY.md."),
            candidates_considered=candidates,
        )

    # Check if Zapier-namespaced calendar tools exist — if so, the user has
    # Zapier Calendar configured but no native; surface a clear reason.
    for t in tools_list:
        if _is_zapier(t.tool_id, zap):
            tid_lower = t.tool_id.lower()
            if _match_platform(tid_lower, _CALENDAR_PLATFORM_HINTS):
                return DiscoveryResult(
                    tool_id=None,
                    reason=(
                        "Native Calendar MCP not connected — only Zapier Calendar "
                        "exposed, which is out-of-scope per the calendar HARD SCOPE "
                        "rule. Connect Google Calendar, Outlook Calendar or "
                        "Superhuman in the Claude app's Settings → Connectors to "
                        "enable calendar actions."
                    ),
                    candidates_considered=candidates,
                )

    return DiscoveryResult(
        tool_id=None,
        reason=("No native Calendar MCP tool found (Google Calendar, Outlook "
                "Calendar, or a mail connector that fronts calendar)."),
        candidates_considered=candidates,
    )


# ============================================================================
# Zapier-threaded-send tool — the named Command Room Zap only (EMAIL_DRAFT_PROTOCOL §3c;
# cr1#1877 slice 2 removed the permissive path)
# ============================================================================


def discover_zapier_send_tool(tools: Iterable[ToolDescriptor],
                              zapier_ids=None) -> DiscoveryResult:
    """Discover the user's Zapier-threaded-send Zap.

    Two matching paths in priority order (per EMAIL_DRAFT_PROTOCOL.md §3c
    v2.12.6+; cr1#1877 slice 2 removed the permissive third):

      1. Tool name contains `command_room_send_threaded_email` (slug variations
         allowed: `command-room-send-threaded-email`, with double underscores,
         etc.)
      2. Tool description contains `Command Room` AND (`Send Threaded Email`
         OR `threaded`)
      (3. The permissive fallback is gone: cr1#1877 slice 2.)

    R12/H-H: "Zapier" is now recognized in a UUID-namespaced env too — the
    server-id is matched against `zapier_ids` (the pinned
    `_zapier_server_ids` list, passed by the caller) plus the
    `get_configuration_url` signature heuristic. Without this, the UUID Zapier
    leg is invisible to this discovery (no `mcp__zapier_` prefix) and the send
    path silently can't fire.

    Returns the matched tool ID or None + plain-English reason.
    """
    tools_list = list(tools)
    zap = zapier_servers(tools_list, zapier_ids)
    candidates = 0

    # Path 1: name slug match
    name_slug_targets = (
        "command_room_send_threaded_email",
        "command-room-send-threaded-email",
        "command_room__send_threaded_email",
    )
    for t in tools_list:
        candidates += 1
        if not _is_zapier(t.tool_id, zap):
            continue
        tid_lower = t.tool_id.lower()
        name_lower = (t.name or "").lower()
        for tgt in name_slug_targets:
            if tgt in tid_lower or tgt in name_lower:
                return DiscoveryResult(tool_id=t.tool_id, candidates_considered=candidates)

    # Path 2: description fuzzy match
    for t in tools_list:
        if not _is_zapier(t.tool_id, zap):
            continue
        desc = (t.description or "").lower()
        if "command room" in desc and ("send threaded email" in desc or "threaded" in desc):
            return DiscoveryResult(tool_id=t.tool_id, candidates_considered=candidates)

    # cr1#1877 slice 2: no permissive path 3. A Zapier tool that merely looks like a Gmail send
    # is a send nobody chose; only the named Command Room Zap (paths 1 and 2) is used.

    return DiscoveryResult(
        tool_id=None,
        reason=(
            "Zapier send tool not detected. Confirm your Zap exists in the "
            "Claude app's Settings → Connectors → Zapier, named exactly "
            "`Command Room — Send Threaded Email` (em-dash). If it's there with "
            "a different name, rename it. Otherwise see the setup guide."
        ),
        candidates_considered=candidates,
    )


# ============================================================================
# Mail — abstraction across Gmail + Outlook (v2.14.2+)
# Per CONTRACT.md Rule 21: every native connector addressable through the same
# helper. Gmail/Outlook routed transparently; orchestrator branches on
# result.platform when adapter logic differs.
# ============================================================================


def _norm_op(value) -> str:
    """The ONE normalization used to compare an operation spelling against a
    tool id — applied to BOTH sides, on BOTH discovery paths (REVIEW_MAILSEAM2
    F-6).

    It used to be two rules. The undeclared mail loop stripped `_` and `-`;
    `discover_for_category` stripped only `_`. They agreed solely because no
    mail keyword and no mail tool id happens to contain a hyphen — an accident,
    not a contract, and the tree already carries hyphenated server segments
    (`mcp__a1b2c3d4-sample__…`). "One list, read by both paths" is the whole
    justification for the seam vocabulary, so the comparison the two paths make
    has to be literally the same function."""
    return str(value).lower().replace("_", "").replace("-", "")


def _norm_op_segment(tool_id: str) -> str:
    """`_norm_op` applied to the OPERATION segment only (DISC1, §0.30).

    Every operation-keyword comparison in this module reads this instead of the
    normalized whole id, so a connector whose DISPLAY NAME spells a verb cannot
    donate that verb to one of its own tools. See `_op_segment_of`."""
    return _norm_op(_op_segment_of(tool_id))


# ---------------------------------------------------------------------------
# The read/write class gate, one category wider than calendar (R-D2, DISC1).
# ---------------------------------------------------------------------------
# `discover_calendar_tool` already refuses to soft-match a read onto a write.
# The drive, Slack and chat seams had no such rule: when the connector exposed
# no tool spelling the operation asked for, they returned the FIRST tool on the
# platform whatever it did — so a drive that exposes no search returned
# `trash_file` for a search, and a chat that exposes no read returned
# `slack_send_message` for a read. That is a delete offered as a read and a
# send offered as a read; both are acts a customer cannot take back by reading
# again. A soft match is a GUESS, and a guess may never land on a tool that
# changes something.
#
# TWO sets, deliberately different widths AND matched in different ways,
# because the cost of a miss differs by side.
#
# The TOOL side decides whether a GUESS is allowed to land on this tool, so a
# missing verb hands a customer a tool that changes something when they asked
# to read. Seven verbs was not enough: `share_file`, `copy_file`, `move_item`,
# `rename_item`, `sharepoint_upload_file`, `sharepoint_move_item`,
# `sharepoint_rename_item`, `upload_assets`, `slack_schedule_message`,
# `slack_add_reaction`, `slack_add_list_record` and `slack_share_canvas` all
# slipped through — a deferred SEND and a change to who can see a customer's
# file among them. So the tool side is a CURATED write vocabulary, below.
#
# It is matched on the TOKEN BOUNDARIES of the operation segment, never as a
# raw substring, and that is not fussiness: `sharepoint_search`,
# `sharepoint_folder_search` and `slack_share_canvas` all contain the letters
# "share", `slack_get_reactions` contains "react", `list_drafts` and
# `get_draft` contain "draft". A substring test over this vocabulary would
# refuse five perfectly good READ tools and leave those seats with no drive
# search and no way to read a channel. Tokens are the words of the operation
# the connector named — `sharepoint` is not `share`.
#
# The OPERATION side is asked a different question: does what the caller asked
# for plainly intend a change? A miss there merely refuses a legitimate write,
# which is unhelpful rather than unsafe, so it stays wider and stays a
# substring test over Command Room's own operation spellings.
_WRITE_CLASS_TOOL_OPS = frozenset((
    "send", "schedule", "add", "create", "update", "delete", "trash",
    "remove", "upload", "move", "rename", "copy", "share", "post", "reply",
    "forward", "set", "mark", "unsubscribe", "respond", "write", "publish",
    "import", "commit", "discard", "undo",
    # cr1#1877 decision 158eh: fail closed on verbs that change something.
    # Microsoft 365's real list has four mail tools the set above missed
    # (`outlook_modify_labels`, `outlook_modify_thread_labels`,
    # `outlook_batch_modify_labels`, `outlook_untrash_thread`), and the chat
    # and drive seams share this set (the calendar seam has its own gate,
    # `_has_calendar_operation`). Over-flagging only refuses a guess, or a
    # chat read's exact match on a write; every chat and drive operation asked
    # today is a read. Still token-matched; `draft`, `me` and `open` stay out on purpose
    # (`list_drafts`, `get_me` and `open`-named readers are reads).
    "modify", "untrash", "edit", "react", "pin", "unpin", "star", "unstar",
    "invite", "join", "leave", "kick", "mute", "unmute", "archive",
    "unarchive", "patch", "put", "submit", "save", "close",
    # cr1#1877 decision 158in (the 2fdf469bd fix check's SHOULD 1): the writes
    # on the Gmail, Granola and Superhuman lists the verbs above still missed
    # (`label_thread`, `apply_sensitive_message_label`, `unmark_thread_spam`,
    # `unreact_shared_thread_comment`, `unshare_thread`, `give_feedback`,
    # `sign_out`, `generate_summary`). Checked against every tool name the
    # repo holds: none of them fences a tool that only reads.
    "apply", "label", "unlabel", "unmark", "unreact", "unshare", "give",
    "sign", "generate",
))

# cr1#1877 decision 158jc (the 85a7d243d fix check's N5): tools that change
# something but spell no write verb, fenced by NAME. A verb would fence real
# reads ("request" alone is not a write), so each one is named. Google Drive's
# `request_access` sends an access request on the owner's behalf.
#
# Decision 158jo (M1): a name is matched as its WORDS, in order, anywhere in the
# operation's words, using the same splitter as the verbs. So casing,
# camelCase, hyphens and a product prefix all reduce to the same run:
# `google_drive_request_access`, `requestAccess`, `request-access` and
# `request_access_to_file` are fenced. `list_access_requests` and
# `get_request_status` are not, because their words do not hold that run.
_WRITE_CLASS_TOOL_NAMES = frozenset((
    "request_access",
))

_WRITE_INTENT_OPS = (
    "trash", "delete", "remove", "send", "post", "update", "create",
    "upload", "write", "share", "move", "rename", "add", "set", "put",
    "modify", "edit", "reply", "forward", "schedule", "invite", "respond",
    "draft", "archive", "copy", "complete", "react",
)

# A word boundary inside an operation segment: any run of non-alphanumerics
# (`slack_add_reaction`, `sharepoint-search`) OR a lowercase-to-uppercase step
# (`createEnvelope`, `sendReminder` — the camelCase connectors spell their
# tools that way, and those were caught by the old substring test, so the
# token split has to keep catching them).
_OP_TOKEN_SPLIT_RE = _re.compile(r"[^A-Za-z0-9]+|(?<=[a-z0-9])(?=[A-Z])")


def _op_tokens(value: str) -> tuple:
    """The words of an operation segment, lowercased."""
    return tuple(p.lower() for p in _OP_TOKEN_SPLIT_RE.split(value or "") if p)


def _spells_any(value: str, tokens) -> bool:
    norm = _norm_op(value)
    return any(tok in norm for tok in tokens)


def _is_write_class_tool(tool_id: str) -> bool:
    """True when a tool's OPERATION segment names a verb that changes
    something — sends, schedules, shares, moves, renames, uploads, removes.

    The segment, never the whole id: a connector DISPLAY NAME that happens to
    contain "update" says nothing about what its tools do. And the segment's
    TOKENS, never its letters: `sharepoint_search` is a search. A few tools
    that change something spell no write verb; they are named in
    `_WRITE_CLASS_TOOL_NAMES` (158jc) and matched as a run of words (158jo)."""
    toks = _op_tokens(_op_segment_of(tool_id))
    # cr1#1964: `share_point_files_search` spells the product, not the verb
    toks = tuple(t for i, t in enumerate(toks)
                 if not (t == "share" and toks[i + 1:i + 2] == ("point",)))
    for name in _WRITE_CLASS_TOOL_NAMES:
        run = _op_tokens(name)
        if run and any(toks[i:i + len(run)] == run for i in range(len(toks) - len(run) + 1)):
            return True
    return any(tok in _WRITE_CLASS_TOOL_OPS for tok in toks)


def _operation_intends_write(operation: str) -> bool:
    """cr1#1964: does the operation the caller asked for intend a change? Read
    from the operation's WORDS, never its letters: `list_shared` and
    `shared_with_me` are reads (their letters spell `share`)."""
    toks = set(_op_tokens(operation))
    return bool(toks & (set(_WRITE_INTENT_OPS) | _WRITE_CLASS_TOOL_OPS))


def _soft_match_refused(operation: str, tool_id: str) -> bool:
    """R-D2: a READ operation never lands on a tool that writes, sends or
    removes, by a guess or by an exact match (cr1#1964). An operation that
    plainly intends a change may."""
    return (_is_write_class_tool(tool_id)
            and not _operation_intends_write(operation))


def _drive_exact_refused(operation: str, tool_id: str) -> bool:
    """cr1#1964: the drive seam's exact match is held to the same read/write
    fence as its guess (its own name so a removal proof can take it out alone)."""
    return _soft_match_refused(operation, tool_id)


# ---------------------------------------------------------------------------
# The mail operation vocabulary — ONE block, read by the seams, by the
# ambiguity census, and by `discover_for_category` when a seam hands its own
# list in. Nothing here is restated anywhere else in the module.
# ---------------------------------------------------------------------------

# SEARCH, in priority order — also the list `discover_for_category`'s intent
# route uses, so a compiled search verb and the search seam can never disagree
# about what a search tool looks like.
_MAIL_SEARCH_KEYWORDS = ("searchthreads", "emailsearch", "searchmessages",
                         "queryemail", "findmessages", "listthreads")
_MAIL_SEND_KEYWORDS = ("sendmessage", "sendemail", "sendmail")
_MAIL_REPLY_KEYWORDS = ("replytoemail", "replytomessage", "reply_message",
                        "reply_to_email")
# MAILSEAM2: `create_or_update_draft` is Superhuman's draft tool and was missing
# — the seam resolved None on Superhuman while the bare-substring path resolved
# it fine, so the two disagreed about what a draft tool is. Appended LAST, and
# the loop is keyword-outer, so it is only ever reached after every precise
# spelling has been tried against every tool: the change can turn a None into a
# hit and can never re-bind a registry that already resolved.
_MAIL_DRAFT_KEYWORDS = ("createdraft", "create_message_draft", "draftmessage",
                        "create_or_update_draft")
_MAIL_THREAD_FETCH_KEYWORDS = ("getthread", "getconversation", "get_message",
                               "fetchconversation")

# PROVIDER-BLIND vocabulary, per operation. This is what the UNDECLARED path
# uses, and it is deliberately conservative: it cannot contain a token whose
# meaning depends on which backend you are talking to.
_MAIL_OPERATION_KEYWORDS = {
    "send": _MAIL_SEND_KEYWORDS,
    "reply": _MAIL_REPLY_KEYWORDS,
    "draft": _MAIL_DRAFT_KEYWORDS,
    "search": _MAIL_SEARCH_KEYWORDS,
    "thread_fetch": _MAIL_THREAD_FETCH_KEYWORDS,
}

# PER-PROVIDER vocabulary, for the DECLARED path only (REVIEW_MAILSEAM2 fix
# round, coordinator ruling: refusing a serviceable backend does not ship).
#
# The blind list above cannot carry `send_draft`, because `send_draft` is
# Superhuman's NEW-THREAD SEND and Gmail's THREADED-REPLY mechanism — one token
# meaning two operations depending on the backend is precisely the hazard this
# seam exists to close. That is an argument about a list used WITHOUT knowing
# the provider. The declared path is not blind: `declared["provider"]` is right
# there, and is already used to tag `result.platform`. So the vocabulary is
# refined per provider, and the ambiguity disappears rather than being refused.
#
# Entries are PREPENDED to the blind list, never a replacement — the blind list
# stays the floor, so a provider row can only ever add precision.
#
# What each row closes, and why the tool named is the right one:
#   gmail.reply    — the live native Gmail connector ships `reply`. The blind
#                    list names only the Graph spellings, so a declared-Gmail
#                    workspace went from resolving a threaded reply to a
#                    capability-absent refusal. A working path became a
#                    refusal; that is a regression, not a fix (D-8/F-3).
#   superhuman.send — `send_draft`. The capability manifest declares
#                    `superhuman.capabilities.send: true` and a suite pins it,
#                    so a seam that refused put the tree in contradiction with
#                    itself on the one operation whose failure is unrecoverable
#                    (F-4).
#   superhuman.reply — Superhuman has no single reply tool; a threaded reply is
#                    composed into the thread with `create_or_update_draft`
#                    (its thread id field is already mapped in
#                    connector_adapters/mail._THREADING_FIELD) and dispatched
#                    separately through the send seam. That matches the
#                    lazy-draft posture: the draft is what gets created, the
#                    send is its own click. See the BUILD record — this row is
#                    the one judgment call in the table.
#   outlook.reply  — the Graph spellings, restated here so the Outlook row is
#                    explicit rather than inherited by luck of the blind list.
_MAIL_PROVIDER_OPERATION_KEYWORDS = {
    "gmail": {
        "reply": ("reply",),
    },
    "superhuman": {
        "send": ("send_draft",),
        "reply": ("create_or_update_draft",),
    },
    "outlook": {
        "reply": ("reply_to_email", "replytomessage"),
    },
}


def _declared_op_candidates(provider: Optional[str], operation: str,
                            blind_keywords) -> list:
    """The operation vocabulary for a DECLARED backend: the provider's own
    spellings first, then the provider-blind list as the floor. Unknown or
    absent provider = the blind list unchanged."""
    row = _MAIL_PROVIDER_OPERATION_KEYWORDS.get((provider or "").lower()) or {}
    return list(row.get(operation, ())) + list(blind_keywords)


# Every token that means "this tool does something mail-shaped", derived from
# the vocabularies above rather than hand-listed, so a keyword added tomorrow
# joins this set for free.
_MAIL_OPERATION_TOKENS = frozenset(
    _norm_op(k)
    for group in _MAIL_OPERATION_KEYWORDS.values()
    for k in group
)


def _has_mail_operation(tool_id: str) -> bool:
    """True when a tool id spells an operation the mail seams can actually use.

    The gate on COUNTING a server as a mail connector (REVIEW_MAILSEAM2 F-7).
    Fingerprint matching runs at `min_overlap=2` over a provider's whole
    signature, and the Microsoft 365 row's signature includes `get_me` and
    `chat_message_search` — so a connector exposing Teams chat and identity and
    NO mailbox scores two hits and is classified as the mail platform
    `outlook`. Harmless for resolution (it exposes no mail tool, so no keyword
    matches it) but not harmless for the ambiguity note, which is
    receipt-facing prose: that workspace would be told, on every mail hit, that
    it has two mail connectors — naming an inbox it does not have."""
    tid = _norm_op(tool_id)
    return any(tok in tid for tok in _MAIL_OPERATION_TOKENS)


# ---------------------------------------------------------------------------
# The CALENDAR operation vocabulary (DISC1) — the mail block's shape, one
# category over. Before this, `discover_calendar_tool` was hint-only: it asked
# whether a tool id spelled a calendar PRODUCT and then took the first tool on
# that server, whatever the tool did. That is why a Superhuman workspace had no
# calendar at all (its ids spell no calendar product) and why even a UUID
# Google Calendar resolved nothing — the seam never got the fingerprint
# fallback mail and chat have. With the fingerprint fallback added, a vocabulary
# becomes mandatory: the moment a mail-and-calendar connector counts as a
# calendar platform, "first tool on the platform" would hand back `list_threads`
# as the event reader.
# ---------------------------------------------------------------------------

# PROVIDER-BLIND floor — spellings whose meaning does not depend on the backend.
_CALENDAR_OPERATION_KEYWORDS = {
    "find_events": ("find_events", "list_events", "calendar_search",
                    "search_events"),
    "create_event": ("create_event",),
    "update_event": ("update_event",),
    "respond_to_event": ("respond_to_event", "rsvp"),
    "availability": ("suggest_time", "find_available_time",
                     "find_meeting_availability", "get_availability"),
}

# PER-PROVIDER vocabulary, PREPENDED to the blind floor (never a replacement),
# exactly as `_MAIL_PROVIDER_OPERATION_KEYWORDS` is. Superhuman's calendar
# surface shares its mail tools' spelling (`query_email_and_calendar` reads the
# calendar; `create_or_update_event` writes it), so the blind floor alone would
# refuse a backend that plainly works.
#
# `superhuman.respond_to_event` is deliberately ABSENT: the merged tool set has
# no respond/RSVP tool, and the manifest row says so (`rsvp: false`). The seam
# refuses rather than soft-binding some other event tool to an RSVP.
_CALENDAR_PROVIDER_OPERATION_KEYWORDS = {
    "superhuman": {
        "find_events": ("query_email_and_calendar",),
        "create_event": ("create_or_update_event",),
        "update_event": ("create_or_update_event",),
        "availability": ("get_availability",),
    },
    "outlook_calendar": {
        "find_events": ("outlook_calendar_search",),
        "availability": ("outlook_find_available_time",
                         "find_meeting_availability"),
    },
}

# Whether an operation READS the calendar, WRITES it, or answers an invitation.
# A soft match may only land on a tool of the SAME class as the operation asked
# for: `find_events` soft-binding `create_or_update_event` would turn a read of
# the week into a write on it, which is the one calendar failure nobody can
# undo by reading again.
_CALENDAR_OPERATION_CLASS = {
    "find_events": "read",
    "create_event": "write",
    "update_event": "write",
    "respond_to_event": "respond",
    "availability": "read",
}


def _build_calendar_token_class() -> dict:
    """normalized keyword → operation class, derived from the two vocabularies
    above rather than hand-listed, so a keyword added tomorrow is classified
    for free."""
    out: dict = {}
    for op, group in _CALENDAR_OPERATION_KEYWORDS.items():
        for k in group:
            out.setdefault(_norm_op(k), _CALENDAR_OPERATION_CLASS[op])
    for row in _CALENDAR_PROVIDER_OPERATION_KEYWORDS.values():
        for op, group in row.items():
            for k in group:
                out.setdefault(_norm_op(k), _CALENDAR_OPERATION_CLASS[op])
    return out


_CALENDAR_TOKEN_CLASS = _build_calendar_token_class()

# Every token that means "this tool does something calendar-shaped".
_CALENDAR_OPERATION_TOKENS = frozenset(_CALENDAR_TOKEN_CLASS)


def _has_calendar_operation(tool_id: str) -> bool:
    """True when a tool id's OPERATION spells something the calendar seam can
    actually use.

    The gate on counting a tool as a calendar candidate — the mail seam's
    `_has_mail_operation` one category over, and the fence that stops probe
    hazard 1: with Superhuman fingerprinting as a calendar provider, an
    ungated soft match binds `list_threads` (its first tool) as the calendar
    tool for every operation."""
    seg = _norm_op_segment(tool_id)
    return any(tok in seg for tok in _CALENDAR_OPERATION_TOKENS)


def _calendar_operation_class(tool_id: str) -> Optional[str]:
    """`"read"` / `"write"` / `"respond"` for the operation a tool spells, or
    None. The LONGEST matching token wins, so a compound spelling is classified
    by the whole verb rather than by a fragment of it."""
    seg = _norm_op_segment(tool_id)
    best = None
    for tok, cls in _CALENDAR_TOKEN_CLASS.items():
        if tok in seg and (best is None or len(tok) > len(best[0])):
            best = (tok, cls)
    return best[1] if best else None


def _calendar_op_candidates(provider: Optional[str], operation: str) -> list:
    """The operation vocabulary for a calendar lookup: the provider's own
    spellings first, then the blind floor. An operation the vocabulary does not
    know (a caller naming a provider tool outright) returns [] — the caller
    then falls back to matching `operation` itself, which is today's
    behaviour."""
    row = _CALENDAR_PROVIDER_OPERATION_KEYWORDS.get((provider or "").lower()) or {}
    return list(row.get(operation, ())) + list(
        _CALENDAR_OPERATION_KEYWORDS.get(operation, ()))


def _discover_mail_tool(
    tools: Iterable[ToolDescriptor],
    operation_keywords: list,
    operation_label: str,
    *,
    operation: str,
    declared: Optional[dict] = None,
    zapier_ids=None,
) -> DiscoveryResult:
    """Generic mail-tool discovery — finds a native Gmail, Outlook or
    Superhuman tool whose ID matches the given operation keywords. Excludes
    Zapier (handled separately by discover_zapier_send_tool).

    Order, mirroring `discover_chat_tool` (MAILSEAM2, off the BUG-8538 class
    one category over):
      1. DECLARED backend, server-id first (`discover_for_category`), using
         the declared PROVIDER's own operation vocabulary ahead of the blind
         one. The deterministic path, the only one immune to substring
         hazards, and the only one that may safely use a spelling whose
         meaning depends on the backend.
      2. With nothing declared: NO tool and the 151i ask (cr1#1877 slice 2).
         The fingerprint and product-name steps that used to follow were a
         guess at whose mail to read; two connectors once made dict order
         decide (DD-3, MAILPICK1 cr1#266), and even one connector is not
         proof that it is the work mailbox. A refused job answers its own
         line before any of this.

    Every `discover_mail_*` entry point lands here, so this is where `tools`
    is wrapped: descriptors, plain tool-id strings and registry dicts all
    resolve alike (`_as_tool_descriptors`, cr1#453).
    """
    tools_list = _as_tool_descriptors(tools)
    candidates = len(tools_list)

    # The same branch `discover_chat_tool` carries, structure for structure —
    # same guard, same hit-return, same unconditional `return res` as the LAST
    # statement, no `or`-fallback and no re-entry into the fingerprint path.
    # The `return res` on a MISS is the whole fix. The one addition mail needs
    # is `op_candidates`: chat resolves one operation name per backend, mail
    # does not (see `discover_for_category`).
    refused = _refused_result(declared, len(tools_list)) if _is_refused(declared) else None
    if refused is not None:
        return refused
    if declared and declared.get("server_id"):
        res = discover_for_category(
            "email", operation, tools_list,
            declared=declared, zapier_ids=zapier_ids,
            op_candidates=_declared_op_candidates(
                declared.get("provider"), operation, operation_keywords),
        )
        if res.tool_id:
            return res
        # A declared backend that GENUINELY cannot serve this operation is a
        # capability gap, not a reason to go looking for some other product's
        # tool: a workspace that declared one mail backend must never be
        # silently read — or WRITTEN — through another. A message delivered
        # from the wrong account is worse than an empty search, and neither is
        # recoverable after the fact.
        #
        # "Genuinely" is load-bearing, and the first cut of this build got it
        # wrong. The vocabulary handed to `discover_for_category` above is
        # per-provider, so a refusal here means the DECLARED PRODUCT has no
        # such tool — not that the blind keyword list happened to spell the
        # operation the way some other product spells it. Refusing a backend
        # that can do the thing is not safety; it is the same silence in a
        # different costume, and the capability manifest would be left
        # advertising an operation the seam denies.
        return res

    # cr1#1877 slice 2 (ruling 151i): with no work mail declared, nothing guesses a connector:
    # no fingerprints, no product-name hints, no first match. The run says the one line that
    # gets it chosen (`provenance.mail_ask_line`). A refused job answered above; a declared one
    # resolved above.
    return DiscoveryResult(
        tool_id=None,
        reason=_mail_ask_line(),
        candidates_considered=candidates,
        mail_ambiguous=None,
    )


def _is_mail_search_intent(operation) -> bool:
    """True when `operation` is a search INTENT compiled by
    `connector_adapters/mail.py` rather than a connector tool name. False when
    the adapter can't be imported — the seam then keeps its old behavior
    instead of routing on a guess."""
    try:
        from connector_adapters.mail import is_search_intent
    except ImportError:
        try:
            from pathlib import Path as _P
            import sys as _sys
            _sys.path.insert(0, str(_P(__file__).resolve().parent))
            from connector_adapters.mail import is_search_intent
        except Exception:
            return False
    except Exception:
        return False
    return is_search_intent(operation)


def discover_mail_send_tool(tools: Iterable[ToolDescriptor], *,
                            declared: Optional[dict] = None,
                            zapier_ids=None) -> DiscoveryResult:
    """Native Gmail or Outlook send tool (NEW thread, NOT a reply).

    Looks for tools matching `send_message`, `send_email`, `send_mail`,
    `sendmessage`, etc. across both stacks. Excludes Zapier — Zapier routing
    happens separately via `discover_zapier_send_tool` per EMAIL_DRAFT_PROTOCOL
    §3c HARD SCOPE.
    """
    return _discover_mail_tool(
        tools,
        operation_keywords=list(_MAIL_SEND_KEYWORDS),
        operation_label="send",
        operation="send",
        declared=declared,
        zapier_ids=zapier_ids,
    )


def discover_mail_reply_tool(tools: Iterable[ToolDescriptor], *,
                             declared: Optional[dict] = None,
                             zapier_ids=None) -> DiscoveryResult:
    """Native Gmail or Outlook threaded-reply tool.

    Gmail: typically achieved by `send_draft` with a threadId, OR direct
    `reply_to_email`. Outlook: `reply_to_email` action. Both stacks expose
    something whose ID matches `reply_to`/`reply_message`/`replytomessage`.
    Excludes Zapier.
    """
    return _discover_mail_tool(
        tools,
        operation_keywords=list(_MAIL_REPLY_KEYWORDS),
        operation_label="threaded reply",
        operation="reply",
        declared=declared,
        zapier_ids=zapier_ids,
    )


def discover_mail_draft_tool(tools: Iterable[ToolDescriptor], *,
                             declared: Optional[dict] = None,
                             zapier_ids=None) -> DiscoveryResult:
    """Native draft-creation tool across every known provider.

    Gmail: `create_draft`. Outlook: `create_draft` / `create_message_draft`.
    Superhuman: `create_or_update_draft`. Excludes Zapier — drafts are NEVER
    sent through Zapier per EMAIL_DRAFT_PROTOCOL §3c.
    """
    return _discover_mail_tool(
        tools,
        operation_keywords=list(_MAIL_DRAFT_KEYWORDS),
        operation_label="draft",
        operation="draft",
        declared=declared,
        zapier_ids=zapier_ids,
    )


def discover_mail_search_tool(tools: Iterable[ToolDescriptor], *,
                              declared: Optional[dict] = None,
                              zapier_ids=None) -> DiscoveryResult:
    """Native mail search tool across every known provider.

    Gmail: `search_threads` / `search_messages`. Outlook: `outlook_email_search`
    / `search_messages` / `find_messages`. Superhuman: `query_email_and_calendar`
    (its structured query surface) or `list_threads`. Excludes Zapier.

    This is where every SEARCH INTENT lands — `in_sent`, `unread`,
    `message_id_lookup` and the rest are scopes compiled into a query by
    `connector_adapters/mail.py`, not tools, so `discover_for_category` routes
    them here (MAILSEAM item 1). The keyword list therefore has to cover the
    providers the seam claims to support: before this it named only the Gmail
    and Graph spellings, so a Superhuman workspace resolved no search tool at
    all and the fetch fell back to whatever the model improvised.
    """
    return _discover_mail_tool(
        tools,
        operation_keywords=list(_MAIL_SEARCH_KEYWORDS),
        operation_label="search",
        operation="search",
        declared=declared,
        zapier_ids=zapier_ids,
    )


def discover_mail_thread_fetch_tool(tools: Iterable[ToolDescriptor], *,
                                    declared: Optional[dict] = None,
                                    zapier_ids=None) -> DiscoveryResult:
    """Native Gmail `get_thread` or Outlook conversation-fetch equivalent.

    Used by orchestrators that need to read the FULL contents of a thread/
    conversation (e.g., `cr-inbox` building the original_thread block in the
    widget). Excludes Zapier.
    """
    return _discover_mail_tool(
        tools,
        operation_keywords=list(_MAIL_THREAD_FETCH_KEYWORDS),
        operation_label="thread fetch",
        operation="thread_fetch",
        declared=declared,
        zapier_ids=zapier_ids,
    )


# ============================================================================
# Meeting notes — the meetings job's connector (cr1#1877 slice 3)
# ============================================================================

#: cr1#1877 slice 3 (151i): what a seat with no meetings connector set up is told. Never a guess by name.
#: 155p, S-a: until a surface can declare meeting notes (slice 3b), the line informs and sends
#: the owner nowhere; the 151i ask switches on with 3b. Said BESIDE the plain search's answer.
MEETINGS_ASK_LINE = "Meeting notes are found by a general search for now. Choosing their connector comes in a later update."
#: 155p, F1: the plain search a seat with no meetings row keeps (the capture's own words).
MEETINGS_PLAIN_QUERY = "meeting notes"
#: 158cd (S2, a MUST): a meetings row the owner marked personal is refused here, in code, not only by the
#: chat wall's prose step: no tool, no plain search, no fallback.
MEETINGS_PERSONAL_LINE = "Meeting notes come from a connector you marked personal, so they are not read here."
#: 158cd (N1): what a refused meetings job says when its refusal carries no line of its own.
MEETINGS_REFUSED_LINE = "Meeting notes are not read here: their connector is turned off for this."


def meetings_row_personal(row) -> bool:
    """True when a declared meetings row is the owner's personal connector (its `role`,
    as `connector_config._settings_from_row` reads it). 158cd S2."""
    return isinstance(row, dict) and str(row.get("role") or "").strip().lower() == "personal"
#: What the undeclared answer's `reason` says (for the reader, never shown to the owner as an ask).
UNDECLARED_MEETINGS_REASON = ("No meeting-notes connector is set up: use the meetings tool the host's "
                              "plain `meeting notes` tool search loads.")
#: The operations a meetings consumer asks for, and the older spellings they still arrive as.
MEETINGS_OPERATIONS = ("list", "search", "get_notes", "get_transcript")
_MEETINGS_OP_SPELLINGS = {"list_meetings": "list", "get_meetings": "get_notes", "get_meeting": "get_notes",
                          "get_meeting_transcript": "get_transcript", "query": "search",
                          "search_meetings": "search"}
#: The provider-blind floor, read after the declared provider's own spellings: EXACT
#: operation names only, matched whole (155h, M2), never a bare `transcript`, `list` or
#: `get_meeting` read as a substring (which reached `create_meeting_note_from_transcript`).
_MEETINGS_OP_FLOOR = {"list": ("list_meetings", "get_meetings"), "search": ("search_meetings", "search"),
                      "get_notes": ("get_meeting", "get_meetings", "get_notes"),
                      "get_transcript": ("get_meeting_transcript", "get_transcript")}
#: 155h, M2: a meetings read never resolves to a tool whose operation starts with a write verb
#: (the manifest rows say `write: false`; the resolver enforces it).
_MEETINGS_WRITE_VERBS = ("create_", "update_", "add_", "remove_", "delete_", "share_", "send_", "set_",
                         "write_", "post_", "edit_", "move_", "rename_", "upload_", "generate_", "give_", "sign_")


def _meetings_write_op(op: str) -> bool:
    """True when a tool's operation segment starts with a write verb."""
    return str(op or "").strip().lower().startswith(_MEETINGS_WRITE_VERBS)


def meeting_providers() -> Tuple[str, ...]:
    """The manifest's meetings providers (cr1#1877 slice 3), sorted: the one
    register of meeting-notes products (prep's citation words read it). Empty
    when the manifest cannot be read."""
    try:
        from connector_adapters import capabilities as cap
        rows = cap.providers()
    except Exception:  # noqa: BLE001 - no manifest, no products
        return ()
    return tuple(sorted(n for n, r in rows.items() if isinstance(r, dict) and r.get("category") == "meetings"))


#: The words prep credits a meeting-notes source by when the manifest cannot be read (N4).
_MEETING_WORDS_FLOOR = ("granola", "fireflies")


def meeting_provider_words() -> Tuple[str, ...]:
    """The words a prep line names a meeting-notes source by (cr1#1877 slice
    3a, N4): each meetings provider's LABEL in lower case ("claude meetings",
    never the key `claude_meetings`, which no prose carries), with a floor so
    an unreadable manifest still credits Granola and Fireflies."""
    words = set(_MEETING_WORDS_FLOOR)
    try:
        from connector_adapters import capabilities as cap
        for name, row in cap.providers().items():
            if isinstance(row, dict) and row.get("category") == "meetings":
                words.add(str(row.get("label") or name).strip().lower())
    except Exception:  # noqa: BLE001 - the floor alone
        pass
    return tuple(sorted(w for w in words if w))


def meetings_op(operation: str) -> str:
    """One of MEETINGS_OPERATIONS for `operation`, an older spelling mapped."""
    op = str(operation or "").strip().lower()
    return _MEETINGS_OP_SPELLINGS.get(op, op)


def _meetings_provider(provider: Optional[str], tools=None, server_ids=None) -> Optional[str]:
    """The manifest meetings provider a declared row names (155h, M2): its
    `provider` looked up case-insensitively (`cap.provider_row`); when that
    is still not a meetings row, the declared server's OWN tools are
    fingerprinted among the meetings rows. None when neither names one."""
    try:
        from connector_adapters import capabilities as cap
        row = cap.provider_row(str(provider or "")) or {}
        cats = set(row.get("categories") or []) | ({row.get("category")} if row.get("category") else set())
        if "meetings" in cats:
            return str(provider).lower()
    except Exception:  # noqa: BLE001
        pass
    sids = {str(x) for x in (server_ids or []) if x}
    if tools is None or not sids:
        return None
    mine = [t for t in _as_tool_descriptors(tools) if _server_id_of(t.tool_id) in sids]
    found = _fingerprint_platforms(mine, "meetings")
    return next(iter(found.values()), None) if found else None


def _meetings_op_candidates(provider: Optional[str], op: str, tools=None, server_ids=None) -> List[str]:
    """The declared provider's own spellings first (its manifest row's
    `meetings_ops`, the provider found by `_meetings_provider`), then the
    provider-blind floor of exact names. No write-verb name is ever listed."""
    out: List[str] = []
    try:
        from connector_adapters import capabilities as cap
        name = _meetings_provider(provider, tools, server_ids)
        row = (cap.provider_row(name) or {}) if name else {}
        out += [str(x) for x in ((row.get("meetings_ops") or {}).get(op) or [])]
    except Exception:  # noqa: BLE001 - the floor alone
        pass
    for x in _MEETINGS_OP_FLOOR.get(op, ()):
        if x not in out:
            out.append(x)
    return [x for x in out if not _meetings_write_op(x)]


def discover_meeting_notes_tool(tools: Iterable[ToolDescriptor], operation: str, job) -> DiscoveryResult:
    """The meetings job's tool for `operation` (cr1#1877 slice 3; spec §5).

    `job` is `connector_config.connector_job("meetings", ws, purpose="read")`'s
    answer, and the ONLY thing this resolver routes on:

      * set (`{"row": ..., "job": ...}`): the tool on the declared server (its
        `server_id` and every recorded alias, `row["server_ids"]`) whose
        operation is the provider's own spelling of `operation`, else the
        provider-blind floor (`discover_for_category`'s match, the one the
        mail seams use). A tool on any other server is never picked.
      * a Refusal: its own line, no tool, and no fallback.
      * None (nothing set): no tool, and `query` ("meeting notes", the plain
        search the host's own tool search runs, 155p F1); `meeting_notes_tool`
        adds `ask_line` (`MEETINGS_ASK_LINE`) once the release action ran. No
        connector is ever picked by its name.

    The answer of a meetings connector can be one text block of XML-like
    markup; nothing here reads an answer (the page records only its shape,
    and the server's one reader is `meeting_discovery.normalize_meeting`)."""
    tools_list = _as_tool_descriptors(tools)
    if job is not None and _is_refused(job):
        return _refused_result(job, len(tools_list))
    row = job.get("row") if isinstance(job, dict) else None
    # 158cd S2: a personal meetings row is never read here, whatever its job block says
    if meetings_row_personal(row):
        return DiscoveryResult(tool_id=None, reason=MEETINGS_PERSONAL_LINE, candidates_considered=len(tools_list))
    if not (isinstance(row, dict) and row.get("server_id")):
        # 155p, F1: nothing set up is the plain search, as the capture plan and the miss leg
        # answer it: no tool picked here (never one found by its name), and `query` for the
        # host's own tool search; `meeting_notes_tool` adds `ask_line` once the action ran
        return DiscoveryResult(tool_id=None, reason=UNDECLARED_MEETINGS_REASON,
                               candidates_considered=len(tools_list), query=MEETINGS_PLAIN_QUERY)
    op = meetings_op(operation)
    sids = [str(x) for x in (row.get("server_ids") or [row["server_id"]]) if x]
    if row["server_id"] not in sids:
        sids.insert(0, str(row["server_id"]))
    # 155h, M2: the operation is matched WHOLE against each candidate (a tool on the declared
    # servers only, in the candidates' order), and a write-verb tool is never an answer. An
    # older registry prefixes the provider's own name to each tool (`granola_get_meeting_transcript`):
    # that one known prefix is taken off before the compare, and the write check runs after it.
    prov = _meetings_provider(row.get("provider"), tools_list, sids)
    prefixes = tuple(sorted({f"{x}_" for x in (prov, str(row.get("provider") or "").strip().lower()) if x}))
    for cand in _meetings_op_candidates(row.get("provider"), op, tools_list, sids):
        want = _norm_op(cand)
        for t in tools_list:
            if _server_id_of(t.tool_id) not in sids:
                continue
            seg = _op_segment_of(t.tool_id).lower()
            for pre in prefixes:
                if seg.startswith(pre) and len(seg) > len(pre):
                    seg = seg[len(pre):]
                    break
            if _meetings_write_op(seg):
                continue
            if _norm_op(seg) == want:
                return DiscoveryResult(tool_id=t.tool_id, candidates_considered=len(tools_list),
                                       platform=row.get("provider"))
    seen = any(_server_id_of(t.tool_id) in sids for t in tools_list)
    why = (f"The meetings connector you set up has no {op.replace('_', ' ')} tool this session can use."
           if seen else "The meetings connector you set up is not connected in this session.")
    return DiscoveryResult(tool_id=None, reason=why, candidates_considered=len(tools_list))


def meeting_notes_tool(workspace_root, tools: Iterable[ToolDescriptor], operation: str) -> DiscoveryResult:
    """`discover_meeting_notes_tool` with the job read from the record: the
    call every meetings consumer makes (meeting-capture, meeting-notes,
    transcript-search, scan-for-commitments, follow-up-ritual, call-prep and
    "Missed something?")."""
    import connector_config
    res = discover_meeting_notes_tool(tools, operation,
                                      connector_config.connector_job("meetings", workspace_root, purpose="read"))
    # 155p, F1: the undeclared answer carries the line beside the plain search once the
    # release action has run (`connector_config.meetings_draft_ran`), never instead of it
    if res.query:
        try:
            if connector_config.meetings_draft_ran(workspace_root):
                res.ask_line = MEETINGS_ASK_LINE
        except Exception:  # noqa: BLE001 - no mark read, no line
            pass
    return res


# ============================================================================
# Chat — the one read-side resolver (cr1#1877 slice 2; was Slack-only, v4.6.0 MC3)
# ============================================================================

# cr1#1931: a chat operation is never answered with a mail tool. A connector
# that fronts mail AND chat on one server (Microsoft 365) carries both kinds
# of tool, and the chat fingerprint classifies the SERVER, not the tool: with
# a mail tool listed first, the soft match handed `outlook_email_search` back
# as the chat read for every operation, so a chat leg would read mail as chat.
# Words of the operation segment decide, chat words first (a chat tool that
# also spells a mail word stays a chat tool).
_CHAT_OP_WORDS = ("slack", "teams", "chat", "channel")
_MAIL_OP_WORDS = ("email", "mail", "outlook", "inbox")
#: The chat products whose connector carries no mail: a tool on a server named
#: for one is never a mail tool. Slack only; never Teams (see below).
_CHAT_NO_MAIL_PLATFORM_HINTS = {"slack": _CHAT_PLATFORM_HINTS["slack"]}


def _spells_chat_op(tool_id: str) -> bool:
    seg = _norm_op_segment(tool_id)
    return any(w in seg for w in _CHAT_OP_WORDS)


def _is_mail_tool_not_chat(tool_id: str) -> bool:
    """True for a tool whose operation segment names mail and not chat. A tool
    on a server NAMED for Slack is a chat tool whatever its operation spells
    (`users_lookupByEmail`; decision 158bt NIT 3): Slack ships no mail. That
    is NOT true of a server named for Teams (decision 158cc): Teams is sold
    beside Outlook on one server, so a Graph server the owner named "teams"
    carries mail tools, and they stay mail (cr1#1931)."""
    seg = _norm_op_segment(tool_id)
    if any(w in seg for w in _CHAT_OP_WORDS):
        return False
    if _match_platform(tool_id, _CHAT_NO_MAIL_PLATFORM_HINTS):
        return False
    return any(w in seg for w in _MAIL_OP_WORDS)


#: The verbs a tool that READS spells. A preferred message reader carries one
#: (decision 158cu): "spells message and is not write-class" also described
#: `slack_edit_message`, `slack_pin_message` and `teams_edit_chat_message`,
#: writes the write vocabulary does not know.
_CHAT_READ_VERBS = frozenset(("list", "read", "search", "get", "fetch", "find", "query", "history"))


def _reads_chat_messages(tool_id: str) -> bool:
    """A chat tool that reads MESSAGES: its operation spells "message", it
    carries a read verb, and it is not write-class. A guess prefers one: on
    Microsoft 365 the first chat tool in list order is as often
    `teams_list_teams` or `teams_list_channels`, which read no message at all
    (decision 158cc)."""
    if "message" not in _norm_op_segment(tool_id) or _is_write_class_tool(tool_id):
        return False
    return any(tok in _CHAT_READ_VERBS for tok in _op_tokens(_op_segment_of(tool_id)))


def _chat_intends_write(operation: str) -> bool:
    """Whether a CHAT operation plainly intends a change, read from its WORDS
    (decision 158cu). The shared R-D2 test reads letters, so "posts",
    "settings", "address", "drafts", "invites", "shared_channels", "archive",
    "edit_history" and "reaction" all counted as intending a change, which
    switched the write fence off for a read. `send_message`, `sendMessage`,
    `add_reaction` and `post_message` still intend one. Chat only: the shared
    test also serves drive and calendar and is left as it is."""
    return any(tok in _WRITE_INTENT_OPS for tok in _op_tokens(operation))


def _chat_read_refused(operation: str, tool_id: str) -> bool:
    """R-D2 for the chat resolver: a READ is never answered with a tool that
    sends, creates, replies, posts or schedules, by exact match or by guess."""
    return _is_write_class_tool(tool_id) and not _chat_intends_write(operation)


def _chat_fingerprint_ops(provider: Optional[str]) -> frozenset:
    """The operation names the manifest's chat row for `provider` is
    fingerprinted by, normalized. Empty when it cannot be read."""
    cap = _capability_manifest()
    try:
        row = ((cap.providers() or {}).get(provider) or {}) if cap is not None else {}
        return frozenset(_norm_op(x) for x in (row.get("fingerprint") or ()))
    except Exception:  # noqa: BLE001
        return frozenset()


def _chat_soft_ok(tool_id: str, provider: Optional[str]) -> bool:
    """Whether a GUESS on a chat-fingerprinted server may land on this tool:
    only one the chat fingerprint names, or one whose operation names chat.
    Identity, files, calendar and mail tools on the same server never are."""
    return _spells_chat_op(tool_id) or _norm_op_segment(tool_id) in _chat_fingerprint_ops(provider)


#: Declared chat providers whose tools spell NONE of Command Room's chat
#: operations (`read_channel`, `read_thread`, `search_channels`,
#: `search_users`, `read_user_profile`): Teams ships `teams_list_chats`,
#: `teams_list_channel_messages`, `chat_message_search`. The declared path is
#: exact-only, so a seat whose chat is DECLARED on Microsoft 365 resolved no
#: chat tool for any of them once capture moved onto this resolver, where
#: main's retired Slack-only resolver had reached a Teams tool (decision
#: 158bt). Until chat gets per-provider operation candidates, as mail has, a
#: declared chat job on one of these answers a chat tool on ITS OWN server by
#: the same guess the undeclared path makes. Slack spells every operation and
#: stays exact-only.
_CHAT_DECLARED_SOFT_PROVIDERS = ("ms365_teams",)
#: Chat providers that SHARE their server with other kinds of tool (mail,
#: files, identity): a server fingerprinted, declared or named as one answers
#: only its chat tools. Its own constant (decision 158cu): the declared guess
#: above can be retired without dropping this hold.
_CHAT_SHARED_SERVER_PROVIDERS = ("ms365_teams",)


def _declared_chat_result(tools_list, operation, declared, zapier_ids):
    """The declared chat path: a tool on the declared server (or a recorded
    alias), never another product's; never a mail tool; on a server the chat
    fingerprint classifies, only a chat tool (cr1#1931: not the file search,
    the people search or a resource read). `tool_id=None` with the reason
    when the declared backend cannot serve the operation."""
    first = discover_for_category("chat", operation, tools_list,
                                  declared=declared, zapier_ids=zapier_ids)
    sid = declared["server_id"]
    sids = [str(x) for x in (declared.get("server_ids") or [sid]) if x]
    if sid not in sids:
        sids.insert(0, sid)
    zap = zapier_servers(tools_list, zapier_ids)
    on_server = [t for t in tools_list
                 if _server_id_of(t.tool_id) in sids and not _is_zapier(t.tool_id, zap)]
    if not on_server:
        return first   # the declared server is not here: its drift reason stands
    by_provider = _fingerprint_platforms(on_server, category="chat")
    declared_provider = str(declared.get("provider") or "").lower()

    def chat_ok(t) -> bool:
        if _is_mail_tool_not_chat(t.tool_id):
            return False
        # a server the chat fingerprint classifies, or one declared as a
        # provider that shares its server with other kinds of tool, answers
        # only its chat tools (a Microsoft 365 server with no chat tools at
        # all is not classified, and must not answer `get_me` as a chat read)
        provider = by_provider.get(_server_id_of(t.tool_id)) or (
            declared_provider if declared_provider in _CHAT_SHARED_SERVER_PROVIDERS else None)
        if not provider:
            # a server NAMED for such a provider (a Graph server called
            # "teams") is held to chat tools too (decision 158cc)
            named = _match_platform(t.tool_id, _CHAT_PLATFORM_HINTS)
            provider = named if named in _CHAT_SHARED_SERVER_PROVIDERS else None
        return _chat_soft_ok(t.tool_id, provider) if provider else True

    # R-D2 on every path (decision 158cc): a READ never answers a tool that
    # sends, creates, replies or schedules, by exact match either. A one-word
    # operation ("message", "chat", "channel") is a substring of a Teams send.
    chat_tools = [t for t in on_server
                  if chat_ok(t) and not _chat_read_refused(operation, t.tool_id)]
    if first.tool_id and any(t.tool_id == first.tool_id for t in chat_tools):
        return first
    if first.tool_id:
        # the operation spelled a tool that is not a chat tool; ask again
        # among the chat tools only
        again = discover_for_category("chat", operation, chat_tools,
                                      declared=declared, zapier_ids=zapier_ids)
        if again.tool_id:
            again.candidates_considered = len(tools_list)
            return again
    provider = declared_provider or next(iter(by_provider.values()), "")
    if provider in _CHAT_DECLARED_SOFT_PROVIDERS:
        # a guess never lands on a write-class tool, whatever the operation
        # spells (158cu); a tool that reads messages first
        guessable = [x for x in chat_tools if not _is_write_class_tool(x.tool_id)]
        for t in ([x for x in guessable if _reads_chat_messages(x.tool_id)] + guessable)[:1]:
            return DiscoveryResult(
                tool_id=t.tool_id,
                reason=(f"matched the declared chat backend but operation hint "
                        f"{operation!r} is not in the tool ID"),
                candidates_considered=len(tools_list),
                platform=declared.get("provider") or provider)
    # The server IS here (158bt NIT 2: never the drift reason for a present
    # server): it cannot serve this operation.
    return DiscoveryResult(
        tool_id=None,
        reason=(f"declared chat backend (server {sid}, {declared.get('provider')}) "
                f"exposes no {operation!r} tool — capability absent; degrade per "
                "RELIABILITY.md."),
        candidates_considered=len(tools_list))



def discover_chat_tool(
    tools: Iterable[ToolDescriptor],
    operation: str = "read_channel",
    declared: Optional[dict] = None,
    zapier_ids=None,
) -> DiscoveryResult:
    """Resolve a chat READ tool without knowing, or caring, which chat product
    the workspace runs.

    cr1#1877 slice 2: this is the ONE chat resolver; the Slack-only one that sat
    beside it is retired. With nothing declared it keeps today's source and
    carries the ask beside it (decision 155r).

    Order, mirroring the mail seam:
      1. DECLARED backend, server-id first (`discover_for_category`). This is
         the deterministic path and the only one immune to substring hazards.
      2. With nothing declared (decision 155r): today's source is kept, the
         FINGERPRINT match against the capability manifest's `chat` rows, then
         product-name hints, and each answer that saw a chat connector carries
         the 151i ask in `job_line`. A refused chat job answers its own line
         before this, with no source.

    `tool_id=None` means the chat job gives no tool for this operation (its
    `reason` says why). Per the connector-down doctrine the calling leg then does not exist for
    this fire: no error, no mention to the user — and a receipt, written by
    the leg, so the silence is still provable.
    """
    # cr1#1877 slice 2: plain tool names too, as the mail seams take them
    # (cr1#453); the morning brief hands the names it can see.
    tools_list = _as_tool_descriptors(tools)

    refused = _refused_result(declared, len(tools_list)) if _is_refused(declared) else None
    if refused is not None:
        return refused
    if declared and declared.get("server_id"):
        # A declared backend that cannot serve THIS operation is a capability
        # gap, not a reason to go looking for some other product's tool: a
        # workspace that declared one chat backend must never be silently read
        # through another.
        return _declared_chat_result(tools_list, operation, declared, zapier_ids)

    # cr1#1877 slice 2, decision 155r (151a, 152m, as 155h S1 for meetings): a
    # seat with NO chat record keeps today's chat source, the fingerprint and
    # name-hint discovery below, until a chat job is declared. Every answer
    # that saw a chat connector carries the ask in `job_line`, said beside the
    # source by the morning brief, never instead of it. A refused job answered
    # above, with its own line and no source.
    zap = zapier_servers(tools_list, zapier_ids)
    op_norm = operation.lower().replace("_", "")
    eligible = [t for t in tools_list if not _is_zapier(t.tool_id, zap)]

    refused_write = False
    # the server is classified on everything it exposes; the ANSWER is never a
    # mail tool (cr1#1931)
    by_provider = _fingerprint_platforms(eligible, category="chat")
    eligible = [t for t in eligible if not _is_mail_tool_not_chat(t.tool_id)]
    if by_provider:
        soft = soft_msg = None
        for t in eligible:
            sid = _server_id_of(t.tool_id)
            provider = by_provider.get(sid) if sid else None
            if not provider:
                continue
            if not _chat_soft_ok(t.tool_id, provider):
                continue   # cr1#1931: on a chat-fingerprinted server only a chat tool answers
            if _chat_read_refused(operation, t.tool_id):
                refused_write = True   # R-D2, exact match included (158cc)
                continue
            # DISC1 site 5 of 8 — operation segment only.
            if op_norm in _norm_op_segment(t.tool_id):
                return DiscoveryResult(tool_id=t.tool_id,
                                       candidates_considered=len(tools_list),
                                       platform=provider, job_line=_chat_ask_line())
            if _is_write_class_tool(t.tool_id):
                refused_write = True   # 158cu: a guess never lands on a write
                continue
            if soft is None:
                soft = (t, provider)
            # 158cu: preferred only on the first candidate's own server, so a
            # seat with two chat products keeps reading the one listed first
            if (soft_msg is None and _reads_chat_messages(t.tool_id)
                    and _server_id_of(t.tool_id) == _server_id_of(soft[0].tool_id)):
                soft_msg = (t, provider)
        soft = soft_msg or soft
        if soft is not None:
            return DiscoveryResult(
                tool_id=soft[0].tool_id,
                reason=(f"matched a chat connector by capability "
                        f"fingerprint but operation hint {operation!r} is not "
                        f"in the tool ID"),
                candidates_considered=len(tools_list),
                platform=soft[1], job_line=_chat_ask_line(),
            )

    soft_hint = soft_hint_msg = None
    for t in eligible:
        platform = _match_platform(t.tool_id, _CHAT_PLATFORM_HINTS)
        if not platform:
            continue
        if platform in _CHAT_SHARED_SERVER_PROVIDERS and not _chat_soft_ok(t.tool_id, platform):
            continue   # 158cc: a server named for Teams answers only its chat tools
        if _chat_read_refused(operation, t.tool_id):
            refused_write = True       # R-D2, exact match included (158cc)
            continue
        # DISC1 site 6 of 8 — operation segment only.
        if op_norm in _norm_op_segment(t.tool_id):
            return DiscoveryResult(tool_id=t.tool_id,
                                   candidates_considered=len(tools_list),
                                   platform=platform, job_line=_chat_ask_line())
        if _is_write_class_tool(t.tool_id):
            refused_write = True       # 158cu: a guess never lands on a write
            continue
        if soft_hint is None:
            soft_hint = (t, platform)
        if (soft_hint_msg is None and _reads_chat_messages(t.tool_id)
                and _server_id_of(t.tool_id) == _server_id_of(soft_hint[0].tool_id)):
            soft_hint_msg = (t, platform)
    soft_hint = soft_hint_msg or soft_hint
    if soft_hint is not None:
        return DiscoveryResult(
            tool_id=soft_hint[0].tool_id,
            reason=(f"matched a chat tool but operation hint {operation!r} is "
                    f"not in the tool ID"),
            candidates_considered=len(tools_list),
            platform=soft_hint[1], job_line=_chat_ask_line(),
        )

    return DiscoveryResult(
        tool_id=None,
        reason=("A chat backend is connected but exposes no tool for "
                f"{operation!r}; the tools it does expose would post or change "
                "something, so nothing was matched."
                if refused_write
                else "No chat backend is connected in this workspace."),
        candidates_considered=len(tools_list),
        # a chat connector was visible (it only offered writes): the ask too
        job_line=_chat_ask_line() if refused_write else None,
    )


# ============================================================================
# Drive / file storage — Google Drive OR OneDrive OR M365/SharePoint
# (v2.14.2+; M365/SharePoint + workspace-host preference v5.11.1, BUG-8538)
# ============================================================================

# Path markers that identify which cloud platform HOSTS a workspace folder.
# Checked against the workspace root, normalized to forward slashes, lowered,
# with a trailing slash appended — so a root that ENDS at the marker folder
# (".../Google Drive/My Drive") still matches. SharePoint is checked before
# OneDrive: a synced SharePoint library path can carry both spellings, and
# the more specific product wins.
_WORKSPACE_DRIVE_MARKERS = (
    ("m365_sharepoint", ("sharepoint",)),
    ("onedrive", ("onedrive", "one drive", "one_drive")),
    ("google_drive", ("google drive/", "googledrive/", "google_drive/",
                      "gdrive/", "my drive/", "shared drives/")),
)


def infer_workspace_drive_platform(workspace_root) -> Optional[str]:
    """Which drive platform hosts the WORKSPACE, read from its root path —
    `"google_drive"` / `"onedrive"` / `"m365_sharepoint"` / None (BUG-8538).

    When a customer has more than one drive connected (the reporting workspace
    had Google Drive AND Microsoft 365), first-match discovery can bind the
    platform that does NOT host the workspace and search it for a file that
    lives in the other — an empty lookup even where the hints all match. The
    decision has to come from the workspace mount, not tool order: pass this
    result as `discover_drive_tool(..., prefer_platform=...)`.

    None means the root carries no marker (a session-scoped mount
    `/sessions/<id>/mnt/<name>` usually doesn't) — the caller then keeps
    first-match behavior and should try the OTHER connected drive platform
    when the first lookup finds nothing.

    >>> infer_workspace_drive_platform("C:/Users/Sample/OneDrive - Stone Industries/Command Room")
    'onedrive'
    >>> infer_workspace_drive_platform("C:/Users/Sample/Google Drive/My Drive/Command Room")
    'google_drive'
    >>> infer_workspace_drive_platform("/sessions/abc/mnt/Command Room") is None
    True
    """
    root = str(workspace_root or "").replace("\\", "/").lower().rstrip("/")
    if not root:
        return None
    root += "/"
    for platform, markers in _WORKSPACE_DRIVE_MARKERS:
        if any(m in root for m in markers):
            return platform
    return None


def discover_drive_tool(
    tools: Iterable[ToolDescriptor],
    operation: str = "search_files",
    prefer_platform: Optional[str] = None,
) -> DiscoveryResult:
    """Discover a file-storage tool across Google Drive, OneDrive, or the
    Microsoft 365 / SharePoint connector (whose file surface spells
    `sharepoint`, e.g. `sharepoint_search` — BUG-8538).

    Used by skills that need to read/write client docs (intel-intake,
    workspace-ingest, memo-writer, etc.) and by the session-scoped brief
    opener lookup. Operation hints: `search_files`, `search`,
    `download_file`, `upload_file`, `list_recent`, etc.

    `prefer_platform` (v5.11.1) is the platform hosting the WORKSPACE —
    normally `infer_workspace_drive_platform(workspace_root)`. When more than
    one drive platform is connected, first-match returns whichever tool the
    registry happens to list first, which can bind the drive that does not
    hold the workspace's files. With a preference set, matching compares
    platform FAMILIES (`onedrive` and `m365_sharepoint` are both the
    Microsoft family), and a soft match on the preferred family outranks an
    exact operation match on the wrong family — the wrong family's drive
    cannot host the workspace file at all. Without it (None), behavior is
    exactly the pre-v5.11.1 first-match.
    """
    tools_list = list(tools)
    candidates = 0
    soft_match: Optional[ToolDescriptor] = None
    soft_platform: Optional[str] = None
    first_exact: Optional[tuple] = None
    preferred_exact: Optional[tuple] = None
    preferred_soft: Optional[tuple] = None
    refused_write = False
    prefer_family = _drive_family(prefer_platform)
    op_norm = operation.lower().replace("_", "")

    for t in tools_list:
        candidates += 1
        platform = _match_platform(t.tool_id, _DRIVE_PLATFORM_HINTS)
        if not platform:
            continue
        # DISC1 site 7 of 8 — operation segment only.
        tid_norm = _norm_op_segment(t.tool_id)
        if op_norm in tid_norm:
            if _drive_exact_refused(operation, t.tool_id):
                # cr1#1964: the exact path is fenced too: `item` is a piece of
                # `sharepoint_copy_item`, and a read never lands on it
                refused_write = True
                continue
            if prefer_family is None:
                return DiscoveryResult(
                    tool_id=t.tool_id,
                    candidates_considered=candidates,
                    platform=platform,
                )
            if first_exact is None:
                first_exact = (t, platform)
            if preferred_exact is None and _drive_family(platform) == prefer_family:
                preferred_exact = (t, platform)
        else:
            if _soft_match_refused(operation, t.tool_id):
                # R-D2: the drive exposes no search, so it offered its trash
                # tool. A guess may never land on a tool that removes a file.
                refused_write = True
                continue
            if soft_match is None:
                soft_match = t
                soft_platform = platform
            if preferred_soft is None and _drive_family(platform) == prefer_family:
                preferred_soft = (t, platform)

    if preferred_exact is not None:
        return DiscoveryResult(
            tool_id=preferred_exact[0].tool_id,
            candidates_considered=candidates,
            platform=preferred_exact[1],
        )
    if preferred_soft is not None:
        return DiscoveryResult(
            tool_id=preferred_soft[0].tool_id,
            reason=(f"matched the workspace-hosting drive family but operation "
                    f"hint {operation!r} not in tool ID"),
            candidates_considered=candidates,
            platform=preferred_soft[1],
        )
    if first_exact is not None:
        return DiscoveryResult(
            tool_id=first_exact[0].tool_id,
            reason=(f"preferred drive platform {prefer_platform!r} exposes no "
                    f"matching tool — matched {first_exact[1]!r} instead; its "
                    "drive may not hold the workspace's files"),
            candidates_considered=candidates,
            platform=first_exact[1],
        )

    if soft_match is not None:
        return DiscoveryResult(
            tool_id=soft_match.tool_id,
            reason=f"matched drive tool but operation hint {operation!r} not in tool ID",
            candidates_considered=candidates,
            platform=soft_platform,
        )

    return DiscoveryResult(
        tool_id=None,
        reason=(
            (f"The connected drive exposes no tool for {operation!r}; the "
             "tools it does expose would change or remove files, so nothing "
             "was matched.")
            if refused_write else
            "No drive/file-storage MCP tool found. Connect Google Drive, "
            "OneDrive, or Microsoft 365 / SharePoint in the Claude app's "
            "Settings → Connectors."
        ),
        candidates_considered=candidates,
    )


# ============================================================================
# Server-id-first resolution (A1 keystone) + fingerprint re-pair (A1b)
# ============================================================================


def discover_for_category(
    category: str,
    operation: str,
    tools: Iterable[ToolDescriptor],
    declared: Optional[dict] = None,
    zapier_ids=None,
    *,
    op_candidates: Optional[list] = None,
) -> DiscoveryResult:
    """Server-id-first resolution — the primary discovery path (A1).

    When a backend is DECLARED for the category (`declared` = the
    `connector_config.declared_backend(category)` row, `{server_id, provider,
    label}`), find the tool ON THAT SERVER whose operation matches. This is
    deterministic and immune to the substring / H-H hazards entirely — the
    Zapier leg is never the declared email backend.

    When NO backend is declared (empty map), returns tool_id=None. For EMAIL the
    reason is the 151i line and nothing guesses a mailbox (cr1#1877 slice 2).
    For every other category the reason names the fallback: the caller falls
    back to the substring `discover_*` helper below, which IS today's behavior
    (R4); chat's helper keeps that source with the ask beside it (decision
    155r). The `zapier_ids` set (from `workspace.connectors._zapier_server_ids`)
    is honored so a pinned Zapier server is excluded even on the fallback path.

    `op_candidates` (MAILSEAM2) lets a SEAM hand in its own operation
    vocabulary instead of having `operation` substring-matched. Two different
    failures make it necessary, and they pull in opposite directions:

      * TOO NARROW. `operation="search"` matches Gmail's `search_threads` and
        Outlook's `outlook_email_search` but NOTHING on Superhuman, whose
        search surface is `query_email_and_calendar`. Declaring Superhuman
        would have refused every mail search — the exact bug the mail seam
        exists to close, one layer down.
      * TOO BROAD. Bare `"send"` is a substring of `undo_send`, so registry
        order alone would decide whether a declared send bound the send tool
        or the undo tool. A send bound by accident is the one failure this
        module must never produce.

    The five `discover_mail_*` seams therefore pass a vocabulary built by
    `_declared_op_candidates`: the DECLARED PROVIDER's own spellings first,
    then the provider-blind list as the floor. Passing only the blind list
    would refuse operations a backend can plainly do (Superhuman's
    `send_draft`, Gmail's `reply`), which is a refusal wearing safety's
    clothes. `operation` still names the refusal, so the reason a caller reads
    is unchanged. Omitted (the default) = today's behavior, and the intent
    route below still owns the compiled search verbs."""
    tools_list = list(tools)
    refused = _refused_result(declared, len(tools_list)) if _is_refused(declared) else None
    if refused is not None:
        return refused
    zap = zapier_servers(tools_list, zapier_ids)
    if declared and declared.get("server_id"):
        sid = declared["server_id"]
        # IDENT1 I-1 (R-RW2-1, the HYBRID). One connector, two registries: the
        # interactive seat names Superhuman by display name, the legacy
        # scheduled sandbox by UUID. A declaration carries every id this
        # workspace has RECORDED for the category (`server_ids`, folded by
        # `connector_config.declared_backend` from the ledger's recorded
        # aliases), and a tool on ANY of them is the declared backend. A row
        # without the key is today's single id.
        sids = [str(x) for x in (declared.get("server_ids") or [sid]) if x]
        if sid not in sids:
            sids.insert(0, sid)
        # MAILSEAM item 1 — an operation is not always a tool NAME. `in_sent`,
        # `unread`, `message_id_lookup` and their siblings are search INTENTS
        # that `connector_adapters/mail.py` compiles into a provider query.
        # Substring-matching one against tool ids resolved to None on EVERY
        # provider, Gmail included (no connector ships a tool called
        # `in_sent`), so the Sent read silently became something the model
        # improvised. An intent resolves through the adapter to the provider's
        # SEARCH tool, which is the thing that can actually run the scope.
        is_intent = category == "email" and _is_mail_search_intent(operation)
        if is_intent:
            ops_to_try = list(_MAIL_SEARCH_KEYWORDS)
        elif op_candidates:
            ops_to_try = list(op_candidates)
        else:
            ops_to_try = [operation]
        # ONE normalization, applied to the operation AND to the tool id, here
        # and in the undeclared mail loop (F-6). It strips `-` as well as `_`,
        # which the pre-MAILSEAM2 spelling of this branch did not: the change
        # is monotone — removing a separator can only let MORE spellings of the
        # same operation match, never fewer — and it is what makes "one list,
        # read by both paths" a fact rather than a coincidence.
        ops_to_try = [_norm_op(o) for o in ops_to_try]
        server_seen = False
        for t in tools_list:
            if _server_id_of(t.tool_id) in sids:
                server_seen = True
                break
        for op_norm in ops_to_try:
            for t in tools_list:
                if _server_id_of(t.tool_id) not in sids:
                    continue
                if _is_zapier(t.tool_id, zap):
                    continue
                # DISC1 site 8 of 8 — operation segment only.
                if op_norm in _norm_op_segment(t.tool_id):
                    return DiscoveryResult(
                        tool_id=t.tool_id,
                        candidates_considered=len(tools_list),
                        platform=declared.get("provider"),
                    )
        if not server_seen:
            # R13 drift: the declared server-id is ABSENT from the fire-time
            # registry (reconnect rotated the UUID, or the connector is off
            # for this session). Distinct from capability-absent — the caller
            # runs detect_backend_drift and follows the R13 split
            # (interactive: confirm a re-pair; silent: skip the leg + flag).
            return DiscoveryResult(
                tool_id=None,
                reason=(
                    f"declared {category} backend (server {sid}, "
                    f"{declared.get('provider')}) is NOT PRESENT in this "
                    "session's tool registry — backend drift (R13); run "
                    "tool_discovery.detect_backend_drift and confirm a "
                    "re-pair interactively, or skip-and-flag on a silent fire."
                ),
                candidates_considered=len(tools_list),
            )
        return DiscoveryResult(
            tool_id=None,
            reason=(
                f"declared {category} backend (server {sid}, "
                f"{declared.get('provider')}) exposes no "
                + (f"search tool to run the {operation!r} scope"
                   if is_intent else f"{operation!r} tool")
                + " — capability absent; degrade per RELIABILITY.md."
            ),
            candidates_considered=len(tools_list),
        )
    # cr1#1877 slice 2 (ruling 151i): mail has no substring fallback any more; with
    # nothing declared the caller says the line that gets one chosen. Chat keeps
    # today's answer: an undeclared chat seat keeps its source (decision 155r).
    if category == "email":
        return DiscoveryResult(
            tool_id=None,
            reason=_mail_ask_line(),
            candidates_considered=len(tools_list),
        )
    return DiscoveryResult(
        tool_id=None,
        reason=(
            f"no declared {category} backend; caller falls back to substring "
            "discovery (empty-map = today's behavior, R4)."
        ),
        candidates_considered=len(tools_list),
    )


def detect_backend_drift(tools: Iterable[ToolDescriptor], declared: Optional[dict],
                         *, min_overlap: int = 2) -> Optional[dict]:
    """R13 drift-detect, code half. Given the fire-time tool list and a
    declared backend row ({server_id, provider, label}), returns None when the
    declared server is present (no drift). When it is ABSENT, groups the
    visible tools by server-id, fingerprints each server, and returns:

      {"declared_server_id", "declared_provider",
       "candidate_server_id": <the ONE server whose fingerprint matches the
                               declared provider, or None>,
       "candidate_provider":  <its matched provider, or None>,
       "candidates": [{"server_id", "provider"}, ...]}

    EXACTLY ONE (IDENT1 I-1, ruling R-RW2-1). `candidates` is EVERY visible
    server whose fingerprint matches the declared provider, and
    `candidate_server_id` is set ONLY when there is exactly one. Several
    mailboxes per customer is the normal case, so "the first server that
    looks like Superhuman" would bind a fire to whichever mailbox the
    registry happened to list first; two candidates is an ambiguity, never a
    pick. The declaration's recorded aliases (`server_ids`) count as the
    declared server: any of them present = no drift.

    The PROSE half decides what to do with it (never this function):
    interactive session → confirm the re-pair with the user, then re-pin via
    connector_config.set_declared_backend + a connector_backend_changed event
    (and a connector_detected event for the new server-id). Silent/scheduled
    session → SKIP that connector's leg this fire + flag for the next
    interactive session (a connector_detected event with
    fingerprint_matched) — never prompt, never ingest through an unconfirmed
    binding."""
    if not declared or not declared.get("server_id"):
        return None
    tools_list = list(tools)
    sid = declared["server_id"]
    sids = [str(x) for x in (declared.get("server_ids") or [sid]) if x]
    if sid not in sids:
        sids.insert(0, sid)
    by_server: dict = {}
    for t in tools_list:
        s = _server_id_of(t.tool_id)
        if s:
            by_server.setdefault(s, []).append(t.tool_id)
    if any(x in by_server for x in sids):
        return None  # declared server (or a recorded alias) present — no drift
    want = (declared.get("provider") or "").lower() or None
    candidates = []
    for s, ids in by_server.items():
        match = repair_backend(ids, min_overlap=min_overlap)
        if match and (want is None or match.lower() == want):
            candidates.append({"server_id": s, "provider": match})
    one = candidates[0] if len(candidates) == 1 else None
    return {
        "declared_server_id": sid,
        "declared_provider": declared.get("provider"),
        "candidate_server_id": one["server_id"] if one else None,
        "candidate_provider": one["provider"] if one else None,
        "candidates": candidates,
    }


def repair_backend(server_tool_ids, min_overlap: int = 2) -> Optional[str]:
    """Fingerprint re-pair (A1b): given the tool-name set of a reconnected
    server whose UUID changed, return the best-matching known provider (or
    None). The caller CONFIRMS with the user before re-pinning — interactive
    only; a silent/scheduled session skips-and-flags (R13). Delegates to the
    capability manifest's fingerprints."""
    try:
        from connector_adapters.capabilities import best_fingerprint_match
    except ImportError:
        from pathlib import Path as _P
        import sys as _sys
        _sys.path.insert(0, str(_P(__file__).resolve().parent))
        from connector_adapters.capabilities import best_fingerprint_match
    return best_fingerprint_match(server_tool_ids, min_overlap=min_overlap)

# ============================================================================
# Docs — the Claude Docs seam (DOCS1 D-2, 2026-09-24)
# ============================================================================
#
# The app's built-in living-doc page ("Claude Docs") is a connector like any
# other: its tools are `mcp__<server>__batch / guide / update / create / read /
# query / delete / export`, and the server segment is a UUID on some accounts
# and a display name on others (the 2026-09-18 account switch changed it on the
# dogfood machine). So a docs tool is never a remembered id. It is DISCOVERED,
# by the capability manifest's `claude_docs` fingerprint, and identity needs
# the two operations no other connector spells: `batch` AND `guide`. A server
# that exposes `read` and `update` but neither of those is not the docs server
# (a drive spells `read_file_content`; a look-alike that spells bare `read` is
# still refused without the pair).
#
# Command Room never CREATES a doc through this seam — the document-routing
# rule (DOCSFENCE1) says a document is produced by the owning skill and lands
# in the folder. The seam's one consumer is `deliverables.export_claude_doc`:
# a doc the composer produced despite the rule is read back through the
# discovered `export` (or `read`) and landed in the folder, with a receipt.

#: The operations the seam will resolve, and nothing else: reading a doc back
#: is the whole job. `batch` (birth), `update`, `delete` are never resolved
#: here — asking for one is refused by name, so a skill cannot reach a
#: doc-writing tool through the seam by accident.
DOCS_READ_OPERATIONS = ("export", "read", "guide")
DOCS_IDENTITY_OPERATIONS = ("batch", "guide")
DOCS_PROVIDER = "claude_docs"


def discover_docs_tool(tools: Iterable[ToolDescriptor], operation: str = "export") -> DiscoveryResult:
    """The Claude Docs tool for ONE read operation, or None with a reason.

    `operation` in `DOCS_READ_OPERATIONS`. The match is the server's identity
    (both `DOCS_IDENTITY_OPERATIONS` present among its operation segments —
    the manifest's `claude_docs` fingerprint, checked here by name so a
    manifest that cannot load still refuses correctly) AND the tool whose
    operation segment IS the operation — never a substring: `read` must not
    bind `read_file_content`. Two docs servers → refused (the seam does not
    guess which account's page a doc lives on).
    """
    op = str(operation or "").strip().lower()
    if op not in DOCS_READ_OPERATIONS:
        return DiscoveryResult(
            tool_id=None,
            reason=(f"{operation!r} is not a read of a doc; the docs seam resolves "
                    f"only {', '.join(DOCS_READ_OPERATIONS)}"),
            candidates_considered=0,
        )
    by_server: dict = {}
    total = 0
    for t in tools:
        tid = getattr(t, "tool_id", t if isinstance(t, str) else "")
        sid = _server_id_of(tid)
        if not sid:
            continue
        total += 1
        by_server.setdefault(sid, []).append(tid)
    docs_servers = []
    for sid, ids in by_server.items():
        ops = {(_op_segment_of(i) or "").lower() for i in ids}
        if all(k in ops for k in DOCS_IDENTITY_OPERATIONS):
            docs_servers.append((sid, ids, ops))
    if not docs_servers:
        return DiscoveryResult(
            tool_id=None,
            reason=("No Claude Docs tools in this chat (no server exposes both "
                    "`batch` and `guide`)."),
            candidates_considered=total,
        )
    if len(docs_servers) > 1:
        return DiscoveryResult(
            tool_id=None,
            reason=(f"{len(docs_servers)} servers look like Claude Docs; the seam "
                    "does not guess which one holds the doc."),
            candidates_considered=total,
        )
    sid, ids, ops = docs_servers[0]
    for tid in ids:
        if (_op_segment_of(tid) or "").lower() == op:
            return DiscoveryResult(tool_id=tid, candidates_considered=total,
                                   platform=DOCS_PROVIDER)
    return DiscoveryResult(
        tool_id=None,
        reason=f"The Claude Docs server exposes no {op!r} operation.",
        candidates_considered=total,
        platform=DOCS_PROVIDER,
    )


__all__ = [
    "ToolDescriptor",
    "DiscoveryResult",
    "discover_for_category",
    "detect_backend_drift",
    "repair_backend",
    "zapier_servers",
    "discover_calendar_tool",
    "discover_zapier_send_tool",
    # v2.14.2+ cross-stack abstractions
    "discover_mail_send_tool",
    "discover_mail_reply_tool",
    "discover_mail_draft_tool",
    "discover_mail_search_tool",
    "discover_mail_thread_fetch_tool",
    # cr1#1877 slice 3 — the meetings job's resolver (the name-matching transcript helpers retired)
    "discover_meeting_notes_tool",
    "meeting_notes_tool",
    "meeting_providers",
    "meeting_provider_words",
    "meetings_row_personal",
    "MEETINGS_PERSONAL_LINE",
    "MEETINGS_REFUSED_LINE",
    "meetings_op",
    "MEETINGS_ASK_LINE",
    "MEETINGS_OPERATIONS",
    "discover_drive_tool",
    # v5.11.1 BUG-8538 — workspace-host preference for multi-drive workspaces
    "infer_workspace_drive_platform",
    # v4.6.0 MC3 — Slack commitment-capture leg
    # DOCS1 (2026-09-24) — the Claude Docs read seam
    "discover_docs_tool",
    "DOCS_READ_OPERATIONS",
    "DOCS_IDENTITY_OPERATIONS",
]


if __name__ == "__main__":
    # Smoke tests
    fake_tools = [
        ToolDescriptor("mcp__zapier__google_calendar_find_events", "Google Calendar: Find Events", "Lists events"),
        ToolDescriptor("mcp__abc123__google_calendar_create_event", "Create Event", "Native Calendar create"),
        ToolDescriptor("mcp__zapier__send_threaded_email_via_gmail", "Send Threaded Email via Gmail", "Reply to Email - Command Room"),
        ToolDescriptor("mcp__abc456__gmail_send_message", "Gmail Send Message", "Native Gmail send"),
        ]

    print("Calendar (find_events):", discover_calendar_tool(fake_tools, "find_events"))
    print("Zapier send (named Zap only):", discover_zapier_send_tool(fake_tools))

    # Negative cases
    only_zap = [
        ToolDescriptor("mcp__zapier__google_calendar_find_events", "Google Calendar: Find Events", "Lists events"),
    ]
    print("\nOnly-Zapier-Calendar case:", discover_calendar_tool(only_zap, "find_events"))
