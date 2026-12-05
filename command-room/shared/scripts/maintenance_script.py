#!/usr/bin/env python3
"""The Maintenance script (R8, slices S1-S3): the maintenance fire's device half,
tried first by the merged branch (`maintenance_dispatcher._script_first_steps`).

One file, standard library and the door only, run from the folder's runtime
(`_hq/.cache/cr-runtime/<version>/shared/scripts/`) on the computer, started
through the door's `plan script maintenance_script <verb>` form:

    <python> <runtime>/shared/scripts/maintenance_script.py <verb> [<arg>]
        [--run-id <id> | --nonce <hex>]

It does, in code, the steps of the merged branch (`maintenance_dispatcher.
merged_branch_steps`) that need no connector and no judgement: the due
question, the fire's start marker, every `script` job, the `cleanup` door
job, the lock-litter and staging sweeps, the scoring, and the ONE
`maintenance_run` receipt. Every write goes through the door's writers, the
same ones the written steps name, so the receipt is the same either way.

Device verbs (writes in brackets):

    boot              (nothing) finds the folder and runtime, asks the fire's
                      guards (reported only), answers a nonce.
    claim             (mark_fire_start, receipt on a skip) asks what is due
                      (`catch_up_plan`) and holds this fire's slot. Answers
                      the run id, or the end of the fire.
    run               (each job's own receipt) the jobs, in the plan's order,
                      while the call has time; `next: run` when it runs out.
    part JOB__WORD    (nothing) after the model ran one of `parts` by its
                      written block: scores it beside the data and files it
                      for the receipt. `next: part` while any are left.
    finish            (maintenance_run) the receipt, then the fire ends.
    finish --m3       (nothing) R8 S3: hands the receipt's arguments to the
                      written M3 instead, when the run has something only
                      the model can add to them (`connectors_unreachable`,
                      `searches_empty`); `next: m3`.
    fail CODE         (fire_stopped) ends this script run; `next: fallback`.
    stop CODE         (fire_stopped) before a claim, with the boot's nonce.

Every answer carries `next`, from a closed set (`NEXT_WORDS`). A job only
the model can run (a connector read, a composition, a scheduler call:
`model_jobs`) is planned here, beside the data, and handed to the model as a
part with its plan (R8 S2): the model runs that job's block of the written
branch from its connector or compose step, through the job's own writers by
the door's lines (its data rides only an `args_file`), then renders `part`
with the job and one word for what happened. A part never closed is left
due, as the written branch leaves a job it could not run.

This file writes only its own run state, in the computer's temporary folder,
never in the workspace.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import secrets
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from hub_tokens import NONCE_RE, RUN_ID_RE  # noqa: E402  the door's token shapes

# ---------------------------------------------------------------------------
# constants
# ---------------------------------------------------------------------------

#: one device call's budget; a `run` stops starting jobs with less than
#: JOB_RESERVE_S left and answers `next: run`
DEVICE_CALL_BUDGET_S = 160
JOB_RESERVE_S = 30
#: the door's own cut, and the most any one door call is given (#934: a job's
#: budget is what the call has left, never more than this)
DOOR_CUT_S = 150
TASK_ID = "maintenance"
HOLDER = "maintenance"
EVENTS_REL = "_hq/data/events.jsonl"
MD = "maintenance_dispatcher:"
#: the verdicts `catch_up_plan` answers a scheduled fire (MAINTJOBS1 MUST 1)
VERDICT_RUN = "run"
VERDICT_NOTHING_DUE = "nothing_due"
VERDICT_SKIP_SERVED = "skip_served"
VERDICT_ROOT_BLOCKED = "root_blocked"
VERDICTS = (VERDICT_RUN, VERDICT_NOTHING_DUE, VERDICT_SKIP_SERVED, VERDICT_ROOT_BLOCKED)
#: the door jobs this script runs whole: a plan beside the data, nothing read
#: or composed in the session, then the job's own writer
CODE_DOOR_JOBS = {"cleanup": ("skill_jobs_door:plan_cleanup", "skill_jobs_door:cleanup_and_receipt")}
#: every `next` a verb answers. `fallback` means: end this script run with
#: `fail`, then follow the written merged branch from its first step.
NEXT_WORDS = ("claim", "run", "part", "finish", "m3", "done", "fallback", "retry")
#: R8 S2: the plan each model job's written block opens with (MAINTSCRIPT1
#: pins these to `maintenance_dispatcher.DOOR_JOBS`), and its extra args
MODEL_JOB_PLANS = {
    "schedule-realign": "maintenance_dispatcher:plan_schedule_realign",
    "meeting-capture": "eod_helpers:catchup_window",
    "inbound-mail": "inbound_mail_leg:plan_inbound_mail",
    "tasks-capture": "tasks_leg:plan_tasks_capture",
    "tasks-close": "tasks_leg:plan_tasks_close",
    "connector-proposals": "connector_proposals:plan_connector_proposals",
    "reconcile-chat": "chat_reconcile:plan_chat_scan",
    "reconcile-sent": "reconcile_sent_commitments:plan_sent_window",
    "weekly-insights": "skill_jobs_door:plan_weekly_insights",
    "monthly-report": "skill_jobs_door:plan_monthly_report",
}
MODEL_PLAN_ARGS = {"meeting-capture": {"task_id": "meeting-capture"}}
#: what the model says a part did, and how it is scored. `due`: left due by
#: its block (no connector, a read that errored), filed due unscored, as the
#: written branch files it; every other word is scored by `score_door_job`
#: with these inputs, so a receipt beside the data decides, not the word.
PART_WORDS = {"wrote": {"refused": False}, "refused": {"refused": True},
              "quiet": {"refused": False, "nothing_due": True}, "due": None}
#: the most plan text one `run` answer carries; a part past it gets no plan
#: and its block's own PLAN line is run instead
PLANS_CUT = 120_000
# a run that ended with the fire's receipt landed: a later verb answers done
RECEIPTED = ("finished", "skipped")
FAIL_CODES = ("stopped", "plan_failed", "claim_failed", "receipt_failed", "guard")
#: the door's two preflight refusals, whose contract is "retry the SAME command"
DOOR_RETRY_REASONS = ("no_workspace_on_this_host", "folder_not_attached")


class Done(Exception):
    """A verb's end: its answer is printed by `main`."""

    def __init__(self, answer: Dict[str, Any], code: int = 0):
        super().__init__(answer.get("reason") or "")
        self.answer = answer
        self.code = code


