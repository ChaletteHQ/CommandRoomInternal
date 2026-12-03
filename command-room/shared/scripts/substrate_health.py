#!/usr/bin/env python3
"""Substrate-integrity health surfacing (T2 — FS-04 / FS-05 / FS-06 / FS-15).

One read-only report the health check + morning brief use to surface substrate
alarms in plain English. These are LOUD by design — the dogfood found the
defensive readers degrading SILENTLY (a truncated entities.json rendered
default-brand docs with no warning anywhere; a clobbered events.jsonl lost ~440
events off disk). Silence is the bug; this module is the alarm.

Checks:
  - FS-04: an events.jsonl seq-high-water regression marker left by a refused
    append (a stale lineage clobbered the live log; batch was quarantined).
  - FS-05 / FS-15: any core substrate JSON (entities / aliases / workspace_config)
    that will not parse — corruption or a mid-sync truncation.
  - FS-06: duplicate seq numbers in events.jsonl (append-gate race across
    machine forks) that mis-target seq-keyed references.
  - CLOCKTS1: rows whose `ts` leads the `.seqhw` witness — forward-dated stamps
    already in the permanent ledger. Nothing in the product detected a future
    timestamp before this, which is how one workspace ran eighteen days and
    1,242 wrong rows with every other check green.
  - FS-15 (read-time): `.readalarm.json` sidecars dropped by the defensive
    readers (read_alarm.py) when a read served corrupt bytes MID-FIRE. This
    catches what the scan-time parse check cannot: the 2026-07-14 dogfood had
    the legacy Cowork app's sync cache serve a truncated entities.json for ~90 minutes while
    disk and Drive were both clean — by the time any scan ran, the file read
    clean again and the evidence was gone. The sidecar survives the window;
    a recent alarm is surfaced even when the file is healthy NOW.

Pure / substrate-only / stdlib. Never raises — a check that can't run returns
a clean result, never a false alarm.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import timezone as _timezone
from pathlib import Path

_UTC = _timezone.utc

_CORE_JSONS = ("entities.json", "aliases.json")

#: cr1#1830: the alarm when the off-limits list is there but cannot be read.
#: Ruling 222: calm words, no list named; starts with mail_rules.HELD_LEAD.
OFF_LIMITS_UNREADABLE_ALARM = (
    "Names on your meetings and new mail are paused for now. Your mail settings "
    "can be changed again once they are restored or set up in Settings.")
#: cr1#1837: the alarm when the last Hub Update could not send the off-limits
#: list to the page (live mail and the live Today wait for a fresh one).
WALL_NOT_SENT_ALARM = (
    "The last Hub Update did not bring your mail settings to the Hub, so the page "
    "keeps the copy it has, and pauses new mail by itself once that copy is a day "
    "old. The next Update tries again.")

#: Every off-limits alarm starts with these words, with or without a copy.
OFF_LIMITS_ALARM_LEAD = "Names on your meetings and new mail are paused for now."


def _off_limits_alarm(workspace_root) -> str:
    """cr1#1831: the off-limits alarm with the last readable copy's date and
    count (`mail_rules.held_line`), never a name; the plain alarm when that
    cannot be worked out."""
    try:
        from mail_rules import held_line
        return held_line(workspace_root)
    except Exception:  # noqa: BLE001
        return OFF_LIMITS_UNREADABLE_ALARM


_CONFIG_JSONS = ("workspace_config.json",)  # under _hq/


def _events_path(ws: Path) -> Path:
    # SPEC SYNC1 B1 — route through the (dormant) resolver; byte-identical to
    # `ws / "_hq" / "data" / "events.jsonl"` with no override.
    try:
        from data_root import resolve as _resolve_data_root
        return _resolve_data_root(ws) / "events.jsonl"
    except Exception:
        return ws / "_hq" / "data" / "events.jsonl"


def check_seq_regression(workspace_root) -> dict | None:
    """FS-04 — the regression marker, if a clobber was caught. None = clean.

    SPEC SYNC1 A2: check_substrate_regression now truth-checks the marker before
    returning it (a marker whose condition has resolved self-archives and
    returns None here), so a stale marker can't keep surfacing a false alarm."""
    from atomic_write import check_substrate_regression
    return check_substrate_regression(_events_path(Path(workspace_root)))


def check_stale_view(workspace_root) -> dict | None:
    """SPEC SYNC1 A1 — read-side staleness: is the events.jsonl view we can see
    behind its own recorded high-water? Returns the freshness dict when
    regressed, else None. Single-machine / fresh workspaces (no seqhw sidecar)
    return None — nothing to be stale against (back-compat, D-5)."""
    from atomic_write import events_freshness
    fr = events_freshness(_events_path(Path(workspace_root)))
    return fr if fr.get("regressed") else None


