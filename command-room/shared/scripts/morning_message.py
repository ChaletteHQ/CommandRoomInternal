#!/usr/bin/env python3
"""The morning message (cr1#1017, train 8 behaviour 1).

The owner's definition: the Hub does not wait to be remembered. Each morning
Sofia sends the owner ONE short email: what the day is about and how many
things need them, with a link that opens the Hub. It is worth reading even if
never tapped, and reads on a phone as well as a desktop (plain text, short
lines).

The owner's ruling of 2026-11-13 (option A) made it the ONE exception to IDENT1
I-12 ("a silent fire never sends"): `inbox_helpers.mail_seams(...,
self_send=<plan>)` resolves send on the morning run only for a plan from
`plan_send` that the seam re-derives itself. The recipient is the owner's own
business-primary address from the account map, its server binding
`connector_asserted` (the connector named the address itself), never anyone
else and never a personal account. One send a day is pinned by
`morning_message_sent`; a day that cannot send records
`morning_message_skipped` with its reason and sends nothing.

The day's words are the Hub's own: `needs_you` and `sentence_parts` are the
Python twin of the page's `needsYou` (the fixed morning, cr1#1197) and
`sentText(sentModel(S))` (one sentence on top, cr1#1205), pinned to the page's
functions run under node by MORNMSG1, so the email and the page say the same
thing. At send time nothing has been pressed yet, so every item in the morning
set still needs the owner.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

# cr1#1591: every title in the day's words reads as the page's `showTitle`
# shows it (one rule, one case table for both); `_cap` stays for the sentence.
from title_display import display_title

PURPOSE = "morning_message"
SENT_TYPE = "morning_message_sent"
CLAIM_TYPE = "morning_message_claimed"
SKIPPED_TYPE = "morning_message_skipped"
SOURCE_SKILL = "morning-brief"
#: The items listed under the sentence, so the email is worth reading untapped.
ITEM_CAP = 5
LINE_CAP = 120
LOCK_STALE_S = 300
PERSONAL_ITEM = "A personal item"
NO_TITLE = "(no subject)"
#: A day of this many timed meetings is full (the page's SENT_FULL_DAY).
SENT_FULL_DAY = 4
#: Why a morning sends nothing, in the owner's words (the receipt's line).
SKIP_LINES = {
    "already_sent": "This morning's message already went out.",
    "no_hub": "There is no Hub on this computer yet, so there is nothing to link to.",
    "no_owner_address": "Your business email is not set as the one business-primary account, so nothing was sent.",
    "unverified_binding": "Your mail connector has not confirmed your business address itself, so nothing was sent.",
    # cr1#1249: Gmail has no "who am I" tool; its address is confirmed from its own Sent mail or not at all
    "address_unconfirmed": "Gmail cannot confirm your business address yet, so nothing was sent.",
    "walled": "Your business mailbox is switched off for Command Room, so nothing was sent.",
    "read_only": "Your mail connector cannot send from Command Room, so nothing was sent.",
    "no_send_tool": "The mail connector's send was not available on this run, so nothing was sent.",
    "send_failed": "The send did not go through, so nothing was sent.",
    "unreadable": "Your settings could not be read, so nothing was sent.",
    "busy": "Another run was sending this morning's message, so this one sent nothing.",
    "not_today": "The message was planned for another day, so nothing was sent.",
    "not_the_owner": "The message was not addressed to your business email, so nothing was sent.",
    "not_the_plan": "The message changed after it was planned, so nothing was sent.",
    "not_the_morning_message": "That was not the morning message, so nothing was sent.",
    # cr1#1877: the work mail job is refused; the refusal's own line is said instead of this one
    "refused": "Your work mail connector is not set to send, so nothing was sent.",
    # cr1#1877 slice 2 (151i): nothing is set, so the run asks. This is the 151i
    # ask; what is SAID is `skip_line("unset")`, which follows
    # `provenance.mail_ask_line` (decisions 158bp, 158bt: until the panel can
    # choose work mail it asks which connector to use for email)
    "unset": "Your work mail connector is not chosen yet. Say 'set up my connectors' to choose it.",
    # cr1#1877 slice 2: the work mail connector is not one the business address is linked on
    "not_bound": "Your business address is not linked on your work mail connector, so nothing was sent.",
}


#: cr1#2416: a morning that skipped because the business address is not
#: confirmed is said, never silent: the brief ends with one of these lines
#: (the plan's `ask`), and set-up on an account acting for the owner ends
#: with `mail_binding_status`'s line. Where the owner confirms it:
MAIL_CONFIRM_WHERE = "Say 'confirm my business email' and I will ask your mail connector for it."
MAIL_ASK_LINES = {
    "unverified_binding": "Your morning email did not go out: your mail connector on this account has not confirmed "
                          "your business address. " + MAIL_CONFIRM_WHERE,
    "no_owner_address": "Your morning email did not go out: no one address is set as your business email. "
                        "Say '<address> is my business account' to set it.",
    # Gmail confirms the address from its own Sent mail at the morning run (cr1#1249), never at set-up
    "address_unconfirmed": "Your morning email did not go out: Gmail could not confirm your business address from "
                           "your sent mail yet. It tries again tomorrow morning.",
}
MAIL_SETUP_LINES = {
    "unverified_binding": "Your morning email waits: your mail connector on this account has not confirmed your "
                          "business address. " + MAIL_CONFIRM_WHERE,
    "no_owner_address": "Your morning email waits: no one address is set as your business email. "
                        "Say '<address> is my business account' to set it.",
}


def mail_binding_status(workspace_root) -> Dict[str, Any]:
    """cr1#2416: READ ONLY. Whether the morning email can go to the owner's
    business address from this account, in plain words: `{ok: True, line: ""}`,
    or `{ok: False, reason, line}` with the one line set-up ends with (what to
    confirm and where). A Gmail seat confirms its address from its own Sent
    mail at the morning run, so set-up says nothing about it (`ok: None`).
    Any other reason the morning would not send is said by its own flow, so
    it answers `ok: None` with no line. Never raises; nothing is written."""
    try:
        own = owner_address(workspace_root)
    except Exception:  # noqa: BLE001 - an unreadable book is said by its own flow
        return {"ok": None, "reason": "unreadable", "line": ""}
    if own.get("ok"):
        return {"ok": True, "reason": "", "line": ""}
    reason = str(own.get("reason") or "")
    if reason in MAIL_SETUP_LINES:
        return {"ok": False, "reason": reason, "line": MAIL_SETUP_LINES[reason]}
    return {"ok": None, "reason": reason, "line": ""}


#: cr1#2416: what "confirm my business email" says, by outcome. Only
#: `confirmed` wrote anything.
CONFIRM_LINES = {
    "confirmed": "Confirmed: your mail connector is signed in as your business address, so your morning email "
                 "can go out from the next morning run.",
    "already": "Your business address is already confirmed on this account's mail connector; nothing changed.",
    "mismatch": "Your mail connector is not signed in as your business address, so nothing was confirmed. Sign it "
                "in to that address in claude.ai Settings, Connectors, then ask again.",
    "several": "Your mail connector is signed in to more than one account, so I cannot tell which one your "
               "morning email would go out from, and nothing was confirmed. Leave only your business address "
               "signed in on it in claude.ai Settings, Connectors, then ask again.",
    "no_answer": "Your mail connector did not say who it is signed in as, so nothing was confirmed. Ask again in "
                 "a moment.",
    "cannot_check": "This mail connector cannot say who it is signed in as, so nothing was confirmed; the morning "
                    "run confirms it from your sent mail instead.",
    "no_owner_address": "No one address is set as your business email, so nothing was confirmed. Say "
                        "'<address> is my business account' first.",
    "no_mail": "No mail connector is set for your email, so nothing was confirmed.",
    "unreadable": "Your settings could not be read, so nothing was confirmed.",
}


def confirm_business_email(workspace_root, *, answer: Any = None, error: Any = None) -> Dict[str, Any]:
    """cr1#2416: A WRITER, run only on the owner's own words ("confirm my
    business email"). The mail connector's own answer about who it is
    signed in as (its identity tool, `connector_setup.identity_plan`, read by
    `connector_jobs.identities_from_answer`) confirms the ONE business-primary
    address on the declared email connector: `{changed, outcome, line}`.

    It stamps the binding `connector_asserted` through the one setter,
    `connector_config.set_account_classification`, and ONLY when the answer
    names that address exactly (folded case, trimmed) and names no other:
    the morning send names no account, so a connector signed in to several
    goes out from its own default, which may be another mailbox (B4 MUST 1,
    the same rule as identity_gate's M3). A call that failed
    (`error`), an answer it cannot read, another address, no one business
    address, no declared mail connector, or a connector with no identity
    reader stamps nothing and says why. A binding already confirmed is not
    written again. The provider and server come from the book, never from
    the caller. Never raises."""
    import connector_config as cc
    import connector_jobs as cj

    def out(outcome: str, changed: bool = False) -> Dict[str, Any]:
        return {"changed": changed, "outcome": outcome, "line": CONFIRM_LINES[outcome]}

    root = Path(str(workspace_root))
    try:
        ent = cc.load_entities(root)
        if not isinstance(ent, dict) or not ent:
            return out("unreadable")
        prim = [a for a in cc.accounts(entities=ent) if a.get("role") == "business-primary"
                and cc._norm_addr(a.get("address"))]
        if len(prim) != 1:
            return out("no_owner_address")
        address = cc._norm_addr(prim[0].get("address"))
        row = cc._declared_backend_raw("email", root) or {}
        sid, provider = row.get("server_id"), str(row.get("provider") or "")
        if not sid:
            return out("no_mail")
        if any(isinstance(b, dict) and b.get("server_id") == sid
               and b.get("binding_verified") == cc.BINDING_CONNECTOR_ASSERTED for b in prim[0].get("bindings") or []):
            return out("already")
        if provider in SENT_MAIL_PROVIDERS:
            return out("cannot_check")
        if error:
            return out("no_answer")
        said = {cc._norm_addr(x) for x in cj.identities_from_answer(provider, answer)}
        said.discard("")
        if not said:
            return out("no_answer")
        if address not in said:
            return out("mismatch")
        if len(said) != 1:
            return out("several")
        cc.set_account_classification(root, prim[0].get("address"), holder="morning_message",
                                      binding={"server_id": sid, "provider": provider,
                                               "binding_verified": cc.BINDING_CONNECTOR_ASSERTED})
        return out("confirmed", True)
    except Exception:  # noqa: BLE001 - nothing confirmed on any failure
        return out("unreadable")


def skip_line(reason: str, workspace_root=None) -> str:
    """The line said for a skip `reason`. `unset` follows the mail adapter's
    own line (`provenance.mail_ask_line`), so the self-send never sends the
    owner to a panel that cannot choose work mail; every other reason is its
    `SKIP_LINES` entry. Never raises."""
    if reason == "unset":
        try:
            from connector_adapters.provenance import mail_ask_line
            return mail_ask_line(workspace_root)
        except Exception:  # noqa: BLE001 - the informing words, never the panel ask (158bt NIT 4)
            return "Your work mail connector is not chosen yet. Say which one to use for email."
    return SKIP_LINES[reason]


# ---------------------------------------------------------------------------
# the twin of the page's words (needsYou, sentModel, sentText)
# ---------------------------------------------------------------------------

def _cap(t: Any) -> str:
    s = str("" if t is None else t).lstrip()
    return s[:1].upper() + s[1:]


def _late(r: Dict[str, Any]) -> bool:
    return r.get("counted") is True or r.get("horizon") in ("overdue", "past_due")


def _day10(v: Any) -> str:
    return str(v or "")[:10]


def needs_you(plate: Optional[Dict[str, Any]], review: Optional[Dict[str, Any]],
              inbox: Optional[Dict[str, Any]], *, day: str, meetings: Any = None,
              now_ms: Optional[int] = None) -> List[Dict[str, Any]]:
    """What needs the owner this morning, in the page's order (the plate,
    then Review, then the Inbox): `[{source, id, title}]`. The page's
    `needsYou`: a commitment due today or one to follow up (never past its
    date), a Review question marked for today, every Inbox item but one the
    Inbox run marked as needing nothing (`needs: false`, cr1#1635), nor an
    old invitation filed closed (S5-A8, `inbox_invites.invite_closed` on
    `meetings`, Today's, at `now_ms`; the page's `ibInviteClosed`)."""
    out: List[Dict[str, Any]] = []
    if isinstance(plate, dict) and plate.get("today") == day:
        for r in plate.get("rows") or []:
            if not isinstance(r, dict) or r.get("id") is None or _late(r):
                continue
            if r.get("lane") == "chase" or (r.get("due") and _day10(r.get("due")) == plate.get("today")):
                out.append({"source": "plate", "id": "c:" + str(r["id"]), "title": r.get("title"),
                            **({"personal": True} if r.get("personal") else {})})
    if isinstance(review, dict):
        for r in review.get("rows") or []:
            if isinstance(r, dict) and r.get("today") and r.get("id") is not None:
                out.append({"source": "review", "id": "q:" + str(r["id"]), "title": r.get("title")})
    if isinstance(inbox, dict):
        for it in inbox.get("items") or []:
            if isinstance(it, dict) and it.get("needs") is not False and not _invite_closed(it, meetings, now_ms):
                out.append({"source": "inbox", "id": "m", "title": it.get("subject") or it.get("name")})
    return out


def _invite_closed(it: Dict[str, Any], meetings: Any, now_ms: Optional[int]) -> bool:
    """S5-A8: an invitation line the invitation rule files closed (past, answered or stale) needs nothing.
    No clock, no rule: the line counts, as before."""
    if it.get("kind") != "calendar_invite" or now_ms is None:
        return False
    import inbox_invites as _iv

    return _iv.invite_closed(it, meetings if isinstance(meetings, list) else [], now_ms) is not None


def _ms(now: _dt.datetime) -> int:
    return int(now.timestamp() * 1000)


def _parse(iso: Any) -> Optional[_dt.datetime]:
    try:
        d = _dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else None


def _local_day(iso: Any, tz) -> str:
    d = _parse(iso)
    return d.astimezone(tz).date().isoformat() if d else ""


def _fmt_time(iso: Any, tz) -> str:
    d = _parse(iso)
    if not d:
        return ""
    d = d.astimezone(tz)
    h = d.hour % 12 or 12
    return f"{h}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"


def _same_meeting(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return bool((a.get("meeting_id") and a.get("meeting_id") == b.get("meeting_id"))
                or (a.get("title") == b.get("title") and a.get("start") == b.get("start")))


def _is_block(m: Dict[str, Any]) -> bool:
    """cr1#1293: a timed event with nobody else on it (the today feed's
    `solo`) is the owner's own time, never a meeting. The page's `isBlock`."""
    return m.get("solo") is True and not m.get("all_day")


def _block_words(blocks: List[Dict[str, Any]]) -> str:
    """The page's `blockWords`: "3 hours blocked for <title>" for one block,
    "... for your own work" for several; under an hour in minutes, else hours
    to the half hour."""
    mins = 0.0
    for m in blocks:
        s, e = _parse(m.get("start")), _parse(m.get("end"))
        d = (e - s).total_seconds() / 60 if s and e else 0
        mins += d if d > 0 else 0
    mins = math.floor(mins + 0.5)
    if mins < 60:
        span = f"{mins} minute" + ("" if mins == 1 else "s")
    else:
        h = math.floor(mins / 30 + 0.5) / 2
        span = (str(int(h)) if h == int(h) else str(h)) + (" hour" if h == 1 else " hours")
    return span + " blocked for " + (display_title(blocks[0].get("title"), kind="meeting", empty="") if len(blocks) == 1 else "your own work")


def _day_clash(today, plate, day: str, now: _dt.datetime, tz) -> Optional[Dict[str, Any]]:
    ms = [m for m in ((today or {}).get("meetings") or []) if isinstance(m, dict)
          and not m.get("all_day") and not _is_block(m) and m.get("start") and m.get("end") and _local_day(m.get("start"), tz) == day]
    ms.sort(key=lambda m: _parse(m["start"]) or now)
    ahead = [m for m in ms if (_parse(m["end"]) or now) > now]
    for i in range(len(ahead)):
        for j in range(i + 1, len(ahead)):
            if (_parse(ahead[j]["start"]) < _parse(ahead[i]["end"])) and not _same_meeting(ahead[i], ahead[j]):
                return {"kind": "overlap", "a": ahead[i], "b": ahead[j]}
    full = [m for k, m in enumerate(ms) if not any(_same_meeting(o, m) for o in ms[:k])]
    if len(full) >= SENT_FULL_DAY and ahead and isinstance(plate, dict) and plate.get("today") == day:
        due = [r for r in plate.get("rows") or [] if isinstance(r, dict) and not _late(r)
               and r.get("lane") not in ("chase", "wait") and r.get("due") and _day10(r.get("due")) == day]
        if due:
            return {"kind": "full", "row": due[0], "more": len(due) - 1, "meetings": full}
    return None


def _words(items: List[Any]) -> str:
    w = [re.sub(r"[\s.!?;:,]+$", "", str(x or "")) for x in items]
    w = [x for x in w if x]
    return " and ".join(w) if len(w) < 3 else ", ".join(w[:-1]) + ", and " + w[-1]


def _lead_words(lead: List[Dict[str, Any]]) -> str:
    """cr1#1290, the page's `leadWords`: the top ranked item due later this
    week is what the week is about, and the next ones are what today moves;
    a top item due today, past its date or undated is today's."""
    top = lead[0] or {}
    rest = [display_title((r or {}).get("title"), empty="") for r in lead[1:]]
    left = top.get("days_left")
    if isinstance(left, int) and not isinstance(left, bool) and left > 0:
        return ("This week is about " + display_title(top.get("title"), empty="")
                + (", due " + str(top["due_day"]) if top.get("due_day") else "")
                + (", and today moves " + _words(rest) if rest else ""))
    return "Today is about " + _words([display_title(top.get("title"), empty="")] + rest)


