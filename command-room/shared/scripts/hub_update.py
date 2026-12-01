#!/usr/bin/env python3
"""The Hub Update script (S1 5.3, D9): the device half (S1 P05).

One file, standard library only, run from the folder's runtime
(`_hq/.cache/cr-runtime/<version>/shared/scripts/`) on the computer, started
through the door's `plan script hub_update <verb>` form:

    <python> <runtime>/shared/scripts/hub_update.py <verb> [--in <file>] [--sha <hex>]
        [--out <folder>] [--run-id <id>]

Every book write goes through the door's writers (`update_claim`,
`update_save`, `update_build`, `update_finish`, `receipts:log_fire_stopped`);
every page write is a batch a writer planned, printed for the run to send.
This file writes only its own run state, in the computer's temporary folder,
never in the workspace.

Device verbs (writes in brackets):

    boot                     (nothing) finds the folder and runtime, asks the
                             fire's guards and the Hub's address, answers the
                             runtime, hash, address, landing folder and nonce.
    claim [--again]          (update_claim) checks in1, prints WRITES.
    run [--continue]         (update_save, update_build) checks in2, prints
                             RESULTS, then `next` or the rebuild.
    vet                      (nothing) after the connector part: checks in3
                             and its results against the presses the save
                             handed over, before step 3 writes any (S1-P21).
    build                    (update_build) the rebuild, or the rest of it;
                             after the connector part, the results `vet` took
                             whose STEP3 entry landed (cland's in3, 158lz).
    part N                   (nothing) one padded `refresh_part`.
    finish sent|notsent|none (receipt) `update_finish`; empties the landing.
    fail CODE                (receipt) `update_finish` with the error.
    stop CODE                (stop row) `receipts:log_fire_stopped`.

Input files (Q1 (a)): the run commits `in1.json`, `in2.json`, `in3.json`
into `<land_dir>/<run_id>/`; each is checked for its hash, run id, nonce,
address, runtime and age before anything is written, and a refused input
writes nothing.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import os
import re
import secrets
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# ---------------------------------------------------------------------------
# constants (S1 5.18)
# ---------------------------------------------------------------------------

#: the quick and slow call budgets (5.18, 5.19)
DEVICE_CALL_BUDGET_S = 80
DEVICE_SLOW_BUDGET_S = 160
#: a rebuild part starts in a quick call only with this much left (5.19)
QUICK_PART_MIN_S = 40
#: a slow call starts another rebuild hop only with this much left (5.18)
UPDATE_BUILD_RESERVE_S = 140
#: the door's own cut, and the most any one door call is given (5.19)
DOOR_CUT_S = 150
#: the input hand-off (5.5, 5.18)
INPUT_WAIT_S = 15
INPUT_POLL_S = 0.5
INPUT_MAX_AGE_S = 300
INPUT_SWEEP_AGE_S = 3600
#: a `made_at` this far ahead of the computer's clock is logged, not refused
#: (coordinator answer 2 on the P05/P08 paper; 5.11's beat rule)
CLOCK_SKEW_LOG_S = 60
#: Q1 (a), probe C: the computer's temp folder holds the inputs only once
#: probe C says the commit tool can write there; until then the synced
#: folder's cache does, emptied at the end through the door's `remove`.
HUB_INPUT_IN_TEMP = False
LAND_REL = "_hq/.cache/hub-in"
#: an answer this long is saved to a file by the cloud tool
PAD_TO = 70_000
#: a device answer is cut here (5.18)
DEVICE_ANSWER_CUT = 262_144
#: at most this many rebuild hops in one call (T3's bound, kept)
BUILD_HOPS_MAX = 6
TASK_ID_DEFAULT = "cockpit-update"
ORCH_REL = "skills/enable-command-room-schedules/references/orchestrator-cockpit-update.md"
HOLDER_REL = "_hq/.system/schedule_holder.json"
CH = "cockpit_helpers:"
INPUT_NAMES = ("in1.json", "in2.json", "in3.json")
#: a landing file, or the aside a refused delete left of one (M2)
LANDING_NAME_RE = re.compile(r"in[123]\.json(\.stale\..+)?")
FINISH_WORDS = {"sent": True, "notsent": False, "none": None}
FAIL_LINES = {
    "input_failed": "The run's input did not reach the computer whole, so nothing was saved.",
    "claim_refused": "The page refused this run's claim of the waiting changes, so nothing was saved.",
    "batch_failed": "The rebuilt documents could not be sent to the page.",
    "unpack_failed": "The rebuilt documents did not arrive whole, so nothing was sent.",
    "stopped": "The update stopped at a step that failed.",
}
#: the verbs that run against the slow budget
SLOW_VERBS = ("build",)
#: S1-P06 (5.18), the save's budget inside a device `run`: the quick call's,
#: and the slow `run --continue`'s. They are cockpit_helpers'
#: UPDATE_SAVE_BUDGET_S and UPDATE_SAVE_SLOW_BUDGET_S, and HUBSCRIPT1 pins
#: them equal (this process never imports the helpers).
SAVE_BUDGET_S = 50
SAVE_SLOW_BUDGET_S = 90
#: S1 P09: what TS's `cbeat --slow` takes as `--next`, the device's answer
SLOW_NEXT = ("continue", "build")
#: S1 P09 round 5 (the S2 paper's connector guard, approved by Mac
#: coordinator 3): False sends a run whose waiting presses include one the
#: save hands to the connector part (an inbox send, draft or other inbox
#: press, or a "Missed something?") down today's slow path, from `c1`,
#: before the claim, so nothing is written. A second send is a MUST class
#: and the script path's connector end (P21) is new. Set it True in a
#: release only after P21's connector end passes a person check on a real
#: seat; that one line is the whole switch.
SCRIPT_TAKES_CONNECTOR_PART = False
#: the door's two preflight refusals, whose contract is "retry the SAME
#: command" (workspace_access); a finish or fail they refuse is not the end (S8)
DOOR_RETRY_REASONS = ("no_workspace_on_this_host", "folder_not_attached")


# ---------------------------------------------------------------------------
# output
# ---------------------------------------------------------------------------

class Done(Exception):
    """A verb's end: its answer is printed by `main`."""

    def __init__(self, answer: Dict[str, Any], code: int = 0):
        super().__init__(answer.get("reason") or "")
        self.answer = answer
        self.code = code


def _line(tag: str, obj: Any) -> str:
    return tag + " " + json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _pad(text: str) -> str:
    """Padded so the cloud tool saves the answer to a file (never read)."""
    return text + ("." * (PAD_TO - len(text)) + "\n" if len(text) < PAD_TO else "")


def _iso(when: Optional[float] = None) -> str:
    t = time.time() if when is None else when
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_ts(value: Any) -> Optional[float]:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            when = _dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return when.timestamp() if when.tzinfo is not None else None  # N2: a naive time is not trusted
    return None


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

