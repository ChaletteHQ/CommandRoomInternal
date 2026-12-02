"""The Update's device-line tokens: one rule, read by the door and the script (slimming P2).

The door's `plan script hub_update <verb>` renders a value only when it
matches here, and `hub_update.py` refuses one that does not, so a line the
door renders is never a line the script refuses. Each pattern is matched
WHOLE (`fullmatch`): a `$` anchor also matches before a final newline,
which would split a start line in two (P04 second review M1).
Standard library only: the script imports it on the computer.
"""
from __future__ import annotations

import re

#: A run id: a letter first, then 7 to 79 letters, digits, `_` or `-`. Every
#: id made today fits: `update-<hex>`, `morning-<hex>` (the helpers) and
#: `page-update-<b36>`, `page-morning-<b36>` (the page).
RUN_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{7,79}")
#: An input file's digest: a full SHA-256, 64 lowercase hex, never a prefix.
SHA_RE = re.compile(r"[0-9a-f]{64}")
#: The boot's nonce (158gi): exactly 16 lowercase hex.
NONCE_RE = re.compile(r"[0-9a-f]{16}")


def whole(pattern: "re.Pattern[str]", value: object) -> bool:
    """True when `value` is a string the pattern matches whole."""
    return isinstance(value, str) and pattern.fullmatch(value) is not None