def sentence_parts(today: Optional[Dict[str, Any]], plate: Optional[Dict[str, Any]],
                   review: Optional[Dict[str, Any]], inbox: Optional[Dict[str, Any]], *,
                   day: str, now: _dt.datetime, tz) -> List[Dict[str, str]]:
    """The day as the Hub writes it: `[{part, text}]` for `about`, `need`,
    `clash` and `goal` (cr1#1294), in that order, the first capitalised. The page's
    `sentText(sentModel(S))` on a fresh morning (nothing pressed yet)."""
    if not today and not plate:
        return []
    wday = plate.get("today") if isinstance(plate, dict) and plate.get("today") else day
    about = None
    ab = (today or {}).get("about") if isinstance(today, dict) else None
    if isinstance(ab, dict) and ab.get("for_date") == wday and (ab.get("items") or []):
        about = {"said": True, "items": ab["items"]}
    if not about:
        focus = (plate.get("focus") or []) if isinstance(plate, dict) and plate.get("today") == day else []
        ms = [m for m in ((today or {}).get("meetings") or []) if isinstance(m, dict)
              and not m.get("all_day") and _local_day(m.get("start"), tz) == day]
        bs = [m for m in ms if _is_block(m)]
        ms = [m for m in ms if not _is_block(m)]
        lead = (plate.get("lead") or []) if isinstance(plate, dict) and plate.get("today") == day else []
        if lead:
            about = {"said": False, "lead": lead[:3]}
        elif focus:
            about = {"said": False, "focus": focus[:3]}
        elif ms or bs:
            about = {"said": False, "meetings": ms, "blocks": bs}
    need = None
    if isinstance(plate, dict) and plate.get("today") and plate.get("today") == day:
        need = len(needs_you(plate, review, inbox, day=day, meetings=(today or {}).get("meetings") if isinstance(today, dict) else None,
                             now_ms=_ms(now)))
    clash = _day_clash(today, plate, day, now, tz)
    # cr1#1294: the confirmed priorities with nothing open, the page's `goal`
    goals = [g for g in ((plate.get("goals") or []) if isinstance(plate, dict) and plate.get("today") == day else [])
             if isinstance(g, dict)]
    out: List[Dict[str, str]] = []
    if about:
        if about.get("lead"):
            out.append({"part": "about", "text": _lead_words(about["lead"])})
        else:
            if about["said"]:
                a = _words(about["items"])
            elif about.get("focus"):
                a = display_title((about["focus"][0] or {}).get("title"), empty="")
            else:
                n = len(about["meetings"])
                w = [f"{n} meeting" + ("" if n == 1 else "s")] if n else []
                if about.get("blocks"):
                    w.append(_block_words(about["blocks"]))
                a = " and ".join(w)
            out.append({"part": "about", "text": "Today is about " + a})
    if need is not None:
        out.append({"part": "need", "text": (f"{need} thing needs you" if need == 1 else f"{need} things need you")
                    if need else "nothing needs you"})
    if clash:
        if clash["kind"] == "overlap":
            t = (display_title(clash["a"].get("title"), kind="meeting", empty="") + " overlaps "
                 + display_title(clash["b"].get("title"), kind="meeting", empty="")
                 + " at " + _fmt_time(clash["b"].get("start"), tz))
        else:
            t = display_title(clash["row"].get("title"), empty="") + " is due on a day of " + str(len(clash["meetings"])) + " meetings"
        out.append({"part": "clash", "text": t})
    if goals:
        n = plate.get("n_goals")
        n = n if isinstance(n, int) and not isinstance(n, bool) and n >= len(goals) else len(goals)
        out.append({"part": "goal", "text": display_title(goals[0].get("statement"), empty="") + " has nothing open"
                    if n == 1 else f"{n} priorities have nothing open"})
    if out:
        out[0]["text"] = _cap(out[0]["text"])
    return out


