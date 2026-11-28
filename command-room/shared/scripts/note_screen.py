#!/usr/bin/env python3
"""The screen every Add context runs before a note is filed (S3r-9a).

READ ONLY: it reads who is hidden and writes nothing, so it sits on the read
door (`workspace_access.RUN_HELPER_ALLOWLIST`, decision 158bx M2).

`screen_note_words(workspace_root, text, stored=None)` answers `None` when the
words name nobody hidden, else one refusal, `{status, line, paired_line,
ok: False}`:
  `note_held`         the words name someone the owner keeps off limits or
                      personal (`followup_draft.hidden_reason`, prose mode);
  `note_held_unread`  who is hidden cannot be read, or the screen raised;
  `note_held_marks`   more runs of invisible marks than the screen can judge
                      (`MAX_MARK_RUNS`), so it holds the note (fails closed).
All fail closed and name no one. They are their own words, registered as
refusals in `apply_audit` (158bx M3): never `held`, `mute_ledger.hold_item`'s
success word. `line` is said when the note was the whole write; `paired_line`
when the note rode an action that still ran (158cg M3).

THE READINGS (158bx M1, 158cg M2, 158dc). An invisible mark (`MARKS`: Unicode
format characters, variation selectors, the combining grapheme joiner and
the rest of the default-ignorable set, 158cg SHOULD 1) prints nothing, so a
run of them can stand for no space (a name split, "Ly<SHY>ra") or for a space
(two words joined, "Ask<ZWSP>Lyra"), and one pasted text can hold both. Each
LIVE run (a letter or digit on both sides, combining marks skipped) is
judged both ways: every drop/space choice across them, 2^k readings for k
live runs, up to `MAX_MARK_RUNS`, judged lazily so the first hit holds. Any
other run (beside a space, an emoji, the start or the end) reads the same
either way and is dropped, so an emoji's variation selector or a pasted
direction mark never counts (158dc MUST 1). Control characters read as a
space. Past the bound the note is held.

THE STORED WORDS (158cg M1). A writer may store the words cut (at
`commitment_state.NOTE_CAP`), and a cut inside a word can leave a hidden
first name at the end ("...Lyrae" cut to "...Lyra"). A caller that stores a
cut passes it as `stored`, and it is judged in the same readings.

Callers: `commitment_state.add_commitment_note(..., screen_hidden=True)` (the
chat and the Hub's Add context), `cockpit_helpers.apply_commitment_choices`'
older `context` verb, and the apply-choices chat widget's Add context (its
orphan-note capture and a note paired with an action), through the read door.
"""
from __future__ import annotations

import itertools
import unicodedata
from typing import Any, Dict, Iterator, List, Optional

STATUS_HELD = "note_held"
STATUS_HELD_UNREAD = "note_held_unread"
STATUS_HELD_MARKS = "note_held_marks"
STATUSES = (STATUS_HELD, STATUS_HELD_UNREAD, STATUS_HELD_MARKS)

#: The most runs of invisible marks judged both ways (2^8 = 256 readings).
MAX_MARK_RUNS = 8

NOTE_HELD_LINE = ("That note names someone you keep off limits or personal, so it was not added; "
                  "nothing was written.")
NOTE_HELD_UNREAD_LINE = ("Who is off limits or personal cannot be read right now, so the note was not "
                         "added; nothing was written.")
NOTE_HELD_MARKS_LINE = ("That note has more hidden characters than can be checked, so it was not added; "
                        "nothing was written.")
#: 158cg M3: a note paired with an action. The action was saved; the note was not.
NOTE_HELD_PAIRED_LINE = ("That note names someone you keep off limits or personal, so it was not saved; "
                         "the rest of what you chose was saved.")
NOTE_HELD_PAIRED_UNREAD_LINE = ("Who is off limits or personal cannot be read right now, so the note was "
                                "not saved; the rest of what you chose was saved.")
NOTE_HELD_PAIRED_MARKS_LINE = ("That note has more hidden characters than can be checked, so it was not "
                               "saved; the rest of what you chose was saved.")

#: The Unicode default-ignorable code points (DerivedCoreProperties), a fixed
#: table because Python has no such property; every `Cf` character counts too.
_IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
    (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164),
    (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)


def is_mark(ch: str) -> bool:
    """An invisible mark the readings judge both ways. Pure."""
    o = ord(ch)
    return unicodedata.category(ch) == "Cf" or any(a <= o <= b for a, b in _IGNORABLE)


