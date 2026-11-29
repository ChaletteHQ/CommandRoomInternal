#!/usr/bin/env python3
"""
Connector-agnostic config — declared backends + compound account map (Layer A/B).

The single reader (and the workspace-manager-owned setter) for the two new
`entities.json` → `workspace.*` blocks introduced by the connector-agnostic
build:

  - `workspace.connectors`  — the DECLARED backend per category, keyed by
      MCP server-id (Layer A1). Shape:
        {"email": {"server_id": "ec5e0bd5-…", "provider": "superhuman", "label": "Superhuman"},
         "calendar": {"server_id": "f9119bb5-…", "provider": "google_calendar", ...}, …}
      Also holds `workspace.connectors._zapier_server_ids: [ …server ids… ]`
      so the Zapier dispatch leg is pinned by id, not sniffed by name (R12/H-H).

  - `workspace.accounts`  — the compound account × bindings map (Layer B1).
      An array of account records; see shared/ACCOUNT_SCOPE.md §1 for the shape.

Ownership (WORKSPACE_API map): **workspace-manager owns both blocks.**
command-room-onboarding and command-room-update-bridge write ONLY through the
setter functions here (declared delegates), never a direct entities.json write.

FAIL-CLOSED / BACK-COMPAT SEMANTICS (shared/ACCOUNT_SCOPE.md §4c, R4):
  - Empty/absent account map  → everything is IN scope (today's behavior; a
    live client mid-upgrade must not regress).
  - Account map present, address/account_id NOT found  → treated as in-scope
    for the WRITE dial (back-compat; a read whose account can't be resolved
    predates the wall). Fail-closed-on-NEW is enforced at the scan/surfacing
    layer (an unclassified account is not scanned — state machine §7a), not by
    rejecting already-flowing writes here.
  - Account found + `write_to_business` off  → OUT of scope (the wall rejects).

Read-only helpers never raise (a broken/edge workspace degrades to in-scope,
= today's behavior). The setter uses the canonical locked entities.json writer.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_ENTITIES_REL = Path("_hq") / "data" / "entities.json"

# tool_id shape: mcp__<server-id>__<operation>. The server-id segment can
# itself contain single underscores (rare) but never the "__" separator.
_TOOL_ID_RE = re.compile(r"^mcp__(?P<server>.+?)__(?P<op>.+)$")

# A server-id minted by the old connector runtime: eight hex characters, alone
# or heading a hyphenated UUID. Those ids ROTATE on reconnect, which is the
# whole reason a binding has to be re-pinned at all. A display-name server-id
# ("Superhuman_Mail") does not rotate, so a binding pinned to one is stable —
# and a UUID binding left behind beside it is a stale route that outbound
# addressing can still pick up (DISC1).
_UUID_SHAPED_RE = re.compile(r"^[0-9a-f]{8}(-|$)", re.IGNORECASE)

# `binding_verified` — HOW the address-to-connector binding was established.
#   user_asserted      the customer said so, or it was implied by a connector
#                      with no way to name its own account (native Gmail, H-A)
#   connector_asserted the address came back FROM the connector — Superhuman
#                      `list_accounts`, Granola `get_account_info` — so it is
#                      the connector's own answer, not a guess (DISC1, §0.31)
BINDING_USER_ASSERTED = "user_asserted"
BINDING_CONNECTOR_ASSERTED = "connector_asserted"
BINDING_VERIFIED_VALUES = (BINDING_USER_ASSERTED, BINDING_CONNECTOR_ASSERTED)


def is_uuid_shaped_server_id(server_id: Optional[str]) -> bool:
    """True when a server-id has the old rotating UUID shape."""
    return bool(_UUID_SHAPED_RE.match((server_id or "").strip()))

# Role → default two-dial posture when a classified account leaves the dials
# unset. business-* accounts file + surface; personal is walled by default;
# mixed surfaces (liberal) but files only by association (write dial off here —
# the promote-queue turns it on per-sender, ACCOUNT_SCOPE §8); functional roles
# are business-scoped. Unclassified is fail-closed on both.
_ROLE_DEFAULT_DIALS = {
    "business-primary": {"surface": True, "write_to_business": True},
    "business-secondary": {"surface": True, "write_to_business": True},
    "mixed": {"surface": True, "write_to_business": False},
    "personal": {"surface": False, "write_to_business": False},
    "shared-support": {"surface": True, "write_to_business": True},
    "billing": {"surface": True, "write_to_business": True},
    "cold-outreach": {"surface": True, "write_to_business": True},
    "unclassified": {"surface": False, "write_to_business": False},
}


# ---------------------------------------------------------------------------
# Low-level: load + locate the workspace.* block (tolerates both shapes)
# ---------------------------------------------------------------------------

def _entities_path(workspace_root) -> Path:
    return Path(workspace_root) / _ENTITIES_REL


def load_entities(workspace_root) -> Dict[str, Any]:
    """Read entities.json. Returns {} on any failure (never raises)."""
    from entities_io import read_entities_json
    try:
        return read_entities_json(_entities_path(workspace_root))
    except Exception:
        return {}


def workspace_block(workspace_root=None, entities: Optional[dict] = None) -> Dict[str, Any]:
    """Return the `workspace` sub-dict, honoring the nested/flat entities shape.
    Never raises; returns {} when absent."""
    ent = entities if isinstance(entities, dict) else load_entities(workspace_root)
    if not isinstance(ent, dict):
        return {}
    # TZFIX v5.9.4 (same class as tz.py's load_workspace_tz): MERGE the two
    # shapes rather than taking the first TRUTHY block. A workspace can carry
    # both, and an inner block created for one key used to shadow a top-level
    # block that still held `connectors` / `accounts` — silently emptying the
    # declared-backend map instead of falling through to the block that has it.
    # INNER wins on conflict here (the opposite of tz.py, deliberately): the
    # writer for these keys is `_workspace_container` below, which maintains the
    # inner block whenever `entities.entities` exists.
    inner = ent.get("entities") if isinstance(ent.get("entities"), dict) else None
    inner_ws = (inner or {}).get("workspace")
    top_ws = ent.get("workspace")
    return {
        **(top_ws if isinstance(top_ws, dict) else {}),
        **(inner_ws if isinstance(inner_ws, dict) else {}),
    }


# ---------------------------------------------------------------------------
# tool_id / server-id utilities (server-id-first resolution keystone)
# ---------------------------------------------------------------------------

def server_id_of(tool_id: Optional[str]) -> Optional[str]:
    """Extract the MCP server-id from a fully-qualified tool id
    (`mcp__<server>__<op>` → `<server>`). None if unparseable."""
    if not tool_id:
        return None
    m = _TOOL_ID_RE.match(tool_id.strip())
    return m.group("server") if m else None


# ---------------------------------------------------------------------------
# Declared backends (Layer A1)
# ---------------------------------------------------------------------------

def declared_backends(workspace_root=None, entities: Optional[dict] = None) -> Dict[str, Any]:
    """The full `workspace.connectors` map. {} when unset (empty-map = fallback
    to substring discovery, R4)."""
    ws = workspace_block(workspace_root, entities)
    conn = ws.get("connectors")
    return conn if isinstance(conn, dict) else {}


def declared_backend(category: str, workspace_root=None,
                     entities: Optional[dict] = None, *, purpose: str = "read",
                     environ: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    """The routing shim (cr1#1877 slice 0): the row as `_declared_backend_raw`
    reads it, a Refusal (`is_refused`) when its job is set but refused (or the
    book cannot be read), or None when undeclared. A row with no job block is today's row, the same
    object. Walls read `declared_backend_ids` / `connector_ids_raw` instead."""
    row = _declared_backend_raw(category, workspace_root, entities)
    if row is None:
        return _unreadable_refusal(category, workspace_root, entities, purpose)
    refused = _job_verdict(category, row, workspace_root, entities, purpose, environ)
    if refused is not None:
        return refused
    return _strip_job(row)


def _declared_backend_raw(category: str, workspace_root=None,
                          entities: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """The declared backend row for a category ({server_id, provider, label}),
    or None when undeclared (caller falls back to substring discovery).

    IDENT1 I-1 (R-RW2-1; coordinator decision D-3): when a workspace root is
    given, and the ledger has recorded at least one alias for the category,
    the row also carries `server_ids` - the declared id FIRST, then every
    alias (`declared_backend_ids`); with no alias the row is today's. The
    `server_id` key is unchanged for every reader. A
    call with no workspace root cannot read the ledger and answers the
    entities row alone, exactly as before."""
    row = declared_backends(workspace_root, entities).get(category)
    if not (isinstance(row, dict) and row.get("server_id")):
        return None
    if workspace_root is None:
        return row
    aliases = [a for a in recorded_aliases(category, workspace_root)
               if a != row["server_id"]]
    if not aliases:
        # No alias recorded: the row is today's, byte for byte, on every seat
        # (fix pass 1, M-5 - a legacy seat's declared row never moves).
        return row
    out = dict(row)
    out["server_ids"] = [row["server_id"]] + aliases
    return out


#: The two ledger rows the alias fold reads (D-3: a recorded alias is a
#: LEDGER row, never an `entities.json` rewrite from a fire).
CONNECTOR_DETECTED_EVENT = "connector_detected"
CONNECTOR_BACKEND_CHANGED_EVENT = "connector_backend_changed"


def recorded_aliases(category: str, workspace_root) -> List[str]:
    """Every server id a silent fire RECORDED for `category` since the
    category was last re-declared, oldest first.

    THE WALK (2026-09-22, HOLD driver 1). One Superhuman connector, two
    registries: the interactive seat names it `Superhuman_Mail`, the legacy
    scheduled sandbox by a UUID. The declaration could match only one, so the
    fire's mail leg went dark by naming. M ruled the HYBRID (R-RW2-1): a
    silent fire that finds EXACTLY ONE server fingerprinting to the declared
    provider uses it and records the id, so the next fire matches exactly and
    never guesses again. The record is a `connector_detected` row with
    `recorded_alias: true` (appended by the fire through `append_jsonl`);
    this fold reads it back. A later `connector_backend_changed` for the
    category (a deliberate re-declaration) drops every alias recorded before
    it. Read through `events_io`; any failure answers no aliases."""
    if workspace_root is None:
        return []
    try:
        from events_io import iter_events
    except ImportError:
        import sys as _sys
        _sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from events_io import iter_events
        except Exception:  # noqa: BLE001
            return []
    aliases: List[str] = []
    try:
        for ev in iter_events(workspace_root):
            if not isinstance(ev, dict):
                continue
            kind = ev.get("type")
            data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            if data.get("category") != category:
                continue
            if kind == CONNECTOR_BACKEND_CHANGED_EVENT:
                aliases = []
            elif (kind == CONNECTOR_DETECTED_EVENT
                  and data.get("recorded_alias") is True):
                cand = data.get("candidate_server_id")
                if isinstance(cand, str) and cand and cand not in aliases:
                    aliases.append(cand)
    except Exception:  # noqa: BLE001 - a reader never raises
        return []
    return aliases


def declared_backend_ids(category: str, workspace_root=None,
                         entities: Optional[dict] = None) -> List[str]:
    """`[declared server_id] + recorded aliases` for a category, or `[]`
    when the category is undeclared (IDENT1 I-1). RAW (cr1#1877): the walls
    read it, so a refused job never loses its scheduled aliases here."""
    row = _declared_backend_raw(category, workspace_root, entities)
    if not row:
        return []
    return list(row.get("server_ids") or [row["server_id"]])


def zapier_server_ids(workspace_root=None, entities: Optional[dict] = None) -> List[str]:
    """Server-ids pinned as the Zapier dispatch leg (R12/H-H). Pinning by id is
    the ONLY reliable Zapier identification in a UUID-namespaced env — the
    `mcp__zapier_` prefix is absent there and the leg's tool names
    (`gmail_send_email`) otherwise mis-match as native Gmail."""
    ws = workspace_block(workspace_root, entities)
    conn = ws.get("connectors") if isinstance(ws.get("connectors"), dict) else {}
    ids = conn.get("_zapier_server_ids")
    return [s for s in ids if isinstance(s, str)] if isinstance(ids, list) else []


def is_zapier_server(server_id: Optional[str], workspace_root=None,
                    entities: Optional[dict] = None,
                    extra_ids: Optional[List[str]] = None) -> bool:
    """True if `server_id` is the declared Zapier dispatch leg. Combines the
    pinned-by-id list (authoritative) with any caller-supplied extra_ids."""
    if not server_id:
        return False
    pinned = set(zapier_server_ids(workspace_root, entities))
    if extra_ids:
        pinned.update(i for i in extra_ids if isinstance(i, str))
    return server_id in pinned


# ---------------------------------------------------------------------------
# Connector kinds, the five dials and the include/exclude lists (cr1#667)
# ---------------------------------------------------------------------------
#
# Rulings of 2026-11-03 (cr1#609). Beside its server id, provider and label,
# a declared connector row may carry:
#
#   kind      one of the manifest's kinds (`mail`, `calendar`, `chat`,
#             `meetings`, `tasks`, `documents`, `deals`, `contracts`); absent,
#             the category answers (`email` is the `mail` kind)
#   dials     {open_commitments, close_commitments, close_mode,
#              update_people, update_projects}; a dial the row does not set
#             reads as the kind's default from the manifest's `kinds` table
#   include   names at the kind's grain the jobs read (empty = everything)
#   exclude   names at the kind's grain the jobs never read
#   scope     `account` (reachable from a scheduled fire) or `desktop_only`
#             (attached only in the desktop app, unreachable from a fire)
#   role      what the source holds, in the ACCOUNT role vocabulary
#             (`CONNECTOR_ROLES`, cr1#1163 ruling (b)): `personal` means the
#             same as on a mail account (#755's wall): the connector is left
#             out of the onboarding pull and of every Maintenance job's
#             read (`connector_reads`; the meetings window comes back empty). `mixed` and the business roles are read as
#             today. ABSENT means "not asked", and reads as today, so every
#             existing book is unchanged (unlike an unclassified mail
#             account, which fails closed at the account layer).
#
# Absent fields read as the defaults, so every existing book keeps today's
# behaviour exactly and nothing migrates. The one writer is
# `set_connector_settings` below; readers never carry a literal default.

DIAL_NAMES = ("open_commitments", "close_commitments", "close_mode",
              "update_people", "update_projects")
BOOL_DIALS = ("open_commitments", "close_commitments", "update_people",
              "update_projects")
CLOSE_MODES = ("close", "propose")
CONNECTOR_SCOPES = ("account", "desktop_only")
SCOPE_ACCOUNT, SCOPE_DESKTOP_ONLY = CONNECTOR_SCOPES
#: A connector's role: the account roles, minus `unclassified` (a connector
#: nobody asked about carries no role at all). Kept beside the account
#: vocabulary so "personal" means one thing everywhere (cr1#1163).
CONNECTOR_ROLES = ("business-primary", "business-secondary", "mixed",
                   "personal", "shared-support", "billing", "cold-outreach")
ROLE_PERSONAL = "personal"
#: Keys on a declared row that `set_declared_backend` keeps across a re-pin.
CONNECTOR_SETTING_KEYS = ("kind", "dials", "include", "exclude", "scope",
                          "role", "set_by", "set_at", "dials_set")
#: The one key under `workspace.connectors` that is not a connector row.
_ZAPIER_PIN_KEY = "_zapier_server_ids"


def connector_kinds() -> Dict[str, Dict[str, Any]]:
    """The manifest's `kinds` table (`shared/data-schemas/
    connector_capabilities.json`): kind -> {categories, grain, dials}.
    Commentary keys (`$...`) are dropped. {} when the manifest is unreadable:
    then no kind resolves and every settings read answers None, which is the
    fail-closed side (a job that cannot read its dials reads no source)."""
    try:
        from connector_adapters.capabilities import load_manifest
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            from connector_adapters.capabilities import load_manifest
        except Exception:  # noqa: BLE001
            return {}
    try:
        table = load_manifest().get("kinds")
    except Exception:  # noqa: BLE001
        return {}
    if not isinstance(table, dict):
        return {}
    return {k: v for k, v in table.items()
            if isinstance(v, dict) and not str(k).startswith("$")}


def categories_for_kind(kind: Optional[str]) -> List[str]:
    """The `workspace.connectors` keys that read as `kind`, from the manifest.
    [] for an unknown kind."""
    row = connector_kinds().get(str(kind or "").strip().lower())
    cats = (row or {}).get("categories")
    return [c for c in cats if isinstance(c, str)] if isinstance(cats, list) else []


def kind_for_category(category: Optional[str],
                      row: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Which kind a declared category is. An explicit `kind` on the row wins
    (the owner corrected it in words); otherwise the manifest's table maps the
    category (`email` -> `mail`); a category that is itself a kind name is
    that kind. None when nothing answers (never a guess)."""
    kinds = connector_kinds()
    explicit = str((row or {}).get("kind") or "").strip().lower() if isinstance(row, dict) else ""
    if explicit in kinds:
        return explicit
    cat = str(category or "").strip().lower()
    if not cat:
        return None
    for kind, spec in kinds.items():
        cats = spec.get("categories")
        if isinstance(cats, list) and cat in [str(c).lower() for c in cats]:
            return kind
    return cat if cat in kinds else None


def kind_default_dials(kind: Optional[str]) -> Optional[Dict[str, Any]]:
    """A COPY of the kind's default dials from the manifest, or None for an
    unknown kind. A caller may change the copy; the table never moves."""
    row = connector_kinds().get(str(kind or "").strip().lower())
    dials = (row or {}).get("dials")
    if not isinstance(dials, dict):
        return None
    return dict(dials)


def _read_bool_dial(value, default: bool) -> bool:
    if value is None:
        return bool(default)
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("on", "true", "yes", "1")


def _read_list(value) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, str) and str(v).strip()]


def _settings_from_row(category: str, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    kind = kind_for_category(category, row)
    defaults = kind_default_dials(kind)
    if not kind or defaults is None:
        return None
    raw = row.get("dials") if isinstance(row.get("dials"), dict) else {}
    dials: Dict[str, Any] = {}
    for name in BOOL_DIALS:
        dials[name] = _read_bool_dial(raw.get(name), bool(defaults.get(name)))
    mode = str(raw.get("close_mode") or "").strip().lower()
    dials["close_mode"] = mode if mode in CLOSE_MODES else defaults.get("close_mode")
    scope = str(row.get("scope") or "").strip().lower()
    role = str(row.get("role") or "").strip().lower()
    return {
        "category": category,
        "kind": kind,
        "server_id": row.get("server_id"),
        "provider": row.get("provider"),
        "label": row.get("label"),
        "dials": dials,
        "include": _read_list(row.get("include")),
        "exclude": _read_list(row.get("exclude")),
        "scope": scope if scope in CONNECTOR_SCOPES else SCOPE_ACCOUNT,
        "role": role if role in CONNECTOR_ROLES else None,
    }


def connector_settings(category: str, workspace_root=None,
                       entities: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """The effective settings of one declared connector:
    `{category, kind, server_id, provider, label, dials, include, exclude,
    scope, role}`, absent fields read as the kind's defaults. None when the
    category is undeclared (no row, or a row with no server id) or its kind
    cannot be resolved. Never raises."""
    try:
        cat = str(category or "").strip()
        if not cat or cat == _ZAPIER_PIN_KEY:
            return None
        row = declared_backends(workspace_root, entities).get(cat)
        if not (isinstance(row, dict) and row.get("server_id")):
            return None
        return _settings_from_row(cat, row)
    except Exception:  # noqa: BLE001 - a reader never raises
        return None


def declared_connector_settings(workspace_root=None,
                                entities: Optional[dict] = None) -> List[Dict[str, Any]]:
    """The effective settings of EVERY declared connector, in the map's
    order. A row whose kind cannot be resolved is left out."""
    out: List[Dict[str, Any]] = []
    try:
        for cat, row in declared_backends(workspace_root, entities).items():
            if cat == _ZAPIER_PIN_KEY or not (isinstance(row, dict) and row.get("server_id")):
                continue
            rec = _settings_from_row(str(cat), row)
            if rec is not None:
                out.append(rec)
    except Exception:  # noqa: BLE001
        return out
    return out


# ---------------------------------------------------------------------------
# Account map (Layer B1) + scope resolution (Layer B2)
# ---------------------------------------------------------------------------

def _norm_addr(address: Optional[str]) -> str:
    return (address or "").strip().lower()


def derive_account_id(address: Optional[str]) -> str:
    """Deterministic address-keyed account id: acct_<sha1[:12]>. Stable across
    server-id rotation (R3) — the provenance normalizer stamps this so
    historical rows resolve to the right account for scope + reply routing even
    after a reconnect changes the server UUID."""
    return "acct_" + hashlib.sha1(_norm_addr(address).encode("utf-8")).hexdigest()[:12]


def accounts(workspace_root=None, entities: Optional[dict] = None) -> List[Dict[str, Any]]:
    """The `workspace.accounts[]` compound records. [] when the map is empty."""
    ws = workspace_block(workspace_root, entities)
    acc = ws.get("accounts")
    return [a for a in acc if isinstance(a, dict)] if isinstance(acc, list) else []


#: cr1#1139 (ruling A5): the accounts the owner named as acting for them,
#: `[{account_mark, named_at, named_by}]` under `workspace`
#: (`schedule_config.name_acting_account` is the one writer).
ACTING_ACCOUNTS_KEY = "acting_accounts"


def acting_account_marks(workspace_root=None, entities: Optional[dict] = None) -> set:
    """cr1#1139: the account marks named as acting for the owner. Never raises."""
    try:
        rows = workspace_block(workspace_root, entities).get(ACTING_ACCOUNTS_KEY)
    except Exception:  # noqa: BLE001
        return set()
    return {str(r.get("account_mark")).strip() for r in (rows or [])
            if isinstance(r, dict) and r.get("account_mark")}


def account_map_populated(workspace_root=None, entities: Optional[dict] = None) -> bool:
    """True iff the workspace has classified at least one account, OR has an
    account acting for its owner (cr1#1139 D2 (a): then the wall is on even
    with nothing classified, so an undeclared mailbox cannot write). When
    False, every account is in-scope (R4 — the wall is a no-op)."""
    ent = entities if isinstance(entities, dict) else load_entities(workspace_root)
    return len(accounts(entities=ent)) > 0 or bool(acting_account_marks(entities=ent))


def account_for_address(address: Optional[str], workspace_root=None,
                       entities: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    a = _norm_addr(address)
    if not a:
        return None
    for rec in accounts(workspace_root, entities):
        if _norm_addr(rec.get("address")) == a:
            return rec
    return None


def account_for_id(account_id: Optional[str], workspace_root=None,
                  entities: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    if not account_id:
        return None
    for rec in accounts(workspace_root, entities):
        if rec.get("account_id") == account_id:
            return rec
        # A record may omit an explicit account_id; derive from its address.
        if derive_account_id(rec.get("address")) == account_id:
            return rec
    return None


def _resolve_record(address, account_id, workspace_root, entities):
    if account_id:
        rec = account_for_id(account_id, workspace_root, entities)
        if rec:
            return rec
    if address:
        return account_for_address(address, workspace_root, entities)
    return None


def _dials_for(rec: Dict[str, Any]) -> Dict[str, bool]:
    """Normalize a record's two dials to booleans, falling back to the role
    default when a dial is unset."""
    role = (rec.get("role") or "unclassified")
    defaults = _ROLE_DEFAULT_DIALS.get(role, _ROLE_DEFAULT_DIALS["unclassified"])
    scope = rec.get("scope") if isinstance(rec.get("scope"), dict) else {}

    def _b(key: str) -> bool:
        v = scope.get(key)
        if v is None:
            return defaults[key]
        if isinstance(v, bool):
            return v
        return str(v).strip().lower() in ("on", "true", "yes", "1")

    return {"surface": _b("surface"), "write_to_business": _b("write_to_business")}


def account_scope(address: Optional[str] = None, account_id: Optional[str] = None,
                 workspace_root=None, entities: Optional[dict] = None,
                 mailbox: bool = False) -> Dict[str, bool]:
    """The effective {surface, write_to_business} dials for an account.

    Empty map  → both on (R4 back-compat). Account not found in a populated map
    → both on for BACK-COMPAT on the write dial (already-flowing provenance);
    an explicitly `unclassified` record → both off (fail-closed). A found +
    classified record → its dials (role default when a dial is unset)."""
    ent = entities if isinstance(entities, dict) else load_entities(workspace_root)
    if not account_map_populated(entities=ent):
        return {"surface": True, "write_to_business": True}
    rec = _resolve_record(address, account_id, None, ent)
    if rec is None:
        if mailbox and acting_account_marks(entities=ent):
            # cr1#1139 (ruling A5, D2 (a)): two accounts use this folder, so
            # a mailbox whose role is not declared may be the second
            # account's own, personal mail. It writes nothing to the book
            # until its role is set; it may still be shown. Only when the
            # lookup is BY THE MAILBOX (`mailbox`): a sender's address that
            # resolved to no account is not a mailbox, and stays in scope.
            return {"surface": True, "write_to_business": False}
        # Unknown account in a populated map — do NOT reject already-flowing
        # writes (ACCOUNT_SCOPE §4c). Surfacing/scan layer gates new accounts.
        return {"surface": True, "write_to_business": True}
    return _dials_for(rec)


def is_in_write_scope(address: Optional[str] = None, account_id: Optional[str] = None,
                     workspace_root=None, entities: Optional[dict] = None,
                     mailbox: bool = False) -> bool:
    """THE writer-wall predicate. True = this account's items may be filed into
    the business substrate. Fail-closed only when an account is FOUND and
    explicitly out of write scope (ACCOUNT_SCOPE §4), or (cr1#1139 D2 (a))
    when `mailbox` names the mailbox the item was read from and the folder
    has an account acting for its owner and that mailbox's role is not declared."""
    return account_scope(address, account_id, workspace_root, entities,
                         mailbox=mailbox)["write_to_business"]


def is_surfaceable(address: Optional[str] = None, account_id: Optional[str] = None,
                  workspace_root=None, entities: Optional[dict] = None) -> bool:
    """True = this account's items may appear in single-user ephemeral surfaces
    (brief/reminders/triage). Independent of the write dial (R9)."""
    return account_scope(address, account_id, workspace_root, entities)["surface"]


def sender_scope_override(account: Optional[Dict[str, Any]],
                          sender_address: Optional[str]) -> Optional[Dict[str, bool]]:
    """Per-sender scope override on an account record (ACCOUNT_SCOPE §1
    `overrides.senders`, populated by the promote/demote queue R8 and the
    email_exclusion_rules migration). Returns {surface, write_to_business}
    with ONLY the explicitly-set dials as booleans, or None when the sender
    has no override. Never raises."""
    try:
        if not isinstance(account, dict):
            return None
        s = _norm_addr(sender_address)
        if not s:
            return None
        ov = account.get("overrides")
        senders = ov.get("senders") if isinstance(ov, dict) else None
        if not isinstance(senders, dict):
            return None
        rec = None
        for k, v in senders.items():
            if _norm_addr(k) == s and isinstance(v, dict):
                rec = v
                break
        if rec is None:
            return None
        out: Dict[str, bool] = {}
        for key in ("surface", "write_to_business"):
            v = rec.get(key)
            if v is None:
                continue
            out[key] = v if isinstance(v, bool) else (
                str(v).strip().lower() in ("on", "true", "yes", "1"))
        return out or None
    except Exception:
        return None


def set_sender_scope_override(workspace_root, account_address: str, sender: str, *,
                              surface: Optional[bool] = None,
                              write_to_business: Optional[bool] = None,
                              reason: Optional[str] = None,
                              holder: str = "workspace-manager") -> Dict[str, Any]:
    """Write a per-sender scope override onto an account record (delegated
    setter — same single-writer discipline as set_account_classification).
    Used by: the promote-queue confirm/demote handlers (R8) and the
    email_exclusion_rules migration (structured replacement for the prose
    rules). Additive: merges dials into an existing override. Returns the
    sender's override dict."""
    ent = _readable_book(workspace_root)
    if ent is None:
        raise NoWorkspaceToWriteInto()
    ws = key_home(ent, "accounts")  # cr1#1898: where the reader sees accounts
    acc = ws.get("accounts")
    if not isinstance(acc, list):
        acc = []
        ws["accounts"] = acc
    a = _norm_addr(account_address)
    rec = None
    for r in acc:
        if isinstance(r, dict) and _norm_addr(r.get("address")) == a:
            rec = r
            break
    if rec is None:
        rec = {"address": account_address, "account_id": derive_account_id(account_address),
               "scope": {}}
        acc.append(rec)
    ov = rec.get("overrides")
    if not isinstance(ov, dict):
        ov = {}
        rec["overrides"] = ov
    senders = ov.get("senders")
    if not isinstance(senders, dict):
        senders = {}
        ov["senders"] = senders
    key = _norm_addr(sender)
    entry = senders.get(key)
    if not isinstance(entry, dict):
        entry = {}
        senders[key] = entry
    if surface is not None:
        entry["surface"] = "on" if surface else "off"
    if write_to_business is not None:
        entry["write_to_business"] = "on" if write_to_business else "off"
    if reason is not None:
        entry["reason"] = reason
    _write_entities(workspace_root, ent, holder)
    return entry


def binding_for_address(address: Optional[str], workspace_root=None,
                       entities: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """The first connector binding on an account (server_id/provider/verified).
    Outbound routing keys on the binding, not the account (B1)."""
    rec = account_for_address(address, workspace_root, entities)
    if not rec:
        return None
    binds = rec.get("bindings")
    if isinstance(binds, list):
        for b in binds:
            if isinstance(b, dict) and b.get("server_id"):
                return b
    return None


# ---------------------------------------------------------------------------
# Setter (workspace-manager-owned; onboarding/update-bridge call as delegates)
# ---------------------------------------------------------------------------

def _load_full(workspace_root) -> Dict[str, Any]:
    try:
        return json.loads(_entities_path(workspace_root).read_text(encoding="utf-8"))
    except Exception:
        return {}


def _workspace_container(ent: Dict[str, Any]) -> Dict[str, Any]:
    """Return the dict that DOES / should hold `workspace`, honoring nested vs
    flat. Creates the `workspace` sub-dict in place, returns it."""
    inner = ent.get("entities") if isinstance(ent.get("entities"), dict) else None
    container = inner if inner is not None else ent
    ws = container.get("workspace")
    if not isinstance(ws, dict):
        ws = {}
        container["workspace"] = ws
    return ws


def key_home(ent: Dict[str, Any], key: str) -> Dict[str, Any]:
    """The workspace block a write of `workspace.<key>` must land in (cr1#1898).

    `workspace_block` merges the top-level `workspace` and `entities.workspace`
    shallowly, the inner one winning. A "split" book holds both, with `key`
    only at the top level; `_workspace_container` always answers the inner
    block, so the first write there creates an inner `key` that hides the
    top-level one from every merged reader. The write goes where the reader
    looks instead: the inner block when it holds `key`, else the top-level
    block when it does. A book that holds `key` nowhere gets it in an
    existing block, the inner one first, and only a book with no block at
    all has one created, by `_workspace_container` as before. An inner key
    counts as held whatever its value (155w S1): an inner `null` still
    shadows the top-level block for the reader, so the write replaces it
    there rather than landing where nobody reads. Shared with the writers
    outside this module (cr1#1903)."""
    held = held_home(ent, key)
    if held is not None:
        return held
    inner = ent.get("entities") if isinstance(ent.get("entities"), dict) else None
    if inner is not None and not isinstance(inner.get("workspace"), dict) \
            and isinstance(ent.get("workspace"), dict):
        return ent["workspace"]
    return _workspace_container(ent)


def held_home(ent: Dict[str, Any], key: str) -> Optional[Dict[str, Any]]:
    """The workspace block whose `workspace.<key>` the merged reader answers
    (the inner block first), or None when neither block holds it. An inner
    key counts whatever its value, as `workspace_block`'s merge lets it win
    (155w S1); a top-level one only as a dict or a list. Creates nothing
    (cr1#1898)."""
    inner = ent.get("entities") if isinstance(ent.get("entities"), dict) else None
    in_ws = inner.get("workspace") if isinstance(inner, dict) else None
    top_ws = ent.get("workspace") if inner is not None else None
    if inner is None:
        in_ws, top_ws = ent.get("workspace"), None
    if isinstance(in_ws, dict) and key in in_ws:
        return in_ws
    if isinstance(top_ws, dict) and isinstance(top_ws.get(key), (dict, list)):
        return top_ws
    return None


#: cr1#1903: the workspace keys whose readers let the TOP-level block win
#: (`tz.py`, `clock_policy`, `workspace_access`: the opposite of
#: `workspace_block`). A write of one goes to the top block when one exists.
#: No shipped caller writes `user_timezone` through `set_workspace_settings`
#: today ("set my timezone" is workspace-manager prose, which also sets
#: `schedule_timezone`; that key is not top-wins, so through `setting_home` the
#: two could land in different blocks of a split book).
TOP_WINS_KEYS = frozenset({"user_timezone"})


def _two_blocks(ent: Dict[str, Any]):
    """(inner workspace block, top-level workspace block), each a dict or
    None. A flat book has only the first."""
    inner = ent.get("entities") if isinstance(ent.get("entities"), dict) else None
    if inner is None:
        ws = ent.get("workspace")
        return (ws if isinstance(ws, dict) else None), None
    in_ws, top_ws = inner.get("workspace"), ent.get("workspace")
    return (in_ws if isinstance(in_ws, dict) else None,
            top_ws if isinstance(top_ws, dict) else None)


def setting_home(ent: Dict[str, Any], key: str) -> Dict[str, Any]:
    """The workspace block a write of a plain setting `workspace.<key>` must
    land in (cr1#1903): beside the value it replaces. Like `key_home`, but a
    key held at the top level counts whatever its type (a time, a number, a
    flag), so a split book's top-level value is replaced in place rather than
    shadowed by a new inner one. A `TOP_WINS_KEYS` key is written to the
    top-level block whenever a nested book has one, because that is the block
    its readers let win. A key held nowhere falls to `key_home`."""
    in_ws, top_ws = _two_blocks(ent)
    if key in TOP_WINS_KEYS:
        return top_ws if top_ws is not None else _workspace_container(ent)
    if in_ws is not None and key in in_ws:
        return in_ws
    if top_ws is not None and key in top_ws:
        return top_ws
    return key_home(ent, key)


def setting_seen(ent: Dict[str, Any], key: str) -> Any:
    """The value of `workspace.<key>` as its reader sees it (cr1#1903): the
    inner block's first, or the top-level one's first for a `TOP_WINS_KEYS`
    key. None when neither block holds it. This is the "old" a setter
    reports."""
    in_ws, top_ws = _two_blocks(ent)
    order = (top_ws, in_ws) if key in TOP_WINS_KEYS else (in_ws, top_ws)
    for block in order:
        if block is not None and key in block:
            return block[key]
    return None


def _connectors_home(ent: Dict[str, Any]) -> Dict[str, Any]:
    """The block whose `connectors` the merged reader sees (cr1#1898; the same
    name and behaviour as cr1#1877 slice 3a's helper; the second to land drops
    one definition)."""
    return key_home(ent, "connectors")


#: cr1#1898: the plain sentence a door says when a writer finds no book to
#: write into. Names no file and no path.
NO_WORKSPACE_LINE = ("Nothing was saved: this folder's Command Room record is missing "
                     "or could not be read.")


#: cr1#1877 slice 2, decision 158bt: the same fact said where nothing was
#: being saved. A line that would tell the owner how to choose a connector
#: says this instead on a folder with no book (`no_book`), because the writer
#: that choice reaches refuses it (`NoWorkspaceToWriteInto`).
NO_BOOK_LINE = "This folder's Command Room record is missing or could not be read."


def no_book(workspace_root) -> bool:
    """True when the folder has no book a writer would write into: the record
    is missing, unreadable, not a dict or empty (`_readable_book`, cr1#1898's
    definition, one home). Never raises."""
    if workspace_root is None:
        return False
    try:
        return _readable_book(workspace_root) is None
    except Exception:  # noqa: BLE001
        return False


class NoWorkspaceToWriteInto(ValueError):
    """cr1#1898: the record is missing, unreadable, not a dict or empty, so a
    writer refuses rather than mint a fresh book over it. Carries
    `cr_refusal_reason` and `line`, so the access layer's `run_writer` answers
    `ok:false` with the plain sentence instead of a traceback."""

    cr_refusal_reason = "no_workspace_to_write_into"
    line = NO_WORKSPACE_LINE

    def __init__(self) -> None:
        super().__init__("no workspace to write into")


def _readable_book(workspace_root) -> Optional[Dict[str, Any]]:
    """The parsed record, or None when it is missing, unreadable (a UTF-8
    byte-order mark included: the readers cannot parse it either), not a
    dict, or empty (cr1#1898). A parsed book with no workspace block is a
    book (155w M1): a fresh onboarding copies the seed, which has none, and
    its first declaration creates one as before."""
    # 155w N3: the readers' own parse, which waits out a half-written file
    # (a sync client mid-replace) before it gives up, so a write racing one
    # is not refused for a moment's torn read.
    from entities_io import read_entities_json
    p = _entities_path(workspace_root)
    try:
        if not p.is_file():
            return None
        ent = read_entities_json(p)
    except Exception:  # noqa: BLE001 - unreadable is no book
        return None
    if not isinstance(ent, dict) or not ent:
        return None
    return ent


def _write_entities(workspace_root, ent: Dict[str, Any], holder: str) -> None:
    # Bump the top-level version (concurrency guard — WORKSPACE_API write protocol).
    try:
        ent["version"] = int(ent.get("version", 0)) + 1
    except Exception:
        ent["version"] = 1
    try:
        from atomic_write import atomic_write_json_locked
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from atomic_write import atomic_write_json_locked
    atomic_write_json_locked(_entities_path(workspace_root), ent, holder=holder)


def retire_uuid_bindings(ws: Dict[str, Any], new_server_id: str,
                         provider: Optional[str] = None,
                         *, prior_server_id: Optional[str] = None,
                         binding_verified: Optional[str] = None) -> List[str]:
    """Move every account binding that still points at a ROTATING server-id
    onto `new_server_id`, in place. Returns the retired ids.

    Called from the re-pin path below, and only when the new id is NOT
    UUID-shaped. `set_account_classification` merges bindings BY server-id, so
    without this a re-pin leaves the old UUID binding sitting beside the new
    one — and `binding_for_address` hands out the FIRST binding it finds, so
    outbound mail could still be addressed through a connection that no longer
    exists. A binding is only moved when it is for the same provider (or was
    the exact id being re-pinned): one account can be bound to two different
    connectors on purpose.

    Mutates `ws` in place; the caller writes."""
    retired: List[str] = []
    accts = ws.get("accounts")
    if not isinstance(accts, list):
        return retired
    want = (provider or "").strip().lower() or None
    for rec in accts:
        if not isinstance(rec, dict):
            continue
        binds = rec.get("bindings")
        if not isinstance(binds, list):
            continue
        kept: List[Any] = []
        for b in binds:
            if not isinstance(b, dict):
                kept.append(b)
                continue
            sid = b.get("server_id")
            if not isinstance(sid, str) or sid == new_server_id:
                kept.append(b)
                continue
            if not is_uuid_shaped_server_id(sid):
                kept.append(b)
                continue
            same_provider = want is not None and (
                str(b.get("provider") or "").strip().lower() == want
                or str(b.get("capabilities_ref") or "").strip().lower() == want)
            if not (same_provider or (prior_server_id and sid == prior_server_id)):
                kept.append(b)
                continue
            moved = dict(b)
            moved["server_id"] = new_server_id
            moved["retired_server_id"] = sid
            if binding_verified:
                moved["binding_verified"] = binding_verified
            retired.append(sid)
            existing = next((k for k in kept
                             if isinstance(k, dict) and k.get("server_id") == new_server_id),
                            None)
            if existing is not None:
                # Already re-pinned by an earlier pass — merge rather than
                # leave two rows for one connector.
                existing.update({k: v for k, v in moved.items() if v is not None})
            else:
                kept.append(moved)
        rec["bindings"] = kept
    return retired


def set_declared_backend(workspace_root, category: str, server_id: str,
                        provider: Optional[str] = None, label: Optional[str] = None,
                        *, is_zapier: bool = False,
                        binding_verified: Optional[str] = None,
                        holder: str = "workspace-manager") -> Dict[str, Any]:
    """Declare (or re-declare) the backend for a category. Workspace-manager
    owned; the runtime verb `set my email backend to [connector]` and
    update-bridge's migration both route here. Returns the new connectors block.

    `is_zapier=True` pins the server-id into `_zapier_server_ids` (R12) instead
    of a category row — the Zapier dispatch leg is never a category backend.

    RE-PIN (DISC1): when the new server-id is not UUID-shaped — a display-name
    id, which does not rotate — every account binding still pointing at a
    rotating id for that provider is moved onto it and the old id recorded as
    `retired_server_id`. `binding_verified` (`connector_asserted` when the
    address came back from the connector itself) is stamped on the moved
    bindings when given. An unknown `binding_verified` value is refused rather
    than written: a routing field nobody can read is worse than an absent
    one.

    cr1#1898: the row lands in the block whose `connectors` the merged reader
    sees (`_connectors_home`), so a split book keeps every connector it had.
    A record that is missing, unreadable, not a dict or empty is refused
    with `NoWorkspaceToWriteInto` and its bytes are left as they were:
    nothing is minted over it. A parsed book with no workspace block gets
    one, as before (155w M1)."""
    if binding_verified is not None and binding_verified not in BINDING_VERIFIED_VALUES:
        raise ValueError(
            f"binding_verified must be one of {BINDING_VERIFIED_VALUES}, "
            f"got {binding_verified!r}")
    ent = _readable_book(workspace_root)
    if ent is None:
        raise NoWorkspaceToWriteInto()
    ws = _connectors_home(ent)
    conn = ws.get("connectors")
    if not isinstance(conn, dict):
        conn = {}
        ws["connectors"] = conn
    if is_zapier:
        ids = conn.get("_zapier_server_ids")
        if not isinstance(ids, list):
            ids = []
            conn["_zapier_server_ids"] = ids
        if server_id not in ids:
            ids.append(server_id)
    else:
        prior = conn.get(category)
        prior_sid = prior.get("server_id") if isinstance(prior, dict) else None
        reset_job = None
        row = {"server_id": server_id, "provider": provider, "label": label}
        if isinstance(prior, dict):
            # cr1#667: a re-pin moves the server id and keeps the owner's
            # kind, dials, lists and scope. A legacy row carries none of
            # these, so its re-pin is byte for byte today's.
            for key in CONNECTOR_SETTING_KEYS:
                if key in prior:
                    row[key] = prior[key]
            # cr1#1877: the job block stays with its row. A new server id puts
            # it back to draft with its test cleared; its origin is kept, so a
            # confirmed job moved by an old writer must be confirmed again and
            # never regains the migrated drafts' exemption (151a).
            if isinstance(prior.get(JOB_KEY), dict):
                job = dict(prior[JOB_KEY])
                if prior_sid != server_id:
                    job["state"] = "draft"
                    job.pop("test", None)
                    job["rev"] = int(job.get("rev") or 0) + 1
                    reset_job = job
                row[JOB_KEY] = job
        conn[category] = row
        # cr1#1898: the bindings moved are the ones the reader sees, which
        # may sit in the other block from the connectors.
        acc_ws = held_home(ent, "accounts")
        if acc_ws is not None and not is_uuid_shaped_server_id(server_id):
            retire_uuid_bindings(acc_ws, server_id, provider,
                                 prior_server_id=prior_sid,
                                 binding_verified=binding_verified)
    _write_entities(workspace_root, ent, holder)
    if not is_zapier and reset_job is not None:
        _job_event(workspace_root, JOB_SET_EVENT, category, reset_job, "server_changed")
    return conn


def _list_key(name: str) -> str:
    """One spelling for matching list entries: stripped, a leading `#`
    dropped, lower-cased (the same key `connector_reads.allowed` uses)."""
    return str(name or "").strip().lstrip("#").strip().lower()


def _normalize_list(name: str, value) -> List[str]:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list of names, got {type(value).__name__}")
    out: List[str] = []
    seen = set()
    for v in value:
        if not isinstance(v, str):
            raise ValueError(f"{name} entries must be strings, got {v!r}")
        text = v.strip()
        key = _list_key(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _merge_list(current: List[str], add: Optional[List[str]],
                remove: Optional[List[str]]) -> List[str]:
    """The merge form: `add` extends the list (order kept, no duplicate by
    key), `remove` drops every entry with a matching key."""
    out = list(current)
    keys = {_list_key(x) for x in out}
    for text in add or []:
        if _list_key(text) not in keys:
            out.append(text)
            keys.add(_list_key(text))
    drop = {_list_key(x) for x in (remove or [])}
    return [x for x in out if _list_key(x) not in drop]


def set_connector_settings(workspace_root, category: str, *,
                           kind: Optional[str] = None,
                           dials: Optional[Dict[str, Any]] = None,
                           include: Optional[List[str]] = None,
                           exclude: Optional[List[str]] = None,
                           scope: Optional[str] = None,
                           role: Optional[str] = None,
                           add_include: Optional[List[str]] = None,
                           remove_include: Optional[List[str]] = None,
                           add_exclude: Optional[List[str]] = None,
                           remove_exclude: Optional[List[str]] = None,
                           holder: str = "workspace-manager") -> Dict[str, Any]:
    """THE one writer for a declared connector's kind, dials, lists and scope
    (cr1#667). Workspace-manager owned; set-up (command-room-onboarding)
    and the one-sentence change in chat both route here, through the same
    locked entities writer `set_declared_backend` uses. Additive: only the
    arguments given are written, the rest of the row stays; the dials given
    merge into the dials already set.

    Two forms for each list. `include=` / `exclude=` replace the whole list.
    `add_include=` / `remove_include=` / `add_exclude=` / `remove_exclude=`
    merge into the list already there ("also exclude the marketing board"
    extends it; "read the ops board again" drops one entry), matched by the
    same key the reader matches on (case and a leading `#` ignored). The
    whole-list form and the merge form on the same list in one call are
    refused: a replacement and an addition do not compose.

    Refuses, with nothing written: an undeclared category (declare the
    backend first); a kind outside the manifest's vocabulary; a dial name
    outside the five; a non-boolean value on a boolean dial; a `close_mode`
    outside `close` / `propose`; a scope outside `account` / `desktop_only`;
    a role outside `CONNECTOR_ROLES` (the account roles; `none` clears it);
    a list that is not a list of strings. A refused setting is worse than an
    absent one: a job would read a value nothing defines.

    Returns the EFFECTIVE settings record (`connector_settings`), with
    `set_by` and `set_at` beside it."""
    cat = str(category or "").strip()
    kinds = connector_kinds()
    if kind is not None:
        kind = str(kind).strip().lower()
        if kind not in kinds:
            raise ValueError(f"kind must be one of {sorted(kinds)}, got {kind!r}")
    clean_dials: Dict[str, Any] = {}
    if dials is not None:
        if not isinstance(dials, dict):
            raise ValueError(f"dials must be a dict, got {type(dials).__name__}")
        for name, value in dials.items():
            if name not in DIAL_NAMES:
                raise ValueError(f"unknown dial {name!r}; the dials are {DIAL_NAMES}")
            if name == "close_mode":
                mode = str(value).strip().lower() if isinstance(value, str) else None
                if mode not in CLOSE_MODES:
                    raise ValueError(f"close_mode must be one of {CLOSE_MODES}, got {value!r}")
                clean_dials[name] = mode
            else:
                if not isinstance(value, bool):
                    raise ValueError(f"dial {name!r} must be a boolean, got {value!r}")
                clean_dials[name] = value
    clean_include = _normalize_list("include", include) if include is not None else None
    clean_exclude = _normalize_list("exclude", exclude) if exclude is not None else None
    merges = {
        "add_include": _normalize_list("add_include", add_include) if add_include is not None else None,
        "remove_include": _normalize_list("remove_include", remove_include) if remove_include is not None else None,
        "add_exclude": _normalize_list("add_exclude", add_exclude) if add_exclude is not None else None,
        "remove_exclude": _normalize_list("remove_exclude", remove_exclude) if remove_exclude is not None else None,
    }
    if clean_include is not None and (merges["add_include"] is not None
                                      or merges["remove_include"] is not None):
        raise ValueError("include= replaces the whole list; it cannot be combined "
                         "with add_include= / remove_include= in one call")
    if clean_exclude is not None and (merges["add_exclude"] is not None
                                      or merges["remove_exclude"] is not None):
        raise ValueError("exclude= replaces the whole list; it cannot be combined "
                         "with add_exclude= / remove_exclude= in one call")
    if scope is not None:
        scope = str(scope).strip().lower()
        if scope not in CONNECTOR_SCOPES:
            raise ValueError(f"scope must be one of {CONNECTOR_SCOPES}, got {scope!r}")
    if role is not None:
        role = str(role).strip().lower()
        if role not in CONNECTOR_ROLES + ("none",):
            raise ValueError(f"role must be one of {CONNECTOR_ROLES} (or none), "
                             f"got {role!r}")
    ent = _load_full(workspace_root)
    ws = _connectors_home(ent)  # cr1#1898: where the reader sees connectors
    conn = ws.get("connectors")
    row = conn.get(cat) if isinstance(conn, dict) else None
    if not cat or cat == _ZAPIER_PIN_KEY or not (isinstance(row, dict) and row.get("server_id")):
        raise ValueError(f"no declared connector for category {cat!r}; declare "
                         "its backend first (set_declared_backend)")
    resolved = kind_for_category(cat, row if kind is None else {"kind": kind})
    if resolved is None:
        raise ValueError(f"category {cat!r} resolves to no kind; pass kind=")
    # The record carries its kind and all five dials once the owner has set
    # anything on it (acceptance 1): a dial holds, so a later change to the
    # manifest's defaults never moves a connector the owner already set up.
    # Only a row nobody set reads the live defaults.
    row["kind"] = resolved
    effective = (_settings_from_row(cat, row) or {}).get("dials") or {}
    effective.update(clean_dials)
    row["dials"] = effective
    if clean_dials:
        # cr1#1235: which dials the owner actually named. `dials` holds all
        # five once anything is set, so it cannot say which were chosen.
        row["dials_set"] = sorted(set(row.get("dials_set") or []) | set(clean_dials))
    if clean_include is not None:
        row["include"] = clean_include
    elif merges["add_include"] is not None or merges["remove_include"] is not None:
        row["include"] = _merge_list(_read_list(row.get("include")),
                                     merges["add_include"], merges["remove_include"])
    if clean_exclude is not None:
        row["exclude"] = clean_exclude
    elif merges["add_exclude"] is not None or merges["remove_exclude"] is not None:
        row["exclude"] = _merge_list(_read_list(row.get("exclude")),
                                     merges["add_exclude"], merges["remove_exclude"])
    if scope is not None:
        row["scope"] = scope
    if role == "none":
        row.pop("role", None)
    elif role is not None:
        row["role"] = role
    import datetime as _dt
    row["set_by"] = holder
    row["set_at"] = _dt.datetime.now(_dt.timezone.utc).isoformat()
    _write_entities(workspace_root, ent, holder)
    out = _settings_from_row(cat, row) or {}
    out["set_by"] = row["set_by"]
    out["set_at"] = row["set_at"]
    return out


def set_account_classification(workspace_root, address: str, *, role: Optional[str] = None,
                              surface: Optional[bool] = None,
                              write_to_business: Optional[bool] = None,
                              what_lives_here: Optional[str] = None,
                              binding: Optional[Dict[str, Any]] = None,
                              holder: str = "workspace-manager") -> Dict[str, Any]:
    """Classify (or reclassify) an account. Workspace-manager owned; the
    onboarding account-enumeration gate and the runtime verbs
    (`[address] is my personal account`, `mark [account] out of scope`) route
    here. Additive: an existing record is updated in place; a new one is
    appended with a derived stable account_id (R3). Returns the record.

    Dial changes are recorded but the account-lifecycle EVENT
    (account_classified / account_role_changed / account_scope_masked) is
    emitted by the CALLING skill through event_gate.append_event — this setter
    owns only the entities.json block (single-writer discipline; the skill owns
    its own event stream + any tombstone emission on a business→personal flip)."""
    ent = _readable_book(workspace_root)
    if ent is None:
        raise NoWorkspaceToWriteInto()
    ws = key_home(ent, "accounts")  # cr1#1898: where the reader sees accounts
    acc = ws.get("accounts")
    if not isinstance(acc, list):
        acc = []
        ws["accounts"] = acc

    a = _norm_addr(address)
    rec = None
    for r in acc:
        if isinstance(r, dict) and _norm_addr(r.get("address")) == a:
            rec = r
            break
    if rec is None:
        rec = {"address": address, "account_id": derive_account_id(address),
               "scope": {}}
        acc.append(rec)
    rec.setdefault("account_id", derive_account_id(address))
    if role is not None:
        rec["role"] = role
    if what_lives_here is not None:
        rec["what_lives_here"] = what_lives_here
    scope = rec.get("scope") if isinstance(rec.get("scope"), dict) else {}
    if surface is not None:
        scope["surface"] = "on" if surface else "off"
    if write_to_business is not None:
        scope["write_to_business"] = "on" if write_to_business else "off"
    rec["scope"] = scope
    if binding is not None:
        binds = rec.get("bindings")
        if not isinstance(binds, list):
            binds = []
            rec["bindings"] = binds
        sid = binding.get("server_id")
        existing = next((b for b in binds if isinstance(b, dict) and b.get("server_id") == sid), None)
        if existing:
            existing.update(binding)
        else:
            binds.append(binding)

    _write_entities(workspace_root, ent, holder)
    return rec


# ---------------------------------------------------------------------------
# The accounts SURFACE (FIX3 F3-3)
# ---------------------------------------------------------------------------
#: The two clauses the reply has always written, moved out of the skill's prose
#: and into the composer that renders them, so one sentence has one home.
SURFACE_CLAUSE_ON = "I'll show it in your brief"
SURFACE_CLAUSE_OFF = "I'll keep it out of your brief"
WRITE_CLAUSE_ON = "I'll file it into your records"
WRITE_CLAUSE_OFF = "I'll never file it"

#: Plain-English names for the roles. A role name is this product's word for a
#: shape, not the reader's; the answer says what it MEANS.
_ROLE_IN_ENGLISH = {
    "business-primary": "your main work address",
    "business-secondary": "a second work address",
    "mixed": "work and personal mixed together",
    "personal": "personal",
    "shared-support": "a shared support address",
    "billing": "a billing address",
    "cold-outreach": "an outreach address",
    "unclassified": "not classified yet",
}


#: An address-shaped token on a composed line. Deliberately loose on the
#: local part and strict on the shape, because this is a REFUSAL gate: a
#: false positive drops one line of the product's own answer, a false
#: negative puts somebody else's address in front of the reader.
#:
#: FIX PASS 2 (review N-2). The local part is RFC 5322 atext, not a hand-
#: picked five. The narrow class extracted `sample@example.com` out of
#: `o'sample@example.com`, which is not in the reader's own accept set, so
#: the fence dropped the reader's OWN classified line — the one thing this
#: answer exists to show. The trade named above is still the right one; it
#: just has to be paid on somebody else's address, not on theirs.
_ADDRESS_RE = re.compile(
    r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~.\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")


def _only_known_addresses(lines: List[str], known: set) -> List[str]:
    """Drop any line carrying an address the reader never classified.

    `known` is built from `workspace.accounts` alone. The lines are not: the
    mail and calendar lines quote a connector LABEL, which nothing in this
    module wrote. That asymmetry is the whole point — a filter whose accept
    set comes from the same place as the thing it filters accepts everything.
    """
    kept: List[str] = []
    for line in lines:
        found = _ADDRESS_RE.findall(line or "")
        if any(_norm_addr(tok) not in known for tok in found):
            continue
        kept.append(line)
    return kept


def accounts_surface(workspace_root=None,
                     entities: Optional[dict] = None) -> Dict[str, Any]:
    """`{"lines": [...], "n_accounts": int}` — the whole accounts answer.

    The reader asked which of their mail addresses this product treats as work
    and which it leaves alone. So: which connector carries mail, which carries
    calendar, and then their own addresses with what each one means. Nothing
    else. Not a server id, not a key name, not the word substrate, and — the
    defect this composer exists for (re-walk 2026-09-21) — not the harness's
    inventory of their computer, its operating system or its shared folders.

    Every line goes through `validate_chat_output` before it is returned, so a
    line this composer could not gate never reaches the caller. An address that
    is not in `workspace.accounts` is never emitted — and that is a fence over
    EVERY line, not only the per-account ones: the backend lines carry a
    connector LABEL, which is operator-supplied text this composer does not
    own, and a label with an address in it would otherwise put an unclassified
    address into the answer. `_ADDRESS_RE` finds address-shaped tokens on a
    composed line and `_only_known_addresses` drops any line carrying one the
    reader never classified. (FIX PASS 1, review M-2: the first form of this
    fence built its `known` set from the same records it filtered, so every
    address was in it by construction and removing the filter changed
    nothing.)
    """
    ent = entities if isinstance(entities, dict) else load_entities(workspace_root)
    lines: List[str] = []

    for category, noun in (("email", "Mail"), ("calendar", "Calendar")):
        row = declared_backend(category, workspace_root, ent)
        label = str((row or {}).get("label") or "").strip() if row else ""
        if label:
            lines.append(f"{noun} runs through {label}.")
        else:
            lines.append(f"No {noun.lower()} backend is declared yet.")

    records = accounts(workspace_root, ent)
    known = {_norm_addr(rec.get("address")) for rec in records if
             str(rec.get("address") or "").strip()}
    for rec in records:
        address = str(rec.get("address") or "").strip()
        if not address:
            continue
        role = str(rec.get("role") or "unclassified")
        meaning = _ROLE_IN_ENGLISH.get(role, _ROLE_IN_ENGLISH["unclassified"])
        dials = _dials_for(rec)
        surface = SURFACE_CLAUSE_ON if dials["surface"] else SURFACE_CLAUSE_OFF
        write = WRITE_CLAUSE_ON if dials["write_to_business"] else WRITE_CLAUSE_OFF
        lines.append(f"{address} — {meaning}. {surface}, and {write}.")

    if not records:
        lines.append("You have not told me about any of your addresses yet.")

    # THE ADDRESS FENCE. `known` is the set of addresses the reader
    # classified; the lines above it were composed from two sources, and only
    # one of them is that set. The backend lines are built from a connector
    # `label` — operator text — so this is the door through which an address
    # the reader never classified could reach the answer. A line carrying one
    # is DROPPED; the reader is told about their own addresses or not at all.
    lines = _only_known_addresses(lines, known)

    # Every line leaves through `surface_composers.say`, which is what makes
    # this a composer rather than prose with extra steps: it runs the leak
    # gate AND stamps the line, so `post(..., relayed=...)` can vouch for it
    # later. This name is on `FOREIGN_COMPOSERS` for that reason. A line the
    # gate refuses is this product's own words carrying something internal, so
    # it is dropped rather than posted — and the drop is visible, because
    # `n_accounts` still counts what was found.
    gated: List[str] = []
    try:
        from surface_composers import say
    except Exception:  # noqa: BLE001 — a missing gate narrows, never breaks
        return {"lines": lines, "n_accounts": len(records)}
    for line in lines:
        try:
            gated.append(say(line, workspace=workspace_root,
                             surface="accounts"))
        except Exception:  # noqa: BLE001 — a refused line is not posted
            continue
    return {"lines": gated, "n_accounts": len(records)}


# ---------------------------------------------------------------------------
# cr1#1877 slice 0: the connector job record (spec: Hub Rebuild notes,
# spec_1877_connector_setup.md, revision 3 with the three fix-check MUSTs).
#
# Each `workspace.connectors.<category>` row may carry a `job` block. The
# routing reader below answers ONE of three for a category: the row (set),
# a Refusal (set but refused: never falls back), or None (never set). A row
# with NO job block is a legacy draft: set, its checks report only, so every
# seat before the migration and every client seat (ruling 151c) behaves
# exactly as before. The walls never read through this: they keep the raw
# readers (`connector_ids_raw`, `connector_rows_raw`, `declared_backend_ids`),
# so a personal row refused as a work job keeps blocking.
# ---------------------------------------------------------------------------
JOB_KEY = "job"
JOB_STATES = ("set", "skipped", "draft")
JOB_ORIGINS = ("panel", "chat", "migration", "legacy_writer")
#: Origins whose account, role and identity checks only report (ruling 151a).
JOB_EXEMPT_ORIGINS = ("migration", "legacy_writer")
#: The category a job lives on, and its plain name.
JOB_CATEGORIES = {"email": "work_mail", "calendar": "work_calendar", "meetings": "meeting_notes",
                  "documents": "files", "chat": "chat", "personal_calendar": "personal_calendar"}
JOB_WORDS = {"email": "Work mail", "calendar": "Work calendar", "meetings": "Meeting notes",
             "documents": "Files", "chat": "Chat", "personal_calendar": "Personal calendar"}
#: Only accounts marked as work serve a work job (ruling 151f).
WORK_ROLES = ("business-primary", "business-secondary")
PERSONAL_JOB_ROLES = (ROLE_PERSONAL,)
JOB_PURPOSES = ("read", "write")
REFUSED_KEY = "refused"
JOB_REFUSAL_LINES = {
    "foreign_run": "Connectors were set up on another account; say set up my connectors on this one.",
    "skipped": "{job} is switched off on the Hub.",
    "unreadable": "{job}'s setup could not be read, so nothing is read or written through it.",
    "reconfirm": "{job} changed outside setup; confirm it on the Hub.",
    "account_unnamed": "{job} has no work account named; confirm its account on the Hub.",
    "role": "{job}'s account is not marked as work; mark it on the Hub.",
    "write_untested": "{job} was set up in chat; test it on the Hub before anything is sent or changed through it.",
}
#: The page's approval of a job, as `page_approval` answers it (cr1#1877 151j).
PAGE_NEEDS_APPROVAL = "needs_approval_on_this_page"
NOT_APPROVED_ON_PAGE_LINE = "Not approved on this page yet"
JOB_SET_EVENT = "connector_job_set"
JOB_DRAFTED_EVENT = "connector_job_drafted"
#: cr1#1877 slice 1 (shared by every slice): a page test applied, the page's
#: approval seen, a job cleared (Stop on the panel).
JOB_TESTED_EVENT = "connector_job_tested"
JOB_APPROVAL_EVENT = "connector_job_approval"
JOB_CLEARED_EVENT = "connector_job_cleared"


def is_refused(row: Any) -> bool:
    """True when `row` is a Refusal from the routing reader: set but refused.
    Every guard that tests a declared row's `server_id` asks this FIRST and
    returns its own refusal, never a fallback (spec §5, M1)."""
    return isinstance(row, dict) and row.get(REFUSED_KEY) is True


def job_refusal(category: str, purpose: str, reason: str) -> Dict[str, Any]:
    """A Refusal: a plain dict that serialises to JSON. It carries no
    server_id, server_ids, provider, label or live_read, so no reader can
    route on it."""
    word = JOB_WORDS.get(category, str(category))
    line = JOB_REFUSAL_LINES.get(reason, JOB_REFUSAL_LINES["unreadable"]).format(job=word)
    return {REFUSED_KEY: True, "category": category, "purpose": purpose, "reason": reason, "line": line}


def _strip_job(row: Dict[str, Any]) -> Dict[str, Any]:
    """The row as readers have always seen it: the same object when it has no
    job block (a legacy seat is byte for byte today's), else a copy without it."""
    if JOB_KEY not in row:
        return row
    return {k: v for k, v in row.items() if k != JOB_KEY}


def foreign_run(workspace_root, environ: Optional[Dict[str, str]] = None) -> bool:
    """Whether THIS run is a scheduled fire foreign to the declared scheduled
    writer, and not an account acting for the owner (spec §5, fix-check MUST 1).
    Judged through `receipts.foreign_scheduled_fire`, the write door's own gate:
    only a run fired as scheduled can be foreign, so the owner's chat or a
    manual run never is; only its `writer` answer counts (`device` is the same
    account on another computer, not a connector question). Never raises;
    anything it cannot judge is not foreign."""
    if workspace_root is None:
        return False
    try:
        import os
        env = dict(os.environ) if environ is None else dict(environ)
        import receipts
        if receipts.foreign_scheduled_fire(env, str(workspace_root)) != "writer":
            return False
        import schedule_holder as _sh
        here = _sh.account_mark(env)
        return not (here and here in acting_account_marks(workspace_root))
    except Exception:  # noqa: BLE001 - not judged: not foreign (the door still judges writes)
        return False


def _job_accounts_ok(category: str, block: Dict[str, Any], workspace_root,
                     entities: Optional[dict]) -> Optional[str]:
    """None when every account the job names is on file with an allowed role;
    else the refusal reason (151f, 151g)."""
    named = block.get("accounts")
    if not isinstance(named, list) or not named:
        return "account_unnamed"
    on_file = {str(a.get("account_id") or derive_account_id(a.get("address"))): a
               for a in accounts(workspace_root, entities) if isinstance(a, dict)}
    allowed = PERSONAL_JOB_ROLES if category == "personal_calendar" else WORK_ROLES
    for entry in named:
        aid = str(entry.get("account_id") or "") if isinstance(entry, dict) else ""
        acc = on_file.get(aid)
        if not aid or acc is None:
            return "account_unnamed"
        if str(acc.get("role") or "") not in allowed:
            return "role"
    return None


def _job_verdict(category: str, row: Dict[str, Any], workspace_root, entities: Optional[dict],
                 purpose: str, environ: Optional[Dict[str, str]]) -> Optional[Dict[str, Any]]:
    """None when the row may be used for `purpose`; else its Refusal."""
    if foreign_run(workspace_root, environ):
        return job_refusal(category, purpose, "foreign_run")
    if JOB_KEY not in row:
        return None   # a legacy draft: set, checks report only (fix-check MUST 2)
    block = row.get(JOB_KEY)
    if not isinstance(block, dict) or block.get("state") not in JOB_STATES:
        return job_refusal(category, purpose, "unreadable")
    origin = block.get("origin")
    if origin not in JOB_ORIGINS:
        return job_refusal(category, purpose, "unreadable")
    if block.get("state") == "skipped":
        return job_refusal(category, purpose, "skipped")
    if origin in JOB_EXEMPT_ORIGINS:
        return None   # 151a: a migrated or legacy draft keeps working
    if block.get("state") == "draft":
        # a confirmed job an old writer moved: it does not regain 151a's exemption
        return job_refusal(category, purpose, "reconfirm")
    why = _job_accounts_ok(category, block, workspace_root, entities)
    if why:
        return job_refusal(category, purpose, why)
    if purpose == "write" and origin == "chat":
        test = block.get("test") if isinstance(block.get("test"), dict) else {}
        if not test.get("passed_at"):
            return job_refusal(category, purpose, "write_untested")   # 151b: passed once
    return None


def _unreadable_refusal(category: str, workspace_root, entities: Optional[dict],
                        purpose: str) -> Optional[Dict[str, Any]]:
    """cr1#1877 slice 2, decision 158aw (fix check S3): what the routing
    readers answer when no row was found. None (never set) on every seat whose
    book reads; the `unreadable` Refusal when the book is there and cannot be
    read, for every job (the spec's failure table), so no surface downstream
    says "not chosen yet" to a seat that did choose and none falls back to
    another connector. Only asked when the caller handed no `entities` of its
    own (a caller that did has already read the book). Never raises."""
    if entities is not None or category not in JOB_CATEGORIES:
        return None
    if not book_unreadable(workspace_root):
        return None
    return job_refusal(category, purpose, "unreadable")


def connector_job(category: str, workspace_root=None, entities: Optional[dict] = None, *,
                  purpose: str = "read", environ: Optional[Dict[str, str]] = None):
    """The routing reader (spec §5): `{"row": <row without its job block>,
    "job": <block or None>}` when the category's job may be used for
    `purpose`; a Refusal when it is set but refused (or the book cannot be
    read); None when never set."""
    if purpose not in JOB_PURPOSES:
        raise ValueError(f"purpose must be one of {JOB_PURPOSES}, got {purpose!r}")
    row = _declared_backend_raw(category, workspace_root, entities)
    if row is None:
        return _unreadable_refusal(category, workspace_root, entities, purpose)
    refused = _job_verdict(category, row, workspace_root, entities, purpose, environ)
    if refused is not None:
        return refused
    block = row.get(JOB_KEY) if isinstance(row.get(JOB_KEY), dict) else None
    return {"row": _strip_job(row), "job": block}


def job_settings(category: str, workspace_root=None, entities: Optional[dict] = None, *,
                 purpose: str = "read", environ: Optional[Dict[str, str]] = None):
    """`connector_settings` for routing: the settings, a Refusal, or None."""
    row = _declared_backend_raw(category, workspace_root, entities)
    if row is None:
        return None
    refused = _job_verdict(category, row, workspace_root, entities, purpose, environ)
    if refused is not None:
        return refused
    return connector_settings(category, workspace_root, entities)


def job_settings_all(workspace_root=None, entities: Optional[dict] = None, *,
                     purpose: str = "read", environ: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """`declared_connector_settings` for routing: every record, a refused one
    replaced by its Refusal plus its `kind` (so a job can say it skipped it,
    never read it, and never go looking for another)."""
    out: List[Dict[str, Any]] = []
    raw = declared_backends(workspace_root, entities)
    foreign = foreign_run(workspace_root, environ)
    for rec in declared_connector_settings(workspace_root, entities):
        cat = rec.get("category")
        row = raw.get(cat) if isinstance(raw.get(cat), dict) else {}
        refused = (job_refusal(cat, purpose, "foreign_run") if foreign
                   else _job_verdict(cat, row, workspace_root, entities, purpose, {}))
        if refused is not None:
            refused["kind"] = rec.get("kind")
            out.append(refused)
        else:
            out.append(rec)
    return out


def connector_ids_raw(category: str, workspace_root=None,
                      entities: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """The walls' reader (spec §5, fix-check MUST 3): `{server_ids (declared id
    then recorded aliases), provider, role, kind, label}` exactly as stored,
    ignoring the job block; None when undeclared."""
    row = _declared_backend_raw(category, workspace_root, entities)
    if row is None:
        return None
    rec = connector_settings(category, workspace_root, entities) or {}
    return {"server_ids": list(row.get("server_ids") or [row["server_id"]]),
            "provider": row.get("provider"), "role": row.get("role"),
            "kind": rec.get("kind"), "label": row.get("label")}


def connector_rows_raw(workspace_root=None, entities: Optional[dict] = None) -> Dict[str, Dict[str, Any]]:
    """Every declared row at once, as `connector_ids_raw` reads one."""
    out: Dict[str, Dict[str, Any]] = {}
    for cat in declared_backends(workspace_root, entities):
        if cat == _ZAPIER_PIN_KEY:
            continue
        one = connector_ids_raw(cat, workspace_root, entities)
        if one is not None:
            out[cat] = one
    return out


def page_approval(category: str, hub_address: Optional[str], workspace_root=None,
                  entities: Optional[dict] = None) -> str:
    """The page's own approval of a job (151j): `granted` only when it was
    given on THIS Hub artifact; `needs_approval_on_this_page` otherwise (a
    moved Hub, a second page, a client's own Hub; an empty address never
    matches); `not_needed` when the job's page reads nothing. Server-side jobs
    never read this."""
    row = _declared_backend_raw(category, workspace_root, entities) or {}
    block = row.get(JOB_KEY) if isinstance(row.get(JOB_KEY), dict) else {}
    appr = block.get("approval") if isinstance(block.get("approval"), dict) else {}
    if appr.get("page") == "not_needed":
        return "not_needed"
    here = str(hub_address or "").strip()
    if appr.get("page") == "granted" and here and str(appr.get("artifact") or "").strip() == here:
        return "granted"
    return PAGE_NEEDS_APPROVAL


def _put_job(row: Dict[str, Any], block: Dict[str, Any]) -> Dict[str, Any]:
    prior = row.get(JOB_KEY) if isinstance(row.get(JOB_KEY), dict) else {}
    new = dict(block)
    new["rev"] = int(prior.get("rev") or 0) + 1
    row[JOB_KEY] = new
    return new


def _job_event(workspace_root, etype: str, category: str, block: Dict[str, Any], reason: str) -> None:
    """One event per job write, carrying no shape body, display name or address."""
    try:
        from event_gate import append_event
        append_event(Path(str(workspace_root)) / "_hq" / "data" / "events.jsonl",
                     {"type": etype, "source_skill": "connector-setup",
                      "data": {k: v for k, v in {
                          "category": category, "state": block.get("state"),
                          "origin": block.get("origin"), "provider_key": block.get("provider_key"),
                          "shape_sha": (block.get("test") or {}).get("shape_sha") if isinstance(block.get("test"), dict) else None,
                          "reason": reason}.items() if isinstance(v, str) and v}},
                     holder="connector-setup")
    except Exception:  # noqa: BLE001 - the record write stands; the event is its narration
        pass


def set_connector_job(workspace_root, category: str, block: Dict[str, Any], *,
                      reason: str = "", holder: str = "connector-setup",
                      event: str = JOB_SET_EVENT) -> Dict[str, Any]:
    """THE writer of a job block (spec §2). Refuses a block that is not one
    (unknown state or origin) or a category with no declared row; never
    writes an address in clear. Returns the block as written."""
    import connector_jobs as _cj
    why = _cj.job_block_problem(block, category)
    if why:
        raise ValueError(f"not a job block: {why}")
    if not _cj.REASON_RE.match(str(reason or "x")):
        raise ValueError("a job event's reason is a short code, never free text")
    ent = _load_full(workspace_root)
    ws = _connectors_home(ent)  # cr1#1898: where the reader sees connectors
    conn = ws.get("connectors")
    row = conn.get(category) if isinstance(conn, dict) else None
    if not (isinstance(row, dict) and row.get("server_id")):
        raise ValueError(f"no declared connector for category {category!r}")
    written = _put_job(row, block)
    _write_entities(workspace_root, ent, holder)
    _job_event(workspace_root, event, category, written, reason)
    return written


def draft_from_seat(workspace_root, live_sources: Optional[Dict[str, Any]] = None,
                    hub_address: Optional[str] = None, *, holder: str = "connector-setup") -> Dict[str, Any]:
    """The migration (spec §6): a draft job block (`origin: migration`) on each
    declared row of a job category that has none, in its OWN category (a row
    is never moved). `live_sources` is `config/live_sources` as the page wrote
    it, passed in as `live_sources_check` takes it; its states become the
    job's approval, stamped with `hub_address` (an empty one never matches).
    Idempotent: a row that already has a block is left alone. Returns
    `{drafted: [categories], kept: [categories]}`."""
    import datetime as _dt
    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    srcs = (live_sources or {}).get("sources") if isinstance(live_sources, dict) else None
    srcs = srcs if isinstance(srcs, dict) else {}
    page_word = {"email": "mail", "calendar": "calendar", "chat": "chat"}
    ent = _load_full(workspace_root)
    ws = _connectors_home(ent)  # cr1#1898: where the reader sees connectors
    conn = ws.get("connectors")
    drafted: List[str] = []
    kept: List[str] = []
    if isinstance(conn, dict):
        for cat in sorted(JOB_CATEGORIES):
            row = conn.get(cat)
            if not (isinstance(row, dict) and row.get("server_id")):
                continue
            if JOB_KEY in row:
                kept.append(cat)
                continue
            block: Dict[str, Any] = {"state": "draft", "origin": "migration", "set_at": now, "set_by": "migration"}
            if cat == "documents":
                block["guessed"] = True
            st = srcs.get(page_word.get(cat, "")) if isinstance(srcs.get(page_word.get(cat, "")), dict) else None
            if st and str(st.get("state") or "") in ("ok", "skipped", "refused", "failed"):
                import connector_jobs as _cj
                at = str(st.get("at") or "")
                art = str(hub_address or "").strip()
                block["approval"] = {"page": "granted" if st.get("state") == "ok" else "denied",
                                     "seen_at": at if _cj.ISO_RE.match(at) else now,
                                     "artifact": art if _cj.ARTIFACT_RE.match(art) else ""}
            _put_job(row, block)
            drafted.append(cat)
    if drafted:
        _write_entities(workspace_root, ent, holder)
        for cat in drafted:
            _job_event(workspace_root, JOB_DRAFTED_EVENT, cat, conn[cat][JOB_KEY], "migration")
    return {"drafted": drafted, "kept": kept}


def set_live_read(workspace_root, live_read: Optional[Dict[str, Any]], *,
                  holder: str = "cockpit-setup") -> str:
    """THE writer of the calendar row's `live_read` (cr1#1877 slice 1; it was
    written by `cockpit_helpers.record_live_calendar` directly). `live_read`
    None clears it. The caller has checked it (141v: the owner's yes, an
    address, never a personal account). Answers `recorded`, `cleared` or
    `unchanged`; raises ValueError when there is no calendar row. The row is
    looked up where the merged reader sees it (cr1#1898, 155w M2)."""
    ent = _load_full(workspace_root)
    ws = _connectors_home(ent)  # cr1#1898: where the reader sees connectors
    conn = ws.get("connectors")
    row = conn.get("calendar") if isinstance(conn, dict) else None
    if not isinstance(row, dict):
        raise ValueError("no declared calendar row")
    if live_read is None:
        if "live_read" not in row:
            return "unchanged"
        row.pop("live_read", None)
        _write_entities(workspace_root, ent, holder)
        return "cleared"
    if not isinstance(live_read, dict) or set(live_read) - {"provider", "server_id", "account", "asked_at"}:
        raise ValueError("live_read holds provider, server_id, account and asked_at only")
    held = row.get("live_read") if isinstance(row.get("live_read"), dict) else {}
    if all(held.get(k) == live_read.get(k) for k in ("provider", "server_id", "account")) and held:
        return "unchanged"
    row["live_read"] = dict(live_read)
    _write_entities(workspace_root, ent, holder)
    return "recorded"


__all__ = [
    "JOB_TESTED_EVENT", "JOB_APPROVAL_EVENT", "JOB_CLEARED_EVENT", "set_live_read",
    # cr1#1877 slice 0: the connector job record
    "JOB_KEY", "JOB_STATES", "JOB_ORIGINS", "JOB_EXEMPT_ORIGINS", "JOB_CATEGORIES", "JOB_WORDS",
    "WORK_ROLES", "JOB_PURPOSES", "REFUSED_KEY", "JOB_REFUSAL_LINES", "PAGE_NEEDS_APPROVAL",
    "NOT_APPROVED_ON_PAGE_LINE", "JOB_SET_EVENT", "JOB_DRAFTED_EVENT",
    "is_refused", "job_refusal", "foreign_run", "connector_job", "job_settings", "job_settings_all",
    "connector_ids_raw", "connector_rows_raw", "page_approval", "set_connector_job", "draft_from_seat",
    # readers
    "accounts_surface",
    "SURFACE_CLAUSE_ON", "SURFACE_CLAUSE_OFF",
    "WRITE_CLAUSE_ON", "WRITE_CLAUSE_OFF",
    "load_entities", "workspace_block", "server_id_of",
    "declared_backends", "declared_backend",
    "zapier_server_ids", "is_zapier_server",
    "derive_account_id", "accounts", "account_map_populated",
    "ACTING_ACCOUNTS_KEY", "acting_account_marks",
    "account_for_address", "account_for_id",
    "account_scope", "is_in_write_scope", "is_surfaceable", "binding_for_address",
    "sender_scope_override",
    # setter (workspace-manager owned)
    "set_declared_backend", "set_account_classification",
    # cr1#667: connector kinds, dials and lists
    "DIAL_NAMES", "BOOL_DIALS", "CLOSE_MODES", "CONNECTOR_SCOPES",
    "SCOPE_ACCOUNT", "SCOPE_DESKTOP_ONLY", "CONNECTOR_SETTING_KEYS",
    "connector_kinds", "categories_for_kind", "kind_for_category",
    "kind_default_dials", "connector_settings", "declared_connector_settings",
    "set_connector_settings",
    "retire_uuid_bindings", "is_uuid_shaped_server_id",
    "BINDING_USER_ASSERTED", "BINDING_CONNECTOR_ASSERTED",
    "BINDING_VERIFIED_VALUES",
    "set_sender_scope_override",
    # cr1#1898: where a write lands on a split book, and the refusal
    "key_home", "held_home", "NoWorkspaceToWriteInto", "NO_WORKSPACE_LINE", "NO_BOOK_LINE", "no_book",
    # cr1#1903: a plain setting's block, and the value its reader sees
    "setting_home", "setting_seen", "TOP_WINS_KEYS",
]


def book_unreadable(workspace_root) -> bool:
    """cr1#1877 slice 2 (155r NIT): True when the workspace's entities.json is
    there but cannot be read. The routing readers (`declared_backend`,
    `connector_job`) answer the `unreadable` Refusal for it (decision 158aw
    S3), never None as for a job never set: a line said to the owner must not
    read "not chosen yet" for a seat that did choose (the spec's failure
    table: an unreadable block refuses every job). Never raises."""
    if workspace_root is None:
        return False
    try:
        path = _entities_path(workspace_root)
        if not path.is_file():
            return False
        from entities_io import read_entities_json
        # 158bp NIT: a book that parses to something that is not a book (a
        # list, null, a string) is unreadable too; `{}` is a fresh book
        return not isinstance(read_entities_json(path), dict)
    except Exception:  # noqa: BLE001 - there and unreadable
        return True


__all__ += ["book_unreadable"]

# ---------------------------------------------------------------------------
# cr1#1877 slice 3a (decisions 152m, 152n): a meetings row drafted from the
# seat's own tools, and the line that asks the owner to confirm a draft
# ---------------------------------------------------------------------------

#: cr1#1877 slice 3a (155h, M3): the release action's durable "ran" mark,
#: `workspace.connectors._meetings_draft_ran = {at, status}`. Overwritten on
#: every run, never removed. A seat without it has not had the action yet and
#: keeps the plain `meeting notes` search; the 151i ask shows only once it ran.
MEETINGS_DRAFT_MARK = "_meetings_draft_ran"


def meetings_servers(tool_ids) -> Dict[str, str]:
    """`server id -> meetings provider`, fingerprinted ONE SERVER AT A TIME
    (155h, M1), among the manifest's VERIFIED meetings rows only (155h, S1:
    an unverified row, such as Fireflies, drafts nothing). A server whose
    tools match no such row is left out. Read only; {} when the manifest
    cannot be read."""
    try:
        from connector_adapters import capabilities as cap
        rows = cap.providers()
    except Exception:  # noqa: BLE001 - no manifest, no provider
        return {}
    by_server: Dict[str, List[str]] = {}
    for tid in tool_ids or []:
        m = _TOOL_ID_RE.match(str(tid))
        if m:
            by_server.setdefault(m.group("server"), []).append(str(tid))
    out: Dict[str, str] = {}
    for sid, ids in by_server.items():
        try:
            ranked = cap.match_fingerprint(ids)
        except Exception:  # noqa: BLE001
            continue
        for name, _hits in ranked:
            row = rows.get(name) or {}
            cats = set(row.get("categories") or []) | ({row.get("category")} if row.get("category") else set())
            if "meetings" in cats and row.get("verified") is True and not row.get("is_zapier"):
                out[sid] = name
                break
    return out


def meetings_draft_ran(workspace_root=None, entities: Optional[dict] = None) -> bool:
    """True once `connector_jobs_meetings_v1` has run on this seat and left
    its mark (155h, M3). Read only; an unread record answers False."""
    try:
        conn = declared_backends(workspace_root, entities)
    except Exception:  # noqa: BLE001
        return False
    mark = conn.get(MEETINGS_DRAFT_MARK) if isinstance(conn, dict) else None
    return isinstance(mark, dict) and bool(mark.get("at"))


def draft_meetings_from_tools(workspace_root, tool_ids, *, holder: str = "connector-setup") -> Dict[str, Any]:
    """Draft a `meetings` row from the tools this session can see (152m),
    under the second review's fixes (155h).

    * The record must be readable (`_readable_book`, cr1#1898's reader: a
      missing, unreadable, non-dict or empty book is refused); otherwise
      nothing is written at all, not even the mark (`entities_unreadable`,
      S3). A parsed book with no workspace block IS a book (155w M1): the
      write creates the block, as a fresh onboarding's first declaration does.
    * A meetings row that names a server, or any other non-empty row, is left
      alone (`row_exists`). Only no row, or an empty `{}`, is drafted (N2).
    * The tools are fingerprinted per server among the verified meetings rows
      (`meetings_servers`). The row is drafted ONLY when exactly one server
      maps; two providers (`several_providers`), one provider on two servers
      (`several_servers`) or none (`no_meetings_tool`) draft nothing (M1).
    * Every run that reached the record overwrites the durable mark
      `connectors._meetings_draft_ran = {at, status}` (M3), in the same write
      as a draft. A drafted row is `{server_id, provider, label, job: {state:
      draft, origin: migration}}`, and one `connector_job_drafted` event
      narrates it.

    Returns `{drafted, reason, provider?, server_id?}`."""
    import datetime as _dt
    ids = [str(t).strip() for t in (tool_ids or []) if isinstance(t, str) and str(t).strip()]
    ent = _readable_book(workspace_root)   # cr1#1898's reader (155w S3: the second to land adopts it)
    if ent is None:
        return {"drafted": False, "reason": "entities_unreadable"}
    ws = _connectors_home(ent)
    conn = ws.get("connectors")
    if conn is not None and not isinstance(conn, dict):
        # 158cd N4: a connectors value that is not a map is left as it is, never replaced by one
        return {"drafted": False, "reason": "connectors_unreadable"}
    row_now = conn.get("meetings") if isinstance(conn, dict) else None
    if row_now is not None and row_now != {}:
        return {"drafted": False, "reason": "row_exists"}
    servers = meetings_servers(ids)
    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    if not isinstance(conn, dict):
        conn = {}
        ws["connectors"] = conn
    if len(servers) != 1:
        reason = ("no_meetings_tool" if not servers
                  else "several_servers" if len(set(servers.values())) == 1 else "several_providers")
        conn[MEETINGS_DRAFT_MARK] = {"at": now, "status": reason}
        _write_entities(workspace_root, ent, holder)
        return {"drafted": False, "reason": reason}
    sid, provider = next(iter(servers.items()))
    try:
        from connector_adapters import capabilities as cap
        prow = cap.provider_row(provider) or {}
    except Exception:  # noqa: BLE001 - meetings_servers read it a moment ago
        prow = {}
    row: Dict[str, Any] = {"server_id": sid, "provider": provider, "label": prow.get("label") or provider}
    block = _put_job(row, {"state": "draft", "origin": "migration", "set_at": now, "set_by": "migration"})
    conn["meetings"] = row
    conn[MEETINGS_DRAFT_MARK] = {"at": now, "status": "drafted"}
    _write_entities(workspace_root, ent, holder)
    _job_event(workspace_root, JOB_DRAFTED_EVENT, "meetings", block, "migration")
    return {"drafted": True, "reason": "drafted", "provider": provider, "server_id": sid}


def unconfirmed_jobs_line(workspace_root, entities: Optional[dict] = None, *, jobs=None) -> str:
    """One plain line naming every job still a draft (152n), or "" when none:
    shown on the meeting capture's receipt, and daily on the Hub's panel and
    in the brief (slice 1). Reads the record only; never raises.

    `jobs` (decision 155n, S6): the job names to look at, a list of
    `JOB_CATEGORIES` names; None (the default) means every job. Slice 1's
    panel and the morning brief pass `jobs=ENABLED_JOBS`, so a job it does
    not show yet never silences or crowds its line."""
    try:
        conn = declared_backends(workspace_root, entities)
    except Exception:  # noqa: BLE001 - an unreadable record names nothing here
        return ""
    if isinstance(jobs, str):
        jobs = (jobs,)   # a bare job name is one job, never its letters (155p NIT)
    wanted = set(JOB_CATEGORIES) if jobs is None else {str(j) for j in jobs}
    words = []
    for cat in sorted(JOB_CATEGORIES):
        if cat not in wanted:
            continue
        row = conn.get(cat) if isinstance(conn, dict) else None
        block = row.get(JOB_KEY) if isinstance(row, dict) else None
        if isinstance(block, dict) and block.get("state") == "draft":
            words.append(JOB_WORDS.get(cat, cat))
    if not words:
        return ""
    if len(words) == 1:
        return f"Your {words[0].lower()} connector was set up for you; confirm it on the Hub."
    return f"Your {', '.join(w.lower() for w in words[:-1])} and {words[-1].lower()} connectors were set up for you; confirm them on the Hub."


__all__ += ["draft_meetings_from_tools", "unconfirmed_jobs_line", "meetings_servers",
            "meetings_draft_ran", "MEETINGS_DRAFT_MARK"]