# ---------------------------------------------------------------------------
# who it may go to: the owner's own business address, verified
# ---------------------------------------------------------------------------

#: cr1#1249 (Coord M30's call under ruling 245, 2026-12-01): native Gmail has
#: no "who am I" tool, so its address is confirmed from the From line of the
#: account's own Sent mail. The run reads the newest SENT_SAMPLE_MAX sent
#: messages; fewer than SENT_SAMPLE_MIN, or no single From holding more than
#: half of those read, confirms nothing.
SENT_SAMPLE_MAX = 20
SENT_SAMPLE_MIN = 3
#: Providers whose address can be confirmed from Sent mail: no whoami, and a
#: send tool the seam must still find on the bound server (Gmail's
#: `send_message`, cr1#1249's 2026-11-14 note). Their manifest `send` stays
#: false because the Zapier leg and the draft protocol branch on it; for the
#: morning message only, the seam's resolved send tool decides.
SENT_MAIL_PROVIDERS = ("gmail",)
#: cr1#1249: providers whose manifest `send` stays false (it gates every
#: seat's sending at once) but whose connector now carries a send tool beside
#: a whoami, so a `connector_asserted` binding on one may carry the morning
#: message alone; the seam must still find the send tool on that server.
#: Microsoft 365: `outlook_send_mail`, `get_me`, Mail.Send granted (2026-12-01).
SEAM_SEND_PROVIDERS = ("outlook",)