def preflight_freshness(
    workspace_root, retries: int = 3, backoff_s: float = 0.05
) -> dict:
    """SPEC SYNC1 A4 — mount-freshness preflight for scheduled fires. Run as
    step 0 of the maintenance dispatch: any write-chained fire refuses up front
    on a stale view instead of crashing into FS-04 five times and hand-writing
    an alert.

    Checks events_freshness regression + entities/aliases parse. Both stale
    mounts and mid-sync parse glitches are frequently transient (sighting #2's
    file was clean on disk), so a failing check is RETRIED ×`retries` with a
    short backoff. Still stale after the retries → write a `.mount_stale.json`
    sidecar (a sidecar, NOT an events append — any append through a stale view
    is exactly the clobber vector), render the alert via alarm_artifacts, sweep,
    and return not-ok so the caller EXITS BEFORE ANY JOB RUNS. Jobs then write no
    receipts → all stay due → auto re-fire next slot (the row-17 machinery,
    now without the five FS-04 crashes and the quarantine litter).

    Returns {ok, retries_used, detail}. A healthy workspace returns ok=True with
    retries_used=0 and never writes anything."""
    import time as _time
    from atomic_write import events_freshness

    ep = _events_path(Path(workspace_root))

    def _probe():
        fr = events_freshness(ep)
        parse_bad = check_json_parse(workspace_root)
        return fr, parse_bad

    fr, parse_bad = _probe()
    retries_used = 0
    while (fr.get("regressed") or parse_bad) and retries_used < retries:
        if backoff_s > 0:
            _time.sleep(backoff_s)
        retries_used += 1
        fr, parse_bad = _probe()

    ok = (not fr.get("regressed")) and not parse_bad
    detail = {
        "regressed": bool(fr.get("regressed")),
        "file_max_seq": fr.get("file_max_seq"),
        "seqhw_max": fr.get("seqhw_max"),
        "parse_bad": [b["file"] for b in parse_bad],
    }
    if not ok:
        _write_mount_stale_sidecar(ep, fr, retries_used)
        # Render the alert FROM a marker-shaped dict (A2: never hand-authored)
        # and immediately sweep — best-effort, must never break the preflight.
        try:
            import datetime as _dt
            from alarm_artifacts import sweep_alerts, write_alert
            marker = {
                "detected": _dt.datetime.now(_dt.timezone.utc).isoformat(),
                "file_max_seq": fr.get("file_max_seq"),
                "sidecar_max_seq": fr.get("seqhw_max"),
                "n_quarantined": 0,
                "quarantine_path": None,
                "holder": "preflight_freshness",
            }
            write_alert(workspace_root, marker)
            sweep_alerts(workspace_root)
        except Exception:
            pass
    return {"ok": ok, "retries_used": retries_used, "detail": detail}


def _write_mount_stale_sidecar(events_path, fr: dict, retries: int) -> None:
    """Best-effort `.mount_stale.json` next to events.jsonl (NOT an events
    append). reconcile_forward folds this into its receipt + clears it on the
    next healthy first-append."""
    try:
        import datetime as _dt
        from atomic_write import atomic_write_json
        from pathlib import Path as _P
        p = _P(events_path)
        gap = None
        if isinstance(fr.get("seqhw_max"), int) and isinstance(fr.get("file_max_seq"), int):
            gap = fr["seqhw_max"] - fr["file_max_seq"]
        atomic_write_json(p.with_name(p.name + ".mount_stale.json"), {
            "detected": _dt.datetime.now(_dt.timezone.utc).isoformat(),
            "file_max_seq": fr.get("file_max_seq"),
            "seqhw_max": fr.get("seqhw_max"),
            "seq_gap": gap,
            "retries": retries,
        })
    except Exception:
        pass


# SPEC SYNC1 D-4 reader half (check_entities_rev) REMOVED — M ruling 2026-07-21
# (SYNC1 review F4): it was wired to no surface and could only warn on a strict
# subset of what check_json_parse already surfaces; rev-based staleness detection
# has a structural ceiling (the sidecar syncs on the same mount as the file).
# The WRITE half stays: atomic_write stamps + bumps the `.rev` sidecar on every
# locked write — forward value if a real reader design ever lands.


def check_git_in_drive(workspace_root, max_hits: int = 25) -> list[str]:
    """SPEC SYNC1 B4 (advisory) — any `.git` directory under the workspace root
    is a git repo living inside a Drive-synced tree (sync churn + corruption
    risk). Warn + name the path; NEVER blocks. Read-only. Capped so a pathological
    tree can't hang system-health."""
    ws = Path(workspace_root)
    out: list[str] = []
    try:
        for gd in ws.rglob(".git"):
            if not gd.is_dir():
                continue
            try:
                rel = gd.parent.relative_to(ws)
            except ValueError:
                rel = gd.parent
            out.append(
                f"⚠ A git repository is living inside your synced workspace at "
                f"`{rel}` — Drive sync can corrupt a live `.git`. Relocate it to "
                f"~/repos/ (advisory; nothing is blocked)."
            )
            if len(out) >= max_hits:
                break
    except OSError:
        pass
    return out


