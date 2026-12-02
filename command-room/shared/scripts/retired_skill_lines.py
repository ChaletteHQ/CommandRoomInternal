#!/usr/bin/env python3
"""The one sentence Command Room says for a retired skill's old phrase (cr1#552).

THE RULING (the owner, 2026-10-28, settled in the triage review of
2026-11-06). Three skills are retired: `show-my-list` (the discuss-later list,
drain-only since MLK1), `balance` (the personal white-space surface) and
`board-pack-assembler`. Their folders are gone. A phrase a customer learned
still gets an answer, one sentence, from the skill that owns the phrase now:
`show-my-reminders` for the list and the mute ledger (the other personal
lane), `workspace-manager` for the other two (the catch-all). This module is
where the sentences live, so the skills, the update bridge and the suite read
one copy.

cr1#1102 (the owner, 2026-11-14) retired two more: `level-up-command-room`,
which only ever answered the dashboards sentence, and `log-resolution`, which
caught the per-click prompt of a dashboard no version still ships. Both
folders are gone and `workspace-manager` answers their phrases.

cr1#2186 (the owner, 2026-12-01) retired the nightly chat capture,
`session-sweep`, and its 60-day catch-up, `session-backfill`: no Claude chat
can read other chats, scheduled or typed. Both folders are gone and
`workspace-manager` answers their phrases with the sentence the capture
already said when it could not read (cr1#1489), and reads and writes nothing.

Shape borrowed from `level_up_lines` (the retired dashboards): constants, no
workspace access, nothing in the text that names a file, a script or an event.
3.10-safe, stdlib only.
"""

from __future__ import annotations

from typing import Dict

from level_up_lines import DASHBOARDS_IN_CHAT

#: The three retired skills and the skill that answers their phrases now.
RETIRED_SKILLS: Dict[str, str] = {
    "show-my-list": "show-my-reminders",
    "balance": "workspace-manager",
    "board-pack-assembler": "workspace-manager",
    "level-up-command-room": "workspace-manager",
    "log-resolution": "workspace-manager",
    "session-sweep": "workspace-manager",
    "session-backfill": "workspace-manager",
}

#: `show my list` and its family. The items that were still open were moved
#: by the update bridge (`release_actions.discuss_list_retired_v1`), so the
#: sentence can say where they went.
DISCUSS_LIST_RETIRED = (
    "Your discuss-later list is retired. Anything still on it became a note "
    "on its person or project, or a task on My Plate, the last time Command "
    "Room updated. Say `what's on my plate` for your tasks, or `show my "
    "reminders` for your reminders."
)

#: `balance check` and its family.
BALANCE_RETIRED = (
    "Balance is retired. Say `who should I reach out to` for the people worth "
    "a note this week, or `remind me about [thing] on [day]` to keep a "
    "personal evening in view."
)

#: `build the board pack` and its family, the tune and customize phrases
#: included.
BOARD_PACK_RETIRED = (
    "The board pack is retired. Say `board update` for a board memo in your "
    "voice, or `one-pager on [topic]` for a one-page brief."
)

#: `level up command room` and every sidebar-dashboard phrase. The sentence
#: is the dashboards sentence itself, so the retired skill and the update
#: bridge keep saying one thing.
LEVEL_UP_RETIRED = DASHBOARDS_IN_CHAT

#: `log resolved: [id]`, the per-click prompt an old dashboard sends. Nothing
#: is closed from it: the id came from a page that no longer refreshes.
LOG_RESOLUTION_RETIRED = (
    "That button is from an older dashboard and no longer closes anything. "
    "Say `triage my commitments` to close it from your list, or tell me what "
    "you finished."
)

#: `sweep my chats`, `catch up my chat history`, `backfill my history` and
#: their family (cr1#2186). The capture's own no-reader sentence, verbatim:
#: nothing is read and nothing is written.
CHAT_CAPTURE_RETIRED = (
    "Reading past chats is not available in this version of the Claude app."
)

_LINES: Dict[str, str] = {
    "show-my-list": DISCUSS_LIST_RETIRED,
    "balance": BALANCE_RETIRED,
    "board-pack-assembler": BOARD_PACK_RETIRED,
    "level-up-command-room": LEVEL_UP_RETIRED,
    "log-resolution": LOG_RESOLUTION_RETIRED,
    "session-sweep": CHAT_CAPTURE_RETIRED,
    "session-backfill": CHAT_CAPTURE_RETIRED,
}


def line_for(skill: str) -> str:
    """The sentence for a retired skill's phrase; "" for a skill that is not
    retired, so a caller surfaces nothing rather than inventing a line."""
    return _LINES.get(str(skill or "").strip(), "")


def owner_of(skill: str) -> str:
    """The skill that answers a retired skill's phrases; "" when not retired."""
    return RETIRED_SKILLS.get(str(skill or "").strip(), "")


__all__ = [
    "BALANCE_RETIRED", "BOARD_PACK_RETIRED", "CHAT_CAPTURE_RETIRED",
    "DISCUSS_LIST_RETIRED",
    "LEVEL_UP_RETIRED", "LOG_RESOLUTION_RETIRED",
    "RETIRED_SKILLS", "line_for", "owner_of",
]