def _addr_of(v: Any) -> str:
    """The bare address in a From value (`Sam Sample <name@example.com>` or `name@example.com`), lowercased; '' when none."""
    s = str(v or "")
    m = re.search(r"<([^<>@\s]+@[^<>\s]+)>", s) or re.search(r"([^<>@\s,;\"']+@[^<>@\s,;\"']+)", s)
    return m.group(1).strip().lower().rstrip(".") if m else ""


def sent_mail_address(sent_from: Any) -> Dict[str, Any]:
    """`{ok, address, n, top}` or `{ok: False, reason: "address_unconfirmed", n, top}`.
    `sent_from` is the From line of each of the account's newest sent
    messages, newest first, as the run read them; only the first
    SENT_SAMPLE_MAX count. Confirmed only when at least SENT_SAMPLE_MIN were
    read and one address holds a strict majority of them. PURE."""
    rows = [_addr_of(x) for x in (sent_from if isinstance(sent_from, list) else [])[:SENT_SAMPLE_MAX]]
    n = len(rows)
    counts: Dict[str, int] = {}
    for a in rows:
        if a:
            counts[a] = counts.get(a, 0) + 1
    if not counts:
        return {"ok": False, "reason": "address_unconfirmed", "n": n, "top": 0}
    address, top = max(sorted(counts.items()), key=lambda kv: kv[1])
    if n < SENT_SAMPLE_MIN or top * 2 <= n:
        return {"ok": False, "reason": "address_unconfirmed", "n": n, "top": top}
    return {"ok": True, "address": address, "n": n, "top": top}


