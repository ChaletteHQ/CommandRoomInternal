#!/usr/bin/env python3
"""The Hub's job list (cr1#1801, owner ruling 130h): the rules for work the page starts, as one request document per meeting and kind.

A press that starts slow work (Prep this one, Process, Enrich) writes one
request document, `jobs/<meeting key>.<kind>`, and shows "working" at once; a
small worker drains the list. This module holds the rules both sides follow,
as reads and pure functions; it writes nothing itself. A kind's own work
writes through its own writers.

The document (the contract in `regions_v6.12.md`, "The job list"):

  key, kind   the meeting's calendar key and the kind of work; no title,
              time or person (the worker finds those in the book)
  state       asked, running, done or failed
  asked_at    when the owner pressed
  at          when the state last changed (the run's last mark)
  claim       {run, at, where}: which run took it, when, and where it ran
              (`local` on the owner's computer, or `cloud`; ruling 135c;
              or `chat`, a chat the owner opened to do it, decision D2)
  attempts    how many runs have taken it
  carry       the ids of the waiting presses for the same meeting that are
              saved before the work (ruling 128g)
  line        one plain sentence for the page: what it did, or why it failed

The rules, each pinned in `tests/run_hub_jobs_test.py` (HUBJOBS1):

  - the page writes only the asked document, and never over a live job;
  - a worker takes a job with one write pinned to the version it read
    (`claim_write`); if the pin fails, another worker took it: leave it and
    go on. The version rule's "redo once" does NOT apply here;
  - a job is taken at most `ATTEMPTS_CAP` times; past that it is failed
    with its line;
  - a job asked and not claimed for `ASK_UNSTARTED_MINUTES`, or running
    with no mark for its kind's `RUNNING_LIMIT_MINUTES`, reads as not
    started and can be taken again while attempts remain;
  - only the run that holds the claim (its run id and where it runs) ends
    a job, and only once;
  - a local worker and a cloud worker can wake for the same job (135c,
    cr1#1811): the claim is decided by the page's version, never by a
    clock, so exactly one takes it. The age rules compare one worker's clock
    to another's mark, so a run reads as dead only past its limit plus
    `CLOCK_SKEW_MINUTES`, and a mark that reads as in the future is live;
  - a job's carried presses are saved before its work (`ready_for_work`);
  - each Hub Update's start wakes the worker when a job waits unclaimed
    (`should_wake`, ruling 132b); a day with no jobs wakes nothing.

The store is behind a small interface (`JobStore`): read the documents with
their versions, write one pinned. On a real seat that is the page's
database through a saved read (cr1#1763, `cockpit_helpers._saved_docs` with
the versions from the read's own answer) and a pinned `batch` of one; this
module never types a version. Nothing here is wired into the page, the
orchestrators or the task registry yet (v6.12 groundwork).
"""
from __future__ import annotations

import datetime as _dt
import re
from typing import Any, Dict, Iterable, List, Optional, Protocol, Tuple

JOB_COLLECTION = "jobs"
KINDS = ("prep", "writeup", "enrich")
STATES = ("asked", "running", "done", "failed")
#: How many runs may take one job; past this it is failed (one retry).
ATTEMPTS_CAP = 2
#: An asked job no run has claimed for this long reads as not started (the
#: page's own `NO_START_MS`, 8 minutes).
ASK_UNSTARTED_MINUTES = 8
#: A running job with no mark for this long, per kind, has a dead run. The
#: `prep` limit is the page's `PREP_ONE_WAIT_MS`; #1787 and #1788 set theirs.
RUNNING_LIMIT_MINUTES = {"prep": 30}
RUNNING_LIMIT_DEFAULT = 30
#: The Update's safety net leaves an ask this new to the press's own wake,
#: so a press and an Update together start one worker, not two.
WAKE_GRACE_MINUTES = 2
#: Where a worker runs (ruling 135c): the owner's computer first, the cloud
#: as the fallback. Every claim names one. A chat the owner opened to do the
#: work is the third runner (`chat`, decision D2 of the background-runs
#: design, notes/design_background_runs.md): it claims the same job the same
#: way, so the Hub shows working and then done whoever did it.
WHERES = ("local", "cloud", "chat")
#: How far two workers' clocks may disagree before a live run could read as
#: dead: a run reads as dead only this far past its kind's limit.
CLOCK_SKEW_MINUTES = 5
#: The worker's own light (`status/work`); a live one is already draining.
WORKER_LEG = "work"
WORKER_LIGHT_MINUTES = 30