def check_json_parse(workspace_root) -> list[dict]:
    """FS-05 / FS-15 — every core substrate JSON that will not parse. Empty =
    all clean. Each entry: {file, error}."""
    ws = Path(workspace_root)
    bad: list[dict] = []
    for name in _CORE_JSONS:
        p = ws / "_hq" / "data" / name
        if not p.exists():
            continue
        try:
            json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            bad.append({"file": name, "error": str(e)[:120]})
    from workspace_config_io import ConfigUnreadable, read_config

    for name in _CONFIG_JSONS:
        p = ws / "_hq" / name
        if not p.exists():
            continue
        try:
            read_config(p)   # cr1#1512: a byte-order mark is not corrupt; bad bytes never raise
        except ConfigUnreadable as e:
            bad.append({"file": name, "error": str(e)[:120]})
    return bad


def check_read_alarms(workspace_root) -> list[dict]:
    """FS-15 (read-time) — recent read-failure alarms recorded by the
    defensive readers. Empty = none. Each entry:
    {file, count, last_seen, last_reader, still_bad} where `still_bad` is
    whether the file fails to read/parse RIGHT NOW (False = the transient
    sync-cache-window case, the one a scan-only check would miss)."""
    try:
        from read_alarm import is_recent, read_alarm_for
    except ImportError:  # pragma: no cover
        return []
    ws = Path(workspace_root)
    out: list[dict] = []
    candidates: list[Path] = []
    data_dir = ws / "_hq" / "data"
    try:
        if data_dir.is_dir():
            candidates.extend(sorted(data_dir.glob("*.readalarm.json")))
    except OSError:
        pass
    cfg_sidecar = ws / "_hq" / ("workspace_config.json" + ".readalarm.json")
    if cfg_sidecar.exists():
        candidates.append(cfg_sidecar)
    for sc in candidates:
        target = sc.with_name(sc.name[: -len(".readalarm.json")])
        alarm = read_alarm_for(target)
        if not alarm or not is_recent(alarm):
            continue
        out.append({
            "file": target.name,
            "count": alarm.get("count") if isinstance(alarm.get("count"), int) else 1,
            "last_seen": str(alarm.get("last_seen") or ""),
            "last_reader": str(alarm.get("last_reader") or ""),
            "still_bad": _still_bad(target),
        })
    return out


def _still_bad(target: Path) -> bool:
    """Does `target` fail to read/parse right now? A missing file counts as
    healthy (its readers fall back quietly by contract). For .jsonl, only the
    FINAL non-blank line is checked — the truncation signature — matching
    what the readers alarm on."""
    if not target.exists():
        return False
    if target.name in _CONFIG_JSONS:
        # cr1#1512: the config is judged by its readers' own rule
        from workspace_config_io import ConfigUnreadable, read_config

        try:
            read_config(target)
            return False
        except ConfigUnreadable:
            return True
    try:
        text = target.read_text(encoding="utf-8")
    except OSError:
        return True
    if target.suffix == ".jsonl":
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        if not lines:
            return False
        try:
            json.loads(lines[-1])
            return False
        except json.JSONDecodeError:
            return True
    try:
        json.loads(text)
        return False
    except json.JSONDecodeError:
        return True


def check_duplicate_seqs(workspace_root) -> dict:
    """FS-06 — duplicate human-counter seq values in events.jsonl. Returns
    {n_duplicated, dupes: [seq, ...]}. Ignores nano-epoch artifacts (>=1e10)
    per the next_seq contract."""
    p = _events_path(Path(workspace_root))
    counts: Counter = Counter()
    if not p.exists():
        return {"n_duplicated": 0, "dupes": []}
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return {"n_duplicated": 0, "dupes": []}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        s = ev.get("seq") if isinstance(ev, dict) else None
        if isinstance(s, (int, float)) and not isinstance(s, bool) and s < 10**10:
            counts[int(s)] += 1
    dupes = sorted(s for s, c in counts.items() if c > 1)
    return {"n_duplicated": len(dupes), "dupes": dupes}