def owner_address(workspace_root, entities: Optional[dict] = None,
                  sent_from: Optional[List[Any]] = None) -> Dict[str, Any]:
    """`{ok, address, server_id, provider}` or `{ok: False, reason}`. The ONE
    business-primary account in the account map, not dialled off, with a
    binding whose address the connector itself returned
    (`connector_asserted`) on a backend whose manifest says it can send. Of
    several such bindings, the one on the declared mail server wins. READ
    ONLY."""
    import connector_config as cc
    from connector_adapters.capabilities import supports

    try:
        ent = entities if isinstance(entities, dict) else cc.load_entities(workspace_root)
    except Exception:  # noqa: BLE001
        return {"ok": False, "reason": "unreadable"}
    if not isinstance(ent, dict) or not ent:
        return {"ok": False, "reason": "unreadable"}
    prim = [a for a in cc.accounts(entities=ent) if a.get("role") == "business-primary"
            and cc._norm_addr(a.get("address"))]
    if len(prim) != 1:
        return {"ok": False, "reason": "no_owner_address"}
    acc = prim[0]
    address = cc._norm_addr(acc.get("address"))
    if not cc._dials_for(acc).get("surface"):
        return {"ok": False, "reason": "walled"}
    binds = [b for b in (acc.get("bindings") or []) if isinstance(b, dict) and b.get("server_id")
             and b.get("binding_verified") == cc.BINDING_CONNECTOR_ASSERTED]
    # cr1#1249: a Gmail binding is never connector_asserted (no whoami); it
    # counts only when the account's own Sent mail names this very address
    gmail = [b for b in (acc.get("bindings") or []) if isinstance(b, dict) and b.get("server_id")
             and str(b.get("provider") or "").lower() in SENT_MAIL_PROVIDERS and b not in binds]
    by_sent: List[Dict[str, Any]] = []
    if gmail:
        seen = sent_mail_address(sent_from)
        if seen.get("ok") and seen["address"] == address:
            by_sent = gmail
    if not binds and not by_sent:
        return {"ok": False, "reason": "address_unconfirmed" if gmail else "unverified_binding"}
    sendable = [b for b in binds if supports(b.get("provider"), "send", category="email")
                or str(b.get("provider") or "").lower() in SEAM_SEND_PROVIDERS] + by_sent
    if not sendable:
        return {"ok": False, "reason": "read_only"}
    try:
        row = cc.declared_backend("email", workspace_root, entities=ent, purpose="write")
    except Exception:  # noqa: BLE001
        row = None
    if cc.is_refused(row):
        # cr1#1877: a refused work mail sends nothing, never through another binding
        return {"ok": False, "reason": "refused", "line": row.get("line")}
    if not isinstance(row, dict) or not row.get("server_id"):
        # cr1#1877 slice 2 (151i): nothing set is asked for, never guessed
        return {"ok": False, "reason": "unset"}
    # cr1#1877 slice 2: only a binding on the work mail connector (its id or a
    # recorded alias) sends; never the first sendable binding as a guess
    ids = [str(i) for i in (row.get("server_ids") or [row["server_id"]]) if i]
    b = next((x for i in ids for x in sendable if x["server_id"] == i), None)
    if b is None:
        return {"ok": False, "reason": "not_bound"}
    return {"ok": True, "address": address, "server_id": str(b["server_id"]), "provider": b.get("provider")}


def _day_of(workspace_root, now: _dt.datetime) -> str:
    from day_intent import workspace_today
    return workspace_today(workspace_root, now=now).isoformat()


def day_state(workspace_root, day: str) -> Dict[str, Any]:
    """`{claim, sent}` for one workspace day: the digest this morning's plan
    claimed, and whether it went out. RAISES when the log cannot be read:
    every caller refuses then, so an unread log never sends twice."""
    from events_io import load_events_org_scoped

    out: Dict[str, Any] = {"claim": None, "sent": False}
    for ev in load_events_org_scoped(str(workspace_root), drop_personal=False)[0]:
        if not isinstance(ev, dict):
            continue
        d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
        if str(d.get("day") or "") != day:
            continue
        if ev.get("type") == CLAIM_TYPE and not out["claim"]:
            out["claim"] = d.get("digest")
        elif ev.get("type") == SENT_TYPE:
            out["sent"] = True
    return out


def sent_on(workspace_root, day: str) -> bool:
    """Has the morning message gone out (or been claimed) on this day. An
    unread log answers True: it never sends on a guess."""
    try:
        st = day_state(workspace_root, day)
    except Exception:  # noqa: BLE001
        return True
    return bool(st["sent"] or st["claim"])


#: cr1#1464 P3: a skip reason that is never news (another run already sent).
_QUIET_SKIPS = frozenset({"already_sent"})
#: How many workspace days back the health check looks for an unsent morning.
NOTICE_DAYS = 2
#: The health check's word for `busy` when nothing else sent that morning:
#: the lock was left over, not another run sending.
NOTICE_BUSY_LINE = ("An earlier run's lock was still in place, so nothing was sent. "
                    "If this is still here tomorrow, say `report a bug`.")
_DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August",
                "September", "October", "November", "December")