#: A meeting key: the characters a page document id takes, the kind after
#: the last dot.
_KEY_RE = re.compile(r"^[A-Za-z0-9_\-.~:@+]{1,180}$")

FAILED_ATTEMPTS_LINE = "This did not finish after {n} tries. Press Try again to ask once more."
FORGED_LINE = "This request was not made by the Hub, so nothing was done."
NOTHING_LINE = "Nothing is waiting."
#: Review of #1810 (item 3): the request document's fields, and only these,
#: are ever written back. A field the page added is not copied on.
CONTRACT_FIELDS = ("key", "kind", "state", "asked_at", "at", "claim", "attempts", "carry", "line")
#: Review of #1810 (item 6): a job put back on the list (a passing failure,
#: or one left for a running Update) is not taken again for this long.
RETRY_BACKOFF_MINUTES = 5
#: Review of #1810 (item 5): a done or failed job is cleared after this long,
#: and past this many the oldest ended ones go first.
ENDED_KEEP_HOURS = 48
ENDED_KEEP_MAX = 50
NO_VERSION_ASK = "no_version"
LOST_CLAIM_LINE = "Another run took this job first; this run left it alone."
NOT_YOURS_LINE = "Another run holds this job now, so this run did not end it."
NOT_RUNNING_LINE = "This job is not running, so it was not ended again."
NO_VERSION_LINE = "The job's version could not be read, so it was not claimed."
NO_WHERE_LINE = "A worker must say where it runs, so this job was not claimed."
#: A second press while the job is live writes nothing and says this.
ALREADY_LINE = "Already working on it."
#: The page wrote the ask but could not start the worker: it marks its own
#: ask `fire: failed` (outside the contract's fields, so the first worker
#: write drops it), and the row offers Try again until a run takes it.
FIRE_FAILED_LINE = "Did not start. Press Try again."


class JobStore(Protocol):
    """What the claim needs of the page's database. On a real seat:
    `read_all` is a saved `list` on `jobs` (cr1#1763: each document's
    fields with the version the read's answer listed), and `write` is one
    pinned `batch` entry, which the database refuses when the document
    changed since it was read, or when a write to an existing document
    carries no pin."""

    def read_all(self) -> List[Tuple[str, Dict[str, Any], Optional[int]]]:
        ...

    def write(self, doc_id: str, fields: Dict[str, Any], if_version: Optional[int]) -> Dict[str, Any]:
        ...


# ---------------------------------------------------------------- time
def _parse(value: Any) -> Optional[_dt.datetime]:
    if not value:
        return None
    try:
        t = _dt.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=_dt.timezone.utc)