class Run:
    """One verb's run on the computer: the door, the clock, the run's state."""

    def __init__(self, verb: str, opts: Dict[str, Any]):
        self.verb = verb
        self.opts = opts
        self.t0 = time.monotonic()
        self.budget = call_budget(verb, opts)
        self.lines: List[str] = []
        self.secs: Dict[str, float] = {}
        self.unemptied: List[str] = []
        # cr1#2184 review M1: a refused delete in boot's sweep stops the deleting for the whole
        # boot (one refusal, one line per boot, DEL1 140h), not for one run folder only
        self.sweep_refused = False
        import workspace_access as wa

        self.wa = wa
        self.ctx = wa.resolve(start=None)
        if not self.ctx.get("vm_path") or self.ctx.get("mode") == getattr(wa, "CONTAINER", "container"):
            raise Done({"ok": False, "reason": "no_workspace_on_this_host",
                        "line": "This step runs on the computer that holds the folder."}, 2)
        self.ws = Path(str(self.ctx["vm_path"]))
        key = sha256_hex(str(self.ws.resolve()).encode("utf-8"))[:16]
        self.key = key
        self.state_dir = _tmp_base() / ("cr-hub-" + key)
        if _unc(_tmp_base()) or _inside(self.state_dir, self.ws):  # M1: the same fence as --out
            raise Done({"ok": False, "reason": "temp_folder_inside_workspace"}, 2)
        self.state_dir.mkdir(parents=True, exist_ok=True)

    # -- the clock --
    def left(self) -> float:
        return self.budget - (time.monotonic() - self.t0)

    def part_budget(self) -> float:
        """S3 (5.19): each part's `budget_s`, of what the call has left, so a
        part stops before the door's cut kills the call and its answer."""
        return round(max(5.0, self.left() - 10.0), 1)

    # -- the door --
    def door(self, verb: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """ONE door call; its envelope, or `{ok: false}` with a reason."""
        timeout = int(max(5, min(DOOR_CUT_S, self.left())))
        t = time.monotonic()
        try:
            fn = self.wa.run_writer if verb == "writer" else self.wa.run_helper
            env = fn(name, args, ctx=self.ctx, timeout_s=timeout)
        except Exception as exc:  # noqa: BLE001 - every way the door fails is one answer
            env = {"ok": False, "reason": "door_raised:" + type(exc).__name__}
        self.secs[name.split(":")[-1]] = round(self.secs.get(name.split(":")[-1], 0.0) + time.monotonic() - t, 2)
        return env if isinstance(env, dict) else {"ok": False, "reason": "door_no_answer"}

    @staticmethod
    def result(env: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        res = env.get("result") if env.get("ok") else None
        return res if isinstance(res, dict) else None

    @staticmethod
    def said_no(env: Dict[str, Any]) -> str:
        if not env.get("ok"):
            return str(env.get("line") or env.get("reason") or "The door refused the call.")
        res = env.get("result")
        if isinstance(res, dict) and res.get("ok") is False and not res.get("token"):
            return str(res.get("line") or "The call answered no.")
        return ""

    def need_identity(self) -> None:
        if not os.environ.get("CR_WRITER_ID") or not os.environ.get("CR_WRITER_DERIVATION"):
            raise Done({"ok": False, "reason": "no_identity",
                        "line": "Start this step with the line the door rendered, exactly as printed."}, 2)

    # -- the run's state, outside the workspace (R5.1) --
    def state_path(self, name: str) -> Path:
        safe = "".join(ch for ch in str(name) if ch.isalnum() or ch in "-_.")[:80]
        if not safe or safe != str(name):
            raise Done({"ok": False, "reason": "bad_run_id"}, 2)
        return self.state_dir / (safe + ".json")

    def load(self, name: str) -> Dict[str, Any]:
        try:
            val = json.loads(self.state_path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return val if isinstance(val, dict) else {}

    def save(self, name: str, state: Dict[str, Any]) -> None:
        path = self.state_path(name)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)

    def rename(self, old: str, new: str) -> None:
        os.replace(self.state_path(old), self.state_path(new))

    # -- the landing folder (R5.14) --
    def land_rel(self, run_id: str, name: str = "") -> str:
        return LAND_REL + "/" + run_id + ("/" + name if name else "")

    def land_dir(self) -> str:
        if HUB_INPUT_IN_TEMP:
            return str(_tmp_base() / ("cr-hub-in-" + self.key))
        return str(self.ws / LAND_REL)

    def read_input(self, run_id: str, name: str, want_sha: str = "") -> Optional[bytes]:
        """The file's bytes once they match `want_sha`, waiting up to
        INPUT_WAIT_S: a file still being written is waited for, not refused
        on its first half (S6). After the wait, the last bytes seen (the
        caller refuses them on the hash), or None when there were none."""
        wait = min(INPUT_WAIT_S, _env_float("HUB_UPDATE_INPUT_WAIT_S", INPUT_WAIT_S))
        until = time.monotonic() + max(0.0, min(wait, self.left() - 5))
        last: Optional[bytes] = None
        while True:
            data = self._input_bytes(run_id, name)
            if data is not None:
                last = data
                if not want_sha or sha256_hex(data) == want_sha:
                    return data
            if time.monotonic() >= until:
                return last
            time.sleep(INPUT_POLL_S)

    def _input_bytes(self, run_id: str, name: str) -> Optional[bytes]:
        if HUB_INPUT_IN_TEMP:
            try:
                return (Path(self.land_dir()) / run_id / name).read_bytes()
            except OSError:
                return None
        got = self.wa.read(self.land_rel(run_id, name), binary=True, ctx=self.ctx)
        if not isinstance(got, dict) or not got.get("ok"):
            return None
        import base64

        try:
            return base64.b64decode(got.get("b64") or "")
        except ValueError:
            return None

    def empty_landing(self, run_id: str, blank: bool = True) -> bool:
        """`finish` and `fail` empty the run's landing folder (R5.10). True
        when no copy holding presses is left; never raises. `blank` false (the
        `boot` sweep, which has no identity) removes only."""
        left = False
        if HUB_INPUT_IN_TEMP:
            folder = Path(self.land_dir()) / run_id
            for name in INPUT_NAMES:
                try:
                    (folder / name).unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    # DEL1 (140h): a folder that refuses deletes costs one refused
                    # delete and one line, then the run stops trying
                    _left_in_place("hub update landing (temp)", folder / name, exc)
                    left = True
                    break
            _rmdir_empty(folder, "hub update landing folder (temp)")
            return not left
        # P05 review M2 (S1 5.5, 158d): emptied through the door, then removed.
        # A mount that refuses the delete moves the file aside, so each file,
        # an aside from an earlier run included, is first written empty; clean
        # means no copy that holds presses is left.
        refused = (not blank) and self.sweep_refused  # review M1: boot carries its first refusal
        for name in self.landing_files(run_id):
            rel = self.land_rel(run_id, name)
            if not blank:
                try:
                    empty = (self.ws / rel).stat().st_size == 0
                except OSError:
                    continue
                if ".stale." in name or empty:
                    # cr1#2184 (C): an aside a refused delete left, or a copy already emptied (A),
                    # holds nothing to keep out of the folder. Where the mount allows a delete
                    # it goes; never a rename (an aside of an aside only grows its name, DEL1),
                    # and after one refusal this call stops trying
                    if not refused and not _plain_unlink(self.ws / rel, "hub update landing sweep"):
                        refused = True
                    continue
            blanked = False
            if blank:
                w = self.wa.write(rel, "", holder="hub_update", ctx=self.ctx)
                blanked = isinstance(w, dict) and bool(w.get("ok")) and _is_empty(self.ws / rel)
            if refused:
                # DEL1 (140h) with P05 review M2 (158d): after one refused delete only the
                # removing stops; every later copy is still written empty, or counted as left
                if not blanked:
                    left = True
                continue
            if blanked:
                # cr1#2184 (A): the copy is written empty and read back empty, so nothing it held
                # is left. A plain delete; where the mount refuses it (a merged seat's sandbox
                # refuses every delete), the empty copy stays where it is, with no rename, so no
                # `.stale` name is left to pile up. The weekly cleanup clears it under its grant.
                if not _plain_unlink(self.ws / rel, "hub update landing"):
                    refused = True
                continue
            got = self.wa.remove(rel, holder="hub_update", ctx=self.ctx)
            gone = isinstance(got, dict) and bool(got.get("removed")) and not got.get("moved_to")
            if not (gone or blanked):
                left = True
            if isinstance(got, dict) and (got.get("moved_to") or got.get("left_in_place")):
                # the door said the mount refuses deletes (its own remove says the one line):
                # one refusal, then no more removes this call
                refused = True
        if not blank and refused:
            self.sweep_refused = True
        else:
            _rmdir_empty(self.ws / LAND_REL / run_id, "hub update landing folder")  # an empty folder only (N7)
        return not left

    def landing_files(self, run_id: str) -> List[str]:
        """The run's landing files, with the asides a refused delete left."""
        folder = self.ws / LAND_REL / run_id
        try:
            names = [p.name for p in folder.iterdir() if p.is_file()] if folder.is_dir() else []
        except OSError:
            return []
        return sorted(n for n in names if LANDING_NAME_RE.fullmatch(n))

    def sweep(self) -> int:
        """`boot` sweeps landing folders and state files past INPUT_SWEEP_AGE_S."""
        n = 0
        cut = time.time() - INPUT_SWEEP_AGE_S
        for f in self.state_dir.glob("*.json"):
            try:
                old = f.stat().st_mtime < cut
            except OSError:
                continue
            if not old:
                continue
            try:
                f.unlink()
                n += 1
            except OSError as exc:
                # DEL1 (140h): one refused delete and one line per boot, never one per old file
                _left_in_place("hub update state sweep", f, exc)
                break
        base = Path(self.land_dir())
        if base.is_dir():
            for folder in base.iterdir():
                try:
                    old = folder.is_dir() and folder.stat().st_mtime < cut
                except OSError:
                    old = False
                if old:
                    # review M1: after the boot's first refused delete, empty_landing tries no
                    # delete and no rmdir; it still says whether a copy holding presses is left.
                    # A folder counts as swept only when it is gone.
                    if not self.empty_landing(folder.name, blank=False):
                        self.unemptied.append(folder.name)
                    elif not folder.exists():
                        n += 1
        return n

    # -- the batches on disk (R5.12) --
    def emit_batch(self, tag: str, obj: Any) -> None:
        self.lines.append(_line(tag, obj))
        out = self.opts.get("out")
        if not out:
            return
        folder = Path(out)
        if out_refusal(folder, self.ws):
            return
        rid = "".join(ch for ch in str(self.opts.get("run_id") or "run") if ch.isalnum() or ch in "-_")[:80]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            n = len(list(folder.glob("%s-%s-*.json" % (tag.lower(), rid))))
            # named by run, opened exclusively: two runs never write one file (N11)
            with open(folder / ("%s-%s-%03d.json" % (tag.lower(), rid, n)), "x", encoding="utf-8") as fh:
                fh.write(json.dumps(obj, sort_keys=True))
        except OSError:
            pass


#: the input file each verb reads (5.5)
VERB_INPUT = {"claim": "in1.json", "run": "in2.json", "vet": "in3.json", "build": "in3.json"}
SHA_RE = re.compile(r"[0-9a-f]{64}")  # always fullmatch (N4)
RUN_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{7,79}")


def fence_paths(run: "Run", verb: str) -> None:
    """S1 P05, from P04's review (158o): the door's `plan script` checks are
    render checks only, and a hand-typed line never passes them, so the
    script holds the same fences itself, before it reads or writes anything:
    no `..` in `--in` or `--out`; `--out` never inside the workspace; `--in`
    only this run's own landing file; `--in` only with a full-digest `--sha`."""
    for key in ("in", "out"):
        val = run.opts.get(key)
        if val:
            run.opts[key] = val = _host_path(val)  # checked and used on one spelling
        if val and ".." in Path(str(val)).parts:
            raise Done({"ok": False, "reason": "path_dotdot", "flag": "--" + key}, 2)
    out = run.opts.get("out")
    why = out_refusal(Path(str(out)), run.ws) if out else ""
    if why:
        raise Done({"ok": False, "reason": why}, 2)
    rid_given = str(run.opts.get("run_id") or "")
    if rid_given and not RUN_ID_RE.fullmatch(rid_given):  # N3, before any path is built from it
        raise Done({"ok": False, "reason": "bad_run_id"}, 2)
    given = run.opts.get("in")
    if given:
        sha = str(run.opts.get("sha") or "")
        if not SHA_RE.fullmatch(sha):
            raise Done({"ok": False, "reason": "in_needs_sha", "line": "`--in` needs the file's full SHA-256."}, 2)
        rid = str(run.opts.get("run_id") or "")
        name = VERB_INPUT.get(verb)
        want = (Path(run.land_dir()) / rid / name) if (rid and name) else None
        if want is None or Path(str(given)).resolve() != want.resolve():
            raise Done({"ok": False, "reason": "in_not_landing",
                        "line": "`--in` is only this run's own file in the landing folder."}, 2)


def _tmp_base() -> Path:
    for key in ("TMPDIR", "TEMP", "TMP"):
        val = os.environ.get(key)
        if val and Path(val).is_dir():
            return Path(val)
    return Path("/tmp")


GITBASH_DRIVE_RE = re.compile(r"/([A-Za-z])(?=/|$)")
DEVICE_PREFIX_RE = re.compile(r"[\\/]{2}[?.][\\/](?=[A-Za-z]:)")


def _host_path(path: Any) -> str:
    """The spelling the script both checks and uses (158 P04 fix check): NFC,
    and on Windows a Git Bash `/c/...` read as `C:/...`, so the place compared
    is the place written."""
    s = unicodedata.normalize("NFC", str(path))
    if os.name == "nt":
        m = GITBASH_DRIVE_RE.match(s)
        if m:
            s = m.group(1).upper() + ":" + s[2:]
    return s


#: macOS firmlink (158cl S-3): /System/Volumes/Data/... is the same place as
#: the path without it, and realpath does not fold it.
MAC_DATA_PREFIX = "/system/volumes/data/"


def _fold_firmlink(folded: str, darwin: Optional[bool] = None) -> str:
    """A resolved, casefolded path with the Mac data-volume prefix taken off."""
    if (sys.platform == "darwin") if darwin is None else darwin:
        if folded.startswith(MAC_DATA_PREFIX):
            return "/" + folded[len(MAC_DATA_PREFIX):]
        if folded == MAC_DATA_PREFIX.rstrip("/"):
            return "/"
    return folded


def _norm(path: Any) -> str:
    """A path as the filesystem resolves it, separators and case folded, so
    a fence compares the place, not the spelling (P05 review M1). `//` and
    `/./` fold in normpath; NFC before and after the resolve."""
    s = _host_path(path)
    if DEVICE_PREFIX_RE.match(s):
        s = s[4:]  # `\\?\C:\...` names C:\... (the UNC fence refuses it anyway)
    real = os.path.normpath(os.path.realpath(s))
    return _fold_firmlink(unicodedata.normalize("NFC", real.replace("\\", "/").rstrip("/")).casefold())


def _inside(path: Any, root: Any) -> bool:
    """`path` is `root` or under it, compared on resolved, folded paths."""
    a, b = _norm(path), _norm(root)
    return a == b or a.startswith(b + "/")


def _unc(path: Any) -> bool:
    """A UNC, admin-share, `\\\\?\\` or `//./` form: never taken (P05 review M1)."""
    s = str(path)
    return s.startswith("\\\\") or s.startswith("//")


def _odd_segment(path: Any) -> bool:
    """A segment ending in a dot or a space, which Windows trims (M1). The
    first one counts too (a root `/Users./...`); only a bare drive `C:` and
    the `.` of a `/./` (normpath folds it) are passed over."""
    parts = [p for p in _host_path(path).replace("\\", "/").split("/") if p and p != "."]
    return any(p.endswith((".", " ")) and not re.fullmatch(r"[A-Za-z]:", p) for p in parts)


def out_refusal(path: Any, ws: Path) -> str:
    """Why `--out` is refused, or "": it must be inside the computer's temp
    folder and never inside the workspace, on any spelling of either."""
    if _unc(path) or _unc(_tmp_base()):
        return "out_unc"
    if _odd_segment(path):
        return "out_odd_segment"
    if not _inside(path, _tmp_base()):
        return "out_not_in_temp"
    if _inside(path, ws):
        return "out_inside_workspace"
    return ""


def _left_in_place(op: str, path: Any, exc: BaseException) -> None:
    """The one line a refused delete says (`atomic_write.left_in_place`)."""
    try:
        from atomic_write import left_in_place

        left_in_place(op, path, exc)
    except Exception:  # noqa: BLE001 - a line about a delete never fails the run
        pass


def _is_empty(path: Path) -> bool:
    """True only when the file reads back as empty (cr1#2184: the condition for
    leaving a copy in place rather than renaming it aside)."""
    try:
        return path.is_file() and path.stat().st_size == 0
    except OSError:
        return False


def _plain_unlink(path: Path, op: str) -> bool:
    """A delete and nothing else, never a rename (cr1#2184). True when the file
    is gone (or was never there); a refusal says one line and answers False."""
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return True
    except OSError as exc:
        _left_in_place(op, path, exc)
        return False


def _rmdir_empty(folder: Path, op: str) -> None:
    """An EMPTY folder only, never raising. One that is not empty stays
    without a word; an empty one the mount refuses to remove says one line."""
    try:
        if not folder.is_dir() or any(folder.iterdir()):
            return
    except OSError:
        return
    try:
        folder.rmdir()
    except OSError as exc:
        _left_in_place(op, folder, exc)


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def call_budget(verb: str, opts: Dict[str, Any]) -> float:
    """A device call's budget (5.18): the slow one for `build` and `run
    --continue`, else the quick one. A seat's HUB_UPDATE_CALL_BUDGET_S can
    set the quick one lower, never higher (158lw, 158lx; HUBSCRIPT1's rebuild
    that says `build`, as a heavy seat's does). A value that is not a number,
    or NaN, leaves it as it is (`min` keeps its first argument)."""
    if verb in SLOW_VERBS or opts.get("continue"):
        return float(DEVICE_SLOW_BUDGET_S)
    return min(float(DEVICE_CALL_BUDGET_S), _env_float("HUB_UPDATE_CALL_BUDGET_S", DEVICE_CALL_BUDGET_S))


def save_budget(cont: bool) -> float:
    """The save's budget in this `run` (S1 P09, 158lw, 158lx): the slow one
    under `--continue`, else the quick one, which a seat's
    HUB_UPDATE_SAVE_BUDGET_S can set lower, never higher (HUBSCRIPT1's save
    that says `continue`)."""
    if cont:
        return float(SAVE_SLOW_BUDGET_S)
    return min(float(SAVE_BUDGET_S), _env_float("HUB_UPDATE_SAVE_BUDGET_S", SAVE_BUDGET_S))


def in2_core(inp: Dict[str, Any]) -> str:
    """What every in2 of one run hands the save the same (S1 P09, new1's S2):
    its presses, waiting and by the page. A `--continue`'s in2 changes only
    its time, its light and its hop."""
    return sha256_hex(json.dumps({"page_actions": inp.get("page_actions") or [], "waiting": inp.get("waiting") or []},
                                 sort_keys=True, separators=(",", ":")).encode("utf-8"))


# ---------------------------------------------------------------------------
# the input check (R5.3)
# ---------------------------------------------------------------------------

def check_input(run: Run, name: str, state: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], str]:
    """`(input, hash)` when the file is this run's, else Done with nothing
    written. `state` is the run's (None at `claim`, where the nonce state is
    found from the input itself)."""
    rid = str(run.opts.get("run_id") or "")
    want_sha = str(run.opts.get("sha") or "").lower()

    def no(reason: str, **kw) -> Done:
        return Done(dict({"ok": False, "reason": reason, "line": FAIL_LINES["input_failed"],
                          "next": "fail input_failed", "run_id": rid}, **kw), 1)

    if not rid or len(rid) < 8:
        raise no("input_run")
    if not SHA_RE.fullmatch(want_sha):  # a full digest, checked before the file is read
        raise no("input_hash")
    data = run.read_input(rid, name, want_sha)
    if data is None:
        raise no("input_missing", file=name)
    got_sha = sha256_hex(data)
    if got_sha != want_sha:
        raise no("input_hash")
    try:
        inp = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise no("input_unreadable")
    if not isinstance(inp, dict) or str(inp.get("run_id") or "") != rid:
        raise no("input_run")
    nonce = str(inp.get("nonce") or "")
    if state is None:
        state = run.load(nonce) if nonce else {}
        if not state or state.get("nonce") != nonce or state.get("run_id") or state.get("ended"):
            raise no("input_nonce")  # S7 (b): a nonce a stop ended is spent
    elif str(state.get("nonce") or "") != nonce or str(state.get("run_id") or "") != rid:
        raise no("input_nonce")
    if str(inp.get("page") or "") != str(state.get("page") or "") or not inp.get("page"):
        raise no("input_page")
    live = str(run.ctx.get("manifest_sha") or "")
    want = str(state.get("manifest_sha") or "")
    if not live or str(inp.get("manifest_sha") or "") != want or live != want:
        raise no("input_runtime")  # S5: the runtime the door runs now is the one boot read
    made = _parse_ts(inp.get("made_at"))
    if made is None or not math.isfinite(made):
        raise no("input_old")  # N2: a time with an offset, and finite
    age = time.time() - made
    skew = 0
    if age < 0:
        # coordinator answer 2: never refused on skew alone; counted as age 0, logged
        skew = int(-age) if -age > CLOCK_SKEW_LOG_S else 0
        age = 0.0
    if age > INPUT_MAX_AGE_S:
        raise no("input_old", age_s=int(age))
    if skew:
        run.secs["clock_skew_s"] = float(skew)
    return inp, got_sha


# ---------------------------------------------------------------------------
# the end of a run that went wrong
# ---------------------------------------------------------------------------

def end_error(run: Run, state: Dict[str, Any], line: str, reason: str, *, name: str = "") -> None:
    """The orchestrator's "When a call says no": ONE `update_finish` with the
    error, the error light printed for the run (set only if `light-guard`
    finds the light this run's), the landing emptied, one answer, stop."""
    rid = str(state.get("run_id") or "")
    light = None
    receipt = False
    if rid and not state.get("ended"):
        env = run.door("writer", CH + "update_finish", {
            "error": line, "fired_via": _fired_via(), "run_id": rid,
            "token": str(state.get("token") or ""), "workspace_root": "<WS>"})
        res = run.result(env)
        if res is not None:
            receipt = True
            light = res.get("light") if isinstance(res.get("light"), dict) else None
        if res is None and env.get("reason") in DOOR_RETRY_REASONS:
            # S8: the door asks for the SAME command again; the run is not ended until it lands
            raise Done({"ok": False, "reason": str(env.get("reason")), "line": Run.said_no(env), "run_id": rid,
                        "next": "retry the same fail line"}, 1)
        state["ended"] = "error"
        run.save(name or rid, state)
    emptied = run.empty_landing(rid) if rid else True
    if light:
        run.emit_batch("LIGHT", light)
    raise Done({"ok": False, "reason": reason, "line": line, "receipt_written": receipt,
                "light": bool(light), "landing_left": not emptied, "run_id": rid,
                "next": "light-guard, then reply with the line" if light else "reply with the line"}, 1)


def _fired_via() -> str:
    return str(os.environ.get("CR_FIRED_VIA") or "scheduled")


def _task_id() -> str:
    return str(os.environ.get("CR_TASK_ID") or TASK_ID_DEFAULT)


# ---------------------------------------------------------------------------
# guards
# ---------------------------------------------------------------------------

def guards(run: Run, identity: bool) -> Dict[str, Any]:
    """The fire's four questions (`fire_guards:fire_checks`). Without the
    identity (`boot`) the declared-writer answer is left to `claim`."""
    env = run.door("helper", "fire_guards:fire_checks", {
        "env_mode": "merged_cloud", "orchestrator_rel": ORCH_REL, "root": str(run.ws), "task_id": _task_id()})
    res = run.result(env)
    if res is None:
        return {"ok": False, "reason": "fire_checks:" + str(env.get("reason") or "no_answer"), "known": False}
    parts = {"root_blocked": (res.get("root_guard") or {}, "blocked"),
             "retired": (res.get("retirement") or {}, "retired"),
             "foreign": (res.get("scheduled_writer") or {}, "foreign"),
             "migration_stop": (res.get("migration") or {}, "stop")}
    out: Dict[str, Any] = {"ok": True, "known": all(k in res for k in
                                                     ("root_guard", "retirement", "scheduled_writer", "migration"))}
    for flag, (src, key) in parts.items():
        hit = bool(src.get(key)) if isinstance(src, dict) else False
        if flag == "foreign" and not identity:
            hit = False
        out[flag] = hit
        if hit and out["ok"]:
            out.update(ok=False, reason=flag, line=str(src.get("line") or src.get("state") or "")[:300])
    return out


def hub_address(run: Run) -> Dict[str, Any]:
    res = run.result(run.door("helper", CH + "load_config", {"workspace_root": "<WS>"})) or {}
    return {"found": bool(res.get("found")), "url": res.get("url") if isinstance(res.get("url"), str) else None}


# ---------------------------------------------------------------------------
# the rebuild (R5.7)
# ---------------------------------------------------------------------------

def rebuild(run: Run, state: Dict[str, Any], results: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """`update_build`, stage `all` (or the part named last time), then each
    `next` while the call has time; `next: build` when it runs out. A part
    that fails is not retried. Answers what the verb prints."""
    rid = state["run_id"]
    hop_min = UPDATE_BUILD_RESERVE_S if run.budget >= DEVICE_SLOW_BUDGET_S else QUICK_PART_MIN_S
    tok = str(state.get("token") or "")
    stage = str(state.get("next_stage") or "") if tok else ""
    ran: List[str] = list(state.get("ran") or [])
    res: Dict[str, Any] = {}
    if results is None and isinstance(state.get("pending_results"), dict):
        results = state["pending_results"]  # N10: in3's results kept across a deferred first call
    if not tok:
        # S3: a slow call holds its first part to the slow reserve too
        if run.left() < (hop_min if run.budget >= DEVICE_SLOW_BUDGET_S else QUICK_PART_MIN_S):
            if results is not None:
                state["pending_results"] = results
            return _build_later(run, state, ran)
        env = run.door("writer", CH + "update_build", {
            "applied_ids": sorted(state.get("applied_ids") or []), "budget_s": run.part_budget(),
            "results": results, "run_id": rid, "stage": "all", "workspace_root": "<WS>"})
        got = run.result(env)
        tok = str((got or {}).get("token") or "")
        if not tok:
            end_error(run, state, Run.said_no(env) or "The rebuild's first part answered no token.", "plate_failed")
        res = got or {}
        state["token"] = tok
        ran += list(res.get("ran") or ["plate"])
    else:
        res = {"stage": "", "next": stage, "token": tok}
    hops = 0
    while res.get("stage") != "record" and hops < BUILD_HOPS_MAX:
        nxt = str(res.get("next") or "record")
        if run.left() < hop_min:
            state.update(next_stage=nxt, ran=ran)
            return _build_later(run, state, ran)
        hops += 1
        env = run.door("writer", CH + "update_build", {
            "budget_s": run.part_budget(), "run_id": rid, "stage": nxt, "token": tok, "workspace_root": "<WS>"})
        got = run.result(env)
        ran.append(nxt)
        if isinstance(got, dict) and (got.get("stage") or got.get("next")):
            res = got
            continue
        if nxt == "record":
            end_error(run, state, Run.said_no(env) or "The rebuild's last part did not answer.", "record_failed")
        res = {"stage": nxt, "next": "record"}
    if res.get("stage") != "record":
        end_error(run, state, str(res.get("line") or "The rebuild's last part did not answer."), "record_failed")
    parts = res.get("parts") or []
    light = res.get("light") if isinstance(res.get("light"), dict) else {}
    state.update(phase="built", n_parts=len(parts), ran=ran, next_stage="", pending_results=None,
                 record_line=str(res.get("line") or ""), applied_ids=list(res.get("applied_ids") or []))
    run.save(rid, state)
    return {"parts": len(parts), "token": tok, "ran": ran, "record_ok": bool(res.get("ok")), "line": state["record_line"],
            "not_finished": list((res.get("counts") or {}).get("not_finished") or res.get("not_finished") or []),
            "scope": "all" if light.get("rebuilt") == "all" else "touched",
            "applied_ids": state["applied_ids"],
            "next": "pull parts 0..%d, re-list status and feed, then c3" % (len(parts) - 1) if parts
            else "re-list status and feed, then c3"}


def _build_later(run: Run, state: Dict[str, Any], ran: List[str]) -> Dict[str, Any]:
    state.update(phase="build", ran=ran)
    run.save(state["run_id"], state)
    return {"next": "build", "ran": ran, "line": "The rebuild goes on in the next call."}


#: the outcomes that count a press as applied (S4; as `_update_keep_applied`)
APPLIED_OUTCOMES = ("applied", "already")

#: S1-P21: a connector result's `outcome` is a short word (`applied`,
#: `already`, `lapsed`, `failed`, ...), never text the run wrote at length.
RESULT_OUTCOME_MAX = 40


def results_problem(results: Any, handed: Optional[List[str]] = None) -> str:
    """S1-P21 (5.4 TC): "" when the connector part's results can be used: a
    map of choice id to result, each result a dict whose `outcome` is a short
    word, and (when `handed` is given, the device's own list from the save)
    every id one this run handed to the connector part. Else the reason."""
    if not isinstance(results, dict):
        return "results_not_a_map"
    allowed = None if handed is None else {str(x) for x in handed}
    for cid, res in results.items():
        if allowed is not None and str(cid) not in allowed:
            return "result_not_handed"
        out = res.get("outcome") if isinstance(res, dict) else None
        if not isinstance(out, str) or not out.strip() or len(out) > RESULT_OUTCOME_MAX:
            return "result_without_outcome"
    return ""


def results_kept(c: "Cont", reads: str, rid: str, results: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """S1-P21, decision 158l S4 (item 3), round 1 (158hd M2): the connector
    part runs for several turns, past the save's margin, so its own write is
    fenced at its end, on ownership only. A result is kept only when its
    press, as re-listed now (cbeat's fresh `choices` read), is still waiting
    and still carries this run's claim: a takeover shows as `claimed_by`
    changing, an apply by anyone as `applied`. The age fence is the hand-off's
    (`apply_run` passes the connector presses through `_keep`, before the
    act); an age test here would leave a result whose act already happened,
    and a left draft is drafted again. The race between this check and step
    3's write is step 3's version pin, on the same re-list. Every other
    result is left for the next run, which reads the press's used token
    first (5.9), so a send that went out is answered as already sent.
    PB13's N1 (158it): a kept press's version was read too, since step 3's
    write is pinned to it; one listed with no version is left, never
    written unpinned."""
    listed = {str(d): (f, v) for d, f, v in c.docs(reads, "choices")}
    kept: Dict[str, Any] = {}
    left: List[str] = []
    for cid, res in results.items():
        f, ver = listed.get(str(cid), (None, None))
        if (isinstance(f, dict) and f.get("applied") is not True
                and isinstance(ver, int) and not isinstance(ver, bool)
                and str(f.get("claimed_by") or "") == rid):
            kept[str(cid)] = res
        else:
            left.append(str(cid))
    return kept, sorted(left)


def applied_from_batches(batches: List[Any]) -> List[str]:
    """The press ids a save's batches write as applied (5.3): ids only. Every
    result is written `applied: true`, so the outcome decides (S4)."""
    out = []
    for batch in batches or []:
        for w in batch if isinstance(batch, list) else []:
            data = w.get("data") if isinstance(w, dict) else None
            result = data.get("result") if isinstance(data, dict) else None
            if isinstance(w, dict) and w.get("collection") == "choices" and isinstance(data, dict) \
                    and data.get("applied") is True and isinstance(w.get("doc_id"), str) \
                    and isinstance(result, dict) and result.get("outcome") in APPLIED_OUTCOMES:
                out.append(w["doc_id"])
    return sorted(set(out))


# ---------------------------------------------------------------------------
# device verbs
# ---------------------------------------------------------------------------

def v_boot(run: Run) -> Dict[str, Any]:
    nonce = secrets.token_hex(8)
    swept = run.sweep()
    g = guards(run, identity=False)
    hub = hub_address(run)
    holder = None
    got = run.wa.read(HOLDER_REL, ctx=run.ctx)
    if isinstance(got, dict) and got.get("ok"):
        try:
            holder = json.loads(got.get("text") or "")
        except ValueError:
            holder = None
    state = {"nonce": nonce, "booted_at": _iso(), "page": hub.get("url") or "",
             "runtime": str(run.ctx.get("runtime_version") or ""),
             "manifest_sha": str(run.ctx.get("manifest_sha") or ""), "phase": "booted"}
    run.save(nonce, state)
    return {"ok": bool(g.get("ok")) and bool(hub.get("found")), "nonce": nonce,
            "runtime": state["runtime"], "manifest_sha": state["manifest_sha"],
            "page": state["page"], "land_dir": run.land_dir(), "land_rel": None if HUB_INPUT_IN_TEMP else LAND_REL,
            "guards": g, "hub_found": bool(hub.get("found")), "holder": holder, "swept": swept, "unemptied": run.unemptied,
            "next": "c1 with this answer's file"}


#: a run's claim folder beside its state file (SHOULD 2 / N6); never a `.json`
CLAIM_MUTEX_SUFFIX = ".claim"


def RUN_KNOWN_RACE(rid: str) -> Dict[str, Any]:
    """A claim that lost the race for its run id: no `next`, so nothing ends
    the run that won."""
    return {"ok": False, "reason": "run_known", "run_id": rid,
            "line": "Another claim of this run is already on this computer."}


def v_claim(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    again = bool(run.opts.get("again"))
    if again:
        state = run.load(rid)
        if state.get("phase") != "claimed" or state.get("again_used") or state.get("ended"):
            raise Done({"ok": False, "reason": "not_a_refused_claim",
                        "line": "`claim --again` follows one refused claim, once."}, 2)
        inp, sha = check_input(run, "in1.json", state)
        if sha == state.get("in1_sha"):
            raise Done({"ok": False, "reason": "input_reused", "next": "fail input_failed", "run_id": rid}, 1)
        state["again_used"] = True
    else:
        if run.state_path(rid).exists():  # S7 (a): an ended or live run is never claimed afresh
            raise Done({"ok": False, "reason": "run_known", "run_id": rid,
                        "line": "This run already has a claim on this computer."}, 2)
        try:
            inp, sha = check_input(run, "in1.json")
        except Done:
            # S7 (c): `fail input_failed` still ends the run whose input was refused
            run.save(rid, {"run_id": rid, "phase": "input_refused"})
            raise
        nonce = str(inp["nonce"])
        # SHOULD 2 of P05's fix check, with the review's N6: two claims of one
        # run id at once. The first to make the run's claim folder goes on; a
        # loser, or a nonce another claim already renamed, answers run_known
        # and never `fail`, which would end the winner's run.
        try:
            os.mkdir(str(run.state_path(rid)) + CLAIM_MUTEX_SUFFIX)
        except OSError:
            raise Done(RUN_KNOWN_RACE(rid), 2)
        state = run.load(nonce)
        if not state or state.get("run_id"):
            raise Done(RUN_KNOWN_RACE(rid), 2)
        state.update(run_id=rid)
        run.save(nonce, state)
        try:
            run.rename(nonce, rid)
        except OSError:
            raise Done(RUN_KNOWN_RACE(rid), 2)
    state["in1_sha"] = sha
    g = guards(run, identity=True)
    if not g.get("ok") or not g.get("known"):  # N1: a shape the script does not know fails closed
        end_error(run, state, g.get("line") or "A fire guard stopped this run.", "guard:" + str(g.get("reason")))
    hub = hub_address(run)
    if not hub.get("found") or hub.get("url") != state.get("page"):
        end_error(run, state, "The Hub page on file is not the page this run read.", "page_mismatch")
    args = {"fired_via": _fired_via(), "full_at": str(inp.get("full_at") or ""),
            "inbox_senders": inp.get("inbox_senders") if isinstance(inp.get("inbox_senders"), dict) else {},
            "page": inp.get("page_actions") or [], "run_id": rid,
            "scope": str(inp.get("scope") or "all"), "start_check": str(inp.get("start_check") or ""),
            "waiting": inp.get("waiting") or [], "workspace_root": "<WS>"}
    if inp.get("sends") == "hold":  # S1 P08 (5.9): a timer request leaves confirmed sends
        args["sends"] = "hold"
    env = run.door("writer", CH + "update_claim", args)
    no = Run.said_no(env)
    if no:
        end_error(run, state, no, "update_claim")
    res = run.result(env) or {}
    if str(res.get("run_id") or "") != rid:
        end_error(run, state, "The claim answered another run's id.", "run_id_changed")
    writes = res.get("writes") or []
    state.update(n_more=int(res.get("n_more") or 0), phase="claimed")
    run.save(rid, state)
    if res.get("nothing"):
        state["phase"] = "saved"
        run.save(rid, state)
        b = rebuild(run, state)
        return dict({"ok": True, "nothing": True, "run_id": rid}, **b)
    if writes:
        run.emit_batch("WRITES", writes)
    return {"ok": True, "nothing": False, "run_id": rid, "n_writes": len(writes), "n_more": state["n_more"],
            "next": "send WRITES as one batch, then re-read and c2" if writes
            else "nothing to send (this run holds its claims): re-read and c2"}


def v_run(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    state = run.load(rid)
    cont = bool(run.opts.get("continue"))
    if state.get("ended") or state.get("phase") != ("continue" if cont else "claimed"):
        raise Done({"ok": False, "reason": "not_after_claim" if not cont else "not_after_continue",
                    "line": "`run` follows a claim once; `run --continue` follows a save that said continue."}, 2)
    inp, sha = check_input(run, "in2.json", state)
    core = in2_core(inp)
    # S1 P09 (new1's S2 on ab29abac2): a `--continue` takes a FRESH in2, made by
    # TS with a new time and the light it just read, so a run of many slow calls
    # never meets in2's age limit and the save's light check reads a light that
    # is current. Its presses must be in2's own (`in2_core`), and it is never
    # the last in2 again.
    if cont and core != state.get("in2_core"):
        raise Done({"ok": False, "reason": "input_not_the_same", "next": "fail input_failed", "run_id": rid}, 1)
    if sha in (state.get("in1_sha"), state.get("in2_sha")):
        raise Done({"ok": False, "reason": "input_reused", "next": "fail input_failed", "run_id": rid}, 1)
    state.update(in2_sha=sha, in2_core=core, phase="saving")
    run.save(rid, state)
    # S1 P09 (158lw; P06's 5.18, 5.3): the save's own budget, the quick call's
    # or the slow `--continue`'s, so it stops between chunks and says
    # `continue`; and in2's read of the light, so it writes nothing over a
    # light that is not this run's running one. An in2 with no light reads
    # as not this run's (`{}`), and the save stands down.
    light = inp.get("light") if isinstance(inp.get("light"), dict) else {}
    env = run.door("writer", CH + "update_save", {
        "budget_s": save_budget(cont), "fired_via": _fired_via(), "light": light,
        "n_more": int(state.get("n_more") or 0),
        "page": inp.get("page_actions") or [], "run_id": rid, "waiting": inp.get("waiting") or [],
        "workspace_root": "<WS>"})
    raw = env.get("result") if isinstance(env.get("result"), dict) else {}
    batches = [b for b in (raw.get("batches") or []) if b]
    for b in batches:  # S2: printed before any check, so a press already in the book keeps its result
        run.emit_batch("RESULTS", b)
    no = Run.said_no(env)
    if no:
        end_error(run, state, no, "update_save")
    res = run.result(env) or {}
    applied = sorted(set(state.get("applied_ids") or []) | set(applied_from_batches(batches)))
    conn = res.get("connectors") or {}
    detail = [str(x) for x in (conn.get("inbox") or []) + (conn.get("miss") or [])]
    state.update(applied_ids=applied, saved=res.get("counts") or {}, detail=detail)
    head = {"ok": True, "run_id": rid, "saved": state["saved"], "result_batches": len(batches)}
    if res.get("stood_down"):
        state["phase"] = "stood_down"
        run.save(rid, state)
        return dict(head, stood_down=True, next="send the RESULTS, then finish none")
    if res.get("next") == "continue":
        state["phase"] = "continue"
        run.save(rid, state)
        return dict(head, left=int(res.get("left") or 0), next="continue")
    if detail:
        state["phase"] = "detail"
        run.save(rid, state)
        return dict(head, detail=detail, next="detail")
    state["phase"] = "saved"
    run.save(rid, state)
    return dict(head, **rebuild(run, state))


def _step3_whole(writes: Any, results: Dict[str, Any], pins: Dict[str, Any]) -> bool:
    """STEP3 as `vet` prints it: exactly one `update` of `choices/<id>` per
    result, each pinned to that result's pin (an int), never unpinned."""
    if not isinstance(writes, list) or len(writes) != len(results):
        return False
    ids = []
    for w in writes:
        if not isinstance(w, dict) or w.get("op") != "update" or w.get("collection") != "choices":
            return False
        did, ver = str(w.get("doc_id") or ""), w.get("if_version")
        if not isinstance(ver, int) or isinstance(ver, bool) or ver != pins.get(did):
            return False
        ids.append(did)
    return sorted(ids) == sorted(str(k) for k in results)


def v_vet(run: Run) -> Dict[str, Any]:
    """S1-P21 round 1 (158hd, S1 raised): the device's own check of the
    connector part's results, BEFORE step 3 writes any of them on the page.
    in3 is checked (hash, run, nonce, address, runtime, age), and each result
    must be for a press this run's save handed to the connector part
    (`state.detail`). A refusal writes nothing, so no press is marked applied
    on the page that the book never takes. On its yes the results are kept
    in the run's state for `build`, which reads in3 no more (step 3 may take
    longer than an input's age).
    PB13's N1 (158it): its yes also makes step 3 of `cockpit-apply-detail.md`
    here, so no result is copied by hand and none is written before this
    check: `apply_repin` with `status` null, each write pinned to the
    version cbeat read for it (in3's `pins`), printed as STEP3. A result
    with no pin, or a plan that does not answer one write per result, is
    refused, and nothing is printed to send."""
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    state = run.load(rid)
    if state.get("ended") or state.get("phase") != "detail":
        raise Done({"ok": False, "reason": "not_after_detail",
                    "line": "`vet` follows a save that said detail, once."}, 2)
    inp, sha = check_input(run, "in3.json", state)
    if sha in (state.get("in1_sha"), state.get("in2_sha")):
        raise Done({"ok": False, "reason": "input_reused", "next": "fail input_failed", "run_id": rid}, 1)
    # S1-P21: only results for presses this run handed to the connector part
    why = results_problem(inp.get("results"), state.get("detail") or [])
    if why:
        raise Done({"ok": False, "reason": why, "next": "fail input_failed", "run_id": rid}, 1)
    results = inp.get("results") if isinstance(inp.get("results"), dict) else {}
    pins = inp.get("pins") if isinstance(inp.get("pins"), dict) else {}
    if any(not isinstance(pins.get(k), int) or isinstance(pins.get(k), bool) for k in results):
        raise Done({"ok": False, "reason": "result_not_pinned", "next": "fail input_failed", "run_id": rid}, 1)
    writes: List[Any] = []
    if results:
        env = run.door("helper", CH + "apply_repin", {
            "docs": [{"doc_id": k, "version": pins.get(k), "data": {"id": k}} for k in sorted(results)],
            "results": results, "status": None, "workspace_root": "<WS>"})
        writes = (run.result(env) or {}).get("writes")
        if not _step3_whole(writes, results, pins):
            raise Done({"ok": False, "reason": "step3_unplanned", "next": "fail stopped", "run_id": rid}, 1)
    state.update(phase="vetted", in3_sha=sha, pending_results=results)
    run.save(rid, state)
    if writes:
        run.emit_batch("STEP3", writes)
    return {"ok": True, "run_id": rid, "results": sorted(results), "step3": len(writes),
            "next": ("send STEP3 as one batch, then " if writes else "")
            + "re-list this run's claims and cland, then its build line (run %s)" % rid}


def v_build(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    state = run.load(rid)
    if not state.get("ended") and state.get("phase") == "detail":
        # S1-P21 round 1: results are taken only once `vet` has checked them, before step 3
        raise Done({"ok": False, "reason": "not_vetted", "run_id": rid,
                    "line": "After the connector part, `vet` checks its results before step 3 and `build`."}, 2)
    if state.get("ended") or state.get("phase") not in ("build", "vetted", "saved"):
        raise Done({"ok": False, "reason": "nothing_to_build",
                    "line": "`build` follows a claim or save that said build, or `vet`."}, 2)
    if state.get("phase") == "vetted" and not str(run.opts.get("sha") or ""):
        # 158lz: after STEP3, `cland` reads what landed and commits it as build's in3
        raise Done({"ok": False, "reason": "not_landed", "run_id": rid,
                    "line": "After STEP3, `cland` reads what landed; `build` takes its in3."}, 2)
    # S1 P09 (158lw): every build takes a fresh in3 of this run (run, nonce,
    # page, runtime, age), never in1, in2 or the last build's in3. After the
    # connector part it is cland's, naming the vetted results that landed
    # (158lz); after a build that said `build` (TS, `cbeat --slow`) it
    # carries none, and the rebuild goes on with the results it kept.
    results = None
    inp, sha = check_input(run, "in3.json", state)
    if sha in (state.get("in1_sha"), state.get("in2_sha"), state.get("in3_sha")):
        raise Done({"ok": False, "reason": "input_reused", "next": "fail input_failed", "run_id": rid}, 1)
    if state.get("phase") == "vetted":
        _take_landed(run, rid, state, inp)
    state["in3_sha"] = sha
    return dict({"ok": True, "run_id": rid}, **rebuild(run, state, results))


def _take_landed(run: Run, rid: str, state: Dict[str, Any], inp: Dict[str, Any]) -> None:
    """158lz: after STEP3, `build` takes only the results whose STEP3 entry
    landed on the page, as `cland` re-listed them (its in3's `landed`). A
    press whose entry was refused is not counted applied in this run's
    receipt, so the next run takes it up again (`cland` gave its claim
    back). `landed` must be results `vet` took."""
    landed = inp.get("landed")
    pend = state.get("pending_results") if isinstance(state.get("pending_results"), dict) else {}
    if not isinstance(landed, list) or any(not isinstance(k, str) or k not in pend for k in landed):
        raise Done({"ok": False, "reason": "landed_not_vetted", "next": "fail input_failed", "run_id": rid}, 1)
    state.update(phase="build", pending_results={k: pend[k] for k in sorted(set(landed))})
    run.save(rid, state)


def v_part(run: Run) -> Tuple[Dict[str, Any], str]:
    rid = str(run.opts.get("run_id") or "")
    if not rid:
        # cr1#2183: a part line rendered without --run-id cannot find the run's token; say so,
        # rather than the empty name's bad_run_id
        raise Done({"ok": False, "reason": "part_needs_run_id",
                    "line": "Render each part with the run id: --json '{\"arg\": <N>, \"run_id\": \"<run id>\"}'."}, 2)
    state = run.load(rid)
    try:
        n = int(run.opts.get("args", [""])[0])
    except (IndexError, ValueError):
        raise Done({"ok": False, "reason": "which_part"}, 2)
    tok = str(state.get("token") or "")
    if not tok:
        raise Done({"ok": False, "reason": "no_rebuild_to_read"}, 2)
    env = run.door("helper", CH + "refresh_part", {"part": n, "task": "update", "token": tok,
                                                     "workspace_root": "<WS>"})
    res = run.result(env)
    if res is None or not res.get("ok") or not isinstance(res.get("pages"), dict):
        raise Done({"ok": False, "reason": "refresh_part", "part": n, "line": Run.said_no(env)}, 1)
    raw = json.dumps(env, separators=(",", ":"))
    if len(raw) > DEVICE_ANSWER_CUT - 2_000:
        raise Done({"ok": False, "reason": "part_over_device_limit", "part": n, "chars": len(raw)}, 1)
    return {}, raw


def v_finish(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    word = str((run.opts.get("args") or [""])[0]).strip().lower()
    if word not in FINISH_WORDS:
        raise Done({"ok": False, "reason": "finish_word", "line": "finish takes sent, notsent or none."}, 2)
    state = run.load(rid)
    if not state or state.get("ended"):
        raise Done({"ok": False, "reason": "not_a_live_run", "run_id": rid}, 2)
    args = {"fired_via": _fired_via(), "run_id": rid, "token": str(state.get("token") or ""),
            "workspace_root": "<WS>"}
    if FINISH_WORDS[word] is not None:
        args["wall_sent"] = FINISH_WORDS[word]
    env = run.door("writer", CH + "update_finish", args)
    res = run.result(env)
    if res is None and env.get("reason") in DOOR_RETRY_REASONS:
        # S8: the door's own preflight said retry the same command; the receipt is still owed
        raise Done({"ok": False, "reason": str(env.get("reason")), "line": Run.said_no(env), "run_id": rid,
                    "next": "retry the same finish line"}, 1)
    state["ended"] = "finished"
    run.save(rid, state)
    emptied = run.empty_landing(rid)
    if res is None:
        raise Done({"ok": False, "reason": "update_finish", "line": Run.said_no(env), "run_id": rid,
                    "landing_left": not emptied}, 1)
    if isinstance(res.get("light"), dict):
        run.emit_batch("LIGHT", res["light"])
    return {"ok": True, "run_id": rid, "line": str(res.get("line") or ""), "landing_left": not emptied,
            "stood_down": state.get("phase") == "stood_down", "next": "reply with the line"}


def v_fail(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    code = str((run.opts.get("args") or [""])[0]).strip()
    code = code if code in FAIL_LINES else "stopped"
    state = run.load(rid)
    if not state or state.get("ended"):  # S7 (c): an unknown run id writes no receipt
        raise Done({"ok": False, "reason": "not_a_live_run", "run_id": rid}, 2)
    state["run_id"] = rid
    end_error(run, state, FAIL_LINES[code], code)
    return {}


def v_stop(run: Run) -> Dict[str, Any]:
    code = str((run.opts.get("args") or [""])[0]).strip() or "stopped"
    nonce = str(run.opts.get("nonce") or "")
    env = run.door("writer", "receipts:log_fire_stopped", {
        "abort_code": code[:60], "fired_via": _fired_via(), "task_id": _task_id(), "workspace_root": "<WS>"})
    if nonce:
        state = run.load(nonce)
        if state:
            state["ended"] = "stopped"
            run.save(nonce, state)
    return {"ok": bool(env.get("ok")), "stopped": code, "line": Run.said_no(env) if not env.get("ok") else ""}


VERBS = {"boot": v_boot, "claim": v_claim, "run": v_run, "vet": v_vet, "build": v_build, "finish": v_finish,
         "fail": v_fail, "stop": v_stop}


#: what `parse` reads: a flag and the option its value sets, and the
#: switches. TURNLIST1 reads these to check that each container line in the
#: turn file passes only options its verb reads (158lw).
PARSE_FLAGS = {"--in": "in", "--sha": "sha", "--out": "out", "--run-id": "run_id", "--nonce": "nonce",
               "--boot": "boot", "--reads": "reads", "--page": "page", "--token": "token", "--parts": "parts",
               "--results": "results", "--base": "base", "--next": "next", "--vetted": "vetted"}
PARSE_SWITCHES = {"--again": "again", "--continue": "continue", "--reclaim": "reclaim", "--slow": "slow"}


def parse(argv: List[str]) -> Tuple[str, Dict[str, Any]]:
    verb = argv[0] if argv else ""
    opts: Dict[str, Any] = {"args": []}
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in PARSE_FLAGS and i + 1 < len(argv):
            opts[PARSE_FLAGS[a]] = argv[i + 1]
            i += 2
            continue
        if a in PARSE_SWITCHES:
            opts[PARSE_SWITCHES[a]] = True
        else:
            opts["args"].append(a)
        i += 1
    return verb, opts


# ---------------------------------------------------------------------------
# container verbs (S1 P08): run in the cloud container from the cloud plugin,
# where the page's reads are saved. No door and no workspace here: each verb
# reads the saved reads, calls the plugin's own planners, prints the lines the
# run sends or commits, and the device line it runs next.
# ---------------------------------------------------------------------------

#: S3's count field, dropped before an input's bytes and hash (5.5)
COUNT_FIELD = "c"


def cont_path_refusal(path: Any, land_dir: Any = "") -> str:
    """Why a container path (`--base`, `--reads`) is refused, or "" (158gh,
    the P08 review's SHOULD 1 raised): the `--out` fence. Inside the
    computer's temp folder, no UNC form, no segment ending in a dot or a
    space, and never inside the workspace, except its landing folder. The
    workspace is the one the run's `land_dir` names, when it names one."""
    if _unc(path) or _unc(_tmp_base()):
        return "cont_unc"
    if _odd_segment(path):
        return "cont_odd_segment"
    if not _inside(path, _tmp_base()):
        return "cont_not_in_temp"
    land = str(land_dir or "")
    if land and _norm(land).endswith("/" + LAND_REL.casefold()):
        ws = _norm(land)[:-(len(LAND_REL) + 1)]
        if _inside(path, ws) and not _inside(path, land):
            return "cont_inside_workspace"
    return ""


#: 158gi: a `DEVICE` line's flags as `plan_script`'s `--json` keys. Only
#: these cross; anything else is refused, never dropped or guessed.
DEVICE_JSON_KEYS = {"--run-id": "run_id", "--sha": "sha", "--in": "in", "--out": "out", "--nonce": "nonce"}
DEVICE_JSON_SWITCHES = {"--again": "again", "--continue": "continue"}


def device_json(argv: List[str]) -> Tuple[str, Dict[str, Any]]:
    """`DEVICE [verb, ...]` as `plan_script`'s verb and options (158gi): the
    flags above to their keys, a switch to true, the one positional to
    `arg`. Raises ValueError on anything else."""
    if not argv:
        raise ValueError("no verb")
    verb, rest = str(argv[0]), [str(a) for a in argv[1:]]
    args: Dict[str, Any] = {}
    i = 0
    while i < len(rest):
        a = rest[i]
        if a in DEVICE_JSON_KEYS and i + 1 < len(rest) and DEVICE_JSON_KEYS[a] not in args:
            args[DEVICE_JSON_KEYS[a]] = rest[i + 1]
            i += 2
            continue
        if a in DEVICE_JSON_SWITCHES and DEVICE_JSON_SWITCHES[a] not in args:
            args[DEVICE_JSON_SWITCHES[a]] = True
        elif not a.startswith("-") and "arg" not in args:
            args["arg"] = a
        else:
            raise ValueError("unmapped: " + a[:40])
        i += 1
    return verb, args


def device_line(argv: List[str], ctx: Optional[Dict[str, Any]] = None,
                env: Optional[Dict[str, str]] = None) -> str:
    """The `DEVICE_LINE` for one device verb, rendered in-process by the
    door's own `plan_script` (158gi), exactly the line `workspace_access.py
    plan script hub_update <verb>` prints; or `DEVICE_REFUSED` with why.
    Never a line put together here."""
    try:
        verb, args = device_json(argv)
        import workspace_access as wa

        line = wa.plan_script("hub_update", verb, json.dumps(args, sort_keys=True), ctx=ctx,
                              env=dict(os.environ) if env is None else env)
        if not isinstance(line, str) or not line.strip() or "\n" in line or "\r" in line:
            raise ValueError("not one line")
    except Exception as exc:  # noqa: BLE001 - any failure to render is a refusal, never a guess
        reason = getattr(exc, "reason", "") or ("render_raised:" + type(exc).__name__)
        return _line("DEVICE_REFUSED", {"reason": str(reason), "key": getattr(exc, "key", None),
                                        "detail": str(exc)[:200]})
    return "DEVICE_LINE " + line


class Cont:
    """One container verb: its options, its state under the container's temp
    folder (never listing text, never book data), its printed lines."""

    def __init__(self, verb: str, opts: Dict[str, Any]):
        self.verb = verb
        self.opts = opts
        self.lines: List[str] = []
        self.base = Path(opts.get("base") or (_tmp_base() / "cr-hub-c"))
        self.fence(self.base, "--base")  # before anything is made there
        import cockpit_helpers as ch

        self.ch = ch

    def fence(self, path: Any, flag: str, land_dir: Any = "") -> None:
        why = cont_path_refusal(path, land_dir)
        if why:
            raise Done({"ok": False, "reason": why, "flag": flag,
                        "line": "`%s` is only a folder in the computer's temp folder, never the workspace." % flag}, 2)

    def ready(self, land_dir: Any = "") -> None:
        """The state folder, checked against the run's workspace, then made."""
        self.fence(self.base, "--base", land_dir)
        self.base.mkdir(parents=True, exist_ok=True)

    def emit(self, tag: str, obj: Any) -> None:
        self.lines.append(_line(tag, obj))

    def device(self, *argv: str) -> None:
        """The device line the run starts next, through the door's form:
        `DEVICE [...]`, then its `DEVICE_LINE` or `DEVICE_REFUSED` (158gi)."""
        args = [str(a) for a in argv]
        self.emit("DEVICE", args)
        self.lines.append(device_line(args))

    def state_path(self, rid: str) -> Path:
        safe = "".join(ch for ch in str(rid) if ch.isalnum() or ch in "-_.")[:80]
        if not safe or safe != str(rid):
            raise Done({"ok": False, "reason": "bad_run_id"}, 2)
        return self.base / (safe + ".json")

    def load(self, rid: str) -> Dict[str, Any]:
        try:
            val = json.loads(self.state_path(rid).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return val if isinstance(val, dict) else {}

    def save(self, rid: str, state: Dict[str, Any]) -> None:
        self.ready(state.get("land_dir") or "")
        path = self.state_path(rid)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)

    def reads(self, land_dir: Any = "") -> str:
        """The folder the page's reads were saved under, with the reads'
        answer text from stdin saved beside them for their versions."""
        folder = str(self.opts.get("reads") or "")
        if folder:
            self.fence(folder, "--reads", land_dir)
        if not folder or not Path(folder).is_dir():
            raise Done({"ok": False, "reason": "no_reads", "line": "Name the folder the reads were saved under."}, 2)
        text = self.opts.get("stdin")
        if text:
            n = len(list(Path(folder).glob("answer-hub-*.txt")))
            (Path(folder) / ("answer-hub-%02d.txt" % n)).write_text(text, encoding="utf-8")
        return folder

    def docs(self, reads: str, coll: str) -> List[Tuple[str, Dict[str, Any], Optional[int]]]:
        return self.ch._saved_docs(reads, coll)


def _saved_texts(raw: str) -> List[str]:
    """The texts a device answer the cloud tool saved may be in. cr1#2178: a
    long answer from an MCP tool (`device_bash`) is saved as a JSON list of
    text content blocks, each with type text and the answer in text (or an
    envelope with a `content` list of them), so its first line is `[`. Each
    text block is read in order. Anything else, a list of plain writes
    included, is the answer as plain text, as before."""
    try:
        val = json.loads(raw)
    except ValueError:
        return [raw]
    if isinstance(val, dict) and isinstance(val.get("content"), list):
        val = val["content"]
    if not (isinstance(val, list) and val and all(isinstance(b, dict) and "type" in b for b in val)):
        return [raw]
    return [b["text"] for b in val if b.get("type") == "text" and isinstance(b.get("text"), str)]


def _read_step3(raw: str) -> Any:
    """STEP3's writes from the file the turn names with `--vetted`: the JSON
    after `STEP3`, as vet printed it, or (cr1#2178) the whole saved answer,
    in which the STEP3 line is found. Raises ValueError when there is none."""
    for text in _saved_texts(raw):
        t = text.strip()
        lines = [ln.strip() for ln in t.splitlines()]
        tagged = [ln[len("STEP3"):].strip() for ln in lines if ln.startswith("STEP3")]
        for cand in tagged or [t]:
            try:
                return json.loads(cand)
            except ValueError:
                continue
    raise ValueError("no STEP3")


def _read_boot(path: str) -> Optional[Dict[str, Any]]:
    """The device's `boot` answer, as the cloud tool saved it (padded): plain
    text, or the content blocks an MCP tool's long answer is saved as."""
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    need = ("nonce", "runtime", "manifest_sha", "page", "land_dir", "guards")
    for text in _saved_texts(raw):
        try:
            val = json.loads(text.lstrip().splitlines()[0])
        except (IndexError, ValueError):
            continue
        if isinstance(val, dict) and val.get("verb") == "boot" and all(k in val for k in need):
            return val
    return None


def _plugin_root() -> Path:
    return HERE.parent.parent


def _input_doc(doc_id: str, fields: Dict[str, Any], version: Optional[int]) -> Dict[str, Any]:
    """One document for an input file: its id, version and fields, with
    S3's count field dropped so it changes neither bytes nor hash."""
    return {"doc_id": doc_id, "version": version, "data": {k: v for k, v in fields.items() if k != COUNT_FIELD}}


def input_bytes(body: Dict[str, Any]) -> bytes:
    """An input file's bytes: canonical JSON (sorted keys, no spaces)."""
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _press_sets(c: Cont, reads: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Read 4's waiting presses and reads 5 and 6's page actions, as saved."""
    waiting, page = [], []
    for doc_id, fields, version in c.docs(reads, "choices"):
        if fields.get("applied") is not True:
            waiting.append(_input_doc(doc_id, fields, version))
        if fields.get("by_page") is True:
            page.append(_input_doc(doc_id, fields, version))
    return waiting, page


def connector_presses(c: Cont, reads: str) -> List[str]:
    """The waiting presses the save would hand to the connector part (S1
    P09 round 5): by the save's own sort, `plan_apply` (read and compute
    only, no workspace): its `inbox` rows and its "Missed something?" hub
    rows, the two lists `apply_run` makes `connectors.inbox` and
    `connectors.miss` from. Ids only."""
    waiting = [dict(fields, id=doc_id) for doc_id, fields, _v in c.docs(reads, "choices")
               if fields.get("applied") is not True]
    if not waiting:
        return []
    plan = c.ch.plan_apply(None, choices=waiting)
    ids = [str(r.get("id")) for r in plan.get("inbox") or [] if isinstance(r, dict) and r.get("id")]
    ids += [str(r.get("id")) for r in plan.get("hub") or []
            if isinstance(r, dict) and str(r.get("kind") or "") == "miss" and r.get("id")]
    return sorted(set(ids))


def _commit(c: Cont, state: Dict[str, Any], rid: str, name: str, body: Dict[str, Any]) -> str:
    """Stage one input file in the container and print its COMMIT: the
    file to commit and where it lands on the computer. Answers its hash."""
    data = input_bytes(body)
    stage = c.base / "stage" / rid
    stage.mkdir(parents=True, exist_ok=True)
    (stage / name).write_bytes(data)
    sha = sha256_hex(data)
    to = str(state["land_dir"]).rstrip("/\\") + "/" + rid + "/" + name
    c.emit("COMMIT", {"from": str(stage / name), "sha": sha, "to": to})
    return sha


def _own_light(c: Cont, reads: str, rid: str) -> Optional[Dict[str, Any]]:
    """`status/update` as the read saved it, when it is this run's and running:
    P07's `beat_refused_next` decides, so a run that reads its light again
    after a refused beat goes on or stands down by the same rule (158gh)."""
    light = next((f for d, f, _v in c.docs(reads, "status") if d == "update"), None)
    if isinstance(light, dict) and c.ch.beat_refused_next({"data": light}, rid) == "go_on":
        return light
    return None


#: S1 5.3 (`requests/update`), as the page's `reqId()` makes it (cockpit.html):
#: `"req-" + Date.now().toString(36) + Math.random().toString(36).slice(2, 8)`,
#: with no separator. The time is 8 base-36 characters for every clock from
#: 1972 to 2059; the random part is up to six (`slice` can give fewer).
_REQ_ID_RE = re.compile(r"req-([0-9a-z]{8})([0-9a-z]{0,6})")


def _req_newer(req_id: Any, answered: Any) -> bool:
    """158gh MUST 1 (case 12): a request is taken when it is newer than the
    one the light already answers (`answers_req`), so a request is taken
    once: by its page time, then its random part. An id that is not the
    page's shape is never taken; with none answered, any well-formed one is."""
    m = _REQ_ID_RE.fullmatch(str(req_id or ""))
    if not m:
        return False
    old = _REQ_ID_RE.fullmatch(str(answered or ""))
    if not old:
        return True
    return (int(m.group(1), 36), m.group(2)) > (int(old.group(1), 36), old.group(2))


def _runner() -> Optional[str]:
    """Where the run is started from (S1 5.3, D10): the container's own
    `CR_RUNNER`, one of the door's values, or None (the claim then names none)."""
    import workspace_access as wa

    val = str(os.environ.get(wa.RUNNER_ENV) or "").strip()
    return val if val in wa.RUNNER_VALUES else None


def stand_down(c: Cont, rid: str, why: str) -> Dict[str, Any]:
    """S1 P08 (5.11): the light is not this run's. The RESULTS already
    printed still go; no feed, beat or light; the device ends `finish none`."""
    c.device("finish", "none", "--run-id", rid)
    return {"ok": True, "stood_down": True, "run_id": rid, "why": why,
            "next": "send any RESULTS the device printed, then the DEVICE line"}


def c_c1(c: Cont) -> Dict[str, Any]:
    boot = _read_boot(str(c.opts.get("boot") or ""))
    if boot is None:
        return {"ok": True, "fallback": True, "reason": "boot_unreadable"}
    root = _plugin_root()
    import workspace_access as wa

    mine = wa.expect(root)
    if str(boot.get("runtime") or "") != str(mine.get("plugin_version") or ""):
        return {"ok": True, "fallback": True, "reason": "runtime_lags",
                "runtime": boot.get("runtime"), "plugin": mine.get("plugin_version")}
    page = str(c.opts.get("page") or "")
    if not page:
        return {"ok": True, "fallback": True, "reason": "no_cr_page"}
    g = boot.get("guards") if isinstance(boot.get("guards"), dict) else {}
    if not g.get("known"):
        return {"ok": True, "fallback": True, "reason": "guards_unknown"}
    nonce = str(boot["nonce"])
    if not g.get("ok"):
        c.device("stop", str(g.get("reason") or "guard"), "--nonce", nonce)
        return {"ok": False, "stop": True, "reason": "guard:" + str(g.get("reason")), "line": g.get("line") or ""}
    if str(boot.get("page") or "") != page:
        # S1 P09 (158lw, PB13's S1 raised): the stub's page is not the one the
        # folder's Hub config names, as after a set-up that published a new page
        # registered the tasks first (#2003). Nothing is written yet, so fall
        # back: the whole bootloader reads the page from the folder's own config.
        return {"ok": True, "fallback": True, "reason": "page_mismatch"}
    if str(boot.get("manifest_sha") or "") != str(mine.get("manifest_sha") or ""):
        c.device("stop", "runtime_mismatch", "--nonce", nonce)
        return {"ok": False, "stop": True, "reason": "runtime_mismatch"}
    c.ready(boot["land_dir"])
    reads = c.reads(boot["land_dir"])
    rid = str(c.opts.get("run_id") or "")
    reclaim = bool(c.opts.get("reclaim"))
    if reclaim:
        state = c.load(rid)
        if not state or state.get("reclaimed") or state.get("nonce") != nonce:
            return {"ok": False, "reason": "not_a_refused_claim", "line": "`c1 --reclaim` follows one refused claim, once."}
        state["reclaimed"] = True
    else:
        # S1 P09 round 5 (the S2 paper), before the claim, so nothing is written
        # either way. (1) The reads never landed: not one collection was
        # answered in `<reads>` (the page tool could not save there: an error,
        # a refusal, an approval nobody gave). That falls back, where it used to
        # stop `page_unread` on every fire. A page that answered something
        # unreadable keeps today's stop.
        if not c.ch.page_read_versions(reads).get("answered"):
            return {"ok": True, "fallback": True, "reason": "reads_not_saved"}
        # (2) The connector guard (SCRIPT_TAKES_CONNECTOR_PART).
        held = connector_presses(c, reads)
        if held and not SCRIPT_TAKES_CONNECTOR_PART:
            return {"ok": True, "fallback": True, "reason": "connector_part", "presses": len(held)}
        out = c.base / "start" / nonce
        # 158gh MUST 1: the script path's claim (its limits and first beat), who
        # runs it, and the request it answers when that one is newer than the light's
        req0 = next((f for d, f, _v in c.docs(reads, "requests") if d == "update"), {})
        light0 = next((f for d, f, _v in c.docs(reads, "status") if d == "update"), {})
        take = isinstance(req0, dict) and _req_newer(req0.get("req_id"),
                                                     (light0 if isinstance(light0, dict) else {}).get("answers_req"))
        ans = c.ch.refresh_start(reads, str(out), leg="update", path="script", runner=_runner(),
                                 answers_req=str(req0["req_id"]) if take else None)
        if ans.get("stop"):
            c.device("stop", "busy", "--nonce", nonce)
            return {"ok": False, "stop": True, "reason": "busy", "line": str(ans.get("line") or "")}
        if not ans.get("ok"):
            c.device("stop", "page_unread", "--nonce", nonce)
            return {"ok": False, "stop": True, "reason": "page_unread", "line": str(ans.get("line") or "")}
        rid = str(ans.get("run_id") or "")
        batches = [b for b in ans.get("batches") or [] if b]
        if not rid or not batches:
            return {"ok": True, "fallback": True, "reason": "start_shape"}
        c.emit("CLAIM", batches[0])
        for b in batches[1:]:
            c.emit("LATER", b)
        state = {"run_id": rid, "nonce": nonce, "page": page, "land_dir": boot["land_dir"],
                 "manifest_sha": boot["manifest_sha"], "scope": str(ans.get("scope") or "all"),
                 "full_at": str(ans.get("full_at") or ""), "inbox_senders": ans.get("inbox_senders") or {},
                 "start_check": str(ans.get("start_check") or ""), "taken": bool(take)}
        if take and str(req0.get("scope") or "") == "all" and state["scope"] != "all":
            # S1 5.3: a taken request's scope widens the run's; the claim says so
            # too, since a busy stop behind it reads the claim's scope
            state["scope"] = "all"
            cf = (batches[0][0] or {}).get("file_path") if batches[0] and isinstance(batches[0][0], dict) else None
            if cf:
                doc = json.loads(Path(cf).read_text(encoding="utf-8"))
                doc["scope"] = "all"
                Path(cf).write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    waiting, page_actions = _press_sets(c, reads)
    held_back = 0
    if reclaim and not SCRIPT_TAKES_CONNECTOR_PART:
        # Train update-1 review M3 (158np): a reclaim follows a claim already
        # written, so it cannot fall back; a send, draft or "Missed something?"
        # pressed since T3 is left out of this in1, unclaimed, and the next run
        # falls back for it, as the guard above does on a first claim.
        held = set(connector_presses(c, reads))
        if held:
            kept = [w for w in waiting if str(w.get("doc_id")) not in held]
            held_back = len(waiting) - len(kept)
            waiting = kept
    req = next((f for d, f, _v in c.docs(reads, "requests") if d == "update"), {})
    body = {"full_at": state["full_at"], "inbox_senders": state["inbox_senders"], "made_at": _iso(),
            "manifest_sha": state["manifest_sha"], "nonce": nonce, "page": page, "page_actions": page_actions,
            "run_id": rid, "scope": state["scope"], "start_check": state["start_check"], "waiting": waiting}
    if state.get("taken") and isinstance(req, dict) and req.get("sends") == "hold":
        # case 12: only a request this run takes rides in1
        body["sends"] = "hold"
    if reclaim:
        # PB8, the Mac red on #1995: `made_at` is to the second and the rest
        # is the same on the same reads, so a reclaim inside the first claim's
        # second made the first in1's bytes, which `claim --again` refuses as
        # input_reused. Marked, the reclaim's in1 is never the first's.
        body["again"] = True
    sha = _commit(c, state, rid, "in1.json", body)
    state["in1_sha"] = sha
    _reads_used(state, reads)
    c.save(rid, state)
    if reclaim:
        c.device("claim", "--again", "--run-id", rid, "--sha", sha)
    else:
        c.device("claim", "--run-id", rid, "--sha", sha)
    return {"ok": True, "run_id": rid, "waiting": len(waiting), "page_actions": len(page_actions),
            "sends": body.get("sends") or "", "held_back": held_back, "next": "send CLAIM alone; on its yes, LATER, COMMIT, then the DEVICE line"
            if not reclaim else "COMMIT, then the DEVICE line"}


def c_c2(c: Cont) -> Dict[str, Any]:
    rid = str(c.opts.get("run_id") or "")
    state = c.load(rid)
    if not state:
        return {"ok": False, "reason": "not_after_c1"}
    reads = c.reads(state.get("land_dir") or "")
    light = _own_light(c, reads, rid)
    if light is None:
        return stand_down(c, rid, "light_not_this_runs")
    waiting, page_actions = _press_sets(c, reads)
    body = {"light": light, "made_at": _iso(), "manifest_sha": state["manifest_sha"], "nonce": state["nonce"],
            "page": state["page"], "page_actions": page_actions, "run_id": rid, "waiting": waiting}
    sha = _commit(c, state, rid, "in2.json", body)
    state["in2_sha"] = sha
    _reads_used(state, reads)
    c.save(rid, state)
    c.device("run", "--run-id", rid, "--sha", sha)
    return {"ok": True, "run_id": rid, "waiting": len(waiting), "next": "COMMIT, then the DEVICE line"}


#: S1-P21 round 1 (158hd M1): cbeat's own refusals of its reads folder
CBEAT_READS_LINES = {
    "no_choices_read": "Re-list `choices` (applied == false) after the connector part, into a new folder, for cbeat.",
    "reads_not_fresh": "cbeat needs the re-list made after the connector part, never a folder c1 or c2 read.",
}
CBEAT_READS_NEXT = ("re-list status and choices (applied == false) into a new folder, then cbeat again; "
                    "if that cannot be done, light-guard, then fail stopped")


def _reads_used(state: Dict[str, Any], reads: str) -> None:
    """Record a reads folder a container verb used (c1, c2), by its place."""
    seen = [str(x) for x in state.get("reads_seen") or []]
    if _norm(reads) not in seen:
        seen.append(_norm(reads))
    state["reads_seen"] = seen


def c_cbeat(c: Cont) -> Dict[str, Any]:
    """The connector part's end (5.4 TC): this run's light, then the results
    file `--results` names, checked (`results_problem`) and fenced on the
    re-listed claims (`results_kept`, S1-P21). Prints KEEP: the results step
    3 of `cockpit-apply-detail.md` writes, and the presses left for the next
    run; then the light's beat (P07's `update_beat`: one pinned `update` of
    `status/update`, printed as a BATCH to send first; none when the light
    was read with no version); then in3 with the kept results only, for the
    device's `vet`, which checks them before step 3 writes any (158hd S1).
    Round 1 (158hd M1): the reads are the re-list made after the connector
    part. A folder whose answers do not include the `choices` re-list is
    refused (`no_choices_read`), so the fence never runs on nothing and
    leaves every result; so is a folder c1 or c2 already read
    (`reads_not_fresh`), which shows the presses as they were before the act.
    A refused beat is read again at the next verb, which stands down by
    `beat_refused_next` (`_own_light`). With `--slow` (TS, S1 P09's 158lw)
    it makes the slow call instead (`c_slow_call`), after the light check."""
    rid = str(c.opts.get("run_id") or "")
    state = c.load(rid)
    if not state:
        return {"ok": False, "reason": "not_after_c1"}
    folder = str(c.opts.get("reads") or "")
    if not folder:
        return stand_down(c, rid, "light_not_this_runs")
    c.fence(folder, "--reads", state.get("land_dir") or "")
    # the reads' answer text (stdin) saved beside them: the light's version,
    # which the beat is pinned to (no version, no beat), and the re-list's
    reads = c.reads(state.get("land_dir") or "")
    if _own_light(c, reads, rid) is None:
        return stand_down(c, rid, "light_not_this_runs")
    # S1 P09 (158lw): TS's slow call reads a fresh light read and no re-list,
    # so it goes its own way here, before the connector part's checks below
    if c.opts.get("slow"):
        return c_slow_call(c, rid, state, reads)
    if _norm(folder) in [str(x) for x in state.get("reads_seen") or []]:
        return {"ok": False, "reason": "reads_not_fresh", "line": CBEAT_READS_LINES["reads_not_fresh"],
                "next": CBEAT_READS_NEXT}
    if "choices" not in (c.ch.page_read_versions(reads).get("answered") or []):
        return {"ok": False, "reason": "no_choices_read", "line": CBEAT_READS_LINES["no_choices_read"],
                "next": CBEAT_READS_NEXT}
    try:
        results = json.loads(Path(str(c.opts.get("results") or "")).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        results = None
    if not isinstance(results, dict):
        return {"ok": False, "reason": "no_results", "line": "Name the file the connector part's results were saved to."}
    why = results_problem(results)
    if why:
        return {"ok": False, "reason": why, "line": "Each result is the one the connector part's call answered."}
    kept, left = results_kept(c, reads, rid, results)
    keep_file = c.base / "stage" / rid / "kept-results.json"
    keep_file.parent.mkdir(parents=True, exist_ok=True)
    keep_file.write_text(json.dumps(kept, sort_keys=True), encoding="utf-8")
    c.emit("KEEP", {"file": str(keep_file), "kept": sorted(kept), "left": left})
    light_v = next(((f, v) for d, f, v in c.docs(reads, "status") if d == "update"), ({}, None))
    n_beat = int(state.get("beat_n") or 0) + 1
    beat = c.ch.update_beat({"data": light_v[0], "version": light_v[1]}, rid, n_beat)
    if beat:
        c.emit("BATCH", [beat])
        state = dict(state, beat_n=n_beat)
    body = {"made_at": _iso(), "manifest_sha": state["manifest_sha"], "nonce": state["nonce"], "page": state["page"],
            "results": kept, "run_id": rid}
    # PB13's N1 (158it): the re-list's version of each kept press, which the
    # device's `vet` pins step 3's writes to, on its yes only
    body["pins"] = {d: v for d, _f, v in c.docs(reads, "choices") if d in kept}
    sha = _commit(c, state, rid, "in3.json", body)
    _reads_used(state, reads)  # 158lz: cland's re-list is made after STEP3, never this one
    c.save(rid, dict(state, in3_sha=sha))
    c.device("vet", "--run-id", rid, "--sha", sha)
    return {"ok": True, "run_id": rid, "results": len(kept), "left": left, "beat": bool(beat),
            "next": ("send the beat's BATCH, then " if beat else "")
            + "COMMIT, then the DEVICE vet line; its yes prints STEP3 (step 3, pinned to this re-list), "
              "then the re-list after it and cland, for run " + rid}


def _vetted_results(c: Cont, rid: str, state: Dict[str, Any], path: str) -> Optional[Dict[str, Any]]:
    """158nl+ (new1's A and B on 4ba9953b0, raised to MUST): the results vet
    passed, shown by the STEP3 it printed on its yes. The container cannot
    see the device's state, so the turn saves STEP3's writes, as vet printed
    them, to a file and names it (`--vetted`). They must be the very plan vet
    makes from cbeat's in3 (staged here, checked by its hash): one update of
    `choices/<id>` per result, pinned to in3's pin, carrying that result.
    Answers in3's results, or None: no STEP3 (cland before vet, or after its
    refusal), or one that is not vet's. With no results vet prints no
    STEP3, and none is needed."""
    try:
        data = (c.base / "stage" / rid / "in3.json").read_bytes()
        in3 = json.loads(data.decode("utf-8")) if sha256_hex(data) == str(state.get("in3_sha") or "") else None
    except (OSError, UnicodeDecodeError, ValueError):
        in3 = None
    if not isinstance(in3, dict) or not isinstance(in3.get("results"), dict):
        return None
    results = in3["results"]
    pins = in3.get("pins") if isinstance(in3.get("pins"), dict) else {}
    if not results:
        return results
    try:
        step3 = _read_step3(Path(path).read_text(encoding="utf-8") if path else "")
    except (OSError, ValueError):
        return None
    if not _step3_whole(step3, results, pins):
        return None
    if any((w.get("data") or {}).get("result") != results.get(str(w.get("doc_id"))) for w in step3):
        return None
    return results


#: 158lz: cland's own refusals of its reads folder
CLAND_READS_LINES = {
    "no_choices_read": "Re-list `choices` (this run's claims) after STEP3 was sent, into a new folder, for cland.",
    "reads_not_fresh": "cland needs the re-list made after STEP3, never a folder c1, c2 or cbeat read.",
    "not_vetted": "cland follows vet's yes: save STEP3, as vet printed it, to a file and name it with --vetted. "
                  "Nothing was written and this run's claims stay; with no STEP3, vet first.",
}


def c_cland(c: Cont) -> Dict[str, Any]:
    """158lz MUST: what STEP3 landed. The reads are the re-list of this run's
    claims, made after STEP3 was sent (and any entry the page refused sent
    again without it), into a new folder. A kept result landed when its press
    shows it: applied, with this very result, and still this run's. Every
    other kept result is left: never counted applied in this run's receipt.
    158nl (PB13's S1 on 4ba9953b0, raised to MUST): every kept press is one
    TC1 acted on (the send went out, or the draft was made), so its claim is
    never given back: a released press would read as never touched, so the
    page's Undo would delete it and the next run would draft it again.
    Instead, its entry is written ONCE more, pinned to this re-list's version
    (RELAND, from `apply_repin` with the kept result), and the turn re-lists
    and runs cland again. That second pass never re-lands. A press whose
    entry is refused again keeps this run's claim, which lapses as before.
    One another run holds is that run's. 158nl+ (new1's A and B): cland
    reads the results vet passed, never cbeat's KEEP file, and only with the
    STEP3 vet printed (`_vetted_results`); cland before vet, or after vet's
    refusal, is refused (`not_vetted`) and writes nothing, so it neither
    re-lands a result vet never passed nor moves a press vet's STEP3 is
    pinned to. The in3 (build's fresh one, 158lw)
    is committed only on the pass that prints no RELAND, and names the
    landed ids only, so the receipt counts no press whose result is not on
    the page."""
    rid = str(c.opts.get("run_id") or "")
    state = c.load(rid)
    if not state:
        return {"ok": False, "reason": "not_after_c1"}
    if not state.get("in3_sha"):
        return {"ok": False, "reason": "not_after_cbeat", "line": "`cland` follows cbeat, vet and STEP3."}
    folder = str(c.opts.get("reads") or "")
    if not folder:
        return stand_down(c, rid, "light_not_this_runs")
    c.fence(folder, "--reads", state.get("land_dir") or "")
    seen = [str(x) for x in state.get("reads_seen") or []]
    if _norm(folder) in seen:
        return {"ok": False, "reason": "reads_not_fresh", "line": CLAND_READS_LINES["reads_not_fresh"]}
    reads = c.reads(state.get("land_dir") or "")
    if _own_light(c, reads, rid) is None:  # PB13 S2: cland stands down on another run's light
        return stand_down(c, rid, "light_not_this_runs")
    answered = c.ch.page_read_versions(reads).get("answered") or []
    if "choices" not in answered:
        return {"ok": False, "reason": "no_choices_read", "line": CLAND_READS_LINES["no_choices_read"]}
    # 158nl+ (new1's A and B): only what vet passed, by the STEP3 it printed;
    # with none, nothing is written and the claims stay, so vet can still run
    kept = _vetted_results(c, rid, state, str(c.opts.get("vetted") or ""))
    if kept is None:
        _reads_used(state, reads)
        c.save(rid, state)
        return {"ok": False, "reason": "not_vetted", "line": CLAND_READS_LINES["not_vetted"]}
    listed = {str(d): (f, v) for d, f, v in c.docs(reads, "choices")}
    landed: List[str] = []
    left: List[str] = []
    pins: Dict[str, Any] = {}
    reland_done = state.get("reland_done") is True
    for cid in sorted(kept):
        f, ver = listed.get(cid, (None, None))
        mine = isinstance(f, dict) and str(f.get("claimed_by") or "") == rid
        if mine and f.get("applied") is True and f.get("result") == kept[cid]:
            landed.append(cid)
            continue
        left.append(cid)
        if (not reland_done and mine and f.get("applied") is not True
                and isinstance(ver, int) and not isinstance(ver, bool)):
            pins[cid] = ver
    c.emit("LANDED", {"landed": landed, "left": left})
    _reads_used(state, reads)
    if pins:
        relanding = {k: kept[k] for k in sorted(pins)}
        plan = c.ch.apply_repin(docs=[{"doc_id": k, "version": pins[k], "data": {"id": k}} for k in sorted(pins)],
                                results=relanding, status=None)
        writes = plan.get("writes") if isinstance(plan, dict) else None
        if _step3_whole(writes, relanding, pins):
            c.emit("RELAND", writes)
            c.save(rid, dict(state, reland_done=True))
            return {"ok": True, "run_id": rid, "landed": len(landed), "left": left, "reland": sorted(pins),
                    "next": "send RELAND as one batch, then re-list this run's claims into a fresh folder "
                            "and cland again (its second answer never re-lands)"}
    body = {"landed": landed, "made_at": _iso(), "manifest_sha": state["manifest_sha"], "nonce": state["nonce"],
            "page": state["page"], "run_id": rid}
    sha = _commit(c, state, rid, "in3.json", body)
    c.save(rid, dict(state, in3_sha=sha))
    c.device("build", "--run-id", rid, "--sha", sha)
    return {"ok": True, "run_id": rid, "landed": len(landed), "left": left,
            "next": "COMMIT, then the DEVICE build line"}


def c_slow_call(c: Cont, rid: str, state: Dict[str, Any], reads: str) -> Dict[str, Any]:
    """TS (5.4, 5.11; S1 P09, 158lw), `cbeat --slow --next <continue|build>`,
    after cbeat's light check: the slow call the device's `next` asked for.
    First the slow mark (P07's `update_slow_mark`: a beat that stretches the
    light's limit to 15 minutes), printed as a BATCH to send first; none when
    the light was read with no version. Then the device line. When the save
    said `continue`, that is `run --continue` on a fresh in2 (new1's S2):
    the last in2's presses, with a new time, the light just read and the next
    hop, so many slow calls never meet in2's age limit. When the rebuild said
    `build`, it is `build` on a new in3 with no results. `hop` keeps two calls
    inside one second from making the same bytes (new1's S1). It reads no
    connector results and makes no other line."""
    nxt = str(c.opts.get("next") or "")
    if nxt not in SLOW_NEXT:
        return {"ok": False, "reason": "slow_next",
                "line": "`cbeat --slow` takes `--next continue` or `--next build`, the device's own `next`."}
    last2: Optional[Dict[str, Any]] = None
    if nxt == "continue":
        # the in2 this run committed last, as staged here, checked by its hash
        try:
            data = (c.base / "stage" / rid / "in2.json").read_bytes()
            last2 = json.loads(data.decode("utf-8")) if sha256_hex(data) == str(state.get("in2_sha") or "") else None
        except (OSError, UnicodeDecodeError, ValueError):
            last2 = None
        if not isinstance(last2, dict) or str(last2.get("run_id") or "") != rid:
            return {"ok": False, "reason": "not_after_c2", "line": "`run --continue` follows c2's in2."}
    light, version = next(((f, v) for d, f, v in c.docs(reads, "status") if d == "update"), ({}, None))
    n_beat = int(state.get("beat_n") or 0) + 1
    mark = c.ch.update_slow_mark({"data": light, "version": version}, rid, n_beat)
    if mark:
        c.emit("BATCH", [mark])
        state = dict(state, beat_n=n_beat)
    if nxt == "continue":
        hop = int(state.get("continue_hop") or 0) + 1
        body = dict(last2 or {}, hop=hop, light=light, made_at=_iso())
        sha = _commit(c, state, rid, "in2.json", body)
        c.save(rid, dict(state, in2_sha=sha, continue_hop=hop))
        c.device("run", "--continue", "--run-id", rid, "--sha", sha)
    else:
        hop = int(state.get("build_hop") or 0) + 1
        body = {"hop": hop, "made_at": _iso(), "manifest_sha": state["manifest_sha"], "nonce": state["nonce"],
                "page": state["page"], "results": {}, "run_id": rid}
        sha = _commit(c, state, rid, "in3.json", body)
        c.save(rid, dict(state, in3_sha=sha, build_hop=hop))
        c.device("build", "--run-id", rid, "--sha", sha)
    return {"ok": True, "run_id": rid, "slow": nxt, "beat": bool(mark),
            "next": ("send the slow mark's BATCH, then " if mark else "") + "COMMIT, then the DEVICE line"}


def c_c3(c: Cont) -> Dict[str, Any]:
    rid = str(c.opts.get("run_id") or "")
    state = c.load(rid)
    if not state:
        return {"ok": False, "reason": "not_after_c1"}
    reads = c.reads(state.get("land_dir") or "")
    if _own_light(c, reads, rid) is None:
        return stand_down(c, rid, "light_not_this_runs")
    files = [a for a in c.opts.get("args") or [] if a]
    try:
        parts = int(str(c.opts.get("parts") or ""))
    except ValueError:
        parts = -1
    token = str(c.opts.get("token") or "")
    if parts < 0 or len(files) != parts or not token:
        c.device("fail", "unpack_failed", "--run-id", rid)
        return {"ok": False, "reason": "unpack_failed", "line": FAIL_LINES["unpack_failed"]}
    ans = c.ch.unpack_refresh(files, str(c.base / "unpack" / rid), reads, token=token, parts=parts)
    if not ans.get("ok"):
        c.device("fail", "unpack_failed", "--run-id", rid)
        return {"ok": False, "reason": "unpack_failed", "line": str(ans.get("line") or FAIL_LINES["unpack_failed"])}
    for b in ans.get("batches") or []:
        if b:
            c.emit("BATCH", b)
    word = "sent" if ans.get("wall_sent") is True else ("notsent" if ans.get("wall_sent") is False else "none")
    c.device("finish", word, "--run-id", rid)
    return {"ok": True, "run_id": rid, "batches": len(ans.get("batches") or []), "wall": word,
            "next": "send each BATCH in order, then the DEVICE line"}


#: #2002 (158gr S1): the folder the page's reads are saved under, made here
#: under the temp folder this file's own fence reads (`_tmp_base`), so the
#: reads' folder and `--reads`' fence can never disagree, wherever a seat's
#: session scratch sits.
READS_DIR_PREFIX = "cr-hub-reads-"


def c_reads_dir(c: Cont) -> Dict[str, Any]:
    """A new, empty folder for this run's page reads. It takes no path."""
    folder = _tmp_base() / (READS_DIR_PREFIX + secrets.token_hex(8))
    c.fence(folder, "--reads")
    folder.mkdir(parents=True, exist_ok=False)
    return {"ok": True, "reads": folder.as_posix(),
            "next": "save every page read of this run under `reads`, and pass it as --reads"}


def c_light_guard(c: Cont) -> Dict[str, Any]:
    rid = str(c.opts.get("run_id") or "")
    reads = c.reads()
    if _own_light(c, reads, rid) is None:
        return {"ok": True, "set_light": False, "run_id": rid, "next": "reply with the line; set no light"}
    return {"ok": True, "set_light": True, "run_id": rid, "next": "set the LIGHT the device printed on status/update"}


CONTAINER_VERBS = {"reads-dir": c_reads_dir, "c1": c_c1, "c2": c_c2, "cbeat": c_cbeat, "cland": c_cland,
                   "c3": c_c3, "light-guard": c_light_guard}


def main_container(verb: str, opts: Dict[str, Any]) -> int:
    if not sys.stdin.isatty() and opts.get("stdin_ok", True):
        try:
            opts["stdin"] = sys.stdin.read()
        except (OSError, ValueError):
            opts["stdin"] = ""
    c: Optional[Cont] = None
    try:
        c = Cont(verb, opts)
        answer = CONTAINER_VERBS[verb](c)
        code = 0 if answer.get("ok") else 1
    except Done as end:
        answer, code = end.answer, end.code
    text = json.dumps(dict(answer, verb=verb), separators=(",", ":"), sort_keys=True) + "\n"
    if c:
        text += "".join(ln + "\n" for ln in c.lines)
    sys.stdout.write(text)
    return code


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    verb, opts = parse(argv)
    if verb in CONTAINER_VERBS:
        return main_container(verb, opts)
    if verb not in VERBS and verb != "part":
        sys.stdout.write(json.dumps({"ok": False, "reason": "unknown_verb", "verb": verb}) + "\n")
        return 2
    run: Optional[Run] = None
    try:
        run = Run(verb, opts)
        fence_paths(run, verb)
        if verb == "part":
            _ans, raw = v_part(run)
            sys.stdout.write(_pad(raw + "\n"))
            return 0
        answer = VERBS[verb](run)
        code = 0
    except Done as end:
        answer, code = end.answer, end.code
    except Exception as exc:  # noqa: BLE001 - S1: one answer, and every line already made, always
        answer = {"ok": False, "reason": "script_raised:" + type(exc).__name__, "next": "fail stopped",
                  "run_id": str(opts.get("run_id") or ""),
                  "line": "The update stopped at a step that failed; nothing more was written."}
        code = 1
    answer = dict(answer, verb=verb, s=(run.secs if run else {}))
    text = json.dumps(answer, separators=(",", ":"), sort_keys=True) + "\n"
    if run:
        text += "".join(ln + "\n" for ln in run.lines)
    sys.stdout.write(_pad(text) if verb == "boot" else text)
    return code


if __name__ == "__main__":
    sys.exit(main())