def unsent_notice(workspace_root, *, now_iso=None) -> Dict[str, Any]:
    """READ ONLY (cr1#1464 P3). The health check's line for the newest
    morning, within `NOTICE_DAYS`, whose email did not go out: `{line, day,
    reason}`, `line` empty when there is nothing to say. Before this,
    `morning_message_skipped` had no reader and the morning run says nothing
    in chat, so a morning email that never went out reached nobody.

    The newest day with any morning-message row decides: sent that day ->
    nothing; else the first skip reason that is news (`already_sent` never
    is). `busy` is said only when no run claimed that day, because a run that
    claimed it records its own outcome. Never raises; names no address."""
    empty = {"line": "", "day": None, "reason": None}
    try:
        import cockpit_helpers as ch
        from events_io import load_events_org_scoped

        root = Path(str(workspace_root))
        now = ch._now(now_iso)
        today = _dt.date.fromisoformat(_day_of(root, now))
        window = {(today - _dt.timedelta(days=n)).isoformat() for n in range(NOTICE_DAYS)}
        days: Dict[str, Dict[str, Any]] = {}
        for ev in load_events_org_scoped(str(root), drop_personal=False)[0]:
            if not isinstance(ev, dict) or ev.get("type") not in (SENT_TYPE, CLAIM_TYPE, SKIPPED_TYPE):
                continue
            d = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            day = str(d.get("day") or "")
            if day not in window:
                continue
            st = days.setdefault(day, {"sent": False, "claim": False, "reasons": []})
            if ev["type"] == SENT_TYPE:
                st["sent"] = True
            elif ev["type"] == CLAIM_TYPE:
                st["claim"] = True
            else:
                st["reasons"].append(str(d.get("reason") or ""))
        if not days:
            return empty
        day = max(days)
        st = days[day]
        if st["sent"]:
            return empty
        news = [r for r in st["reasons"] if r in SKIP_LINES and r not in _QUIET_SKIPS]
        reason = next((r for r in reversed(news) if r != "busy"), None)
        if reason is None and "busy" in news and not st["claim"]:
            reason = "busy"
        if reason is None:
            return empty
        when = _dt.date.fromisoformat(day)
        said = ("this morning" if when == today else
                f"on {_DAY_NAMES[when.weekday()]}, {_MONTH_NAMES[when.month - 1]} {when.day}")
        why = NOTICE_BUSY_LINE if reason == "busy" else SKIP_LINES[reason]
        return {"line": f"Your morning email from Command Room did not go out {said}. {why}",
                "day": day, "reason": reason}
    except Exception:  # noqa: BLE001 - the health check keeps what it knows
        return empty