def check_future_ts(workspace_root) -> dict:
    """CLOCKTS1 — rows dated later than the moment they were actually written.
    Returns `{n_future, n_exact, newest_ts, seqhw_updated, lead_seconds}`;
    `n_future == 0` is clean.

    TWO REFERENCES, PER ROW, and the order matters (fix round, F-1). Each row
    is judged by `trusted_now.forward_dated_lead`: against its own `machine_ts`
    where the append gate left one — a PERMANENT record of what the machine
    really said for that row — and against the `.seqhw` witness otherwise.

    The first version used only the witness, and the witness MOVES: it is
    overwritten from the raw machine clock on every append, so it advances with
    real time and a row stops leading it as soon as later activity carries it
    past. On the operator workspace's own 24-row dose, fourteen days on, that
    version reported zero. A detector that goes quiet at the moment the damage
    becomes permanent is worse than no detector, because it also reports
    "healthy".

    `lead_seconds` is the WORST PER-ROW lead — measured against whatever
    reference judged that row, never `newest_ts - witness`, which with a moved
    witness produces a negative "lead" in a sentence claiming rows are ahead.

    `n_exact` counts the rows judged by their own `machine_ts`, i.e. the ones
    the repair tool can restore exactly. Rows without that trail are detectable
    only while the witness still postdates them — stated in the repair report,
    not hidden.
    """
    empty = {"n_future": 0, "n_exact": 0, "newest_ts": None,
             "seqhw_updated": None, "lead_seconds": None}
    p = _events_path(Path(workspace_root))
    if not p.exists():
        return empty
    try:
        from trusted_now import forward_dated_lead, read_seqhw_updated
        from event_time import parse_ts
    except Exception:
        return empty
    witness = read_seqhw_updated(p)
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return empty

    def _parse(value):
        if not isinstance(value, str) or not value.strip():
            return None
        out = parse_ts(value)
        return out.astimezone(_UTC) if out is not None else None

    n_future = 0
    n_exact = 0
    newest = None
    worst = None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(ev, dict):
            continue
        row_ts = None
        for field in ("ts", "timestamp", "date"):
            value = ev.get(field)
            if isinstance(value, str) and value.strip():
                row_ts = _parse(value)
                break
        bad, lead, reference = forward_dated_lead(
            row_ts, _parse(ev.get("machine_ts")), witness)
        if not bad:
            continue
        n_future += 1
        if reference == "machine_ts":
            n_exact += 1
        if newest is None or row_ts > newest:
            newest = row_ts
        if worst is None or lead > worst:
            worst = lead
    if not n_future:
        return empty
    return {
        "n_future": n_future,
        "n_exact": n_exact,
        "newest_ts": newest.isoformat() if newest else None,
        "seqhw_updated": witness.isoformat() if witness else None,
        "lead_seconds": worst,
    }