def _iso(when: Optional[float] = None) -> str:
    t = time.time() if when is None else when
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _fired_via() -> str:
    """The run mode the door forwards (M0); `scheduled` when none is named."""
    return "manual" if str(os.environ.get("CR_FIRED_VIA") or "") == "manual" else "scheduled"


def _tmp_base() -> Path:
    for key in ("TMPDIR", "TEMP", "TMP"):
        val = os.environ.get(key)
        if val and Path(val).is_dir():
            return Path(val)
    return Path("/tmp")


def _inside(path: Path, root: Path) -> bool:
    try:
        a = os.path.normcase(os.path.realpath(str(path)))
        b = os.path.normcase(os.path.realpath(str(root)))
    except OSError:
        return True
    return a == b or a.startswith(b.rstrip("\\/") + os.sep)


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------

class Run:
    """One verb's run on the computer: the door, the clock, the run's state."""

    def __init__(self, verb: str, opts: Dict[str, Any]):
        self.verb = verb
        self.opts = opts
        self.t0 = time.monotonic()
        self.budget = float(DEVICE_CALL_BUDGET_S)
        self.secs: Dict[str, float] = {}
        import workspace_access as wa

        self.wa = wa
        self.ctx = wa.resolve(start=None)
        if not self.ctx.get("vm_path") or self.ctx.get("mode") == getattr(wa, "CONTAINER", "container"):
            raise Done({"ok": False, "reason": "no_workspace_on_this_host", "next": "fallback",
                        "line": "This step runs on the computer that holds the folder."}, 2)
        self.ws = Path(str(self.ctx["vm_path"]))
        key = hashlib.sha256(str(self.ws.resolve()).encode("utf-8")).hexdigest()[:16]
        self.state_dir = _tmp_base() / ("cr-maint-" + key)
        if str(_tmp_base()).startswith(("\\\\", "//")) or _inside(self.state_dir, self.ws):
            raise Done({"ok": False, "reason": "temp_folder_inside_workspace", "next": "fallback"}, 2)
        self.state_dir.mkdir(parents=True, exist_ok=True)

    def left(self) -> float:
        return self.budget - (time.monotonic() - self.t0)

    def door(self, kind: str, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """ONE door call; its envelope, or `{ok: false}` with a reason."""
        timeout = int(max(5, min(DOOR_CUT_S, self.left())))
        t = time.monotonic()
        try:
            fn = self.wa.run_writer if kind == "writer" else self.wa.run_helper
            env = fn(name, args, ctx=self.ctx, timeout_s=timeout)
        except Exception as exc:  # noqa: BLE001 - every way the door fails is one answer
            env = {"ok": False, "reason": "door_raised:" + type(exc).__name__}
        short = name.split(":")[-1]
        self.secs[short] = round(self.secs.get(short, 0.0) + time.monotonic() - t, 2)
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
        if isinstance(res, dict) and res.get("ok") is False:
            return str(res.get("line") or "The call answered no.")
        return ""

    def need_identity(self) -> None:
        """The script's own entry check, as the Update's: a writing verb reached
        here with no writer only from a line that was not the door's."""
        if not os.environ.get("CR_WRITER_ID") or not os.environ.get("CR_WRITER_DERIVATION"):
            raise Done({"ok": False, "reason": "no_identity", "next": "fallback",
                        "line": "No writer was named on this line: start this step with the line "
                                "the door rendered, exactly as printed."}, 2)

    # -- the run's state, outside the workspace --
    def state_path(self, name: str) -> Path:
        safe = "".join(ch for ch in str(name) if ch.isalnum() or ch in "-_")[:80]
        if not safe or safe != str(name):
            raise Done({"ok": False, "reason": "bad_run_id", "next": "fallback"}, 2)
        return self.state_dir / (safe + ".json")

    def load(self, name: str) -> Dict[str, Any]:
        try:
            val = json.loads(self.state_path(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return val if isinstance(val, dict) else {}

    def save(self, name: str, state: Dict[str, Any]) -> None:
        path = self.state_path(name)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
        os.replace(tmp, path)

    def live(self, rid: str) -> Dict[str, Any]:
        """The run's state, or Done: a verb after `claim` needs a live run."""
        if not rid:
            raise Done({"ok": False, "reason": "needs_run_id", "next": "fallback",
                        "line": "Render this step with the run id the claim answered."}, 2)
        state = self.load(rid)
        ended = (state or {}).get("ended")
        if ended in RECEIPTED:
            # L5 on cr1#2446: the fire's one receipt already landed (or is
            # M3's to land), so a repeat must never lead to the fallback and
            # a second receipt
            raise Done({"ok": False, "reason": "run_ended", "ended": ended, "run_id": rid,
                        "fire_id": state.get("fire_id"), "next": "done"}, 2)
        if ended == "handed_to_m3":
            raise Done({"ok": False, "reason": "run_ended", "ended": ended, "run_id": rid,
                        "m3_args": receipt_args(state, skipped_min_gap=False), "next": "m3"}, 2)
        if not state or ended:
            raise Done({"ok": False, "reason": "not_a_live_run", "run_id": rid, "next": "fallback"}, 2)
        return state


def fence_args(run: Run) -> None:
    """The device line's own checks, before anything is read or written: a
    run id and nonce only in the door's shapes, and no option the script
    does not read."""
    stray = [str(a) for a in run.opts.get("args") or [] if str(a).startswith("-")]
    if stray:
        raise Done({"ok": False, "reason": "unknown_option", "option": stray[0][:40], "next": "fallback"}, 2)
    rid = str(run.opts.get("run_id") or "")
    if rid and not RUN_ID_RE.fullmatch(rid):
        raise Done({"ok": False, "reason": "bad_run_id", "next": "fallback"}, 2)
    nonce = str(run.opts.get("nonce") or "")
    if nonce and not NONCE_RE.fullmatch(nonce):
        raise Done({"ok": False, "reason": "bad_nonce", "next": "fallback"}, 2)
    if rid and nonce:
        raise Done({"ok": False, "reason": "nonce_beside_run_id", "next": "fallback"}, 2)


# ---------------------------------------------------------------------------
# guards and the receipt
# ---------------------------------------------------------------------------

def guards(run: Run, identity: bool) -> Dict[str, Any]:
    """The fire's four questions (`fire_guards:fire_checks`). Any hit, or a
    shape the script does not know, is a fallback, never a decision: the
    written branch then asks and decides as it does today."""
    env = run.door("helper", "fire_guards:fire_checks", {"env_mode": "merged_cloud", "root": str(run.ws),
                                                          "task_id": TASK_ID})
    res = run.result(env)
    if res is None:
        return {"ok": False, "reason": "fire_checks:" + str(env.get("reason") or "no_answer")}
    out: Dict[str, Any] = {"ok": True}
    parts = {"root_blocked": (res.get("root_guard"), "blocked"), "retired": (res.get("retirement"), "retired"),
             "foreign": (res.get("scheduled_writer"), "foreign"), "migration_stop": (res.get("migration"), "stop")}
    for flag, (src, key) in parts.items():
        if not isinstance(src, dict):
            out.update(ok=False, reason="guard_shape:" + flag)
            continue
        hit = bool(src.get(key)) and (identity or flag != "foreign")
        out[flag] = hit
        if hit and out["ok"]:
            out.update(ok=False, reason=flag)
    return out


def receipt_args(state: Dict[str, Any], *, skipped_min_gap: bool) -> Dict[str, Any]:
    """M3's arguments for this run, as the written branch composes them."""
    args: Dict[str, Any] = {
        "fired_via": state.get("fired_via") or _fired_via(),
        "jobs_completed": list(state.get("completed") or []), "jobs_due": list(state.get("due") or []),
        "jobs_failed": list(state.get("failed") or []),
        "skipped_disabled": list(state.get("skipped_disabled") or []),
        "skipped_min_gap": bool(skipped_min_gap), "triggered_by": None,
        "windows": dict(state.get("windows") or {}), "workspace_root": "<WS>"}
    if state.get("fire_id"):
        args["fire_id"] = state["fire_id"]
    return args


def write_receipt(run: Run, state: Dict[str, Any], *, skipped_min_gap: bool) -> Dict[str, Any]:
    """M3: ONE maintenance_run receipt, composed beside the data by its own
    writer (`plan_maintenance_receipt`), landed through `append_jsonl`.
    `{ok, rows}` or `{ok: false, reason}`."""
    args = receipt_args(state, skipped_min_gap=skipped_min_gap)
    env = run.door("helper", "morning_brief_helpers:plan_maintenance_receipt", args)
    res = run.result(env)
    rows = res.get("rows") if isinstance(res, dict) else None
    if not isinstance(rows, list) or not rows:
        return {"ok": False, "reason": "receipt_plan:" + str(env.get("reason") or "no_rows")}
    t = time.monotonic()
    try:
        got = run.wa.append_jsonl(EVENTS_REL, rows, holder=HOLDER, ctx=run.ctx)
    except Exception as exc:  # noqa: BLE001 - one answer
        got = {"ok": False, "reason": "append_raised:" + type(exc).__name__}
    run.secs["append_jsonl"] = round(time.monotonic() - t, 2)
    if not isinstance(got, dict) or not got.get("ok"):
        return {"ok": False, "reason": "receipt_append:" + str((got or {}).get("reason") or "no_answer")}
    return {"ok": True, "rows": len(rows)}


def stop_row(run: Run, code: str) -> bool:
    env = run.door("writer", "receipts:log_fire_stopped", {"abort_code": code[:60], "task_id": TASK_ID,
                                                            "workspace_root": "<WS>"})
    return bool(env.get("ok"))


# ---------------------------------------------------------------------------
# device verbs
# ---------------------------------------------------------------------------

def v_boot(run: Run) -> Dict[str, Any]:
    nonce = secrets.token_hex(8)
    g = guards(run, identity=False)
    state = {"nonce": nonce, "booted_at": _iso(), "phase": "booted",
             "runtime": str(run.ctx.get("runtime_version") or ""),
             "manifest_sha": str(run.ctx.get("manifest_sha") or "")}
    run.save(nonce, state)
    ok = bool(g.get("ok"))
    return {"ok": ok, "nonce": nonce, "runtime": state["runtime"], "guards": g,
            "next": "claim" if ok else "fallback", "reason": "" if ok else str(g.get("reason") or "guard")}


def _new_run_id() -> str:
    return "m" + time.strftime("%Y%m%d%H%M%S", time.gmtime()) + secrets.token_hex(3)


def v_claim(run: Run) -> Dict[str, Any]:
    run.need_identity()
    nonce = str(run.opts.get("nonce") or "")
    if not nonce:
        raise Done({"ok": False, "reason": "needs_nonce", "next": "fallback",
                    "line": "Render the claim with the boot's nonce."}, 2)
    boot = run.load(nonce)
    if not boot or boot.get("phase") != "booted" or boot.get("ended"):
        raise Done({"ok": False, "reason": "not_after_boot", "next": "fallback"}, 2)
    if str(run.ctx.get("manifest_sha") or "") != str(boot.get("manifest_sha") or ""):
        raise Done({"ok": False, "reason": "runtime_changed", "next": "fallback"}, 1)
    g = guards(run, identity=True)
    if not g.get("ok"):
        raise Done({"ok": False, "reason": "guard:" + str(g.get("reason")), "guards": g, "next": "fallback"}, 1)
    # the boot's nonce is spent here, whatever the answer below
    boot.update(phase="claimed", ended="claimed")
    run.save(nonce, boot)
    fired_via = _fired_via()
    env = run.door("helper", MD + "catch_up_plan", {"fired_via": fired_via, "surface": "maintenance",
                                                    "workspace_root": "<WS>"})
    plan = run.result(env)
    verdict = str((plan or {}).get("verdict") or "")
    if plan is None or verdict not in VERDICTS:
        raise Done({"ok": False, "reason": "plan_failed", "line": Run.said_no(env), "next": "fallback"}, 1)
    # the plan's fire id goes on the nonce first: a claim that stops after this
    # point (a marker write that errored, a raise, a killed call) ends in `stop`,
    # and `stop` answers it so the fallback's M1 holds the same slot
    boot["fire_id"] = str(plan.get("fire_id") or "") or None
    run.save(nonce, boot)
    rid = _new_run_id()
    state: Dict[str, Any] = {
        "run_id": rid, "phase": "claimed", "fired_via": fired_via, "verdict": verdict,
        "fire_id": str(plan.get("fire_id") or "") or None, "run_start": plan.get("run_start"),
        "skipped_disabled": list(plan.get("skipped_disabled") or []),
        "completed": [], "due": [], "failed": [], "windows": {}, "jobs": [], "done_ids": []}
    chats = plan.get("chats") if isinstance(plan.get("chats"), dict) else {}
    head = {"ok": True, "run_id": rid, "verdict": verdict, "check_listing": bool(chats.get("check_listing"))}
    if verdict == VERDICT_ROOT_BLOCKED:
        # cr1#1466 F-8: run nothing; this fire's one stop record, then the end
        landed = stop_row(run, "root_blocked")
        state.update(ended="root_blocked")
        run.save(rid, state)
        return dict(head, stop_row=landed, next="done")
    if verdict == VERDICT_SKIP_SERVED:
        return _skip_end(run, state, head)
    marker = plan.get("fire_marker") if isinstance(plan.get("fire_marker"), dict) else {}
    if marker.get("held"):
        menv = run.door("writer", MD + "mark_fire_start", {"fire_id": state["fire_id"] or "",
                                                           "workspace_root": "<WS>"})
        mres = run.result(menv)
        if mres is None:
            raise Done({"ok": False, "reason": "claim_failed", "line": Run.said_no(menv), "next": "fallback",
                        "fire_id": state["fire_id"]}, 1)
        if mres.get("claimed") is False:
            return _skip_end(run, state, head)
    if verdict == VERDICT_NOTHING_DUE:
        state["phase"] = "ran"
        run.save(rid, state)
        return dict(head, n_jobs=0, next="finish")
    jobs = [j for j in plan.get("jobs") or [] if isinstance(j, dict) and j.get("job_id")]
    state["jobs"] = [{"job_id": str(j["job_id"]), "class": str(j.get("class") or "skill")} for j in jobs]
    state["windows"] = {str(j["job_id"]): j.get("window") for j in jobs if "window" in j}
    state["due"] = [str(x) for x in plan.get("refused_container") or [] if isinstance(x, str)]
    run.save(rid, state)
    return dict(head, n_jobs=len(jobs), model_jobs=model_jobs(state), next="run")


def _skip_end(run: Run, state: Dict[str, Any], head: Dict[str, Any]) -> Dict[str, Any]:
    """`skip_served`, or a marker another fire holds: M3 with empty lists and
    `skipped_min_gap: true`, then the end."""
    state["phase"] = "skipped"
    rec = write_receipt(run, state, skipped_min_gap=True)
    if not rec.get("ok"):
        run.save(state["run_id"], state)
        raise Done(dict(head, ok=False, reason="receipt_failed", detail=rec.get("reason"), next="fallback"), 1)
    state["ended"] = "skipped"
    run.save(state["run_id"], state)
    return dict(head, skipped=True, next="done")


def model_jobs(state: Dict[str, Any]) -> List[str]:
    """The plan's jobs only the model can run (R8 S2): every `door` job but
    the code-only ones."""
    return [j["job_id"] for j in state.get("jobs") or []
            if j.get("class") == "door" and j["job_id"] not in CODE_DOOR_JOBS]


def part_code(job_id: str) -> str:
    """A job id in the door's code shape (`-` is not in it)."""
    return job_id.replace("-", "_")


def plan_part(run: Run, state: Dict[str, Any], jid: str) -> Optional[str]:
    """A model job's plan, asked here beside the data. Answers the job's
    outcome when the plan alone settles it (`due` on `ready` false; a quiet
    realign scored), else None with the plan kept for its part. A plan the
    door would not answer is kept as None: the model runs the block's own
    PLAN line."""
    name = MODEL_JOB_PLANS[jid]
    res = run.result(run.door("helper", name, dict(MODEL_PLAN_ARGS.get(jid) or {}, workspace_root="<WS>")))
    if isinstance(res, dict) and res.get("ready") is False:
        return "due"
    if jid == "schedule-realign" and isinstance(res, dict) and res.get("nothing_due") is True:
        return score(run, state, jid, refused=False, nothing_due=True)
    state.setdefault("plans", {})[jid] = res
    return None


def parts_answer(state: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The parts left to the model, in the plan's order, each with its plan
    while it still fits: a plan that would take the answer past PLANS_CUT
    rides as null, and each later plan that still fits keeps its own."""
    out: List[Dict[str, Any]] = []
    used = 0
    plans = state.get("plans") or {}
    for jid in state.get("pending") or []:
        plan = plans.get(jid)
        size = len(json.dumps(plan, separators=(",", ":"))) if plan is not None else 0
        keep = plan is not None and used + size <= PLANS_CUT
        used += size if keep else 0
        out.append({"job_id": jid, "code": part_code(jid), "plan": plan if keep else None})
    return out


def _refused(env: Dict[str, Any]) -> bool:
    """SCORE's `refused`: the write answered ok false, ran false, or a
    non-zero return code."""
    if not env.get("ok"):
        return True
    res = env.get("result")
    if isinstance(res, dict) and (res.get("ok") is False or res.get("ran") is False):
        return True
    rc = env.get("returncode")
    return isinstance(rc, int) and rc != 0


def score(run: Run, state: Dict[str, Any], job_id: str, *, refused: bool, nothing_due: bool = False) -> str:
    """SCORE: `score_door_job` beside the data, never this script's guess."""
    args: Dict[str, Any] = {"job_id": job_id, "nothing_due": bool(nothing_due), "refused": bool(refused),
                            "workspace_root": "<WS>"}
    if state.get("fired_via") == "manual" and state.get("run_start"):
        args["since_iso"] = state["run_start"]
    res = run.result(run.door("helper", MD + "score_door_job", args)) or {}
    out = str(res.get("outcome") or "")
    return out if out in ("completed", "due", "failed") else "failed"


def run_one(run: Run, state: Dict[str, Any], job: Dict[str, str]) -> str:
    """One job, by its class. Answers its outcome (completed, due, failed)."""
    jid, cls = job["job_id"], job.get("class")
    if cls == "script":
        env = run.door("writer", MD + "run_job", {"job_id": jid, "workspace_root": "<WS>"})
        return score(run, state, jid, refused=_refused(env))
    if cls == "door" and jid in CODE_DOOR_JOBS:
        plan_name, writer_name = CODE_DOOR_JOBS[jid]
        plan = run.result(run.door("helper", plan_name, {"workspace_root": "<WS>"}))
        if not isinstance(plan, dict) or not plan.get("ready"):
            return "due"
        env = run.door("writer", writer_name, {"maintenance_window": plan.get("maintenance_window"),
                                               "workspace_root": "<WS>"})
        return score(run, state, jid, refused=_refused(env))
    if cls == "door" and jid in MODEL_JOB_PLANS:
        settled = plan_part(run, state, jid)
        return "part" if settled is None else settled
    # a skill job: left due for a seat that holds the files
    return "due"


def v_run(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    state = run.live(rid)
    if state.get("phase") not in ("claimed", "running"):
        raise Done({"ok": False, "reason": "not_after_claim", "run_id": rid, "next": "fallback"}, 2)
    state["phase"] = "running"
    done = set(state.get("done_ids") or [])
    ran: List[Dict[str, str]] = []
    for job in state.get("jobs") or []:
        jid = job["job_id"]
        if jid in done:
            continue
        if run.left() < JOB_RESERVE_S:
            run.save(rid, state)
            return {"ok": True, "run_id": rid, "ran": ran, "next": "run",
                    "line": "The jobs go on in the next call."}
        t = time.monotonic()
        outcome = run_one(run, state, job)
        secs = round(time.monotonic() - t, 2)
        state.setdefault("job_s", {})[jid] = secs  # cr1#934: each job's own time
        if outcome == "part":
            pending = state.setdefault("pending", [])
            if jid not in pending:
                pending.append(jid)
        else:
            _file(state, jid, outcome)
        state["done_ids"] = sorted(done | {jid})
        done.add(jid)
        ran.append({"job_id": jid, "outcome": outcome, "s": secs})
        run.save(rid, state)
    # M2b: the lock litter (moves only), then stale staging a stopped typed run left
    sweeps = {
        "sweep_lock_litter": bool(run.door("writer", "cleanup_actions:sweep_lock_litter",
                                           {"workspace_root": "<WS>"}).get("ok")),
        "clear_fire_staging": bool(run.door("writer", "eod_helpers:clear_fire_staging",
                                            {"fire": "run-maintenance", "stale_only": True,
                                             "workspace_root": "<WS>"}).get("ok"))}
    state["phase"] = "ran"
    run.save(rid, state)
    parts = parts_answer(state)
    return {"ok": True, "run_id": rid, "ran": ran, "sweeps": sweeps, "parts": parts,
            "job_s": dict(state.get("job_s") or {}), "next": "part" if parts else "finish"}


def _file(state: Dict[str, Any], jid: str, outcome: str) -> None:
    """One job's outcome into the receipt's lists, in one list only."""
    key = {"completed": "completed", "due": "due"}.get(outcome, "failed")
    for other in ("completed", "due", "failed"):
        if other != key and jid in state[other]:
            state[other].remove(jid)
    if jid not in state[key]:
        state[key].append(jid)


def v_part(run: Run) -> Dict[str, Any]:
    """One model job's tail: the model ran its written block (connector or
    compose step, its writers through the door) and says in one word what
    happened. `due` files it due unscored; every other word is scored beside
    the data by `score_door_job`, never taken on the word alone."""
    rid = str(run.opts.get("run_id") or "")
    state = run.live(rid)
    if state.get("phase") != "ran":
        raise Done({"ok": False, "reason": "not_after_run", "run_id": rid, "next": "fallback"}, 2)
    code = str((run.opts.get("args") or [""])[0]).strip()
    job_code, _sep, word = code.rpartition("__")
    pending = list(state.get("pending") or [])
    jid = {part_code(j): j for j in pending}.get(job_code)
    if jid is None or word not in PART_WORDS:
        raise Done({"ok": False, "reason": "not_a_pending_part", "run_id": rid, "code": code[:48],
                    "pending": [part_code(j) for j in pending], "words": sorted(PART_WORDS), "next": "retry",
                    "line": "Render part with <code>__<word>: a code from `pending`, a word from `words`."}, 2)
    inputs = PART_WORDS[word]
    outcome = "due" if inputs is None else score(run, state, jid, **inputs)
    _file(state, jid, outcome)
    state["pending"] = [j for j in pending if j != jid]
    run.save(rid, state)
    left = [part_code(j) for j in state["pending"]]
    return {"ok": True, "run_id": rid, "job_id": jid, "outcome": outcome, "pending": left,
            "next": "part" if left else "finish"}


def v_finish(run: Run) -> Dict[str, Any]:
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    state = run.live(rid)
    if state.get("phase") != "ran":
        raise Done({"ok": False, "reason": "not_after_run", "run_id": rid, "next": "fallback"}, 2)
    # a part the model never closed is left due, as the written branch files it
    for jid in list(state.get("pending") or []):
        _file(state, jid, "due")
    state["pending"] = []
    if run.opts.get("m3"):
        # R8 S3: the model has receipt fields only it holds; it lands the ONE
        # receipt by the written M3 with these args plus its own, and this
        # run ends here so no second receipt can follow
        state["ended"] = "handed_to_m3"
        run.save(rid, state)
        return {"ok": True, "run_id": rid, "m3_args": receipt_args(state, skipped_min_gap=False), "next": "m3"}
    rec = write_receipt(run, state, skipped_min_gap=False)
    if not rec.get("ok"):
        raise Done({"ok": False, "reason": "receipt_failed", "detail": rec.get("reason"), "run_id": rid,
                    "fire_id": state.get("fire_id"), "next": "fallback"}, 1)
    state["ended"] = "finished"
    run.save(rid, state)
    return {"ok": True, "run_id": rid, "completed": len(state["completed"]), "due": len(state["due"]),
            "failed": len(state["failed"]), "next": "done"}


def v_fail(run: Run) -> Dict[str, Any]:
    """Ends this script run with a stop row and no receipt: the written
    branch, which runs next, writes the fire's one receipt. Its answer
    carries the fire id, so the fallback's repeat of M1 holds the same slot."""
    run.need_identity()
    rid = str(run.opts.get("run_id") or "")
    code = str((run.opts.get("args") or [""])[0]).strip()
    code = code if code in FAIL_CODES else "stopped"
    state = run.live(rid)
    landed = stop_row(run, "script_" + code)
    state["ended"] = "failed"
    run.save(rid, state)
    return {"ok": True, "run_id": rid, "stop_row": landed, "fire_id": state.get("fire_id"), "next": "fallback"}


def v_stop(run: Run) -> Dict[str, Any]:
    run.need_identity()
    code = str((run.opts.get("args") or [""])[0]).strip()
    code = code if code in FAIL_CODES else "stopped"
    nonce = str(run.opts.get("nonce") or "")
    fire_id = None
    if nonce:
        state = run.load(nonce)
        if state:
            fire_id = state.get("fire_id")
            state["ended"] = "stopped"
            run.save(nonce, state)
    return {"ok": True, "stop_row": stop_row(run, "script_" + code), "fire_id": fire_id, "next": "fallback"}


VERBS = {"boot": v_boot, "claim": v_claim, "run": v_run, "part": v_part, "finish": v_finish, "fail": v_fail,
         "stop": v_stop}
PARSE_FLAGS = {"--run-id": "run_id", "--nonce": "nonce"}
PARSE_SWITCHES = {"--m3": "m3"}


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


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    verb, opts = parse(argv)
    if verb not in VERBS:
        sys.stdout.write(json.dumps({"ok": False, "reason": "unknown_verb", "verb": verb[:40],
                                     "next": "fallback"}) + "\n")
        return 2
    run: Optional[Run] = None
    try:
        run = Run(verb, opts)
        fence_args(run)
        answer = VERBS[verb](run)
        code = 0
    except Done as end:
        answer, code = end.answer, end.code
    except Exception as exc:  # noqa: BLE001 - one answer, always
        answer = {"ok": False, "reason": "script_raised:" + type(exc).__name__, "next": "fallback",
                  "run_id": str(opts.get("run_id") or "")}
        code = 1
    answer = dict(answer, verb=verb, s=(run.secs if run else {}))
    sys.stdout.write("SCRIPT maintenance " + verb + " " + json.dumps(answer, separators=(",", ":"), sort_keys=True)
                     + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