def digest(plan: Dict[str, Any]) -> str:
    """The seal on a plan: what it says and to whom. A plan whose recipient,
    server, day, subject or body was changed after `plan_send` no longer
    matches its claim."""
    keys = ("purpose", "day", "to", "server_id", "subject", "body")
    if plan.get("sent_from") is not None:
        keys = keys + ("sent_from",)   # cr1#1249: the Sent-mail sample a Gmail plan rests on
    raw = json.dumps({k: plan.get(k) for k in keys}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def check_self_send(workspace_root, plan: Any, *, server_id: Optional[str] = None) -> Dict[str, Any]:
    """What `mail_seams(self_send=...)` asks before it lets send resolve on a
    silent fire. The plan is the morning message's; its recipient and server
    are the ones this code derives now from the account map (never taken
    from the plan); the resolved send tool is on that server; its day is
    today; it is the very plan `plan_send` claimed (its digest); nothing went
    out yet. `{ok, address}` or `{ok: False, reason}`. READ ONLY; never
    raises, and refuses whatever it cannot read."""
    try:
        if not isinstance(plan, dict) or plan.get("purpose") != PURPOSE or plan.get("send") is not True:
            return {"ok": False, "reason": "not_the_morning_message"}
        own = owner_address(workspace_root, sent_from=plan.get("sent_from"))
        if not own.get("ok"):
            return {"ok": False, "reason": own.get("reason")}
        if str(plan.get("to") or "").strip().lower() != own["address"] or plan.get("server_id") != own["server_id"]:
            return {"ok": False, "reason": "not_the_owner"}
        if server_id is not None and server_id != own["server_id"]:
            return {"ok": False, "reason": "not_the_owner"}
        today = _day_of(workspace_root, _dt.datetime.now(_dt.timezone.utc))
        if plan.get("day") != today:
            return {"ok": False, "reason": "not_today"}
        st = day_state(workspace_root, today)
        if st["sent"]:
            return {"ok": False, "reason": "already_sent"}
        if not st["claim"] or st["claim"] != digest(plan):
            return {"ok": False, "reason": "not_the_plan"}
        return {"ok": True, "address": own["address"]}
    except Exception:  # noqa: BLE001 - a check that cannot answer refuses
        return {"ok": False, "reason": "unreadable"}


# ---------------------------------------------------------------------------
# the message
# ---------------------------------------------------------------------------

def _clip(s: Any) -> str:
    s = " ".join(str(s or "").split())
    return s if len(s) <= LINE_CAP else s[:LINE_CAP - 1].rstrip() + "…"


def _list_titles(items: List[Dict[str, Any]]) -> List[str]:
    """The "Needs you" lines: each title as the Hub shows it (an Inbox line
    is mail, the rest are the owner's own words), and where two would read
    the same, those show their stored titles, so no two lines look alike
    (cr1#1591 review round 1)."""
    clean = [display_title(i.get("title"), kind="mail" if i.get("source") == "inbox" else "item", empty=NO_TITLE)
             for i in items]
    seen: Dict[str, int] = {}
    for t in clean:
        seen[t.lower()] = seen.get(t.lower(), 0) + 1
    return [(_cap(i.get("title") or "") or NO_TITLE) if seen[t.lower()] > 1 else t for i, t in zip(items, clean)]


def compose(parts: List[Dict[str, str]], items: List[Dict[str, Any]], url: str,
            brain_name: str = "") -> Dict[str, str]:
    """`{subject, body}`: the sentence first, then what needs the owner, then
    the link. Plain text and short lines, so a phone shows it as well as a
    desktop does; the subject alone tells the day's count. An item marked
    `personal` is listed only as "A personal item"."""
    need = next((p["text"] for p in parts if p["part"] == "need"), "")
    subject = "Your day: " + (need[:1].lower() + need[1:]) if need else "Your day"
    lines = []
    if parts:
        lines.append(_clip("; ".join(p["text"] for p in parts) + "."))
    if items:
        lines += ["", "Needs you:"]
        for i, t in zip(items[:ITEM_CAP], _list_titles(items[:ITEM_CAP])):
            title = PERSONAL_ITEM if i.get("personal") else t
            lines.append("- " + _clip(title))
        if len(items) > ITEM_CAP:
            lines.append(f"- and {len(items) - ITEM_CAP} more")
    lines += ["", "Open the Hub: " + url]
    if brain_name:
        lines += ["", brain_name]
    return {"subject": _clip(subject), "body": "\n".join(lines)}


def _personal_ids(root: Path) -> Optional[set]:
    """The commitments on the personal lane: in the owner's whole book but
    not in the organisation's view. None when that cannot be told, and then
    every commitment title is held back."""
    try:
        from events_io import load_events_org_scoped

        def ids(drop: bool) -> set:
            return {str((e.get("data") or {}).get("id")) for e in
                    load_events_org_scoped(str(root), drop_personal=drop)[0]
                    if isinstance(e, dict) and e.get("type") == "commitment" and (e.get("data") or {}).get("id")}
        return ids(False) - ids(True)
    except Exception:  # noqa: BLE001
        return None


def _hide_personal(plate: Any, personal: Optional[set]) -> Any:
    """The plate as the email may show it: a commitment on the personal lane
    keeps its place and its count, but its title reads "a personal item",
    in the list, in the day's first thing to move and in a clash. With
    `personal` unknown (None), every title is held back."""
    if not isinstance(plate, dict):
        return plate
    out = dict(plate)
    hidden = set()
    rows = []
    for r in plate.get("rows") or []:
        if isinstance(r, dict) and (personal is None or str(r.get("id")) in personal):
            hidden.add(r.get("title"))
            r = dict(r, title=PERSONAL_ITEM.lower(), personal=True)
        rows.append(r)
    out["rows"] = rows
    out["focus"] = [dict(f, title=PERSONAL_ITEM.lower()) if isinstance(f, dict)
                    and (personal is None or f.get("title") in hidden) else f for f in plate.get("focus") or []]
    # cr1#1290: the ranked top line reads the same way
    out["lead"] = [dict(f, title=PERSONAL_ITEM.lower()) if isinstance(f, dict)
                   and (personal is None or str(f.get("id")) in personal or f.get("title") in hidden) else f
                   for f in plate.get("lead") or []]
    # cr1#1294: a priority on the personal lane (the feed marks it), or any
    # priority while the personal lane is unknown, reads as a personal item
    out["goals"] = [dict(g, statement=PERSONAL_ITEM.lower()) if isinstance(g, dict)
                    and (personal is None or g.get("personal") is not False) else g
                    for g in plate.get("goals") or []]
    return out


class _Lock:
    """One morning message at a time on this computer: an exclusive lock
    file beside the log, reclaimed when older than `LOCK_STALE_S`.

    cr1#1464 P3: some folders refuse deletes (moves are allowed). Before
    this, the lock a run could not delete stayed, and every later morning
    found it, failed to delete it again and stopped as `busy`, so the owner
    never got the message again. Now a lock is always taken away by moving
    it aside under a unique name first (a move works on those folders too),
    then deleting the moved copy when the folder allows it. A reclaim checks
    the copy it moved: when that copy turns out fresh, another run took the
    lock in between, so it is put back and this run answers busy. Each lock
    carries its own token, and a run only ever removes the lock it wrote."""

    def __init__(self, root: Path):
        self.path = root / "_hq" / "data" / ".morning_message.lock"
        self.held = False
        self.token = ""

    def _move_aside(self) -> Optional[Path]:
        """Move the lock file to a unique name: the moved path, or None when
        it is gone already or the folder refuses the move too."""
        import time
        import uuid
        aside = self.path.with_name(f"{self.path.name}.stale.{int(time.time() * 1000)}-{uuid.uuid4().hex[:8]}")
        try:
            self.path.rename(aside)
        except OSError:
            return None
        return aside

    @staticmethod
    def _drop(moved: Path) -> None:
        try:
            moved.unlink()
        except OSError:
            pass  # a folder that refuses deletes keeps the moved copy; cleanup archives `*.lock.stale.*`

    def _reclaim(self) -> bool:
        """Take away a stale lock. False when it could not be moved, or when
        the lock moved was fresh (another run's): that one is put back."""
        import time
        moved = self._move_aside()
        if moved is None:
            return not self.path.exists()
        try:
            fresh = time.time() - moved.stat().st_mtime <= LOCK_STALE_S
        except OSError:
            fresh = False
        if fresh:
            if not self.path.exists():
                try:
                    moved.rename(self.path)
                except OSError:
                    pass
            return False
        self._drop(moved)
        return True

    def __enter__(self):
        import os
        import time
        import uuid
        for _ in range(3):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                token = f"{os.getpid()}-{uuid.uuid4().hex}"
                os.write(fd, token.encode())
                os.close(fd)
                self.held, self.token = True, token
                return self
            except FileExistsError:
                try:
                    age = time.time() - self.path.stat().st_mtime
                except OSError:
                    continue  # it went away between the two calls: try again
                if age > LOCK_STALE_S and self._reclaim():
                    continue
                return self
        return self

    def __exit__(self, *exc):
        if not self.held:
            return False
        try:
            mine = self.path.read_text(encoding="utf-8") == self.token
        except OSError:
            mine = False
        if mine:
            moved = self._move_aside()
            if moved is not None:
                self._drop(moved)
        return False


def hub_address(workspace_root) -> Dict[str, Any]:
    """READ. `{found, url}`: the Hub page whose `feed/inbox` the morning run
    reads before it plans the message (`cockpit_helpers.hub_pointer`'s
    address; the brief's own last line stays that helper's). Never raises."""
    try:
        import cockpit_helpers as ch
        p = ch.hub_pointer(workspace_root)
        return {"found": bool(p.get("found")), "url": p.get("url")}
    except Exception:  # noqa: BLE001
        return {"found": False, "url": None}


def plan_send(workspace_root, *, now_iso=None, meetings: Optional[List[Dict[str, Any]]] = None,
              inbox: Optional[Dict[str, Any]] = None, sent_from: Optional[List[Any]] = None) -> Dict[str, Any]:
    """A WRITER. This morning's message, planned and CLAIMED: `{send: True,
    purpose, day, to, server_id, provider, subject, body, n_need}` or
    `{send: False, reason, line, day}`.

    The claim (`morning_message_claimed` with the plan's `digest`) is written
    under a lock before anything can be sent, so two runs on one computer
    never both send, and the seam sends only this exact plan. A claimed day
    is not planned again, even when its send then failed: at most one
    message a day. It builds the plate (`cockpit_helpers.feed_plate`, which
    mints display numbers). `meetings` is the calendar the run read; a
    meeting on a personal calendar never reaches the email. `inbox` is the
    Hub's `feed/inbox` document as read, or null (the count then leaves the
    Inbox out, as the page does without that feed). `sent_from` (cr1#1249):
    on a Gmail seat, the From line of each of the account's newest sent
    messages as the run read them (see `sent_mail_address`); the plan carries
    it, sealed, so the seam and the record re-derive the same address.
    Nothing is sent here."""
    import cockpit_helpers as ch
    from event_gate import append_event

    root = Path(str(workspace_root))
    try:
        now = ch._now(now_iso)
        day = _day_of(root, now)
    except Exception:  # noqa: BLE001
        return {"send": False, "purpose": PURPOSE, "reason": "unreadable", "line": SKIP_LINES["unreadable"],
                "day": None}

    def skip(reason: str) -> Dict[str, Any]:
        out = {"send": False, "purpose": PURPOSE, "reason": reason, "line": skip_line(reason, root), "day": day}
        if reason in MAIL_ASK_LINES:   # cr1#2416: said at the end of the brief, never a silent skip
            out["ask"] = MAIL_ASK_LINES[reason]
        return out

    with _Lock(root) as lock:
        if not lock.held:
            return skip("busy")
        try:
            if sent_on(root, day):
                return skip("already_sent")
            hub = ch.hub_pointer(root)
            if not hub.get("found"):
                return skip("no_hub")
            sample = [str(x)[:320] for x in sent_from[:SENT_SAMPLE_MAX]] if isinstance(sent_from, list) else None
            own = owner_address(root, sent_from=sample)
            if not own.get("ok"):
                if own.get("reason") == "refused":
                    # cr1#1877: the refusal's own line, said as it is
                    return dict(skip("refused"), line=str(own.get("line") or SKIP_LINES["refused"]))
                return skip(own.get("reason") or "no_owner_address")
            tz = ch._workspace_tz(root)
            plate = ch.feed_plate(root, now_iso=now_iso)
            try:
                review = ch.feed_review(root, now_iso=now_iso)
            except Exception:  # noqa: BLE001 - the page without its Review feed
                review = None
            business = [m for m in meetings or [] if isinstance(m, dict)
                        and str(m.get("calendar") or "").lower() != "personal"]
            today = ch.feed_today(root, business, now_iso=now_iso)
            inbox = inbox if isinstance(inbox, dict) else None
            plate = _hide_personal(plate, _personal_ids(root))
            parts = sentence_parts(today, plate, review, inbox, day=day, now=now, tz=tz)
            items = needs_you(plate, review, inbox, day=day, meetings=(today or {}).get("meetings"), now_ms=_ms(now))                 if (isinstance(plate, dict) and plate.get("today") == day) else []
            import connector_config as cc
            try:
                brain = str(((cc.load_entities(root) or {}).get("entities") or {}).get("workspace", {})
                            .get("brain_name") or "")
            except Exception:  # noqa: BLE001
                brain = ""
            msg = compose(parts, items, hub["url"], brain)
            plan = {"send": True, "purpose": PURPOSE, "day": day, "to": own["address"],
                    "server_id": own["server_id"], "provider": own.get("provider"), "subject": msg["subject"],
                    "body": msg["body"], "n_need": len(items)}
            if sample is not None and str(own.get("provider") or "").lower() in SENT_MAIL_PROVIDERS:
                plan["sent_from"] = sample
            append_event(root / "_hq" / "data" / "events.jsonl",
                         {"type": CLAIM_TYPE, "source_skill": SOURCE_SKILL,
                          "data": {"day": day, "digest": digest(plan)}}, holder="morning_message")
            return plan
        except Exception:  # noqa: BLE001 - a plan that cannot be built sends nothing
            return skip("unreadable")


def record(workspace_root, plan: Optional[Dict[str, Any]], *, sent: bool, via: Optional[str] = None,
           reason: Optional[str] = None, now_iso=None) -> Dict[str, Any]:
    """A WRITER. One row for the morning: `morning_message_sent` `{day, to,
    via, subject, n_need}` once the claimed plan went out (refused for any
    plan that is not the day's claim, or not to the owner), else
    `morning_message_skipped` `{day, reason}`, naming no address. A second
    `sent` for the same day writes nothing."""
    from event_gate import append_event

    plan = plan if isinstance(plan, dict) else {}
    root = Path(str(workspace_root))
    day = plan.get("day")
    if not day:
        import cockpit_helpers as ch
        day = _day_of(root, ch._now(now_iso))
    if sent:
        try:
            st = day_state(root, day)
        except Exception:  # noqa: BLE001
            return {"ok": False, "written": False, "reason": "unreadable"}
        if st["sent"]:
            return {"ok": True, "written": False, "reason": "already_sent"}
        own = owner_address(root, sent_from=plan.get("sent_from"))
        if plan.get("send") is not True or not own.get("ok") \
                or str(plan.get("to") or "").strip().lower() != own["address"]:
            return {"ok": False, "written": False, "reason": "not_the_owner"}
        if not st["claim"] or st["claim"] != digest(plan):
            return {"ok": False, "written": False, "reason": "not_the_plan"}
        data = {"day": day, "to": own["address"], "via": via or "native", "subject": plan.get("subject"),
                "n_need": plan.get("n_need")}
        etype = SENT_TYPE
    else:
        why = reason or plan.get("reason") or "send_failed"
        data = {"day": day, "reason": why if why in SKIP_LINES else "send_failed"}
        if data["reason"] == "refused" and plan.get("line"):
            data["line"] = str(plan.get("line"))[:300]   # cr1#1877: the refusal's own line
        etype = SKIPPED_TYPE
    append_event(root / "_hq" / "data" / "events.jsonl",
                 {"type": etype, "source_skill": SOURCE_SKILL,
                  "data": {k: v for k, v in data.items() if v not in (None, "")}},
                 holder="morning_message")
    return {"ok": True, "written": True, "type": etype}