def check_ts_review(workspace_root) -> dict:
    """CLOCKTS1 — batches the append gate REFUSED because a caller-supplied
    `ts` led the clock. Returns `{n_episodes, n_refused, reason, detected}`;
    `n_episodes == 0` is clean.

    Wired here because a refusal that nothing surfaces is a refusal nobody acts
    on (fix round, F-4): the marker was written and read by no code at all, so
    the only signal was a stderr line at the instant of the raise, which a
    scheduled fire discards.

    The marker has a FIXED name, so it describes only the MOST RECENT refusal.
    The review side files are stamp-unique, so they are what the episode count
    comes from — no episode is lost even though only the last one is described.
    """
    empty = {"n_episodes": 0, "n_refused": 0, "reason": None, "detected": None}
    p = _events_path(Path(workspace_root))
    try:
        episodes = sorted(p.parent.glob(p.name + ".tsreview-*.jsonl"))
    except OSError:
        return empty
    if not episodes:
        return empty
    marker = {}
    try:
        marker = json.loads(
            p.with_name(p.name + ".tsreview.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        marker = {}
    if not isinstance(marker, dict):
        marker = {}
    n_refused = marker.get("n_refused")
    return {
        "n_episodes": len(episodes),
        "n_refused": n_refused if isinstance(n_refused, int) else 0,
        "reason": marker.get("reason"),
        "detected": marker.get("detected"),
    }


def check_append_markers(workspace_root) -> dict:
    """INDEX1A follow-up (night-6 review, item 3): the two side markers the
    true-append writer leaves behind when it could NOT fully trust its own
    write. Neither is data loss — that is the point of surfacing them:
      - `events.jsonl.appendverify-<stamp>.jsonl` — a batch whose post-write
        read-back did not find it in the live tail; the batch is set aside
        there (deliberately NOT the quarantine family that `reconcile_forward`
        auto-replays) and is NOT in the ledger until someone looks.
      - `events.jsonl.seqhw.rescan.json` — the `.seqhw` witness could not be
        advanced after an append; the next append does a one-time full scan
        to allocate seqs. Harmless if it clears itself; persistent = the
        sidecar is unwritable (permissions / sync lock).
    Read-only; every failure reads as "nothing to report"."""
    out = {"n_appendverify": 0, "rescan_pending": False}
    try:
        ws = Path(workspace_root)
        p = _events_path(ws)
        parent = p.parent
        if parent.is_dir():
            prefix = p.name + ".appendverify-"
            out["n_appendverify"] = sum(
                1 for child in parent.iterdir()
                if child.name.startswith(prefix) and child.name.endswith(".jsonl"))
            out["rescan_pending"] = (parent / (p.name + ".seqhw.rescan.json")).is_file()
    except (OSError, ValueError):
        pass
    return out


#: LEASE3 MUST 3 / fix N-2 — the one line for saves that landed as another
#: session took the activity log's lock over. `{n}` counts INCIDENTS in the
#: last `LEASE_HOLD_LOST_WINDOW_DAYS` days, so the line clears itself a week
#: after the last one. No remedy verb: a clash that doubled a change is already
#: said by the duplicate-entry line.
LEASE_HOLD_LOST_LINE = ("⚠ {times} in the last 7 days, a save landed just as another "
                        "session took over the activity log. Nothing needs doing unless a change "
                        "looks doubled or missing; if one does, tell me which one.")
LEASE_HOLD_LOST_WINDOW_DAYS = 7


def lease_hold_lost_times(n) -> str:
    """LEASE3 RF-2 (cr1#204): the count as a customer reads it — "Once",
    "Twice", "3 times" — never "3 time(s)"."""
    try:
        n = int(n or 0)
    except (TypeError, ValueError):
        n = 0
    if n == 1:
        return "Once"
    if n == 2:
        return "Twice"
    return f"{n} times"


def lease_hold_lost_line(n) -> str:
    """The one pinned line for `n` lost-hold incidents in the window, rendered
    through `LEASE_HOLD_LOST_LINE` and `lease_hold_lost_times`."""
    return LEASE_HOLD_LOST_LINE.format(times=lease_hold_lost_times(n))


def check_lease_hold_lost(workspace_root, now=None) -> dict:
    """LEASE3 MUST 3 (REVIEW_T2_LEASE2 N-7): the marker the append leaves
    when a batch landed under a lease that was taken over AFTER its pre-write
    check (`_hq/.system/lease_hold_lost.json`, written by
    `lease_lock.record_hold_lost`). Read-only; an absent or unreadable marker
    reads as nothing to report. Returns `{count, last_ts, recent_n}`:
    `recent_n` is how many of the marker's `recent` incidents fall inside the
    last `LEASE_HOLD_LOST_WINDOW_DAYS` days of `now` (default: the clock)."""
    import datetime as _dt
    out = {"count": 0, "last_ts": None, "recent_n": 0}
    try:
        try:
            from lease_lock import hold_lost_marker_path
        except ImportError:
            import sys as _sys
            _sys.path.insert(0, str(Path(__file__).resolve().parent))
            from lease_lock import hold_lost_marker_path
        d = json.loads(hold_lost_marker_path(workspace_root).read_text(encoding="utf-8"))
        if isinstance(d, dict):
            n = d.get("count")
            out["count"] = n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 0
            out["last_ts"] = d.get("last_ts")
            ref = now or _dt.datetime.now(_dt.timezone.utc)
            floor = ref - _dt.timedelta(days=LEASE_HOLD_LOST_WINDOW_DAYS)
            n_recent = 0
            for ts in d.get("recent") or []:
                try:
                    t = _dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
                except ValueError:
                    continue
                if t.tzinfo is None:
                    t = t.replace(tzinfo=_dt.timezone.utc)
                if floor <= t <= ref + _dt.timedelta(minutes=5):
                    n_recent += 1
            out["recent_n"] = n_recent
    except Exception:
        pass
    return out


def check_conflict_copies(workspace_root) -> list[str]:
    """cr1#724 / cr1#385 — one plain line per sync conflict copy of the
    activity log still beside the live file, and one for the other copies
    together. Empty when there is none. Read-only; never raises."""
    out: list[str] = []
    try:
        import sync_conflict_copies as scc
        found = scc.scan(workspace_root)
    except Exception:
        return out
    others = 0
    for item in found.get("copies") or []:
        if item.get("kind") != "events":
            others += 1
            continue
        try:
            plan = scc.plan_events(item["live"], item["copy"])
        except Exception:
            continue
        n = int(plan.get("n_missing") or 0)
        if plan.get("held"):
            out.append(
                "⚠ A second computer's copy of your activity log holds everything "
                f"this one holds and {n} more entr{'y' if n == 1 else 'ies'}, so "
                "this computer's log may be the older one. Nothing was merged; "
                "tell me which computer is current.")
        elif n:
            out.append(
                f"⚠ {n} entr{'y' if n == 1 else 'ies'} a second computer wrote "
                "while out of sync are waiting beside your activity log; "
                "Maintenance merges them on its next run.")
    if others:
        out.append(
            f"⚠ {others} conflict cop{'y' if others == 1 else 'ies'} of your "
            "Command Room files from a second computer are waiting; Maintenance "
            "merges and archives them on its next run.")
    return out


def _names(names: list) -> str:
    """`a`, `a and b`, `a, b and c`: file names joined in plain words."""
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _root_year_files(root: Path) -> list[str]:
    """cr1#1400: year files of the activity log (`events-YYYY.jsonl`) at the
    top of a workspace root, sorted. Read-only; [] on any error."""
    try:
        from events_io import _SHARD_RE, is_workspace_root
        if not is_workspace_root(root):
            return []
        return sorted(p.name for p in root.glob("events-*.jsonl")
                      if p.is_file() and _SHARD_RE.match(p.name))
    except Exception:  # noqa: BLE001
        return []


def stray_root_health_line(workspace_root) -> str:
    """cr1#1400 (owner ruling 2026-11-18 on #1376): the one plain line the
    health check says about an activity log at the top of the Command Room
    folder, naming the files, or '' when there is none.

    (a) The data folder holds the real log: the top-level one is a stray that
        nothing reads, and Maintenance's sync sweep sets it aside.
    (b) The data folder holds none: the seat is running on the top-level log,
        which is kept as it is (the ruling); the line says so.
    A year file of the log at the top is named as well: in (b) it is part of
    the log in use, otherwise nothing reads or moves it.

    Read-only. It moves, refuses and merges nothing. Never raises."""
    try:
        import sync_conflict_copies as scc
        root = Path(workspace_root)
        scan = scc.stray_root_scan(root)
        years = _root_year_files(root)
        if not scan.get("found") and not years:
            return ""
        if scan.get("found") is False:
            # A relocated data root on the workspace root itself makes the
            # top-level files the real ones (the scan says nothing): so do we.
            real_dir = scc._real_data_dir(root)
            if scc._same_dir(real_dir, root):
                return ""
        log = scan.get("log")
        helpers = list(scan.get("sidecars") or [])
        n = int(scan.get("n_rows") or 0)
        entries = f"{n} entr{'y' if n == 1 else 'ies'}"
        held = scan.get("held") == scc.STRAY_HELD_ONLY_LOG
        if log and held:
            files = _names([log] + years + helpers)
            return ("⚠ Your activity log sits at the top of your Command Room "
                    f"folder ({files}, {entries}) and its data folder, _hq/data, "
                    "holds none, so Command Room is reading and writing this one "
                    "as your activity log. Nothing was moved, refused or deleted; "
                    "if your log belongs in _hq/data, tell me.")
        parts = []
        if log or helpers:
            files = _names(([log] if log else []) + helpers)
            what = (f"A stray activity log ({files}, {entries})" if log
                    else f"Leftover activity log files ({files})")
            if held:
                parts.append(
                    f"{what} sit at the top of your Command Room folder and "
                    "_hq/data holds no activity log. Command Room does not read "
                    "them. Nothing was moved or deleted.")
            else:
                verb, it = ("sits", "it") if log else ("sit", "them")
                parts.append(
                    f"{what} {verb} at the top of your Command Room folder, outside "
                    f"its data folder. Command Room does not read {it}; your real "
                    "activity log in _hq/data is the one in use. Maintenance "
                    f"moves {it} aside into _archive on its next run and deletes "
                    "nothing; say \"run maintenance\" to do it now.")
        if years:
            one = len(years) == 1
            parts.append(
                f"{'A year file' if one else 'Year files'} of your activity log "
                f"({_names(years)}) {'sits' if one else 'sit'} at the top of "
                "your Command Room folder, outside _hq/data. Command Room does "
                f"not read {'it' if one else 'them'}. Nothing was moved or "
                "deleted; tell me if that year is missing from your log.")
        return "⚠ " + " ".join(parts) if parts else ""
    except Exception:  # noqa: BLE001
        return ""


def check_stray_root_log(workspace_root) -> list[str]:
    """cr1#1376 / cr1#1400: one plain line when an activity log sits at the top
    of the Command Room folder instead of its data folder. Empty when there is
    none. Read-only; never raises. Maintenance moves a stray aside (never
    deletes it), except when the data folder holds no log, when it is only
    reported."""
    line = stray_root_health_line(workspace_root)
    return [line] if line else []


def substrate_alarm_lines(workspace_root, sweep: bool = True) -> list[str]:
    """The LOUD, plain-English alarm lines for the health check / brief. Empty
    list = substrate is healthy (surface nothing). Ordered most-severe first.

    cr1#2387: `sweep=False` skips the resolved-alert sweep, so the owner's
    health question writes no alert file (the lines come from their own
    checks below, never from the alert files). The brief, the preflight and
    reconcile keep the default and sweep."""
    lines: list[str] = []
    # SPEC SYNC1 A2 — sweep resolved alerts FIRST, so an alarm that has already
    # resolved can't survive even a single healthy fire (row 17: the alert
    # outlived its truth). Best-effort — a sweep failure must never blank the
    # brief's health surface.
    if sweep:
        try:
            from alarm_artifacts import sweep_alerts
            sweep_alerts(workspace_root)
        except Exception:
            pass
    reg = check_seq_regression(workspace_root)
    if reg:
        n = reg.get("n_quarantined", "some")
        lines.append(
            f"⚠ Your activity log was clobbered by an out-of-date copy — "
            f"{n} recent change(s) were set aside safely, not lost. Recover the "
            f"log from Drive version history before relying on counts. (Ask me "
            f"to walk you through it.)"
        )
    # SPEC SYNC1 A1 — read-side staleness. Distinct from the FS-04 marker above
    # (that's a refused WRITE); this is a stale READ view with no write attempted
    # (a mid-sync flush or a stale sandbox mount). Only when no marker already
    # fired (one loud line, not two for the same condition).
    if not reg:
        stale = check_stale_view(workspace_root)
        if stale:
            gap = None
            if isinstance(stale.get("seqhw_max"), int) and isinstance(stale.get("file_max_seq"), int):
                gap = stale["seqhw_max"] - stale["file_max_seq"]
            n = gap if gap is not None else "several"
            lines.append(
                f"⚠ The activity log I can see is {n} entr"
                f"{'y' if n == 1 else 'ies'} behind its own high-water mark — "
                f"this view is stale (mid-sync, or a stale sandbox mount). Counts "
                f"and recent activity are unreliable; nothing is written while "
                f"this is true."
            )
    # cr1#724 / cr1#385 — a second computer's conflict copy of the book
    # sitting beside a live file. Waiting: Maintenance merges it on its next
    # run. Held: the copy holds everything this log holds and more, so this
    # computer's log may be the stale one, and only the owner can say.
    lines.extend(check_conflict_copies(workspace_root))
    # cr1#1376 - a stray activity log at the top of the folder.
    lines.extend(check_stray_root_log(workspace_root))
    bad = check_json_parse(workspace_root)
    for b in bad:
        lines.append(
            f"⚠ I couldn't read your {b['file']} — it may be mid-sync or "
            f"corrupted. If this persists, fully quit and reopen the Claude app."
        )
    # cr1#1830: the off-limits list is there but cannot be read. Every Hub
    # surface then names nobody, which looks like an empty day without this.
    try:
        from account_scope_gate import off_limits_readable
        if not off_limits_readable(workspace_root):
            lines.append(_off_limits_alarm(workspace_root))
    except Exception:  # noqa: BLE001 - a check that cannot run says nothing
        pass
    # cr1#1788 (fix check, required item a): the Prep page's edits store is
    # there but cannot be read; the page shows no edits without this.
    try:
        from hub_prep_edit import health_line as _prep_edits_line
        _pl = _prep_edits_line(workspace_root)
        if _pl:
            lines.append(_pl)
    except Exception:  # noqa: BLE001 - a check that cannot run says nothing
        pass
    # cr1#1837: the list did not go. Review round 1 (must 1): read from the
    # newest Hub Update receipt that says "sent" or "not_sent"; only a newer
    # one that says "sent" clears it (an Update that ended early after its
    # claim says "not_sent"). Skipped: "not_attempted" (a refused claim: the
    # run that holds the light speaks for the list) and receipts naming none.
    try:
        from receipts import iter_receipts
        rows = [r for r in iter_receipts(workspace_root, task_ids=["cockpit-update"]) if r.get("dt") is not None]
        for r in sorted(rows, key=lambda r: r["dt"], reverse=True):
            word = ((((r.get("raw") or {}).get("data") or {}).get("counts") or {}).get("update") or {}).get("wall")
            if word not in ("sent", "not_sent"):
                continue  # not_attempted, or a receipt from before cr1#1837
            if word != "sent":
                lines.append(WALL_NOT_SENT_ALARM)
            break
    except Exception:  # noqa: BLE001 - a check that cannot run says nothing
        pass
    # FS-15 read-time alarms. Files already reported unreadable above are
    # skipped (one loud line per file, not two). What's left is either the
    # activity log still reading truncated, or — the sync-cache-window case —
    # a file that failed DURING a fire but reads clean now: that window is
    # exactly what a scan-only check misses, so it gets its own line even
    # though everything looks healthy at scan time.
    currently_bad = {b["file"] for b in bad}
    for a in check_read_alarms(workspace_root):
        if a["file"] in currently_bad:
            continue
        when = a["last_seen"].replace("T", " ")[:16]
        when = f" (last at {when} UTC)" if when else ""
        n = a["count"]
        times = f"{n} time{'s' if n != 1 else ''}"
        if a["still_bad"]:
            lines.append(
                f"⚠ Your {a['file']} failed to read {times}{when} and still "
                f"looks cut off. Fully quit and reopen the Claude app (quit the app "
                f"completely — closing the window is not enough), then check "
                f"again. Your records are very likely intact in Drive."
            )
        else:
            lines.append(
                f"⚠ Your {a['file']} failed to read {times}{when} but reads "
                f"fine now — the app's sync cache likely served a cut-off copy "
                f"for a while. Anything I produced in that window may have "
                f"used incomplete records, so double-check recent outputs. If "
                f"it happens again, fully quit and reopen the Claude app (quit the "
                f"app completely — closing the window is not enough)."
            )
    # CLOCKTS1 — forward-dated stamps. Named, counted, and ahead of the
    # duplicate-seq line because this one changes what the numbers MEAN rather
    # than how tidy they are: every window, the dormancy math and the
    # confirmed-tier age-out read these dates as fact.
    fut = check_future_ts(workspace_root)
    if fut["n_future"] > 0:
        n = fut["n_future"]
        n_exact = fut.get("n_exact") or 0
        # The lead is the WORST PER-ROW one, so this sentence is arithmetic
        # about the rows it is describing. Deriving it from
        # `newest_ts - witness` produced "the furthest is -342.2 hour(s)
        # ahead" once the witness had moved past the rows (fix round, F-1).
        lead = fut.get("lead_seconds")
        how_far = ""
        if isinstance(lead, (int, float)) and lead > 0:
            how_far = (f" — the furthest by {lead / 86400.0:.1f} day(s)"
                       if lead >= 86400
                       else f" — the furthest by {lead / 3600.0:.1f} hour(s)")
        restorable = ""
        if n_exact:
            restorable = (f" {n_exact} of them still carr{'ies' if n_exact == 1 else 'y'} "
                          f"a record of the real time and can be restored exactly.")
        lines.append(
            f"⚠ {n} entr{'y' if n == 1 else 'ies'} in your activity log "
            f"{'is' if n == 1 else 'are'} dated later than the moment "
            f"{'it was' if n == 1 else 'they were'} actually written"
            f"{how_far}. Anything measured in days — how long something has "
            f"been quiet, when you last spoke to someone, what aged out — is "
            f"reading those dates as fact.{restorable} Ask me to run the "
            f"timestamp repair."
        )
    # CLOCKTS1 F-4 — a refused batch that nothing surfaces is a refusal nobody
    # acts on. The rows are safe in the review file, but they are also NOT in
    # the ledger, so the operator has to learn that from somewhere.
    rev = check_ts_review(workspace_root)
    if rev["n_episodes"] > 0:
        e = rev["n_episodes"]
        n_ref = rev.get("n_refused") or 0
        most_recent = (f" The most recent set aside {n_ref} "
                       f"entr{'y' if n_ref == 1 else 'ies'}." if n_ref else "")
        lines.append(
            f"⚠ {e} time{'s' if e != 1 else ''}, something tried to record an "
            f"activity dated in the future and I stopped it at the door rather "
            f"than filing it under a date that has not happened.{most_recent} "
            f"Nothing was lost — it is held next to your activity log waiting "
            f"on a decision. Ask me to show you what is waiting."
        )
    # INDEX1A — the true-append writer's two side markers (night-6 review,
    # item 3: "silent to the user until system_health lines exist").
    am = check_append_markers(workspace_root)
    if am["n_appendverify"] > 0:
        n = am["n_appendverify"]
        lines.append(
            f"⚠ {n} batch{'es' if n != 1 else ''} of recent changes could not "
            f"be confirmed as written to your activity log and {'were' if n != 1 else 'was'} "
            f"set aside next to it instead. Nothing is lost, but those changes "
            f"are not in your counts until they are replayed. Ask me to show "
            f"you what is waiting."
        )
    if am["rescan_pending"]:
        lines.append(
            "⚠ The activity log's position marker could not be updated on the "
            "last write, so the next write will re-scan the whole log first. "
            "Harmless once; if this line stays, the log's sidecar file is not "
            "writable (a sync lock or permissions) and writes are slowing down."
        )
    held = check_lease_hold_lost(workspace_root)
    if held["recent_n"] > 0:
        lines.append(lease_hold_lost_line(held["recent_n"]))
    dup = check_duplicate_seqs(workspace_root)
    if dup["n_duplicated"] > 0:
        lines.append(
            f"⚠ {dup['n_duplicated']} duplicate entry number(s) in your activity "
            f"log (from two machines writing at once) — harmless to read, but "
            f"worth a cleanup pass."
        )
    return lines


__all__ = [
    "check_seq_regression",
    "check_stale_view",
    "check_conflict_copies",
    "preflight_freshness",
    "check_git_in_drive",
    "check_json_parse",
    "check_read_alarms",
    "check_duplicate_seqs",
    "check_future_ts",
    "check_ts_review",
    "check_append_markers",
    "check_lease_hold_lost",
    "LEASE_HOLD_LOST_LINE",
    "lease_hold_lost_line",
    "lease_hold_lost_times",
    "LEASE_HOLD_LOST_WINDOW_DAYS",
    "substrate_alarm_lines",
]