def _iso(t: _dt.datetime) -> str:
    return t.astimezone(_dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _now(now_iso: Any) -> _dt.datetime:
    t = _parse(now_iso) if not isinstance(now_iso, _dt.datetime) else now_iso
    return t or _dt.datetime.now(_dt.timezone.utc)


def _minutes(since: Any, now: _dt.datetime) -> Optional[float]:
    t = _parse(since)
    return None if t is None else (now - t).total_seconds() / 60.0


# ---------------------------------------------------------------- the document
def job_id(key: str, kind: str) -> str:
    """`<meeting key>.<kind>`, the document id in `jobs`."""
    return f"{key}.{kind}"


def parse_job_id(doc_id: str) -> Optional[Tuple[str, str]]:
    """`(key, kind)`, or None for an id that is not a job's."""
    key, dot, kind = str(doc_id or "").rpartition(".")
    if not dot or kind not in KINDS or not _KEY_RE.match(key):
        return None
    return key, kind


def ask_doc(key: str, kind: str, carry: Iterable[str] = (), *, now_iso=None) -> Dict[str, Any]:
    """The page's one write: the asked document."""
    at = _iso(_now(now_iso))
    return {"key": key, "kind": kind, "state": "asked", "asked_at": at, "at": at, "claim": None,
            "attempts": 0, "carry": [str(c) for c in carry or () if str(c)], "line": ""}


def read_job(doc_id: str, fields: Any, version: Optional[int]) -> Dict[str, Any]:
    """One saved job document as the rules read it: `{id, key, kind, fields,
    version, forged}`. A document whose id, key and kind disagree, or whose
    kind or state is unknown, is forged: never taken, never worked."""
    f = dict(fields) if isinstance(fields, dict) else {}
    parsed = parse_job_id(doc_id)
    forged = (parsed is None or not isinstance(fields, dict)
              or (str(f.get("key") or ""), str(f.get("kind") or "")) != parsed
              or str(f.get("state") or "") not in STATES)
    key, kind = parsed if parsed else ("", "")
    v = version if isinstance(version, int) and not isinstance(version, bool) and version >= 1 else None
    return {"id": str(doc_id), "key": key, "kind": kind, "fields": f, "version": v, "forged": forged}


def jobs_from_read(docs: Iterable[Tuple[str, Any, Optional[int]]]) -> List[Dict[str, Any]]:
    """Every document of a saved read of `jobs` (`(doc_id, fields, version)`,
    as `cockpit_helpers._saved_docs` answers), read as jobs. Nothing is
    dropped: a reload sees every job the database holds."""
    return [read_job(d, f, v) for d, f, v in docs or []]


def _attempts(f: Dict[str, Any]) -> int:
    a = f.get("attempts")
    return a if isinstance(a, int) and not isinstance(a, bool) and a >= 0 else 0


def _mark(f: Dict[str, Any]) -> Any:
    """The run's last mark: the later of the state's time and the claim's."""
    claim = f.get("claim") if isinstance(f.get("claim"), dict) else {}
    marks = [t for t in (_parse(f.get("at")), _parse(claim.get("at"))) if t is not None]
    return _iso(max(marks)) if marks else None


def running_limit(kind: str) -> int:
    return int(RUNNING_LIMIT_MINUTES.get(kind, RUNNING_LIMIT_DEFAULT))


def _mark_age(f: Dict[str, Any], now: _dt.datetime) -> Optional[float]:
    """Minutes since the run's last mark, or None when there is none. Review
    of #1810 (item 2): a mark further in the future than `CLOCK_SKEW_MINUTES`
    is no mark (another clock may run a little ahead, never more), so it can
    never keep a dead run live forever."""
    age = _minutes(_mark(f), now)
    if age is None or age < -CLOCK_SKEW_MINUTES:
        return None
    return age


def _stale_running(job: Dict[str, Any], now: _dt.datetime) -> bool:
    f = job["fields"]
    if str(f.get("state") or "") != "running":
        return False
    age = _mark_age(f, now)
    # cr1#1811: another worker's clock wrote the mark. A mark a little in the
    # future is live (age below zero), and only a run past the limit plus the
    # skew is dead.
    return age is None or age > running_limit(job["kind"]) + CLOCK_SKEW_MINUTES


def takeable(job: Dict[str, Any], now_iso=None) -> bool:
    """A worker may take this job: asked, or running with a dead run, and
    attempts remain. A forged job is never taken."""
    if job.get("forged"):
        return False
    now = _now(now_iso)
    f = job["fields"]
    if _attempts(f) >= ATTEMPTS_CAP:
        return False
    state = str(f.get("state") or "")
    if state == "asked" and _backing_off(f, now):
        return False
    return state == "asked" or _stale_running(job, now)


def _backing_off(f: Dict[str, Any], now: _dt.datetime) -> bool:
    """Review of #1810 (item 6): a job put back on the list carries its line
    (a fresh ask has none) and is not taken again for
    `RETRY_BACKOFF_MINUTES` after it was put back. Nothing wakes a worker at
    the end of the back-off itself: the job is taken by the next wake, the
    next Hub Update's safety net (`should_wake`) or the page's own re-wake
    when it loads or comes back into view (review of #1828)."""
    if not str(f.get("line") or ""):
        return False
    age = _minutes(f.get("asked_at") or f.get("at"), now)
    return age is not None and -CLOCK_SKEW_MINUTES <= age < RETRY_BACKOFF_MINUTES


def exhausted(job: Dict[str, Any], now_iso=None) -> bool:
    """A job no run may take again: its run died or it waits, and the
    attempts are used up. The worker fails it with its line."""
    if job.get("forged"):
        return False
    now = _now(now_iso)
    f = job["fields"]
    state = str(f.get("state") or "")
    return _attempts(f) >= ATTEMPTS_CAP and (state == "asked" or _stale_running(job, now))


def job_state(fields: Any, *, kind: str = "", now_iso=None) -> Dict[str, Any]:
    """Where a job stands, for drawing (the page's `mxWork`): `nothing`,
    `working`, `done` or `failed` with its line. An ask no run claimed in
    `ASK_UNSTARTED_MINUTES`, or a run with no mark past its kind's limit,
    reads as not started (`nothing`, `stale: true`)."""
    if not isinstance(fields, dict) or str(fields.get("state") or "") not in STATES:
        return {"state": "nothing", "line": "", "stale": False}
    now = _now(now_iso)
    state = str(fields["state"])
    if state == "done":
        return {"state": "done", "line": str(fields.get("line") or ""), "stale": False}
    if state == "failed":
        return {"state": "failed", "line": str(fields.get("line") or ""), "stale": False}
    if state == "asked" and str(fields.get("fire") or "") == "failed":
        return {"state": "failed", "line": FIRE_FAILED_LINE, "stale": False}
    if state == "asked":
        age = _minutes(fields.get("asked_at") or fields.get("at"), now)
        # review of #1828: an ask dated further ahead than the clock skew is no
        # time at all, so it can never read as working forever
        stale = age is None or age > ASK_UNSTARTED_MINUTES or age < -CLOCK_SKEW_MINUTES
    else:
        age = _mark_age(fields, now)
        stale = age is None or age > running_limit(kind or str(fields.get("kind") or "")) + CLOCK_SKEW_MINUTES
    return {"state": "nothing" if stale else "working", "line": "", "stale": stale}


def ask_plan(existing: Any, key: str, kind: str, carry: Iterable[str] = (), *, version: Optional[int] = None,
             now_iso=None) -> Dict[str, Any]:
    """The page's press (`mxStart`): `{write, if_version, why}`. `write` is
    the asked document, or None when the job is live (asked and not yet
    stale, or running with a live run): a second press, a second tab or a
    reload adds nothing and never writes over it. A job that is done, failed
    or reads as not started is asked afresh.

    Review of #1810 (item 1), "Try again": a press over an existing job is
    pinned to the `version` the page read it at (`if_version`). So a worker
    that claimed the job after that read makes the press's write refused,
    and the work never runs twice; with no version read, nothing is written
    (`why: no_version`). A new job has none to pin."""
    if kind not in KINDS or not _KEY_RE.match(str(key or "")):
        return {"write": None, "if_version": None, "why": "forged"}
    if isinstance(existing, dict) and job_state(existing, kind=kind, now_iso=now_iso)["state"] == "working":
        return {"write": None, "if_version": None, "why": "live", "line": ALREADY_LINE}
    if not isinstance(existing, dict):
        return {"write": ask_doc(key, kind, carry, now_iso=now_iso), "if_version": None, "why": "new"}
    v = version if isinstance(version, int) and not isinstance(version, bool) and version >= 1 else None
    if v is None:
        return {"write": None, "if_version": None, "why": NO_VERSION_ASK}
    return {"write": ask_doc(key, kind, carry, now_iso=now_iso), "if_version": v, "why": "again"}


# ---------------------------------------------------------------- the worker
def _pinned(job: Dict[str, Any], fields: Dict[str, Any]) -> Dict[str, Any]:
    data = {k: fields[k] for k in CONTRACT_FIELDS if k in fields}
    return {"op": "set", "collection": JOB_COLLECTION, "doc_id": job["id"], "data": data,
            "if_version": job["version"]}


def claim_write(job: Dict[str, Any], run_id: str, *, where: Optional[str] = None,
                now_iso=None) -> Dict[str, Any]:
    """The claim: one write that sets running, this run, where it runs and
    the time, and adds one to attempts, pinned to the version the run read.
    `{ok, write, line}`; with no version read, or no place it runs, it is
    refused in code, never sent unpinned."""
    if where not in WHERES:
        return {"ok": False, "write": None, "line": NO_WHERE_LINE}
    if not takeable(job, now_iso):
        return {"ok": False, "write": None, "line": NOTHING_LINE}
    if job.get("version") is None:
        return {"ok": False, "write": None, "line": NO_VERSION_LINE}
    at = _iso(_now(now_iso))
    f = dict(job["fields"], state="running", at=at, claim={"run": str(run_id), "at": at, "where": where},
             attempts=_attempts(job["fields"]) + 1, line="")
    return {"ok": True, "write": _pinned(job, f), "line": ""}


def _held_by(job: Dict[str, Any], run_id: str, where: Optional[str]) -> Optional[str]:
    """None when this run, where it runs, holds the job's live claim; else
    the reason not. A local and a cloud run with the same id are two runs."""
    f = job["fields"]
    if str(f.get("state") or "") != "running":
        return NOT_RUNNING_LINE
    claim = f.get("claim") if isinstance(f.get("claim"), dict) else {}
    if str(claim.get("run") or "") != str(run_id):
        return NOT_YOURS_LINE
    if str(claim.get("where") or "") != str(where or ""):
        return NOT_YOURS_LINE
    return None


def mark_write(job: Dict[str, Any], run_id: str, *, where: Optional[str] = None, now_iso=None) -> Dict[str, Any]:
    """The run's mark while it works: only the claim's holder, pinned."""
    why = _held_by(job, run_id, where)
    if why or job.get("version") is None:
        return {"ok": False, "write": None, "line": why or NO_VERSION_LINE}
    return {"ok": True, "write": _pinned(job, dict(job["fields"], at=_iso(_now(now_iso)))), "line": ""}


def finish_write(job: Dict[str, Any], run_id: str, *, ok: bool, line: str, retry: bool = False,
                 where: Optional[str] = None, now_iso=None) -> Dict[str, Any]:
    """The end of a job: done, or failed with its line, by the run that
    holds the claim only, pinned. A run that lost its claim (its run was
    taken over), or a job already ended, is refused: a job never completes
    twice. `retry` puts a job whose work failed for a passing reason back
    to asked while attempts remain. The claim stays on the record, so a job
    ended says where it ran."""
    why = _held_by(job, run_id, where)
    if why or job.get("version") is None:
        return {"ok": False, "write": None, "line": why or NO_VERSION_LINE}
    at = _iso(_now(now_iso))
    f = dict(job["fields"], at=at, line=str(line or ""))
    if ok:
        f["state"] = "done"
    elif retry and _attempts(job["fields"]) < ATTEMPTS_CAP:
        # asked again now: it reads as waiting, and backs off from now
        f.update(state="asked", claim=None, asked_at=at, line=str(line or "") or "Trying again shortly.")
    else:
        f["state"] = "failed"
    return {"ok": True, "write": _pinned(job, f), "line": ""}


def fail_write(job: Dict[str, Any], *, line: str, now_iso=None) -> Dict[str, Any]:
    """Failing a job no run holds: an exhausted job, or a forged request.
    Pinned; refused with no version read."""
    if job.get("version") is None:
        return {"ok": False, "write": None, "line": NO_VERSION_LINE}
    f = dict(job["fields"], state="failed", at=_iso(_now(now_iso)), line=str(line))
    return {"ok": True, "write": _pinned(job, f), "line": ""}


def plan_prune(jobs: Iterable[Dict[str, Any]], *, now_iso=None) -> List[Dict[str, Any]]:
    """Review of #1810 (item 5): the ended jobs to clear, as pinned deletes:
    every done or failed job ended more than `ENDED_KEEP_HOURS` ago, and past
    `ENDED_KEEP_MAX` ended jobs the oldest ones. A job that is asked or
    running is never cleared, and nothing is deleted without its version."""
    now = _now(now_iso)
    ended = [j for j in jobs or [] if not j.get("forged") and j.get("version") is not None
             and str(j["fields"].get("state") or "") in ("done", "failed")]
    ended.sort(key=lambda j: (str(j["fields"].get("at") or ""), j["id"]), reverse=True)
    out = []
    for i, j in enumerate(ended):
        age = _minutes(j["fields"].get("at"), now)
        if i >= ENDED_KEEP_MAX or age is None or age > ENDED_KEEP_HOURS * 60:
            out.append({"op": "delete", "collection": JOB_COLLECTION, "doc_id": j["id"], "if_version": j["version"]})
    return out


def next_job(jobs: Iterable[Dict[str, Any]], *, now_iso=None) -> Optional[Dict[str, Any]]:
    """The job a worker takes next: the oldest ask among the takeable ones."""
    ready = [j for j in jobs or [] if takeable(j, now_iso)]
    if not ready:
        return None
    return min(ready, key=lambda j: (str(j["fields"].get("asked_at") or ""), j["id"]))


def plan_drain(jobs: Iterable[Dict[str, Any]], run_id: str, *, where: Optional[str] = None,
               now_iso=None) -> Dict[str, Any]:
    """What a worker does next, from one read of the list: `{claim, job,
    settle, prune, line}`. `settle` fails every exhausted job and every forged
    request that still reads asked or running, each with its line, pinned.
    `prune` clears the ended jobs past their keep (`plan_prune`), pinned.
    `claim` takes the next job, or is None with `NOTHING_LINE`. One job per
    claim: after a job ends, the worker reads the list again."""
    jobs = list(jobs or [])
    settle = []
    for j in jobs:
        state = str(j["fields"].get("state") or "")
        if j.get("forged") and state in ("asked", "running"):
            w = fail_write(j, line=FORGED_LINE, now_iso=now_iso)
        elif exhausted(j, now_iso):
            w = fail_write(j, line=FAILED_ATTEMPTS_LINE.format(n=ATTEMPTS_CAP), now_iso=now_iso)
        else:
            continue
        if w["ok"]:
            settle.append(w["write"])
    prune = plan_prune(jobs, now_iso=now_iso)
    nxt = next_job(jobs, now_iso=now_iso)
    if nxt is None:
        return {"claim": None, "job": None, "settle": settle, "prune": prune, "line": NOTHING_LINE}
    c = claim_write(nxt, run_id, where=where, now_iso=now_iso)
    return {"claim": c["write"], "job": nxt if c["ok"] else None, "settle": settle, "prune": prune, "line": c["line"]}


def claim_next(store: JobStore, run_id: str, *, where: Optional[str] = None, now_iso=None) -> Dict[str, Any]:
    """Read the list and take the next job through `store`, once: `{job,
    line, lost}`. A refused claim means another worker took it: this run
    leaves it (`lost`), and does NOT read again and retry that job."""
    plan = plan_drain(jobs_from_read(store.read_all()), run_id, where=where, now_iso=now_iso)
    for w in plan["settle"]:
        store.write(w["doc_id"], w["data"], w["if_version"])
    if not plan["claim"]:
        return {"job": None, "line": plan["line"], "lost": None}
    res = store.write(plan["claim"]["doc_id"], plan["claim"]["data"], plan["claim"]["if_version"])
    if not res.get("ok"):
        return {"job": None, "line": LOST_CLAIM_LINE, "lost": plan["claim"]["doc_id"]}
    job = dict(plan["job"], fields=plan["claim"]["data"], version=res.get("version"))
    return {"job": job, "line": "", "lost": None}


def ready_for_work(job: Dict[str, Any], choices: Iterable[Any]) -> Dict[str, Any]:
    """Carried presses first (ruling 128g): `{ready, save}`. `save` lists
    the job's carried presses that still wait on the page (not applied), in
    the order the job names them; they are saved through the Update's own
    save (`update_claim`, `update_save`) before the work, and the work
    starts only when none waits (`ready`). A carried press the page no
    longer holds was saved already, or removed: it is not waited on."""
    waiting: Dict[str, Any] = {}
    for raw in choices or []:
        c = raw.get("data") if isinstance(raw, dict) and isinstance(raw.get("data"), dict) else raw
        if isinstance(c, dict) and c.get("applied") is not True and not c.get("applied_at"):
            cid = str(c.get("id") or (raw.get("doc_id") if isinstance(raw, dict) else "") or "")
            if cid:
                # Review of #1828 (MUST 2): the document exactly as read, its
                # envelope kept (`doc_id`, `version`), so the Update's claim of
                # it is pinned; the inner data alone would lose the version.
                waiting[cid] = raw
    carry = [str(x) for x in job["fields"].get("carry") or [] if str(x)]
    save = [waiting[c] for c in carry if c in waiting]
    return {"ready": not save, "save": save}


def should_wake(jobs: Iterable[Dict[str, Any]], lights: Optional[Dict[str, Any]] = None, *,
                now_iso=None) -> Dict[str, Any]:
    """Ruling 132b, the safety net: should a Hub Update's start wake the
    worker? `{wake, jobs}`. Yes when a job is takeable or exhausted (it needs
    a worker to take or to fail it), unless it is an ask younger than
    `WAKE_GRACE_MINUTES` (the press's own wake is on its way) or the
    worker's light shows a live run (it drains the list itself). A list with
    nothing waiting wakes nothing."""
    now = _now(now_iso)
    lights = lights or {}
    wl = lights.get(WORKER_LEG) if isinstance(lights.get(WORKER_LEG), dict) else {}
    if str(wl.get("state") or "") == "running":
        age = _minutes(wl.get("at"), now)
        if age is not None and age <= WORKER_LIGHT_MINUTES:
            return {"wake": False, "jobs": []}
    need = []
    for j in jobs or []:
        if not (takeable(j, now_iso) or exhausted(j, now_iso)):
            continue
        f = j["fields"]
        if str(f.get("state") or "") == "asked" and not f.get("claim"):
            age = _minutes(f.get("asked_at") or f.get("at"), now)
            if age is not None and age < WAKE_GRACE_MINUTES:
                continue
        need.append(j["id"])
    return {"wake": bool(need), "jobs": need}


# ---------------------------------------------------------------- the drain
#: cr1#1801, the temporary-folder rule (140h): the claim and the work may run
#: in two steps on two machines (on a device seat the run's shell is the
#: cloud container, the door's writer the computer). So nothing is kept in a
#: folder between them: the claim's answer travels with the run, under a
#: check over the job as claimed, and the work step takes the job only when
#: that check holds. It checks the run's copying, not an adversary.
JOB_CHECK_SALT = "cr1-hub-job-v1"
JOB_CHECK_LINE = "The job this run was handed did not match its claim, so nothing was done."
#: The kinds a worker knows how to do today, each with the step it runs.
#: #1787 adds `writeup` (cr1#1801: the capture leg narrowed to one meeting),
#: #1788 `enrich` (cr1#1801: a cited research brief saved beside the prep, no
#: record changed), one entry each.
DISPATCH: Dict[str, str] = {"prep": "prep", "writeup": "writeup", "enrich": "enrich"}
NO_KIND_LINE = "This kind of work is not ready yet, so nothing was done."
PREPARED_LINE = "Prepared."
ALREADY_PREPARED_LINE = "Already prepared, so nothing was prepared twice."
WRITTEN_UP_LINE = "Written up."
ALREADY_WRITTEN_UP_LINE = "Already written up, so nothing was written twice."
RESEARCHED_LINE = "Research brief saved."
ALREADY_RESEARCHED_LINE = "Already researched, so nothing was researched twice."
#: The done and the already-done line, by kind.
DONE_LINES: Dict[str, Tuple[str, str]] = {"prep": (PREPARED_LINE, ALREADY_PREPARED_LINE),
                                          "writeup": (WRITTEN_UP_LINE, ALREADY_WRITTEN_UP_LINE),
                                          "enrich": (RESEARCHED_LINE, ALREADY_RESEARCHED_LINE)}
WORK_FAILED_LINE = "The work did not finish. Press Try again to ask once more."


def job_check(run_id: Any, where: Any, job: Any) -> str:
    """The check over a claimed job as the claim answered it: the SHA-256
    of the run, where it runs, the job's id, version and fields in one fixed
    form (sorted keys, no spaces, ASCII). Pure."""
    import hashlib
    import json

    j = job if isinstance(job, dict) else {}
    body = json.dumps({"run_id": run_id, "where": where, "id": j.get("id"), "version": j.get("version"),
                       "fields": j.get("fields")}, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256((JOB_CHECK_SALT + "|" + body).encode("utf-8")).hexdigest()


def job_handed(run_id: Any, where: Any, job: Any, check: Any) -> Dict[str, Any]:
    """The work step's intake: `{ok, job, line}`. The job is taken only when
    `check` is the claim's check over exactly what was handed; anything
    changed, added or dropped stops the step with `JOB_CHECK_LINE`."""
    ok = isinstance(check, str) and re.fullmatch(r"[0-9a-f]{64}", check) is not None \
        and isinstance(job, dict) and check == job_check(run_id, where, job)
    return {"ok": ok, "job": job if ok else None, "line": "" if ok else JOB_CHECK_LINE}


def dispatch(job: Dict[str, Any]) -> Dict[str, Any]:
    """`{step, line}`: the step a claimed job runs, by its kind. A kind with
    no step yet has none, and the job is ended failed with `NO_KIND_LINE`."""
    kind = str((job or {}).get("kind") or (job or {}).get("fields", {}).get("kind") or "")
    step = DISPATCH.get(kind)
    return {"step": step, "line": "" if step else NO_KIND_LINE}


def work_outcome(job: Dict[str, Any], run_id: str, result: Any, *, where: Optional[str] = None,
                 now_iso=None) -> Dict[str, Any]:
    """The job's end from what its work answered, as `finish_write` writes
    it. `result` is one of: `{done: true}` (the work was done), `{already:
    true}` (it had been done before: done, nothing written twice),
    `{refused: <line>}` (a fence said no: failed with that line, never
    retried), `{error: <line>, retry: bool}` (it did not finish: back to
    asked while attempts remain when `retry`, else failed), `{wait: <line>}`
    (its presses belong to a running Update, `carry_plan`: back to asked
    with the try given back). Anything else is a failure with
    `WORK_FAILED_LINE`."""
    r = result if isinstance(result, dict) else {}
    if isinstance(r.get("wait"), str) and r["wait"].strip():
        # cr1#1801: left for a running Update; back on the list as it was
        # asked, the try this run took given back
        why = _held_by(job, run_id, where)
        if why or job.get("version") is None:
            return {"ok": False, "write": None, "line": why or NO_VERSION_LINE}
        at = _iso(_now(now_iso))
        f = dict(job["fields"], state="asked", claim=None, at=at, asked_at=at, line=r["wait"].strip(),
                 attempts=max(0, _attempts(job["fields"]) - 1))
        return {"ok": True, "write": _pinned(job, f), "line": ""}
    done_line, already_line = DONE_LINES.get(str((job.get("fields") or {}).get("kind") or ""), DONE_LINES["prep"])
    if r.get("done") is True:
        return finish_write(job, run_id, ok=True, line=str(r.get("line") or done_line), where=where, now_iso=now_iso)
    if r.get("already") is True:
        return finish_write(job, run_id, ok=True, line=already_line, where=where, now_iso=now_iso)
    if isinstance(r.get("refused"), str) and r["refused"].strip():
        return finish_write(job, run_id, ok=False, line=r["refused"].strip(), where=where, now_iso=now_iso)
    line = str(r.get("error") or "").strip() or WORK_FAILED_LINE
    return finish_write(job, run_id, ok=False, line=line, retry=r.get("retry") is True, where=where, now_iso=now_iso)


# ---------------------------------------------------------------- carried presses and a running Update
#: cr1#1801 (the Coordinator's ruling on #1828): while an Update's light reads
#: running, the presses waiting on the page belong to that Update or its
#: queued rerun. The worker then saves none of them, and leaves the job on
#: the list untouched; it carries them only when no Update holds the light.
UPDATE_LEG = "update"
#: How long an Update's running light is live: the Hub's own limit for it.
UPDATE_LIGHT_MINUTES = 15
CARRY_OWN_LINE = "Saved this meeting's waiting presses first."
CARRY_UPDATE_LINE = "An update is saving this meeting's presses now, so this job waits for it."


def update_holds(lights: Optional[Dict[str, Any]] = None, *, now_iso=None) -> bool:
    """True while the Update's light reads running and is live."""
    ul = (lights or {}).get(UPDATE_LEG)
    if not isinstance(ul, dict) or str(ul.get("state") or "") != "running":
        return False
    age = _minutes(ul.get("at"), _now(now_iso))
    return age is not None and age <= UPDATE_LIGHT_MINUTES + CLOCK_SKEW_MINUTES


def carry_plan(job: Dict[str, Any], choices: Iterable[Any], lights: Optional[Dict[str, Any]] = None, *,
               now_iso=None) -> Dict[str, Any]:
    """Carried presses first (128g), and never under a running Update:
    `{ready, save, by_update, line}`. With nothing of the job's waiting, the
    work is ready and nothing is saved. With presses waiting and an Update
    holding its light, nothing is saved, the work is not ready (`by_update`),
    and the job goes back on the list with `CARRY_UPDATE_LINE`
    (`work_outcome`'s `wait`). Otherwise the worker saves them itself, and
    says so with `CARRY_OWN_LINE`."""
    r = ready_for_work(job, choices)
    if not r["save"]:
        return {"ready": True, "save": [], "by_update": False, "line": ""}
    if update_holds(lights, now_iso=now_iso):
        return {"ready": False, "save": [], "by_update": True, "line": CARRY_UPDATE_LINE}
    return {"ready": False, "save": r["save"], "by_update": False, "line": CARRY_OWN_LINE}
