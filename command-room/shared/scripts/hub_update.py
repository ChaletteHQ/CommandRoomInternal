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
    build                    (update_build) the rebuild, or the rest of it;
                             after the connector part, in3's results.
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
        self.budget = DEVICE_SLOW_BUDGET_S if (verb in SLOW_VERBS or opts.get("continue")) \
            else DEVICE_CALL_BUDGET_S
        self.lines: List[str] = []
        self.secs: Dict[str, float] = {}
        self.unemptied: List[str] = []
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
        refused = False
        for name in self.landing_files(run_id):
            rel = self.land_rel(run_id, name)
            if not blank and ".stale." in name:
                continue  # an aside a refused delete left: renaming it again only grows its name (DEL1)
            if not blank:
                try:
                    if (self.ws / rel).stat().st_size == 0:
                        continue  # empty already: nothing to keep out of the folder, and no aside of an aside
                except OSError:
                    continue
            blanked = False
            if blank:
                w = self.wa.write(rel, "", holder="hub_update", ctx=self.ctx)
                blanked = isinstance(w, dict) and bool(w.get("ok"))
            if refused:
                # DEL1 (140h) with P05 review M2 (158d): after one refused delete only the
                # removing stops; every later copy is still written empty, or counted as left
                if not blanked:
                    left = True
                continue
            got = self.wa.remove(rel, holder="hub_update", ctx=self.ctx)
            gone = isinstance(got, dict) and bool(got.get("removed")) and not got.get("moved_to")
            if not (gone or blanked):
                left = True
            if isinstance(got, dict) and (got.get("moved_to") or got.get("left_in_place")):
                # the door said the mount refuses deletes (its own remove says the one line):
                # one refusal, then no more removes this call
                refused = True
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
                    if self.empty_landing(folder.name, blank=False):
                        n += 1
                    else:
                        self.unemptied.append(folder.name)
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
VERB_INPUT = {"claim": "in1.json", "run": "in2.json", "build": "in3.json"}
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
    return {"parts": len(parts), "ran": ran, "record_ok": bool(res.get("ok")), "line": state["record_line"],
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
        state = run.load(nonce)
        state.update(run_id=rid)
        run.save(nonce, state)
        run.rename(nonce, rid)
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
    if cont and sha != state.get("in2_sha"):
        raise Done({"ok": False, "reason": "input_not_the_same", "next": "fail input_failed", "run_id": rid}, 1)
    if not cont and sha == state.get("in1_sha"):
        raise Done({"ok": False, "reason": "input_reused", "next": "fail input_failed", "run_id": rid}, 1)
    state.update(in2_sha=sha, phase="saving")
    run.save(rid, state)
    env = run.door("writer", CH + "update_save", {
        "fired_via": _fired_via(), "n_more": int(state.get("n_more") or 0),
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


def v_build(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    state = run.load(rid)
    if state.get("ended") or state.get("phase") not in ("build", "detail", "saved"):
        raise Done({"ok": False, "reason": "nothing_to_build",
                    "line": "`build` follows a claim or save that said build, or the connector part."}, 2)
    results = None
    if state.get("phase") == "detail":
        inp, sha = check_input(run, "in3.json", state)
        if sha in (state.get("in1_sha"), state.get("in2_sha")):
            raise Done({"ok": False, "reason": "input_reused", "next": "fail input_failed", "run_id": rid}, 1)
        results = inp.get("results") if isinstance(inp.get("results"), dict) else {}
        state["in3_sha"] = sha
    return dict({"ok": True, "run_id": rid}, **rebuild(run, state, results))


def v_part(run: Run) -> Tuple[Dict[str, Any], str]:
    rid = str(run.opts.get("run_id") or "")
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


VERBS = {"boot": v_boot, "claim": v_claim, "run": v_run, "build": v_build, "finish": v_finish,
         "fail": v_fail, "stop": v_stop}


def parse(argv: List[str]) -> Tuple[str, Dict[str, Any]]:
    verb = argv[0] if argv else ""
    opts: Dict[str, Any] = {"args": []}
    flags = {"--in": "in", "--sha": "sha", "--out": "out", "--run-id": "run_id", "--nonce": "nonce"}
    i = 1
    while i < len(argv):
        a = argv[i]
        if a in flags and i + 1 < len(argv):
            opts[flags[a]] = argv[i + 1]
            i += 2
            continue
        if a == "--again":
            opts["again"] = True
        elif a == "--continue":
            opts["continue"] = True
        else:
            opts["args"].append(a)
        i += 1
    return verb, opts


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    verb, opts = parse(argv)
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