def _anchor(ch: str) -> bool:
    """A letter or digit as the screen's fold reads it (158ea): the fold is
    NFKD, so a compatibility character counts by what it folds to (the
    trade mark sign folds to "TM", the kilogram sign to "kg"); a combining
    accent is folded away, so it never stands between a run and its
    letter. Pure."""
    return any(c.isalnum() for c in unicodedata.normalize("NFKD", ch))


def _pieces(text: Any):
    """The words cut at each run of marks, and for each run whether it is
    LIVE: a letter or digit on both sides of it, skipping combining marks
    (158dc MUST 1). Only a live run can join or split a word, so only a live
    run is judged both ways; any other run reads the same either way and is
    dropped. Control characters read as a space. k runs give k + 1 pieces and
    k flags. Pure."""
    raw = str(text or "")
    out, cur, lives, in_run = [], [], [], False

    def side(k: int, step: int) -> str:
        while 0 <= k < len(raw) and (is_mark(raw[k]) or unicodedata.combining(raw[k])
                                       or unicodedata.category(raw[k]) in ("Mn", "Mc", "Me")):
            k += step
        return raw[k] if 0 <= k < len(raw) else ""

    for k, ch in enumerate(raw):
        if is_mark(ch):
            if not in_run:
                out.append("".join(cur))
                cur, in_run = [], True
                end = k
                while end < len(raw) and is_mark(raw[end]):
                    end += 1
                lives.append(_anchor(side(k - 1, -1)) and _anchor(side(end, 1)))
            continue
        in_run = False
        cur.append(ch if ch.isprintable() else " ")
    out.append("".join(cur))
    return out, lives


def live_runs(text: Any) -> int:
    """How many runs of marks can change a reading. Pure."""
    return sum(_pieces(text)[1])


def iter_readings(text: Any) -> Iterator[str]:
    """Every reading of `text`, lazily: each live run dropped or read as a
    space, every other run dropped. The caller checks `live_runs` against
    `MAX_MARK_RUNS` first. Pure."""
    parts, lives = _pieces(text)
    seen = set()
    choices = [("", " ") if live else ("",) for live in lives]
    for joins in itertools.product(*choices):
        s = parts[0] + "".join(j + p for j, p in zip(joins, parts[1:]))
        s = " ".join(s.split())
        if s not in seen:
            seen.add(s)
            yield s


def readings(text: Any) -> Optional[List[str]]:
    """Every reading of `text`; `None` past `MAX_MARK_RUNS` live runs. Pure."""
    if live_runs(text) > MAX_MARK_RUNS:
        return None
    return list(iter_readings(text))


def _refusal(status: str) -> Dict[str, Any]:
    """The refusal for `status`, each written out, so the outcome census
    (`apply_census_lib`, FS-18) reads every word this screen can answer."""
    if status == STATUS_HELD:
        return {"status": STATUS_HELD, "line": NOTE_HELD_LINE, "paired_line": NOTE_HELD_PAIRED_LINE, "ok": False}
    if status == STATUS_HELD_MARKS:
        return {"status": STATUS_HELD_MARKS, "line": NOTE_HELD_MARKS_LINE,
                "paired_line": NOTE_HELD_PAIRED_MARKS_LINE, "ok": False}
    return {"status": STATUS_HELD_UNREAD, "line": NOTE_HELD_UNREAD_LINE,
            "paired_line": NOTE_HELD_PAIRED_UNREAD_LINE, "ok": False}


def screen_note_words(workspace_root, text: Any = "", stored: Any = None) -> Optional[Dict[str, Any]]:
    """READ. `None`, or the refusal (see the module doc). Writes nothing."""
    try:
        texts = [t for t in (text, stored) if t is not None]
        if any(live_runs(t) > MAX_MARK_RUNS for t in texts):
            return _refusal(STATUS_HELD_MARKS)
        import followup_draft as _fd

        hw = _fd.hidden_words(workspace_root)
        if hw is None:
            return _refusal(STATUS_HELD_UNREAD)
        for t in texts:
            for reading in iter_readings(t):  # lazily: the first hit holds (158dc N1)
                if _fd.hidden_reason([reading], hw) is not None:
                    return _refusal(STATUS_HELD)
    except Exception:  # noqa: BLE001 - a screen that cannot run files nothing
        return _refusal(STATUS_HELD_UNREAD)
    return None
