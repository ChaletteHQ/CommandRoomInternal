#!/usr/bin/env python3
"""
Maintenance dispatcher — the due-jobs engine for the single `maintenance`
scheduled task (MAINT1, 2026-07).

WHY ONE TASK
------------
Every new taskId needs a manual Run Now per client machine (the legacy Cowork app's one-time
permission gate), so every release that added a silent task created a
fleet-wide silent-failure risk: the task registers on update but never fires,
and nothing visible breaks (`task_watchdog.check_tasks`'s `never_authorized`
status exists only to detect it after the fact). The five silent tasks
(cleanup / reconcile-sent / monthly-report / weekly-insights / session-sweep)
now run as JOBS inside one `maintenance` task (cron
`15 6,8,10,12,14,16,18,20 * * *`: two-hourly since cr1#2180, at :15 since
cr1#2419 so it never starts with Hub Morning; BOOT3's hourly-minimum form
of 2026-09-19 was `45 6,12,16,17 * * *`), and
any future silent job lands inside the already-authorized taskId — zero
client action, ever.

DUE-NESS IS CODE, NEVER LLM-JUDGED
----------------------------------
One uniform rule for every job, whatever its cadence: a job is DUE iff its
last receipt (via the v4.5.2 R1 receipt contract) is older than the most
recent nominal-cron slot <= now. No receipt ever = due. The registered
maintenance prompt asks this module (its CLI, or `catch_up_plan` through the
door) and executes what it returns, in order —
it never decides due-ness from the prompt (the Bug #99 hand-rolled-arithmetic
class). "Due since last receipt" also beats fixed crons on reliability: a
laptop closed through Sunday evening means cleanup is still due at Monday
6:45 and runs then — missed work self-heals instead of skipping a cycle.

FAILURE CONTAINMENT = JOBS STAY DUE
-----------------------------------
Each job's success criterion is its OWN existing receipt validator
(validate_reconcile_ran, validate_sweep_ran, cleanup_run, the insights
pack_run, the report events) — the dispatcher never vouches for a job. A job
that fails or gets cut off writes no receipt, so it is still due at the next
fire: self-healing by construction. The dispatcher's own `maintenance_run`
audit event records jobs_due / jobs_completed / jobs_failed so the watchdog
and cleanup's Monday note can surface chronic failures.

ORDER IS THE CONTRACT
---------------------
`MAINTENANCE_JOBS` insertion order is execution order and is load-bearing.
CAPTURES BEFORE CLOSES (cr1#663, the cr1#609 ruling of 2026-11-03): the
legs that open commitments (`meeting-capture`, `tasks-capture`) run before
every leg that closes them (`reconcile-sent`, `reconcile-chat`,
`calendar-close`, `exit-doors`), so a fire over a two-day gap never closes
something it has not yet opened. `JOB_KIND` names each row's kind and
`job_order_violations` is the pin (`run_guard_maintenance_order_test.py`).
The whole weekday family still runs inside the 6:45 fire, before the 7:00
morning brief reads the substrate (Bug #98-v3's original reason for the
6:45 anchor); only the order WITHIN the fire changed, and reconcile-sent is
no longer its first row. weekly-insights runs AFTER cleanup (synthesis
wants a settled substrate). Never parallelize the jobs.

EVERY JOB READS ONE WINDOW (cr1#663)
------------------------------------
Each due dict carries `window`, `catchup.maintenance_window`'s answer for
that job: since its own last receipt, no day cap; the last 30 days when it
has no receipt; a gap longer than 30 days treated as a first run (30 days),
`reason: first_run_window`. The run-level receipt names every window it was
handed (`maintenance_windows`, keyed by job), and each job with its own
receipt writer names its own under `maintenance_window`.

A SKIPPED RECEIPT IS VOIDED BY THE CONFIG CHANGE THAT REMOVES ITS REASON
------------------------------------------------------------------------
(SPEC BRIEFFIX1 Item D, 2026-08-09)

The uniform rule above treats every receipt alike: a receipt after the slot
means the slot was served. That is right for a COMPLETED run and wrong for a
SKIPPED one, because a skip is not work — it is a recorded answer to a
question the workspace was asked at that moment ("is a chat backend
declared?"), and a config change can make that answer obsolete before the next
slot arrives.

Lived on 2026-08-09: the chat leg skipped at 22:05 with "no chat backend is
declared", the user declared one at 22:15, and the leg stayed inert until
Monday 06:45 — a whole weekend of chat closures nobody was watching for —
because Friday's skip receipt was serving Friday's slot. Nothing was broken;
the rule simply could not see that the reason had evaporated.

So a job may declare `voided_by`: event shapes whose appearance AFTER a
skipped receipt voids it for dueness. COMPLETED receipts serve their slot
unconditionally — a config change never re-runs finished work. It lives on the
registry ROW rather than in the due function so the next config-skipped leg
inherits the behaviour by declaring one line, instead of by someone
remembering this paragraph.

PARTITIONED JOBS PROCESS EVERY MISSED PERIOD (CATCHUP1, 2026-07-28)
-------------------------------------------------------------------
Due-ness above answers "should this job run"; for most jobs that is the whole
question, because their work is a current-state pass or a cursor-driven span
that self-heals whenever it next runs. A `partitioned` job is different: each
PERIOD is its own deliverable under its own label. Miss the 1st of August and
the September fire produces August's report — and July's is lost forever,
because "the previous full calendar month" is measured from `now` and the
job's due rule (`expected_fires(count=1)`) structurally cannot see that two
periods went unserved. So a partitioned job's due dict additionally carries
`periods` — every unserved nominal slot since its last receipt, oldest first
(`catchup.missed_periods`) — and the registered prompt produces ONE
deliverable per entry. Non-partitioned jobs are untouched: no `periods` key,
same dict they have always returned.

THE MIN-GAP GUARD — FIRST-FIRE-WINS BY CONSTRUCTION (MAINTGAP1, 2026-08-27;
CLOSED FOR REAL BY FIREGAP2, 2026-08-28)
----------------------------------------------------------------------------
CAPSLOT1's cross-product outer cron fires the `maintenance` task in :30/:45
PAIRS 15 minutes apart (M's Option A ruling accepted the pairs' side effect
of moving session-sweep to 6:30 and the Sunday family to 17:30 as design —
see the schedule_config.py comment on this task's row). REVIEW CAPSLOT1's F2
flagged the pair-overlap risk this creates: receipts land at job
COMPLETION, so a :30 fire's job chain still in flight when the :45 fire
reads receipts 15 minutes later is indistinguishable from an unserved one,
and every not-yet-receipted job — including `--apply` jobs — would be listed
due again by the :45 fire, worst case on the Sunday 7-job family, EVERY
WEEK. `dispatch_plan`'s guard: a `scheduled` fire whose PREDECESSOR
maintenance fire's own START landed fewer than `task_watchdog.MIN_GAP_MINUTES`
(20) minutes before THIS fire's own slot dispatches NOTHING — due-ness is
never even evaluated for a single job. `_check_min_gap` is the check; it
runs BEFORE due-ness, right after the PATHREPAIR1 root check, so it is a
true zero-cost early exit. The :30/:45 pairs thereby get first-fire-wins
semantics: the :45 twin of any pair is a guaranteed, receipted no-op
(`skipped_min_gap: true` on its `maintenance_run` receipt).

THE FIRE-START MARKER (SPEC_FIREGAP2, 2026-08-28 — "the guard sees fires
START, not only fires that have already finished"). MAINTGAP1's first cut
could only read the predecessor's own `maintenance_run` receipt
(`fired_at_slot` on that receipt — the fire-start side of a COMPLETED fire,
since the receipt's own append timestamp reflects completion, not the
nominal instant that triggered it), and that receipt is written at
COMPLETION — the empty-due exit or step 4 — AFTER the fire's job chain
finishes. So a receipt-LESS predecessor still IN FLIGHT (a :30 chain still
mid-run when the :45 dispatcher reads receipts) was invisible to the guard
by construction: REVIEW_MAINTGAP1_2026-08-27.md F1 named this precisely —
"no detector confined to the existing receipts can see that state" — and
left it for the maintainer, exactly the "commission a fire-START marker"
option that finding's own closing line offered.

SPEC_FIREGAP2 §0 ruling 1 is that marker. Every SCHEDULED maintenance fire
that actually clears both the root-repair gate and this same min-gap guard
writes a tiny start marker — `write_fire_start_marker`, one atomically
written, machine-stamped JSON sidecar at
`_hq/.system/maintenance_fire_start_marker.json` — BEFORE due-ness is ever
evaluated (the CRU walk ledger's own `_hq/.system/` sidecar discipline,
`eod_incremental.py`, imitated: one JSON, atomic write, best-effort, never
substrate). `_check_min_gap` reads MARKER-OR-RECEIPT, whichever names the
NEWER slot, as the predecessor: a :30 chain that has only just started
already has a marker naming its own slot, so the :45 fire sees it
immediately, from its first second — REVIEW MAINTGAP1 F1's window, closed,
not merely narrowed. The claim that the :30/:45 pair overlap is closed
MECHANICALLY, independent of how long the :30 twin's job chain actually
ran, is now true; this paragraph is what makes it true (SPEC_FIREGAP2,
retiring the caveat REVIEW_MAINTGAP1_2026-08-27.md F1 asked the maintainer
to resolve).

STALE MARKERS SELF-EXPIRE (SPEC_FIREGAP2 §0 ruling 3). A crashed :30 chain
must never wedge the cadence behind a marker no completion receipt will
ever follow: a start marker older than `FIRE_MARKER_STALE_MINUTES` (90)
reads as a DEAD chain, not an in-flight one, and the guard falls back to
the receipt-only predecessor exactly as MAINTGAP1 always did.

A marker is written ONLY once THIS fire has itself cleared the guard —
never by a fire the guard just skipped, or the "predecessor" would ratchet
forward by 15 minutes every pair, forever, and the guard could never
reopen — and ONLY for `scheduled` fires (SPEC_FIREGAP2 §0 ruling 2, closing
REVIEW MAINTGAP1 F2). F2 was a second, independent gap: predecessor
detection read ANY `maintenance_run` receipt regardless of `fired_via`, so
a manual Run Now press in the 6:30-6:44 window could receipt slot 6:30 and
suppress the 6:45 SCHEDULED reconcile legs until 12:30 — a manual fire
silently arming the guard against the very cadence it never asked to
gate. `_newest_fired_at_slot` now skips manual receipts when picking the
newest, and manual fires never write a start marker: the gap check
compares against the last SCHEDULED fire's start only, on both signals.
The manual fire ITSELF stays exempt from being refused (MAINTGAP1 §0.2,
kept, RUNNOW1 posture) — a person's press is never suppressed by this
guard either.

A machine with no marker file at all — a pre-FIREGAP2 install, or the very
first fire since upgrade — degrades to MAINTGAP1's original receipt-only
behavior byte-for-byte: the marker read returns None and `_check_min_gap`
falls straight through to the receipt comparison, exactly as it always
did. `fired_via: "manual"` (Run Now) stays EXEMPT unconditionally — the
RUNNOW1 posture: a person pressing the button is never refused by a
robot's spacing rule. A wake after missed slots is unaffected: the
predecessor's slot (from either signal) is whatever was last actually
served, which after any real sleep is always > MIN_GAP_MINUTES behind the
wake fire's own slot, so catch-up fires normally with no special-casing.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Iterable, Optional

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from schedule_config import DEFAULT_SCHEDULES, CronParseError  # noqa: E402
from schedule_config import MAINTENANCE_CRON, MAINTENANCE_LATE_HOUR, MAINTENANCE_MINUTE  # noqa: E402

# cr1#2419: the weekday job slots ride Maintenance's own minute and late hour,
# so a job is always due at the fire that serves it (never left to the next).
_DAY_SLOTS = f"{MAINTENANCE_MINUTE} 6,12,{MAINTENANCE_LATE_HOUR} * * 1-5"
_CAPTURE_SLOTS = MAINTENANCE_CRON  # cr1#2180: meeting capture is due at every fire, seven days
from task_watchdog import (  # noqa: E402
    MIN_GAP_MINUTES,
    _FIRE_GRACE,
    _now_local,
    _to_local_naive,
    expected_fires,
    expected_fires_multi,
    last_receipts,
)


# The job registry — insertion order IS execution order (see module docstring).
# `nominal_cron` is each job's own cadence, evaluated by the uniform due rule;
# the task's actual fire slots come from DEFAULT_SCHEDULES["maintenance"].
# `skill` names what the registered prompt executes for the job (customer copy
# never shows these — job identity stays internal vocabulary).
MAINTENANCE_JOBS: dict[str, dict] = {
    # ---- CAPTURE LEGS (cr1#663): the rows that OPEN commitments run first,
    # so a fire over a gap opens before it closes. `inbound-mail` (cr1#664,
    # lane 2) opens AND closes, so it sits between the two groups: after
    # both capture legs, ahead of every other close leg.
    #
    # SPEC EODSPEED1 (2026-08-26) — the End of Day's capture leg, run
    # INCREMENTALLY during the day so the 5 PM close finds the day's meetings
    # already captured and re-verifies instead of fetching. First row of the
    # registry since cr1#663 (captures before closes); it shares the two
    # reconcile legs' weekday cron, and
    # the 12:45 slot is the one that moves the day's fetching off the close
    # (the 6:45 slot picks up the prior evening; 17:45 drains stragglers for
    # the NEXT day's close). It rides the already-authorized `maintenance`
    # taskId, so it registers ZERO scheduled tasks on any machine — the
    # piggyback IS the design, and a new registration was explicitly the
    # thing to avoid (a fleet-wide never_authorized risk per release).
    #
    # The job executes the close's OWN Phase D contract, verbatim —
    # orchestrator-past-meetings.md Phases 3 → 4.8, same canonical writers,
    # same admission gates, no relaxed floors — under the EODSPEED1
    # incremental rules stated in that file: SILENT (writes and receipts
    # only; the close remains the one narrator), window from
    # `eod_helpers.catchup_window(ws, task_id="meeting-capture")`, which for
    # this job is the one maintenance window rule (cr1#663: since the last
    # capture receipt, 30 days on a first run or a gap beyond 30 days; the
    # close's own `past-meetings` window is untouched), receipt via
    # `eod_incremental.log_capture_pass_receipt` (a pack_run under THIS job
    # id — NEVER a receipt under `past-meetings`, which would arm
    # skip_render against the real close). A machine that never runs this
    # job loses nothing: the close's own window computation is untouched and
    # degrades to fetch-at-close exactly.
    # CAPSLOT1 (2026-08-27) — gained the 16:30 pre-close slot, weekdays only,
    # so the incremental capture leg's last chance to help the 17:00 close
    # moves from 12:45 to 16:30 (the EODSPEED1 live test measured a
    # structural 12:45->17:00 blind window: every workday had a 4h15m gap
    # in which meetings landed but nothing captured them ahead of the
    # close). The nominal cadence is a TUPLE of two clean cron strings
    # rather than one cron folding 16 into the same field as 6/12/17: the
    # sibling reconcile legs below keep their unchanged "45 6,12,17 * * 1-5"
    # cadence exactly (that was the cadence then; since cr1#2419 they run
    # "15 6,12,18 * * 1-5", built from MAINTENANCE_MINUTE / _LATE_HOUR), and a SINGLE expression covering all four hours
    # would need minute="30,45" — which, per standard cron field semantics,
    # cross-products EVERY listed hour against EVERY listed minute (6:30 and
    # 12:30 and 16:45 and 17:30 all becoming nominal slots nobody wants),
    # quadrupling this job's real fire count for zero benefit. The tuple
    # form keeps this job's own due-ness EXACT — read by
    # `task_watchdog.expected_fires_multi` (see its docstring), not by
    # `expected_fires`/`schedule_config.parse_cron` directly, both of which
    # only accept a single string. The outer `maintenance` TASK's own
    # registered cron (`schedule_config.DEFAULT_SCHEDULES["maintenance"]`)
    # is a different story — that one genuinely is a single string handed
    # to the legacy scheduler's registrar, and DOES cross-product (see its own comment).
    # cr1#2180 (owner ruling 2026-11-30): every two hours, seven days a week,
    # so a weekend meeting is captured the same day; at :15 since cr1#2419
    # (6:15 to 20:15). The capture still runs ahead of the reconcile legs in
    # every one of their fires (6:15, 12:15 and the late 18:15), as since
    # EODSPEED1, and 16:15 is still before the 17:00 close. Exactly the outer
    # task's cron (`_CAPTURE_SLOTS`); one minute value, so one clean string
    # (a one-item tuple, read by `expected_fires_multi` as before).
    "meeting-capture": {
        "skill": ("end-of-day capture leg, incremental "
                  "(orchestrator-past-meetings.md Phase D under the "
                  "EODSPEED1 incremental rules; receipt via "
                  "eod_incremental.log_capture_pass_receipt)"),
        "nominal_cron": (_CAPTURE_SLOTS,),  # cr1#2180: every fire, seven days; cr1#2419: one minute with the outer cron
        "description": ("capture the day's meetings as they land, so the "
                        "evening close reconciles instead of fetching"),
    },
    # cr1#2186 (the owner, 2026-12-01): the second capture leg, the nightly
    # chat capture (`session-sweep`), is out of the product: no Claude chat
    # can read other chats. A seat config that still names it plans nothing.
    # cr1#668 (lane 6 of cr1#609): THE TASKS CAPTURE, the third capture leg.
    # A declared `tasks` connector is read for the owner's open items with a
    # due date, inside its include list: assigned to the owner -> the
    # owner's own row; created by the owner or assigned to someone else ->
    # a waiting-on; no due date or no relation to the owner -> people and
    # project signal only (the owner's ruling of 2026-11-03). Weekday, on
    # the reconcile legs' cadence, so a gap opens before the close legs
    # below run. A workspace with no tasks connector writes its skip
    # receipt and nothing else. Entry point:
    # tasks_leg.capture_tasks_and_receipt.
    "tasks-capture": {
        "skill": "tasks leg, capture half (shared/scripts/tasks_leg.py)",
        "nominal_cron": _DAY_SLOTS,  # cr1#2419
        "description": "track the dated items on your task boards that are "
                       "yours or that you are waiting on",
    },
    # cr1#664 (lane 2 of cr1#609) - THE INBOUND-MAIL JOB. It OPENS
    # commitments from inbound mail (the Inbox chat's Phase 4b capture, same
    # gate, cap and below-bar declaration) and CLOSES them from inbound
    # replies (the write half of the inbound reconcile), every weekday fire.
    # Until it existed, inbound promises were captured only inside the Inbox
    # chat (a missed Inbox run was a missed capture, cr1#514), and the
    # inbound close leg's only scheduled home was the commitments chat that
    # cr1#618 retired.
    #
    # ONE ROW, BOTH HALVES, AND WHY IT SITS HERE. A capture-and-close leg
    # placed after every capture leg and before every other close leg keeps
    # captures-before-closes for the whole fire: its own open half runs
    # before its own close half (inside `inbound_mail_leg.run_inbound_mail`),
    # and both run before `reconcile-sent` can close a reply-owed item the
    # open half just captured. `JOB_KIND` files it as a close leg (it is on
    # the closure roster, `RECONCILE_LEGS`), so G83 keeps every capture leg
    # ahead of it; the order guard also pins it ahead of every other close.
    #
    # Same weekday cadence as the two reconcile legs. A workspace with no
    # mail connector still runs it: it writes its skip receipt, and a
    # `connector_backend_changed` for `email` voids that receipt, exactly as
    # the chat leg's. It rides the already-authorized `maintenance` taskId:
    # ZERO scheduled tasks on any machine. A door job on the merged shape
    # (`DOOR_JOBS`, `_inbound_steps`). Entry point:
    # `eod_helpers.inbound_mail_staged` -> `inbound_mail_leg.run_inbound_mail`.
    "inbound-mail": {
        "skill": ("inbound-mail job (shared/scripts/inbound_mail_leg.py: "
                  "plan_inbound_mail, then the inbox fetch it names, each "
                  "message's Phase 4b captures judged as "
                  "orchestrator-inbox.md says, then run_inbound_mail over "
                  "them; it writes its own pack_run receipt and says "
                  "nothing to the CEO)"),
        "nominal_cron": _DAY_SLOTS,  # cr1#2419
        "description": ("open commitments from new mail and close the ones "
                        "a reply already delivered"),
        "voided_by": (
            {"type": "connector_backend_changed", "match": {"category": "email"}},
        ),
        "voided_reason": ("its last run skipped because no mail connector was "
                          "declared, and one has been declared since"),
    },
    # ---- CLOSE LEGS, the cursor-driven pair (cr1#663): after both capture
    # legs, before everything else in the weekday fire. `inbound-mail`
    # (cr1#664) runs just ahead of them, above.
    #
    # Weekday fires only (dow 1-5 in the nominal cron): due at every weekday
    # slot, exactly the pre-MAINT1 reconcile-sent cadence (SPEC-2.4). Until
    # cr1#663 this was the registry's first row; it still runs inside the
    # 6:45 fire ahead of the 7:00 brief, after the two capture legs.
    "reconcile-sent": {
        "skill": "reconcile-sent",
        "nominal_cron": _DAY_SLOTS,  # cr1#2419
        "description": "close commitments completed by mail sent outside the product",
    },
    # CHATSCAN1 — the chat closure leg, ordered IMMEDIATELY BESIDE the mail
    # one and on the identical nominal cron. M's ruling 2026-08-06: closing
    # and review from chat are wired into the maintenance cadence exactly like
    # mail, first-class and registered, never an on-demand extra. Same slot as
    # `reconcile-sent` and ordered after it so both legs land before the 7:00
    # brief reads the substrate. It rides the already-authorized `maintenance`
    # taskId, so it adds ZERO scheduled tasks on any machine. A workspace with
    # no declared chat backend still runs it: the leg skips silently and
    # writes its skip receipt, which is what keeps "no chat backend" readable
    # apart from "swept and found nothing". Entry point:
    # chat_reconcile.reconcile_chat_and_receipt.
    "reconcile-chat": {
        "skill": "reconcile-sent (chat leg — shared/scripts/chat_reconcile.py)",
        "nominal_cron": _DAY_SLOTS,  # cr1#2419
        "description": "close commitments discharged in the declared chat backend",
        # BRIEFFIX1 Item D — this leg's ONE skip reason is "no chat backend is
        # declared", and declaring one is exactly the event below. A skip
        # receipt written before that declaration is answering a question the
        # workspace has since answered differently, so it stops serving its
        # slot and the leg runs at the next fire instead of at the next slot.
        "voided_by": (
            {"type": "connector_backend_changed", "match": {"category": "chat"}},
        ),
        "voided_reason": ("its last run skipped because no chat backend was "
                          "declared, and one has been declared since"),
    },
    # cr1#164: THE CHAT POINTER SWEEP, beside the reconcile legs. Every saved
    # chat-evidenced close is re-checked for the pointer back to its message
    # (the writer's own read-side predicate), weekly, and the findings land
    # on its receipt; nothing is edited. Entry point:
    # chat_pointer_sweep.run_chat_pointer_sweep(ws, apply=True).
    "chat-pointer-sweep": {
        "skill": "chat pointer sweep (shared/scripts/chat_pointer_sweep.py "
                 "--workspace <root> --apply, a dry run without the flag)",
        "nominal_cron": "0 17 * * 0",
        "description": "check that every close made from chat still points "
                       "back to the message that justified it (reports, "
                       "never edits)",
    },
    # cr1#668 (lane 6 of cr1#609): THE TASKS CLOSE, after both capture legs
    # and beside the other cursor-paced close legs. A done item on a board
    # the owner declared as project tracking (`close_mode: close` on its
    # connector) closes the matched row outright, the board item as its
    # source pointer; done anywhere else, the close is proposed. Matched by
    # the item itself first, then by the existing matchers at their own
    # thresholds. Entry point: tasks_leg.close_tasks_and_receipt.
    "tasks-close": {
        "skill": "tasks leg, close half (shared/scripts/tasks_leg.py)",
        "nominal_cron": _DAY_SLOTS,  # cr1#2419
        "description": "close or propose closing what your task boards show done",
    },
    # cr1#668: THE PROPOSE-ONLY KINDS. A declared `documents`, `deals` or
    # `contracts` connector is read for people and projects, and a match
    # against an open commitment is only ever PROPOSED (no capture rule for
    # these kinds is ruled yet). Entry point:
    # connector_proposals.propose_from_connectors_and_receipt.
    "connector-proposals": {
        "skill": "propose-only kinds (shared/scripts/connector_proposals.py)",
        "nominal_cron": _DAY_SLOTS,  # cr1#2419
        "description": "propose closes your documents, deals and contracts "
                       "show done, and note the people and projects in them",
    },
    # Nominal Sunday 17:00 -> due at the Sunday 17:45 fire; still due Monday
    # 6:45 if the laptop was closed (the self-heal the old fixed cron lacked).
    "cleanup": {
        "skill": "cleanup",
        "nominal_cron": "0 17 * * 0",
        "description": "weekly workspace tidy + brain self-heal",
    },
    # Same Sunday slot as cleanup, ordered AFTER it: settled substrate first.
    "weekly-insights": {
        "skill": "insight-generator",
        "nominal_cron": "0 17 * * 0",
        "description": "recompute the analytical views from the settled week",
    },
    # SPEC_LEARN1 D6 — same Sunday slot, ordered AFTER weekly-insights and
    # BEFORE deal-signals: the substrate has settled by then, and Monday's
    # brief opens with the narration of what this job changed. Entry point:
    # `learning_pass.run_learning_job` — three automatic legs (voice block,
    # prep section weights, workspace exemplar), each proposed through the
    # auto rail, each with a registered reverser, each narrated once and
    # reversible with one word. Nothing here asks a question.
    "learning": {
        "skill": "learning pass (shared/scripts/learning_pass.py)",
        "nominal_cron": "0 17 * * 0",
        "description": "promote repeated corrections into behaviour: how I "
                       "write for you, which prep sections render, which "
                       "document shape is the standard",
    },
    # LB1 — same Sunday slot, ordered after insights: the deal-signal
    # detector proposes over the settled week's events, so Monday's card
    # (and the Monday 9 AM Staff Meeting, where registered) opens with a
    # fresh queue. Entry point: deal_signal_detector.run_deal_signal_job —
    # detection + brain_proposals.propose(tier="confirm") only; nothing
    # mutates a deal until the user confirms through apply-choices.
    "deal-signals": {
        "skill": "deal-signal detector (shared/scripts/deal_signal_detector.py)",
        "nominal_cron": "0 17 * * 0",
        "description": "propose observed deal stage/value/creation changes for confirmation",
    },
    # PID1 D7 — the identity reconciler: same Sunday slot, ordered AFTER
    # deal-signals (settled substrate first; Monday's Staff Meeting opens
    # with a fresh, clustered identity queue). Entry point:
    # identity_reconcile.run_identity_reconcile(workspace_root, apply=True,
    # caps=STEADY_CAPS) — auto-adds ride the R1 rail (narrated + batch-
    # undoable), links/merges are propose-only, caps spill narrated.
    "identity-reconcile": {
        "skill": "identity reconciler (shared/scripts/identity_reconcile.py "
                 "--apply — dry-run without the flag)",
        "nominal_cron": "0 17 * * 0",
        "description": "reconcile person identities: auto-add corroborated "
                       "people, link/merge-propose the rest for review",
    },
    # LIFECYCLE1 — the project lifecycle pass, same Sunday slot, ordered LAST
    # of the Sunday group: it reads the settled week AND it reads the expiry
    # tombstones `cleanup`'s `brain_proposals.expire_stale` sweep writes
    # earlier in this same fire (an ask that expired unanswered is the
    # precondition for the active->dormant flip, so running before cleanup
    # would delay every flip by a week). Entry point:
    # lifecycle_pass.run_lifecycle_pass(workspace_root, apply=True) — dormancy
    # asks ride the LB2 confirm rail (on-demand rows, never a scheduled
    # surface), and past 180 days dormant it asks about archiving the same
    # way; it never archives (cr1#845).
    "lifecycle": {
        "skill": "project lifecycle pass (shared/scripts/lifecycle_pass.py "
                 "--apply — dry-run without the flag)",
        "nominal_cron": "0 17 * * 0",
        "description": "ask about projects gone quiet; retire and revive the "
                       "ones the lifecycle rules already decided",
    },
    # SCHEDVIEW1 5.2 — THE DEDUP APPLY. The capture gate STAMPS an auto-merge
    # (`commitment_dedup.flag_suspected_duplicates`) and structurally cannot
    # apply it there: the new event is not on disk yet. Until this row the
    # apply half had exactly one caller in the whole tree — the commitments
    # scheduled chat — so on a seat where that chat is paused (the shipped
    # posture since FOLD1-A) a stamped duplicate sat open beside the row it
    # was stamped a merge of, indefinitely (attended test v5.31.0, B1.1).
    #
    # FIRST OF THE LEGS THAT JUDGE ROWS, ahead of `review-expiry`, and the
    # order is the contract for one reason: a merge is an IDENTITY operation
    # — it says two rows are one promise — and every leg behind it argues
    # ABOUT rows. A drain that reaches a duplicate before the merge does
    # judges one promise twice in one fire. It is NOT first of the daily legs
    # and should not be: the CAPTURE legs above it (`meeting-capture`,
    # `tasks-capture`) run earlier, so a duplicate captured in this same fire
    # is stamped before this leg reaches it. The pinned ordering contract of the legs that follow
    # (review-expiry -> question-expiry -> calendar-close -> exit-doors ->
    # binding-gauge) is unchanged; this row sits in front of all of it.
    #
    # DAILY, nominal midnight -> due once a day, served at the day's FIRST
    # fire (6:45), before the 7:00 brief reads the plate.
    #
    # QUIET-RUN SEMANTICS, the binding-gauge posture: a fire with nothing
    # stamped writes nothing and receipts nothing, so the job stays due and
    # re-derives at the next fire for the price of one open-set read. The
    # dead-fire fallback (`commitment_dedup.has_stale_auto_merge_stamp`,
    # which makes CAPTURE go back to asking when a stamp ages out unapplied)
    # is untouched and stays the second line of defence — this job is what
    # should stop it ever firing, not a replacement for it.
    #
    # It rides the already-authorized `maintenance` taskId, so it registers
    # ZERO scheduled tasks on any machine, and a job id is not a
    # DEFAULT_SCHEDULES key, so `load_schedule_config`'s renamed-predecessor
    # carry-over cannot reach it (the 2026-08-19 seam). Entry point:
    # `commitment_dedup.run_dedup_apply_job(ws, apply=True)`.
    "dedup-apply": {
        "skill": "duplicate merge apply (shared/scripts/commitment_dedup.py "
                 "--workspace <root> --apply — dry-run without --apply; the "
                 "script writes its own pack_run receipt on a run that "
                 "merged something, leaves NO trace on a run with nothing "
                 "stamped, and surfaces NOTHING to the CEO)",
        "nominal_cron": "0 0 * * *",
        "description": "collapse a capture the gate already decided is the "
                       "same promise as an open row (reversible, one batch)",
    },
    # REVSCHED1 §3-2 / UNCONFEXP1 — the unconfirmed-pile drain. Ordered after
    # every substrate-writing leg above it, and the order is the contract for
    # a specific reason: this job argues FROM SILENCE, so it must read the
    # substrate the rest of the fire has already finished writing. A row that
    # a reconcile leg or a capture leg touched twenty seconds earlier has
    # moved, and moving is exactly what should keep it out of a lapse.
    #
    # DAILY since UNCONFEXP1 (M's ruling, 2026-08-30: an unconfirmed
    # extraction "can nag for like a day or two", then it closes out —
    # superseding REVSCHED1's weekly cadence, which fit the old 14-day bar).
    # With `UNCONFIRMED_NAG_DAYS = 2` a weekly pass would let a lapsed guess
    # keep nagging up to 8 days; nominal midnight -> due once per day, served
    # at the day's FIRST fire (6:45), before the 7:00 brief — so the brief's
    # CHANGED line can disclose what lapsed the same morning (change_feed).
    # It is the FIRST of the silence-drains, which is what makes the rest of
    # the fire safe to order behind it (insertion order is the contract). Its
    # old Sunday sibling `age-out` is gone — R1, 2026-09-13 — and that changes
    # nothing here: this drain's place was never defined by what followed it.
    #
    # It rides the already-authorized `maintenance` taskId, so it registers
    # ZERO scheduled tasks on any machine — and, because a job id is not a
    # DEFAULT_SCHEDULES key, it cannot inherit a retired predecessor's
    # `enabled: false` through `load_schedule_config`'s renamed-predecessor
    # override carry-over (the seam that silently disabled the end-of-day task
    # on 2026-08-19). Entry point:
    # `commitment_backlog_sweep.run_review_expiry_job(ws, apply=True)`.
    "review-expiry": {
        "skill": "commitment-backlog-sweep review amnesty "
                 "(shared/scripts/commitment_backlog_sweep.py review-expiry "
                 "--apply — dry-run without the flag)",
        "nominal_cron": "0 0 * * *",
        "description": "lapse unconfirmed captures nobody answered inside the "
                       "review window (reversible, one batch)",
    },
    # TTL1 (SPEC_FLOW1 Lane G, 2026-09-07) — THE QUESTION-EXPIRY ENGINE.
    #
    # Ordered AFTER `review-expiry` and BEFORE `calendar-close`, on the same
    # daily cron as the first. It used to sit between `review-expiry` and
    # SWEEPSCHED1's `age-out`; R1 (M, 2026-09-13) deleted that job, and this
    # engine keeps its place and its reason unchanged.
    #
    # AFTER `review-expiry`: the review lapse owns the capture-card rows with
    # no likely answer (the let-go half), so it must finish before this engine
    # reads what is left. Everything this engine then settles — the four-day
    # chip, the seven-day deal signal, the fourteen-day housekeeping row, and
    # (post-IDENT1) the fourteen-day identity question — resolves to its
    # class's default under ONE batch id with ONE `undo`.
    #
    # BEFORE THE CLOSERS: with SWEEPSCHED1 retired this is the LAST leg in
    # the fire that argues from silence, and the two that remain run in BAR
    # ORDER — review-expiry's two days, then this engine's two to fourteen.
    # The rule the deleted job wrote for its own place survives as the reason
    # this one keeps its: "a row it lapses is one this job then has no
    # business looking at". It applies here word for word, because the
    # proposal class's default runs
    # `commitment_policy_pass.resolve_stale_chips`, which CLOSES commitment
    # rows through `commitment_state.close_commitment` — a row this engine
    # closes today is a row the evidence closers below must not then re-read
    # as untouched.
    #
    # DAILY, not weekly, for the same reason UNCONFEXP1 moved the review
    # drain: the shortest lifetime in the registry is two days, and a weekly
    # pass would let a question sit for its window plus most of a week.
    #
    # It rides the already-authorized `maintenance` taskId, so it registers
    # ZERO scheduled tasks on any machine, and a job id is not a
    # DEFAULT_SCHEDULES key, so `load_schedule_config`'s renamed-predecessor
    # carry-over cannot reach it. Entry point:
    # `question_ttl.run_question_expiry(ws, apply=True)`; the per-workspace
    # switch `questions.expire_to_default` turns it off by word (default ON,
    # fail-to-default), in which case the run is a no-op with a receipt line
    # that says so.
    #
    # DUENESS reads the engine's OWN receipt — `question_expiry_run`,
    # registered in `receipts.py` (CANONICAL_TASK_IDS, RECEIPT_TYPES and
    # `_TYPE_IMPLIES_TASK`, one writer) and therefore derived into
    # `task_watchdog.RECEIPT_SPECS`. It is written ONLY on a run that settled
    # something, the GAUGEJOB1 quiet-run posture deliberately: a day on which
    # no question was old enough leaves no trace, so the job stays due and
    # re-derives at the next fire (cheap), rather than banking a ledger row
    # that says a run happened when nothing did.
    "question-expiry": {
        "skill": "question expiry (shared/scripts/question_ttl.py --apply "
                 "— dry-run without the flag)",
        "nominal_cron": "0 0 * * *",
        "description": "let every question that nobody answered settle to its "
                       "default (reversible, one batch a run)",
    },
    # R1 (M, 2026-09-13) — THE `age-out` JOB IS GONE. SWEEPSCHED1's 30-day
    # confirmed-pile drain used to sit here, between `question-expiry` and
    # `calendar-close`. It closed 48 agreed rows and parked 51 more on one
    # unattended Sunday fire at a bar nobody had ruled, while night 10 had
    # already ruled the silence door at 45 rest / 60 let-go. M's ruling is
    # one sentence: EXIT1's `exit-doors` leg below is THE ONLY SILENCE DOOR
    # in the product. Three silence bars live at once was the defect; one
    # is the fix.
    #
    # The id is NOT erased from history: `receipts.CANONICAL_TASK_IDS`,
    # `event_types.MACHINE_SOURCE_SKILLS` and `schedule_config.DISPLAY_NAMES`
    # all keep their `age-out` rows forever, exactly as `pulse` keeps its
    # row after LIFECYCLE1 retired that chat — receipts already on disk have
    # to keep parsing and keep reading as English. What is gone is the job
    # that WRITES them. `release_actions.retire_age_out_job` switches it off
    # on every seat that still carries it in `schedule_config`.
    #
    # The ORDERING CONTRACT is therefore now, in registry order:
    #   review-expiry -> question-expiry -> calendar-close -> exit-doors
    #   -> binding-gauge
    # and the reasoning the deleted rows carried survives unchanged in the
    # rows that remain: the drains that argue from SILENCE run in bar order
    # and before the closers that argue from EVIDENCE.
    # POLICY1-B DD-7 — the CALENDAR CLOSER for `scheduling` rows (M ruling
    # 2, 2026-09-03: scheduling rows book silently and the calendar closer
    # finishes them). DAILY, ordered AFTER `review-expiry` and
    # `question-expiry` (both drains argue from silence; this closer argues
    # from EVIDENCE and runs once they are done). Confirm-first for its first
    # three fires (it plans, closes nothing, leaves the offer as its receipt
    # line), then closes on one run batch with a group per meeting. It reads
    # the book AND the observed tier (ATTRIB1-B diverts undated scheduling
    # rows there). Entry point:
    # `calendar_close.run_calendar_close_job(ws, apply=True)`.
    "calendar-close": {
        "skill": "calendar closer for scheduling rows "
                 "(shared/scripts/calendar_close.py --workspace <root> "
                 "--apply — dry-run without the flag)",
        "nominal_cron": "0 0 * * *",  # daily at the day's first fire, beside review-expiry and binding-gauge (the dispatcher serves by slot, so the spec's :15 offset had no meaning and broke the midnight-served fixture convention)
        "description": "close a scheduling item once the meeting it was "
                       "about has happened with the other side in the room "
                       "(reversible, one batch; proposes before it acts)",
    },
    # EXIT1 (SPEC_FLOW1 Lane B) — the two exit rails a SCHEDULE can own.
    #
    # DAILY, ordered immediately AFTER `calendar-close` and before the gauge,
    # which keeps the registry's standing shape exactly: every writing leg
    # first, the measurement last. It is the last writing leg because it is
    # the one that argues from silence about rows the earlier legs may have
    # just closed — a row the calendar closer finishes in this same fire must
    # not also be rested by this one for having been quiet.
    #
    # TWO of the three routes run here. The paid-or-signed leg closes a row
    # whose agreement was signed or whose invoice was paid; the silence leg
    # rests a row nobody has touched in six weeks and lets go one nobody has
    # touched in two months, one batch and one `undo` each. The CALENDAR leg
    # is deliberately NOT run from here — `calendar-close` is its own job in
    # this same fire, and its probation counts its own receipts, so firing it
    # twice per fire would spend two of a row's three offers in one pass
    # (`exit_doors.apply_fact_closes(run_calendar=False)` is that fence).
    # The third route — closing on the customer's own word — cannot be a
    # scheduled job at all: it reads a transcript, and a transcript arrives
    # when a call is captured, not when a clock strikes.
    #
    # It rides the already-authorized `maintenance` taskId, so it registers
    # ZERO scheduled tasks on any machine. Entry point:
    # `exit_doors.run_exit_doors_job(ws, apply=True)`.
    "exit-doors": {
        "skill": "exit doors — paid-or-signed closes and the silence drain "
                 "(shared/scripts/exit_doors.py --workspace <root> --apply "
                 "— dry-run without the flag)",
        "nominal_cron": "0 0 * * *",
        "description": "close what the record shows finished, rest what "
                       "nobody has touched in six weeks and let go what "
                       "nobody has touched in two months (reversible, one "
                       "batch each)",
    },
    # GAUGEJOB1 (memory program R1 prerequisite) — the binding-gauge refresh.
    # READER1 shipped the writer (`binding_gauge.write_gauge`) and the reader
    # (`load_thread_knowledge._load_gauge`) with nothing running the writer on
    # a schedule, so every reader saw the honest "unmeasured" forever. This
    # job is the missing cadence.
    #
    # DAILY, nominal midnight -> due once per day, served at the day's FIRST
    # fire (6:45), and ordered LAST of the substrate-facing legs — after BOTH
    # silence-drains — deliberately: the gauge is a pure MEASUREMENT (it
    # writes only its own `_hq/data/binding_gauge.json` sidecar artifact,
    # never substrate), so it must read the substrate every writing leg of
    # this same fire has already finished with, and it stamps the
    # post-drain events high-water mark (`events_max_seq`) — which is what
    # keeps the reader's stale_substrate flag honest for the rest of the day.
    # Daily is affordable: measured 2026-08-31 at live scale (~13k events, 43
    # threads) a full build_gauge pass — RECL1 fold included — runs ~2.5s.
    # The artifact's own staleness detection covers intra-day drift between
    # runs.
    #
    # Inserted BEFORE monthly-report so the silence-drains keep their pinned
    # "review-expiry then question-expiry" ordering contract intact, and the
    # monthly reporting leg stays the registry's caboose. (This row was
    # written when `review-expiry` and SWEEPSCHED1's `age-out` were an
    # adjacent pair; TTL1 put `question-expiry` between them in 2026-09-07 and
    # R1 deleted `age-out` in 2026-09-13. Nothing here changes: the gauge
    # still runs after every writing leg of the fire, silence-drains
    # included, which is the only property this row depends on.)
    #
    # It rides the already-authorized `maintenance` taskId, so it registers
    # ZERO scheduled tasks on any machine, and a job id is not a
    # DEFAULT_SCHEDULES key, so `load_schedule_config`'s renamed-predecessor
    # carry-over cannot reach it (the 2026-08-19 seam). The registered prompt
    # is UNTOUCHED: this row's `skill` string carries the complete invocation,
    # and the prompt's step 2 executes each due job's skill in plan order —
    # the script writes its own pack_run receipt on a CHANGE run and leaves
    # NO trace on a quiet one (binding_gauge's QUIET-RUN SEMANTICS note: a
    # quiet receipt would advance the very high-water mark whose standstill
    # made the run quiet, so on a zero-movement day the job simply stays due
    # and quietly exits at each fire — a ~2s accepted trade), and it never
    # says anything to the CEO. Entry point:
    # `binding_gauge.run_gauge_refresh_job(ws, apply=True)`.
    "binding-gauge": {
        "skill": "binding-gauge refresh (shared/scripts/binding_gauge.py "
                 "<workspace_root> --job --apply — dry-run without --apply; "
                 "the script writes its own pack_run receipt on a change "
                 "run, leaves no trace on a quiet one, and surfaces NOTHING "
                 "to the CEO — its verdicts reach surfaces through "
                 "load_thread_knowledge)",
        "nominal_cron": "0 0 * * *",
        "description": "re-measure per-project binding trust so memory "
                       "surfaces read a fresh gauge instead of a stale one",
    },
    # MEASURE1 (SPEC_FLOW1 Lane D) — the daily FLOW MEASURE: rows in, rows
    # out by route, the open plate and its pages, written as one
    # `flow_measure` ledger row per COMPLETE workspace-local day. Night 10
    # rebuilds the intake door, the exit door and the plate on one claim —
    # the plate shrinks — and nothing on any book records whether it did.
    # This job is that record.
    #
    # DAILY, nominal midnight -> due once a day, served at the day's FIRST
    # fire (6:45), and ordered IMMEDIATELY AFTER `binding-gauge` for the
    # same reason the gauge sits where it does and one more besides. Like
    # the gauge it is a pure MEASUREMENT — it writes only its own
    # `flow_measure` rows and its own receipt, never substrate — so it must
    # read the substrate every writing leg of this same fire has already
    # finished with. And it must run after the gauge specifically, because
    # the gauge's own receipt is a ledger event: measuring before it would
    # count the fire's own bookkeeping into a different day than the gauge
    # stamps. It stays BEFORE `monthly-report`, which remains the registry's
    # caboose.
    #
    # HEALTH1 (2026-09-07) moved the health block off the morning brief and
    # onto the maintenance run's weekly note; this job is the DAILY sibling
    # of that move — the measure belongs to the maintenance run's own job
    # registry, beside the health work, and never to a customer surface. Its
    # one customer-facing sentence is the weekly wrap's line, composed by
    # `flow_measure.wrap_line`, and nothing on the brief or the day-close
    # says a word about it.
    #
    # FOLD1-A SAFE BY CONSTRUCTION. When maintenance starts firing three to
    # four times a day, every fire after the first finds every complete day
    # already carrying its row: the job writes NOTHING, receipts NOTHING and
    # stays due, which costs a few milliseconds and cannot produce four
    # contradicting rows for one date. There is no superseding row and none
    # is needed — a closed day's input does not change on the clock, and
    # rewriting an old row is exactly what LEDGERFENCE1 forbids.
    #
    # It rides the already-authorized `maintenance` taskId, so it registers
    # ZERO scheduled tasks on any machine, and a job id is not a
    # DEFAULT_SCHEDULES key, so `load_schedule_config`'s renamed-predecessor
    # carry-over cannot reach it (the 2026-08-19 seam). Entry point:
    # `flow_measure.run_measure_job(ws, apply=True)`.
    "daily-measure": {
        "skill": ("daily flow measure (shared/scripts/flow_measure.py "
                  "<workspace_root> --apply — dry-run without --apply; the "
                  "script writes one flow_measure row per complete day plus "
                  "its own pack_run receipt, leaves NO trace on a fire with "
                  "nothing new to measure, and surfaces NOTHING to the CEO — "
                  "its one sentence reaches the weekly wrap through "
                  "flow_measure.wrap_line)"),
        "nominal_cron": "0 0 * * *",
        "description": "count what came in, what went out and by which door, "
                       "so the plate's shrinking is a measurement and not a "
                       "claim",
    },
    # ---- cr1#665 (lane 3 of cr1#609): THE DAILY PEOPLE AND PROJECT
    # UPDATES, after the judging legs and before the realign row (the place
    # cr1#663 settled). People and projects used to move only on Sunday; a
    # person first seen in yesterday's meeting should be in the book this
    # morning. Each runs its Sunday sibling's own script with `--daily`,
    # which reads the one maintenance window (since the job's own last
    # receipt, 30 days on a first run) and judges only what that window
    # brought in, through the same writers and the same gates. The Sunday
    # rows above stay the weekly deep pass, untouched and still due on
    # Sunday: each daily job receipts a `pack_run` under its OWN id, never
    # its sibling's type. After the capture legs on purpose: the morning's
    # meeting-capture lands the mentions and the activity these two read.
    # Kind `other` in `JOB_KIND`: neither opens nor closes a commitment.
    # DAILY, nominal midnight -> due once a day at the day's first fire.
    "people-update": {
        "skill": "daily people update (shared/scripts/identity_reconcile.py "
                 "--daily --apply - dry-run without --apply; its pack_run "
                 "receipt names the window it read)",
        "nominal_cron": "0 0 * * *",
        "description": "add the people the last day brought in where the "
                       "evidence is strong, and ask about the rest",
    },
    "project-update": {
        "skill": "daily project update (shared/scripts/lifecycle_pass.py "
                 "--daily --apply - dry-run without --apply; its pack_run "
                 "receipt names the window it read)",
        "nominal_cron": "0 0 * * *",
        "description": "bring a quiet project back to active the morning "
                       "after it moves again",
    },
    # cr1#1018 (train 9 of the memory and Hub programme): THE NUMBER
    # LEDGERS. Ruling A1 of 2026-11-10: the now layer is a folder of ready
    # answers rebuilt by Maintenance. DAILY, nominal midnight, so it is due
    # once a day at the day's first fire, beside the people and project
    # updates; an every-fire cadence would end the quiet no-op fire. Between
    # rebuilds an answer whose ledger has gone stale is counted from the log
    # (ledgers.py), so a number is never older than the log. It rebuilds
    # `_hq/data/now/ledgers/` (sessions by client, pipeline by stage) whole
    # from the log and writes one pack_run; it reads the log and entities
    # and writes neither. After the people and project updates, so the
    # morning's new people and revived projects are in what it counts.
    # Kind `other`: it opens and closes no commitment.
    "number-ledgers": {
        "skill": ("number ledgers (shared/scripts/ledgers.py <workspace_root> "
                  "rebuild --apply - dry-run without --apply; one pack_run "
                  "per applying run, which never makes the ledger stale)"),
        "nominal_cron": "0 0 * * *",
        "description": "count sessions by client and the pipeline by stage, "
                       "so those numbers are ready when you ask",
    },
    # cr1#1073 (train 6 follow-up): THE DECISION LIST. Ruling A1 of
    # 2026-11-10, the same as the number ledgers: DAILY, nominal midnight, so
    # it is due once a day at the day's first fire and the quiet no-op fire
    # stays quiet. It rebuilds `_hq/data/now/decisions/decisions.json` whole
    # from the log and the entities file and writes one pack_run; it reads
    # both and writes neither. Between rebuilds an answer whose list is
    # behind counts from the log (decision_list.py), so "what did we decide"
    # is never older than the log; the job only makes it fast. Kind `other`:
    # it opens and closes no commitment.
    "decision-list": {
        "skill": ("decision list (shared/scripts/decision_list.py "
                  "<workspace_root> rebuild --apply - dry-run without "
                  "--apply; one pack_run per applying run, which never makes "
                  "the list stale)"),
        "nominal_cron": "0 0 * * *",
        "description": "list every decision and whether it still stands, so "
                       "what you decided is ready when you ask",
    },
    # cr1#1012 (train 2 of the memory and Hub programme): THE OPEN LIST.
    # Ruling A1 of 2026-11-10: the open list is a file rebuilt every run, and
    # the log stays the record. It rebuilds `_hq/data/now/open_list/` whole
    # from the log (every open top-level promise, with direction, people,
    # thread, due and source) and writes one pack_run; it reads the log and
    # writes neither it nor the entities file. Due at EVERY weekday fire, on
    # the reconcile legs' cadence, because those fires are never quiet no-ops
    # and each one moves promises; plus a daily slot so a weekend fire
    # rebuilds it too. Last in the fire, after every capture and close leg,
    # so it lists what the fire left open. Between rebuilds a reader whose
    # list the log has moved past counts from the log (open_list.py), so the
    # overdue number is never older than the log. Kind `other`: it opens and
    # closes no commitment.
    "open-list": {
        "skill": ("open list (shared/scripts/open_list.py <workspace_root> "
                  "rebuild --apply - dry-run without --apply; one pack_run "
                  "per applying run, which never makes the list stale)"),
        "nominal_cron": (_DAY_SLOTS, "0 0 * * *"),  # cr1#2419
        "description": "list every open promise in one place, so every "
                       "count of them is the same number",
    },
    # Nominal midnight on the 1st -> due at the first fire on/after the 1st.
    # PARTITIONED (CATCHUP1 F-3): one report per missed month, each labelled
    # with its own month. A machine closed across a 1st loses that month
    # entirely without this — the next fire produces the NEWEST prior month
    # and the skipped one is never written.
    # BOOT3 (2026-09-19) — the DST re-projection. A scheduled chat in the
    # merged Claude app is registered with a UTC cron, which is a fixed instant
    # of the day; the customer's 7 AM is not. Without this job the morning brief
    # fires at 6 AM all winter, silently, until somebody touches the schedule.
    # This leg compares the offset stored on each trigger with the offset the
    # workspace's timezone is actually on and PLANS one update per drifted
    # chat; the maintenance fire executes the plans. A quiet job by design: on
    # the ~363 days a year when nothing has shifted it finds nothing, writes
    # nothing and says nothing. On the two that have, it writes
    # `schedule_refreshed(field="cron_utc")` and NOT `schedule_config_changed`,
    # because the customer did not move anything — the clocks did. Entry point:
    # `schedule_backend.plan_realign`.
    "schedule-realign": {
        "skill": "schedule realign (shared/scripts/schedule_backend.py"
                 "::plan_realign — plans only, the fire executes)",
        "nominal_cron": "0 0 * * *",
        "description": "keep each scheduled chat on the time you picked when "
                       "the clocks change",
    },
    "monthly-report": {
        "skill": "operator-report + value-receipt",
        "nominal_cron": "0 0 1 * *",
        "description": "monthly operating report + value receipt for the prior month",
        "partitioned": True,
    },
}

# OPT-IN jobs (SPEC OUT7). A separate registry from MAINTENANCE_JOBS so the
# silent-job execution ORDER above stays the load-bearing contract it is (the
# order pin never sees these). An optional job is NEVER due unless the
# workspace explicitly opted it in — `schedule_config.maintenance_jobs.<id> =
# {"enabled": true}`, written only after a propose-and-confirm through
# enable-command-room-schedules. This is the "never auto-registered" posture in
# code: the job rides inside the already-authorized `maintenance` task (zero
# client Run-Now), but it stays inert until the user turns it on, and its own
# pack_run receipt self-limits it to its nominal cadence thereafter. Due
# optional jobs run AFTER the core jobs.
OPTIONAL_JOBS: dict[str, dict] = {
    # The monthly KPI scorecard (SPEC OUT7 §3c route 2). Renders the prior
    # month's scorecard via scorecard.py through the board-pack render path;
    # writes a pack_run receipt tagged monthly-scorecard so the uniform due
    # rule self-limits it to once a month. Opt-in ONLY.
    "monthly-scorecard": {
        "skill": "scorecard (shared/scripts/scorecard.py) via the board-pack render path",
        "nominal_cron": "0 0 1 * *",
        "description": "monthly KPI scorecard for the prior month (opt-in)",
        "opt_in": True,
        # Same class as monthly-report (CATCHUP1 F-4): a scorecard IS its
        # month. One per missed period, never one standing in for several.
        "partitioned": True,
    },
}

MAINTENANCE_TASK_ID = "maintenance"
RECEIPT_EVENT_TYPE = "maintenance_run"
#: On that receipt: the days a long gap cost, once (cr1#746).
GAP_UNREAD_FIELD = "gap_unread"

# cr1#666 (lane 4 of cr1#609). `completed_at` on the receipt: `{job_id: UTC
# ISO}` for each job the fire scored completed. The heartbeat: ONE row right
# after every `maintenance_run`, a no-op fire included, saying when the fire
# finished. It is not a receipt type (no task owns it in `receipts`), so the
# watchdog's freshness reading, which keys on the receipt, is unchanged; the
# Hub's `status/maintenance` document is composed from it
# (`cockpit_helpers.maintenance_status`).
COMPLETED_AT_FIELD = "completed_at"
HEARTBEAT_EVENT_TYPE = "maintenance_heartbeat"

# CHATSCAN1 V1b — THE CLOSURE ROSTER.
#
# The set of legs a maintenance fire is expected to close commitments through.
# Declared HERE, separately from MAINTENANCE_JOBS, and that separation is the
# whole mechanism: if a leg were only ever "expected" because it appeared in
# the job registry, then deleting it from the registry would delete the
# expectation too, and a fire that reconciled mail and not chat would report
# a clean, complete run. The roster is the independent statement of what
# SHOULD be there, so a missing leg reads as a GAP instead of a smaller plan.
#
# A gap is not an error — a workspace can legitimately disable a leg — but it
# is never invisible: it lands on the receipt as `roster_gap`, and
# `validate_maintenance_ran` refuses to call such a run complete.
# cr1#664: `inbound-mail` joins the roster. It is the only scheduled leg that
# closes from an inbound reply (the commitments chat that carried that leg
# was retired by cr1#618), so a registry without it is a gap, not a smaller
# plan.
RECONCILE_LEGS: tuple = ("reconcile-sent", "reconcile-chat", "inbound-mail")


def roster_gap(jobs=None) -> list:
    """Which closure legs the registry is MISSING, in roster order.

    `jobs` defaults to the live `MAINTENANCE_JOBS` keys. A leg the workspace
    explicitly disabled is NOT a gap — it is a registered leg that was turned
    off, which `skipped_disabled` already records honestly. A gap means the
    leg is not in the roster's registry at all: nothing will run it, nothing
    will report it, and without this check nothing would say so."""
    registered = set(jobs if jobs is not None else MAINTENANCE_JOBS.keys())
    return [leg for leg in RECONCILE_LEGS if leg not in registered]


# cr1#663 (cr1#609 ruling, 2026-11-03): WHAT KIND OF LEG EACH ROW IS, so the
# order can be pinned by rule rather than by a typed list. A `capture` leg
# opens commitments; a `close` leg closes them; a `judge` leg argues about
# rows already on the book (the merge, the two silence drains, the two
# measurements); `weekly` is the Sunday family; `monthly` the caboose;
# `other` is bookkeeping that touches no commitment. Not `JOB_CLASS`: that
# word already means script / door / skill here (`job_class`), which is HOW
# a job runs, not WHAT it does to the book. Every registry row must have an
# entry; `job_order_violations` refuses an unclassified row by name, so a
# new job cannot dodge the pin by leaving this table alone.
KIND_CAPTURE = "capture"
KIND_CLOSE = "close"
KIND_JUDGE = "judge"
KIND_WEEKLY = "weekly"
KIND_MONTHLY = "monthly"
KIND_OTHER = "other"
JOB_KINDS: tuple = (KIND_CAPTURE, KIND_CLOSE, KIND_JUDGE, KIND_WEEKLY,
                    KIND_MONTHLY, KIND_OTHER)
JOB_KIND: dict[str, str] = {
    "meeting-capture": KIND_CAPTURE,
    "tasks-capture": KIND_CAPTURE,  # cr1#668: opens from the task boards
    # cr1#664: opens and closes; filed as a close (it is on the closure
    # roster) and placed after every capture and before every other close.
    "inbound-mail": KIND_CLOSE,
    "reconcile-sent": KIND_CLOSE,
    "reconcile-chat": KIND_CLOSE,
    "tasks-close": KIND_CLOSE,  # cr1#668: closes or proposes from done items
    "connector-proposals": KIND_CLOSE,  # cr1#668: proposes closes only
    "chat-pointer-sweep": KIND_OTHER,  # cr1#164: reads closes, touches none
    "cleanup": KIND_WEEKLY,
    "weekly-insights": KIND_WEEKLY,
    "learning": KIND_WEEKLY,
    "deal-signals": KIND_WEEKLY,
    "identity-reconcile": KIND_WEEKLY,
    "lifecycle": KIND_WEEKLY,
    "dedup-apply": KIND_JUDGE,
    "review-expiry": KIND_JUDGE,
    "question-expiry": KIND_JUDGE,
    "calendar-close": KIND_CLOSE,
    "exit-doors": KIND_CLOSE,
    "binding-gauge": KIND_JUDGE,
    "daily-measure": KIND_JUDGE,
    "people-update": KIND_OTHER,   # cr1#665: touches no commitment
    "project-update": KIND_OTHER,  # cr1#665: touches no commitment
    "number-ledgers": KIND_OTHER,  # cr1#1018: touches no commitment
    "decision-list": KIND_OTHER,  # cr1#1073: reads decisions, touches no commitment
    "open-list": KIND_OTHER,  # cr1#1012: reads promises, opens and closes none
    "schedule-realign": KIND_OTHER,
    "monthly-report": KIND_MONTHLY,
}


def job_order_violations(jobs=None) -> list:
    """Every (close, capture) pair where the close row precedes the capture
    row, in registry order; empty when captures run before closes.

    `jobs` defaults to the live `MAINTENANCE_JOBS` (any ordered mapping or
    sequence of job ids). A row with no `JOB_KIND` entry raises `KeyError`
    naming it: an unclassified row is refused, never scanned around."""
    order = list(jobs if jobs is not None else MAINTENANCE_JOBS)
    missing = [j for j in order if j not in JOB_KIND]
    if missing:
        raise KeyError(f"maintenance job(s) with no JOB_KIND entry: {missing}")
    out = []
    for i, close in enumerate(order):
        if JOB_KIND[close] != KIND_CLOSE:
            continue
        for capture in order[i + 1:]:
            if JOB_KIND[capture] == KIND_CAPTURE:
                out.append((close, capture))
    return out


def _all_job_ids() -> list[str]:
    """Every job id whose receipts drive due-ness — core plus optional."""
    return list(MAINTENANCE_JOBS) + list(OPTIONAL_JOBS)


def _optin_enabled(overrides: dict, job_id: str) -> bool:
    """An opt-in job is due-eligible ONLY when the workspace turned it on
    (`{"enabled": true}` in schedule_config.maintenance_jobs). Absent /
    malformed / anything but an explicit True = not opted in (never auto)."""
    ov = overrides.get(job_id)
    return isinstance(ov, dict) and ov.get("enabled") is True


def _job_overrides(workspace_root) -> dict:
    """Job-level overrides from entities.json
    `workspace.schedule_config.maintenance_jobs.<job_id>` — change-schedule can
    pause ONE job (`{"enabled": false}`) without touching the task. Defensive:
    missing/corrupt config means no overrides."""
    # SPEC SYNC1 B1 — route the entities.json read through the (dormant)
    # resolver; byte-identical to `_hq/data/entities.json` with no override.
    try:
        from data_root import resolve as _resolve_data_root
        path = _resolve_data_root(workspace_root) / "entities.json"
    except Exception:
        path = Path(workspace_root) / "_hq" / "data" / "entities.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    ws = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    sc = ws.get("schedule_config") if isinstance(ws.get("schedule_config"), dict) else {}
    mj = sc.get("maintenance_jobs")
    return mj if isinstance(mj, dict) else {}


SKIPPED_STATUS = "skipped"

#: cr1#743. The jobs whose writer asks for proof of each read, and the rule,
#: carried on their row of every plan as `read_proof`. It sits on the row
#: because the row is what a typed run and a local seat hold: the merged fire
#: has the same rule in its steps, and the local prompt has no step for these
#: jobs at all. Without it a run that read an empty board records blocked.
READ_PROOF_JOBS = frozenset({"tasks-capture", "tasks-close", "connector-proposals"})
READ_PROOF_RULE = (
    "Its writer asks for proof of each read. Pass `connectors_read`: the "
    "`category` of each connector whose read answered, an empty answer "
    "included, and leave out one that errored. When no read answered, pass "
    "`fetch_blocked` saying why in plain words. Empty `items` with neither "
    "records the job blocked.")


def _newest_receipt(workspace_root, job_id) -> tuple:
    """`(status, machine-local naive dt)` for this job's newest RECEIPT, or
    `(None, None)`.

    Deliberately returns the receipt's own instant rather than reusing the
    dueness `last` (review F11). `task_watchdog.last_receipts` takes the newer
    of {receipt, analytical-view mtime} for jobs that declare `views`, so
    `last` is not always a receipt timestamp — and comparing a voiding EVENT
    against a view's file mtime while reading the status from a receipt would
    be two clocks in one decision. No job declares both today; the divergence
    is one registry row away, and it would be invisible when it arrived.

    Best-effort like everything else here: an unreadable substrate must never
    crash a fire, and "unknown" falls through to the unchanged uniform rule.
    """
    try:
        from receipts import iter_receipts

        rows = iter_receipts(workspace_root, task_ids=[job_id])
    except Exception:  # noqa: BLE001
        return None, None
    newest, newest_dt = None, None
    for r in rows or []:
        dt = r.get("dt")
        if dt is None:
            continue
        if newest_dt is None or dt > newest_dt:
            newest, newest_dt = r, dt
    if newest is None:
        return None, None
    status = newest.get("status")
    return (status if isinstance(status, str) else None,
            _to_local_naive(newest_dt))


def _voiding_event_after(workspace_root, specs, after: _dt.datetime) -> Optional[str]:
    """The newest event matching any of `specs` that is NEWER than `after`
    (machine-local naive), as an ISO string — or None.

    `specs` are the registry's own `voided_by` rows: `{"type": ...,
    "match": {<data key>: <value>}}`. Matching on the DATA payload rather than
    on the type alone is what keeps a mail-backend change from re-arming the
    chat leg — same event type, different category, unrelated fact.
    """
    try:
        import events_io
        from event_time import event_dt

        events = events_io.iter_events(workspace_root)
    except Exception:  # noqa: BLE001
        return None
    wanted = []
    for spec in specs or ():
        if not isinstance(spec, dict) or not spec.get("type"):
            continue
        wanted.append((spec["type"], dict(spec.get("match") or {})))
    if not wanted:
        return None
    newest = None
    try:
        for ev in events:
            if not isinstance(ev, dict):
                continue
            etype = ev.get("type")
            data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            if not any(etype == t and all(data.get(k) == v for k, v in m.items())
                       for t, m in wanted):
                continue
            dt = event_dt(ev)
            if dt is None:
                continue
            local = _to_local_naive(dt)
            if local is None or local <= after:
                continue
            if newest is None or local > newest:
                newest = local
    except Exception:  # noqa: BLE001
        return None
    return newest.isoformat() if newest else None


def _skip_rearm(workspace_root, job_id, spec, last: _dt.datetime) -> Optional[str]:
    """Is this job's served slot VOIDED because the config changed under a
    SKIPPED receipt? Returns the voiding event's ISO instant, or None.

    Two conditions, both required and both deliberate:
      * the newest receipt says `skipped` — a completed run serves its slot
        unconditionally, because a config change is not a reason to redo
        finished work;
      * a declared voiding event is NEWER than that receipt — the reason the
        run skipped is gone.

    "Newer than that receipt" means newer than the RECEIPT's own instant, not
    than the dueness `last` this function is handed: for a job declaring
    `views`, `last` can be an analytical-view mtime, and one decision must not
    straddle two clocks (review F11). `last` stays the parameter because it is
    the correct fallback when the receipt read fails.

    Only ever consulted for a job that declares `voided_by`, so the common
    path pays nothing.
    """
    specs = spec.get("voided_by")
    if not specs:
        return None
    status, receipt_dt = _newest_receipt(workspace_root, job_id)
    if status != SKIPPED_STATUS:
        return None
    return _voiding_event_after(workspace_root, specs, receipt_dt or last)


_MIN_GAP = _dt.timedelta(minutes=MIN_GAP_MINUTES)


def _coerce_now(now):
    """A `now` argument as a machine-local naive datetime.

    HEAL1 — the access layer hands a helper its arguments as JSON, so a
    merged seat's `plan run_helper` line can only pass an ISO STRING where a
    local caller passes a datetime. Every entry point that takes `now` reads
    it through here so the two callers cannot diverge. A datetime is handled
    exactly as before (this is the same two lines every caller already ran);
    an unparseable string degrades to the real clock rather than crashing a
    surface, the same direction as every other read in this module.
    """
    if now is None:
        return _now_local()
    if isinstance(now, str):
        try:
            now = _dt.datetime.fromisoformat(now.strip().replace("Z", "+00:00"))
        except ValueError:
            return _now_local()
    if getattr(now, "tzinfo", None) is not None:
        return _to_local_naive(now)
    return now


def _stood_down(receipt_row) -> bool:
    """Is this `maintenance_run` row a fire that stood down behind another
    fire in flight (cr1#772)? It ran nothing and served nothing, so a first
    fire that dies mid-run must leave its slot unserved, not served by the
    fire that deferred to it. The readers that ask whether a slot was served
    or when a fire ran read past it: the two here, `_own_fire_receipts`,
    `receipts.last_receipt_times` (so the watchdog's `last_fired`) and
    `task_watchdog.honestly_due_jobs`. The Hub's reader in `cockpit_helpers`
    still counts it; `validate_maintenance_ran` does too, on purpose: the
    row proves the fire reached its receipt."""
    raw = receipt_row.get("raw") if isinstance(receipt_row, dict) else None
    data = raw.get("data") if isinstance(raw, dict) else None
    return isinstance(data, dict) and data.get("in_flight") is True


def _newest_fired_at_slot(workspace_root) -> Optional[_dt.datetime]:
    """MAINTGAP1 — the predecessor maintenance fire's own SLOT: the newest
    `maintenance_run` receipt's `fired_at_slot` field, machine-local naive.

    This is the FIRE-START side deliberately, never the receipt's own append
    timestamp: `maintenance_receipt` writes its event only after the fire's
    due jobs have all run, so the event's own `ts` reflects completion, not
    the nominal instant that triggered the fire. `fired_at_slot` is computed
    the same way for every fire regardless of how long job execution took
    (see `maintenance_receipt` below — same `expected_fires` call, same
    task cron), which is what makes gap math between two fires deterministic
    instead of a function of how slow one of them happened to run.

    FIREGAP2 §0 ruling 2 (closing REVIEW MAINTGAP1 F2) — a receipt whose
    `fired_via` is `manual` is SKIPPED when picking the newest: a Run Now
    press must never become the predecessor a scheduled fire's gap is
    measured against. A receipt with no `fired_via` field at all (written
    before MAINTGAP1 threaded it, or by a caller that never set it) counts
    AS scheduled — the CLI's own `--fired-via` default and the pre-MAINTGAP1
    receipt shape both already treated an unlabelled fire as scheduled, and
    this filter must not start silently discarding history that predates
    the field.

    Best-effort like every other substrate read in this module: no prior
    SCHEDULED `maintenance_run` receipt (first-ever fire, or every receipt on
    record is manual), an unreadable substrate, or a malformed/missing field
    all return None — the gap check degrades to 'not skipped', the safe
    direction (a fire that SHOULD dispatch never silently doesn't because a
    read failed).
    """
    try:
        from receipts import iter_receipts

        rows = iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID])
    except Exception:  # noqa: BLE001
        return None
    newest_row, newest_dt = None, None
    for r in rows or []:
        dt = r.get("dt")
        if dt is None:
            continue
        raw = r.get("raw")
        data = raw.get("data") if isinstance(raw, dict) else None
        fired_via = data.get("fired_via") if isinstance(data, dict) else None
        if fired_via == "manual":
            continue  # FIREGAP2 ruling 2 — never a predecessor
        if _stood_down(r):
            continue  # cr1#772: it served nothing, so it is no predecessor
        if newest_dt is None or dt > newest_dt:
            newest_row, newest_dt = r, dt
    if newest_row is None:
        return None
    raw = newest_row.get("raw")
    data = raw.get("data") if isinstance(raw, dict) else None
    slot_iso = data.get("fired_at_slot") if isinstance(data, dict) else None
    if not isinstance(slot_iso, str) or not slot_iso.strip():
        return None
    try:
        parsed = _dt.datetime.fromisoformat(slot_iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _to_local_naive(parsed)


# ---------------------------------------------------------------------------
# FIREGAP2 — the fire-start marker (SPEC_FIREGAP2 §0 ruling 1)
# ---------------------------------------------------------------------------
#
# One JSON sidecar naming the last SCHEDULED fire's own slot, written BEFORE
# that fire's due-ness is ever evaluated — the CRU walk ledger's own
# `_hq/.system/` discipline (`eod_incremental.py`: one JSON, atomic write,
# machine-stamped, best-effort, bookkeeping about work already receipted
# through canonical writers, never substrate) imitated for a single-slot
# record rather than a keyed one, because there is only ever one "most
# recent fire in flight" to remember.

FIRE_MARKER_RELPATH = "_hq/.system/maintenance_fire_start_marker.json"

# How long a start marker stays honorable with no completion receipt to
# back it up (SPEC_FIREGAP2 §0 ruling 3). Past this, the chain it named is
# presumed dead, not merely slow — the guard must never wedge the cadence
# behind a crashed fire that will never write the receipt this marker was
# standing in for.
FIRE_MARKER_STALE_MINUTES = 90
_MARKER_STALE = _dt.timedelta(minutes=FIRE_MARKER_STALE_MINUTES)


def _marker_path(workspace_root) -> Path:
    return Path(workspace_root) / FIRE_MARKER_RELPATH


#: cr1#772. THE FIRE'S NAME. A fire's steps are separate processes on a merged
#: seat (the plan in one helper child, the mark in a writer child, each job in
#: its own), so no process can stand for the fire: the id rides the fire. The
#: plan answers `fire_id`, and the fire hands that same word to
#: `mark_fire_start` and to any later plan call. A fresh marker for this very
#: slot under another id is another fire, still in flight (a scheduler that
#: delivered the slot twice, or a retry from outside); its own id, or a marker
#: from before this field, is this fire's own. One call with no id handed in
#: mints this process's id: on the local seat one CLI call is one fire, and a
#: caller that plans twice in one process for one `now` stays one fire.
#:
#: ONLY A NAMED MARKER STANDS ANOTHER FIRE DOWN. A marker carries
#: `fire_id_named`: true when its id was handed in by the fire (the plan's id
#: carried to the mark, or the local CLI's `--fire-id new`), false when the
#: process minted it. A prompt baked before cr1#772 never hands an id in, so
#: its retry of the same slot is a new process under a new minted id; reading
#: that as a second fire stood the real fire down. An unnamed marker is
#: therefore this fire's own, as on main; two fires racing on such a prompt
#: still both run, until the prompt is re-baked.
_PROCESS_FIRE_ID = uuid.uuid4().hex


def _named_fire(fire_id: Optional[str]) -> bool:
    """Was this id handed in by the fire, rather than minted here?"""
    return bool(str(fire_id or "").strip())


def _fire_id(fire_id: Optional[str] = None) -> str:
    """The id a plan or a mark answers to: the one the fire carried, else
    this process's own."""
    return str(fire_id or "").strip() or _PROCESS_FIRE_ID


def _in_flight_marker(marker: dict) -> dict:
    """The first fire's marker, as a stood-down fire names it."""
    return {"started_at": marker["started"].isoformat(),
            "fire_id": marker["fire_id"]}


def write_fire_start_marker(workspace_root, *, now: _dt.datetime,
                            fire_id: Optional[str] = None,
                            named: Optional[bool] = None) -> dict:
    """FIREGAP2 §0 ruling 1 — stamp THIS scheduled fire's own slot before its
    due-ness is ever evaluated, so a chain still in flight is visible to the
    next fire's gap check from its first second rather than only at
    completion.

    Called from `dispatch_plan` exactly once, only after a `scheduled` fire
    has itself cleared both the root-repair gate and this same min-gap
    guard — never for a fire the guard just skipped (that would ratchet the
    recorded "predecessor" forward every 15 minutes forever and the guard
    could never reopen) and never for a `manual` fire (ruling 2 — only a
    SCHEDULED fire's start counts as a predecessor at all).

    `now` is this module's own testable clock thread (every other timestamp
    here takes the same parameter) — `started_at` is stamped from it, not
    the real wall clock, so a fixture that writes a marker and one that
    later reads it for staleness agree on what "90 minutes" means.

    Best-effort like every other write in this module: a marker that fails
    to persist costs the NEXT fire the sight-line improvement, never THIS
    one — due-ness evaluation proceeds unaffected, and the guard simply
    degrades to MAINTGAP1's original receipt-only behavior on the next
    fire. Returns `{"recorded": bool}`.

    THE CLAIM (cr1#772). Two fires can both plan before either marks, so the
    plan alone cannot settle a slot; this write does. Under the marker's own
    lock it reads the marker first: a fresh marker for this very slot under
    another `fire_id` wins, nothing is overwritten, and the answer is
    `{"recorded": False, "claimed": False, "in_flight": True,
    "predecessor_marker": ...}`, on which the fire stands down. A lock that
    cannot be had costs the claim, never the marker (best-effort, as above).
    The same fire marking again keeps its first `started_at`.

    NOT UNDER THE HELPER DOOR (MF-M2-2, 2026-09-20). HEAL1 put
    `maintenance_dispatcher:catch_up_plan` on `workspace_access
    .RUN_HELPER_ALLOWLIST`, whose one rule is that a helper reads or computes
    and never writes. That call reaches this function only through
    `dispatch_plan`'s `fired_via == "scheduled"` branch, which
    `catch_up_plan` never takes — but "never takes" there is a constant it
    passes, not a shape, and ORCH1's transitive write-scan is a static
    instrument built precisely because a writer two frames below an
    allow-listed name is invisible to an argument-level promise (review F-8).
    The layer stamps `CR_HELPER_DOOR` on every helper child process and that
    is the one condition under which this marker is refused. A real
    scheduled fire, a legacy seat's in-shell python and every in-process
    import write it exactly as before, byte for byte.
    """
    if os.environ.get("CR_HELPER_DOOR"):
        return {"recorded": False, "held": True, "reason": "helper_door"}
    try:
        task_cron = DEFAULT_SCHEDULES[MAINTENANCE_TASK_ID]["cron"]
        slots = expected_fires(task_cron, now=now, count=1)
        fired_at_slot = slots[0].isoformat() if slots else None
    except (KeyError, CronParseError):
        fired_at_slot = None
    if fired_at_slot is None:
        return {"recorded": False}
    own_id = _fire_id(fire_id)
    payload = {"fired_at_slot": fired_at_slot, "started_at": now.isoformat(),
               "fire_id": own_id,  # cr1#772: whose marker this is
               "fire_id_named": (_named_fire(fire_id) if named is None
                                 else bool(named))}
    try:
        from receipts import machine_fields

        payload.update(machine_fields())
    except Exception:  # noqa: BLE001 — a missing machine stamp never blocks
        pass                                       # the marker itself
    lock = None
    try:
        from atomic_write import (acquire_write_lock, atomic_write_json,
                                  release_write_lock)

        path = _marker_path(workspace_root)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            lock = acquire_write_lock(path, holder=MAINTENANCE_TASK_ID,
                                      timeout_s=5.0)
        except Exception:  # noqa: BLE001 - the claim is lost, never the marker
            lock = None
        held = _read_fire_marker(workspace_root, now=now)
        if (held and held["fire_id"] and held["named"] and held["fire_id"] != own_id
                and held["slot"].isoformat() == fired_at_slot
                and not _marker_finished(workspace_root, held)):
            return {"recorded": False, "claimed": False, "in_flight": True,
                    "predecessor_marker": _in_flight_marker(held)}
        mine = _read_fire_marker(workspace_root, now=now,
                                 stale_after=OWN_RECEIPT_LOOKBACK)
        if (mine and (mine["fire_id"] == own_id or not mine["named"])
                and mine["slot"].isoformat() == fired_at_slot):
            # The same fire marking again: `started_at` is when the fire
            # began, and the receipt scores jobs from that instant, so a
            # later stamp would fail the jobs already done.
            payload["started_at"] = mine["started"].isoformat()
        atomic_write_json(path, payload)
        out = {"recorded": True, "claimed": True}
    except Exception:  # noqa: BLE001
        out = {"recorded": False}
    finally:
        if lock is not None:
            try:
                release_write_lock(lock)
            except Exception:  # noqa: BLE001 - a stale lock is reclaimed
                pass
    out["sync_conflicts"] = _sync_conflict_sweep(workspace_root)
    out["off_limits_aside"] = _off_limits_aside(workspace_root)
    out["prep_edits_watch"] = _prep_edits_watch(workspace_root)
    return out


def _prep_edits_watch(workspace_root) -> dict:
    """cr1#1847 (decision 147t): EVERY scheduled Maintenance fire notes what
    it sees of the Prep page's edits file (`hub_prep_edit.watch`). It never
    moves or replaces the file: a confirmed episode only lets the health
    check and the Prep page offer the owner's repair. Best-effort."""
    try:
        import hub_prep_edit

        return hub_prep_edit.watch(workspace_root)
    except Exception as exc:  # noqa: BLE001
        return {"outcome": "error", "reason": f"{type(exc).__name__}"}


def _off_limits_aside(workspace_root) -> dict:
    """cr1#1831 (owner rulings 142a, 142b): EVERY scheduled Maintenance fire,
    on its way in and beside the sync-conflict sweep, sets a damaged
    off-limits list aside (`mail_rules.set_aside_if_unreadable`): its bytes
    go into a dated archive folder and a held list takes its place, so the
    brief and the health check can say when the last readable copy was taken
    and how many people are on it. Nothing restores here; the owner does.
    Best-effort: a step that fails costs this fire nothing."""
    try:
        import mail_rules

        return mail_rules.set_aside_if_unreadable(workspace_root)
    except Exception as exc:  # noqa: BLE001
        return {"outcome": "error", "reason": f"{type(exc).__name__}"}


def _sync_conflict_sweep(workspace_root) -> dict:
    """cr1#724 (cr1#385): EVERY scheduled Maintenance fire, on its way in,
    finds a second computer's sync conflict copies of the book beside the
    live files and merges them back (`sync_conflict_copies.run`): it rides
    the one write every fire makes once its gates have cleared, so it needs
    no registry row, no cadence and no receipt of its own on a quiet fire,
    and the helper door never reaches it (`write_fire_start_marker` returns
    before this on `CR_HELPER_DOOR`). Best-effort like the marker: a sweep
    that fails costs this fire nothing. `CR_SYNC_CONFLICTS=0` turns it off."""
    if os.environ.get("CR_SYNC_CONFLICTS", "1") == "0":
        return {"ran": False, "reason": "disabled"}
    try:
        import sync_conflict_copies as scc

        res = scc.run(workspace_root, apply=True, fired_via="scheduled")
        return {"ran": True, "n_found": res.get("n_found", 0),
                "n_recovered": res.get("n_recovered", 0),
                "held": len(res.get("held") or []), "line": res.get("line", "")}
    except Exception as exc:  # noqa: BLE001
        return {"ran": False, "reason": f"{type(exc).__name__}"}


def _receipt_fire_id(fire_id) -> Optional[str]:
    """A fire id handed to a receipt, or None: blank, `None`/`null` spelled
    as words, or a placeholder left unfilled (`<...>`) names no fire."""
    text = str(fire_id or "").strip()
    if not text or text.lower() in ("none", "null") or text.startswith("<"):
        return None
    return text


def _marker_finished(workspace_root, marker: Optional[dict]) -> bool:
    """cr1#977: has the fire that holds `marker` already finished? True when
    THAT fire's own `maintenance_run` receipt (its `fire_id`, the marker's)
    for the marker's slot landed at or after the marker's start: its chain is
    done, so its fresh marker no longer stands a later fire down as in flight
    (cr1#772). The fire is named, never inferred from slot and time: a long
    earlier fire that finishes in the next slot is stamped with that slot
    (`_fire_start_slot`), and its receipt must never finish the later fire
    still running there. A receipt with no `fire_id` (the legacy steps' and
    every receipt from before this field) finishes nothing, so those seats
    keep standing down until the marker is stale, as before. Never a manual
    receipt, a stood-down one (`_stood_down`) or a min-gap skip. Best-effort:
    an unreadable book, or a marker with no id, slot or start, is not
    finished (the safe direction, a chain in flight keeps standing down).
    The scan reads only the last day before the marker's start onwards (it
    runs under the marker's lock in `write_fire_start_marker`)."""
    if (not marker or marker.get("slot") is None or marker.get("started") is None
            or not marker.get("fire_id")):
        return False
    try:
        from receipts import iter_receipts

        # A naive bound is read as UTC by the reader; a day of margin keeps
        # every zone's receipts from the marker's start in the scan.
        rows = iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID],
                             since=marker["started"] - _dt.timedelta(days=1))
    except Exception:  # noqa: BLE001
        return False
    for r in rows or []:
        when = r.get("dt")
        raw = r.get("raw")
        data = raw.get("data") if isinstance(raw, dict) else None
        if when is None or not isinstance(data, dict):
            continue
        if (data.get("fired_via") == "manual" or _stood_down(r)
                or data.get("skipped_min_gap") is True
                or data.get("fire_id") != marker["fire_id"]):
            continue
        slot_iso = data.get("fired_at_slot")
        try:
            slot = _to_local_naive(_dt.datetime.fromisoformat(
                str(slot_iso).replace("Z", "+00:00")))
            landed = _to_local_naive(when)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        if slot == marker["slot"] and landed >= marker["started"]:
            return True
    return False


def _read_fire_marker(workspace_root, *, now: _dt.datetime,
                      stale_after: Optional[_dt.timedelta] = None) -> Optional[dict]:
    """The fire-start marker as `{slot, started, fire_id}` (machine-local
    naive datetimes; `fire_id` None on a marker written before cr1#772),
    honored only when it is not STALE. None on: no marker file at all (a
    pre-FIREGAP2 machine, or the very first fire since upgrade: the ruling-1
    degrade clause), unparseable or malformed contents, or a marker whose
    `started_at` is more than `FIRE_MARKER_STALE_MINUTES` behind `now`
    (ruling 3: a crashed chain, not an in-flight one)."""
    try:
        raw = _marker_path(workspace_root).read_text(encoding="utf-8")
        marker = json.loads(raw)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(marker, dict):
        return None
    slot_iso = marker.get("fired_at_slot")
    started_iso = marker.get("started_at")
    if not isinstance(slot_iso, str) or not isinstance(started_iso, str):
        return None
    try:
        slot = _dt.datetime.fromisoformat(slot_iso.replace("Z", "+00:00"))
        started = _dt.datetime.fromisoformat(started_iso.replace("Z", "+00:00"))
        slot = _to_local_naive(slot)
        started = _to_local_naive(started)
    except (ValueError, OverflowError, OSError):  # a time past the calendar
        return None
    if slot is None or started is None:
        return None
    if now - started > (stale_after or _MARKER_STALE):
        return None  # ruling 3 — stale-expired, a dead chain
    fire_id = marker.get("fire_id")
    return {"slot": slot, "started": started,
            "fire_id": fire_id if isinstance(fire_id, str) and fire_id else None,
            # Only an id the fire handed in stands another fire down.
            "named": marker.get("fire_id_named") is True}


def _marker_predecessor_slot(workspace_root, *, now: _dt.datetime) -> Optional[_dt.datetime]:
    """FIREGAP2 §0 rulings 1 and 3: the fire-start marker's own slot,
    honored only when it is not STALE (`_read_fire_marker`)."""
    marker = _read_fire_marker(workspace_root, now=now)
    return marker["slot"] if marker else None


def _check_min_gap(workspace_root, *, now: _dt.datetime, fired_via: str,
                   fire_id: Optional[str] = None) -> dict:
    """MAINTGAP1 §0 rulings 1-3, extended by SPEC_FIREGAP2 §0 — the
    fire-start gap guard.

    A `scheduled` fire whose predecessor maintenance fire's own START landed
    fewer than `MIN_GAP_MINUTES` before THIS fire's own slot dispatches
    NOTHING (ruling 1). "Predecessor's own start" is MARKER-OR-RECEIPT,
    whichever names the NEWER slot (FIREGAP2 §0 ruling 1): the fire-start
    marker (`_marker_predecessor_slot`, not stale-expired — ruling 3) when
    one exists, else the newest SCHEDULED `maintenance_run` receipt
    (`_newest_fired_at_slot`, which itself already excludes manual receipts
    — FIREGAP2 §0 ruling 2). A marker and a receipt for the SAME fire always
    agree on the slot value (both are `expected_fires(task_cron, ...)` over
    the fire's own clock), so "whichever is newer" only ever matters when
    the marker names a fire STILL in flight that has no receipt yet —
    exactly the case REVIEW_MAINTGAP1_2026-08-27.md F1 could not see.
    `fired_via == "manual"` is exempt unconditionally (ruling 2 — RUNNOW1).
    A catch-up wake needs no special-casing (ruling 3): the predecessor's
    slot is whatever was last actually served, which after a genuine sleep
    is always far more than MIN_GAP_MINUTES behind the wake fire's own
    slot.

    Returns {"skipped": bool, "gap_minutes": float|None, "predecessor_slot":
    iso|None, "this_slot": iso|None}. Never raises — every failure mode
    (unparseable task cron, no prior receipt, no marker, unreadable
    substrate) degrades to `skipped: False`, the same "never let a read
    failure silently refuse a fire that should run" direction as the rest
    of this module.

    cr1#772: a fresh marker for THIS slot under ANOTHER `fire_id` is a fire
    still in flight in the same slot: `skipped: True`, `in_flight: True`, and
    `predecessor_marker` names it (its start and id), until that marker is
    stale. A same-slot marker under this fire's id, or a marker from before
    the field (none at all), is this fire's own and is ignored as before.
    `fire_id` is what the fire carries; see `_PROCESS_FIRE_ID`. None means no
    fire is asking (a read, a typed surface's catch-up): nothing stands down
    behind a marker that is not a fire of its own.

    cr1#977: a fire that lands more than MIN_GAP_MINUTES after its own slot
    is not the twin of a fire that already finished, so a receipt
    predecessor never skips it (`off_slot: True` on the answer). On the
    owner's seat a Run press 275 minutes after the 6:45 slot read as the 6:45
    slot's twin and ran nothing. A chain still in flight (a fresh marker newer
    than every receipt, FIREGAP2 ruling 1, or another fire's marker for this
    slot, cr1#772) still stands it down.
    """
    empty = {"skipped": False, "gap_minutes": None,
             "predecessor_slot": None, "this_slot": None}
    if fired_via == "manual":
        return dict(empty)
    try:
        task_cron = DEFAULT_SCHEDULES[MAINTENANCE_TASK_ID]["cron"]
        this_slots = expected_fires(task_cron, now=now, count=1)
    except (KeyError, CronParseError):
        return dict(empty)
    if not this_slots:
        return dict(empty)
    this_slot = this_slots[0]
    predecessor_slot = _newest_fired_at_slot(workspace_root)
    marker_slot = _marker_predecessor_slot(workspace_root, now=now)
    in_flight_predecessor = False
    if marker_slot is not None and marker_slot >= this_slot:
        marker = _read_fire_marker(workspace_root, now=now) or {}
        if (fire_id and marker.get("fire_id") and marker.get("named")
                and marker["fire_id"] != fire_id
                and not _marker_finished(workspace_root, marker)):
            # cr1#977: a marker whose fire already wrote its receipt for this
            # slot is a finished fire, not one in flight; it falls through to
            # the receipt below like any served slot.
            # cr1#772: ANOTHER fire's marker for this very slot, not stale:
            # that fire is still in flight (or the scheduler delivered this
            # slot twice). Running the full job list beside it is the
            # defect; this fire stands down until the marker is stale.
            return {
                "skipped": True,
                "gap_minutes": 0.0,
                "predecessor_slot": marker_slot.isoformat(),
                "this_slot": this_slot.isoformat(),
                "in_flight": True,
                "predecessor_marker": _in_flight_marker(marker),
            }
        # SELF-REFERENCE GUARD, marker side only. A predecessor's marker, by
        # definition, names a STRICTLY EARLIER slot than this fire's own —
        # a marker naming THIS slot or later under this fire's own id (or
        # none, from before cr1#772) is not a distinct predecessor, it
        # is THIS fire's own start marker (written by an earlier call
        # within the same dispatch, e.g. a caller that invokes
        # `dispatch_plan`/`due_jobs` more than once for one `now`, as several
        # of this file's own callers and this module's test battery both
        # do). Without this, that marker would be read back as its own
        # predecessor with a zero-minute gap and self-skip forever.
        # Receipt-sourced candidates are NOT filtered this way — an equal-
        # slot RECEIPT genuinely means a distinct earlier fire already
        # served this exact slot, and skipping on that is MAINTGAP1's
        # original, unchanged behavior (a receipt is only ever written at
        # completion, so a fire cannot see its own receipt before it
        # finishes — no self-reference is possible on that side).
        marker_slot = None
    if marker_slot is not None and (
        predecessor_slot is None or marker_slot > predecessor_slot
    ):
        # FIREGAP2 §0 ruling 1 — the marker names a fire that started MORE
        # RECENTLY than the newest completed receipt on record, which can
        # only happen when that fire is still in flight (no receipt yet) or
        # its receipt simply hasn't been read here before the marker was —
        # either way, the marker is the truer "when did the predecessor
        # start" answer.
        predecessor_slot = marker_slot
        in_flight_predecessor = True
    if predecessor_slot is None:
        out = dict(empty)
        out["this_slot"] = this_slot.isoformat()
        return out
    gap = this_slot - predecessor_slot
    gap_minutes = gap.total_seconds() / 60.0
    skipped = _dt.timedelta(0) <= gap < _MIN_GAP
    out = {
        "skipped": skipped,
        "gap_minutes": gap_minutes,
        "predecessor_slot": predecessor_slot.isoformat(),
        "this_slot": this_slot.isoformat(),
    }
    if skipped and not in_flight_predecessor and now - this_slot > _MIN_GAP:
        # cr1#977: this fire landed too long after its slot to be the twin of
        # a fire that already finished (a fresh marker newer than every
        # receipt is a chain still in flight, FIREGAP2, and still binds).
        out["skipped"] = False
        out["off_slot"] = True
    return out


def _check_and_repair_root(workspace_root, *, now: Optional[_dt.datetime] = None,
                           machine: Optional[str] = None,
                           repair: bool = True) -> dict:
    """SPEC PATHREPAIR1 — the dispatch preamble's root-validation leg (ruling
    3: 'inside the maintenance task's dispatch preamble'), called from
    `dispatch_plan` BEFORE due-ness is ever evaluated (ruling 1: detection
    without repair is an alarm; repair without detection is a lottery — this
    is the code chokepoint that guarantees both run, every fire, regardless
    of whether the registered prompt remembers to ask).

    `machine` is an optional identity override, forwarded to
    `path_repair.fire_time_guard` — real callers never pass it (production
    wants the real per-machine identity); tests pass one explicitly so a
    multi-machine fixture never touches this box's own identity marker.

    Returns {"blocked": bool, "ok": bool, ...}. `blocked=True` means the
    caller must dispatch NOTHING this fire (the acceptance pin: 'dead root +
    no candidate -> alarm class emitted, dispatch skipped loudly').

    THE CHEAP CHECK (ruling 3): read this workspace's OWN registration
    record and ask whether its stored root still carries the marker. On a
    healthy workspace this costs one stat() call plus an idempotent
    fingerprint backfill for a config that has never carried one (so a
    FUTURE rename has evidence to repair against) — already-fingerprinted
    configs are untouched.

    ON A DEAD STORED ROOT: `path_repair.repair` is asked to repoint the
    stale self-reported value to `workspace_root` ITSELF via
    `trusted_candidate` — no filesystem scan, no guess. `workspace_root` is
    not a candidate this function is proposing; it is the directory this
    code is DEMONSTRABLY executing against (the legacy Cowork bash discovery /
    CONTRACT.md Rule 22 already resolved and verified it before this script
    was ever invoked). Passing it corrects the stale self-reference.

    UNREPAIRABLE (repair() still refuses — e.g. the stored fingerprint
    disagrees with this live root) is loud by construction: `dispatch_plan`
    returns `due: []` plus this dict under `root_repair`, so ANY reader of
    the plan (the registered prompt, a test) sees an explicit refusal
    instead of an empty-due silence. `task_alarm.classify_dead_root`
    independently recomputes the SAME verdict for the next rendered
    surface (morning-brief / end-of-day / system-health) — the TASKALARM1-
    visible failure class ruling 1 requires, without this function ever
    writing a duplicate signal itself.

    A thin wrapper over `path_repair.fire_time_guard` — the SAME function
    the scheduled-task bootloader's fire-time leg calls (item 3 of the
    spec's work list), so there is exactly one place this decision is made.

    `repair=False` (HEAL1) ASKS THE SAME QUESTION AND ANSWERS IT WITHOUT
    WRITING. The guard above is a repairer: on a healthy root it backfills a
    missing fingerprint, and on a dead-but-repairable one it repoints the
    stored value and receipts it. Both are right for a FIRE and wrong for a
    PLAN — and wrong in a way that matters now, because `catch_up_plan` sits
    on `workspace_access.RUN_HELPER_ALLOWLIST`, whose one rule is that a
    helper reads or computes and never writes (access-layer review B-1: a
    gated writer on that list turned the helper verb into a write door). So
    the planning path composes the verdict out of `path_repair`'s own PURE
    parts — the registration, the vantage, `plan_repair` — and takes no
    branch that writes. A root that a fire WOULD repair does not block a
    plan: the plan is not the thing that repairs it, and refusing to plan
    would be an outage where the fire has a fix.

    NOT UNDER THE HELPER DOOR (MF-M2-2, 2026-09-20). `repair=True` is this
    function's DEFAULT, and a default is a promise about arguments, not about
    shape: ORCH1's transitive write-scan follows the repairing branch down
    into `path_repair.fire_time_guard` and finds real writes below an
    allow-listed name. `CR_HELPER_DOOR` — stamped by the layer on every
    helper child process — pins the read-only answer regardless of what the
    caller asked for, so the promise `run_helper` makes in its own docstring
    ("this verb writes nothing at all") is a shape here too. Off the door,
    both branches are byte-for-byte what they were.
    """
    if os.environ.get("CR_HELPER_DOOR"):
        return _plan_root_check(workspace_root, machine=machine)
    if not repair:
        return _plan_root_check(workspace_root, machine=machine)
    try:
        import path_repair as pr
    except Exception as exc:  # noqa: BLE001 — never let an import hiccup
        # block a fire; the fire-time guard degrades to "unchecked", not
        # "crashed".
        return {"blocked": False, "ok": True, "checked": False, "error": str(exc)}
    return pr.fire_time_guard(workspace_root, now=now, machine=machine)


def _plan_root_check(workspace_root, *, machine: Optional[str] = None) -> dict:
    """The root-validation verdict composed out of `path_repair`'s PURE parts
    — the registration, the vantage, `plan_repair` — and nothing that writes.

    Split out of `_check_and_repair_root` by MF-M2-2 so the read-only answer
    is reachable from the helper door without the repairing branch being in
    the same body: a static scan that follows calls (ORCH1's, seven frames)
    reads shapes, not the arguments a caller happens to pass. The returned
    dicts are the ones HEAL1's `repair=False` path already returned, key for
    key, including the no-`read_only` shape on an import failure.
    """
    try:
        import path_repair as pr
    except Exception as exc:  # noqa: BLE001 — never let an import hiccup
        # block a fire; the fire-time guard degrades to "unchecked", not
        # "crashed".
        return {"blocked": False, "ok": True, "checked": False, "error": str(exc)}
    try:
        reg = pr.registration(workspace_root)
        vantage = pr.current_vantage(workspace_root, machine=machine)
        verdict = pr.plan_repair(reg, trusted_candidate=workspace_root,
                                 vantage=vantage)
    except Exception as exc:  # noqa: BLE001 — a read failure is "unchecked"
        return {"blocked": False, "ok": True, "checked": False,
                "read_only": True, "error": str(exc)}
    cls = verdict.get("class")
    blocked = cls not in ("alive", "unknown", "repaired")
    return {"blocked": blocked, "ok": not blocked, "checked": True,
            "read_only": True, "repaired": False, "plan_class": cls,
            "reason": verdict.get("reason")}


def dispatch_plan(workspace_root, now: Optional[_dt.datetime] = None,
                  *, machine: Optional[str] = None,
                  fired_via: Optional[str] = None,
                  mode: Optional[str] = None,
                  repair_root: bool = True,
                  fire_id: Optional[str] = None) -> dict:
    """The full fire plan: which jobs are due (ordered), which were skipped by
    a job-level disable. Machine-local naive `now` (the clock cron evaluates
    in); defaults to the real clock. `fired_via` ("scheduled" | "manual")
    gates the MAINTGAP1 min-gap guard below — pass the same word the fire
    used to determine its own run mode (DOGFIX1-style); a Run Now press is
    "manual" and is always exempt.

    Returns {"now": iso, "due": [job dicts], "skipped_disabled": [job ids],
    "root_repair": {...}, "min_gap": {...}}. Each due dict: {job_id, skill,
    description, reason, last_receipt (iso|None), slot (iso)}.

    `root_repair` (SPEC PATHREPAIR1) is the dispatch preamble's verdict —
    see `_check_and_repair_root`. When it reports `blocked: True` (the
    workspace's registered root is dead and could not be auto-repaired with
    high confidence), `due` and `skipped_disabled` are both forced empty:
    NOTHING dispatches this fire, and the refusal rides the return value
    itself rather than an empty-due silence a reader could mistake for "all
    caught up".

    `min_gap` (MAINTGAP1, extended by FIREGAP2) is the fire-start gap
    guard's verdict — see `_check_min_gap`. When it reports `skipped: True`
    (a `scheduled` fire whose predecessor maintenance fire's own START —
    marker-or-receipt, whichever is newer — landed under
    `task_watchdog.MIN_GAP_MINUTES` ago), `due` and `skipped_disabled` are
    both forced empty exactly like the `root_repair.blocked` case above —
    checked AFTER the root-repair gate (a dead root is a different, more
    urgent refusal) and BEFORE any job's due-ness is evaluated, so this is a
    true zero-cost early exit: not one job-level receipt read happens on a
    min-gap-skipped fire. When `min_gap.skipped` is False and `fired_via`
    is `scheduled`, THIS fire immediately writes its own fire-start marker
    (SPEC_FIREGAP2 §0 ruling 1, `write_fire_start_marker`) before due-ness
    is evaluated — so a chain that turns out to run long is visible to the
    NEXT fire's gap check from this instant, not only once this fire's own
    completion receipt lands. A `manual` fire, and a fire the guard itself
    just skipped, never write one (ruling 2; and see `write_fire_start_marker`'s
    own docstring for why a skipped fire must not).

    A job whose newest receipt is `skipped` and whose registry row declares a
    `voided_by` event that has since fired is due ANYWAY (BRIEFFIX1 Item D) —
    its due dict carries `skip_voided_at` and a reason naming the change.
    Completed receipts are unaffected.

    `mode` (HEAL1, SPEC_NIGHTM2 §4 amendment (a)) is the HOST mode this
    dispatch is being planned from — `workspace_access`'s vocabulary
    (`vm` / `local` / `cowork_legacy` / `container`), never `env_detect`'s.
    `None` means "the caller has no opinion", and that is today's behaviour
    byte for byte: nothing is refused. `container` is the one mode that
    changes anything — a process in the cloud container has no workspace on
    its own host, so every job with an `--apply` leg is refused there (see
    `apply_class_jobs`, and REVIEW M-1: that is NOT every job that writes)
    and named on `refused_container` with `refused_line`. The rest are still
    planned, because a container CAN run them through the access layer's
    `run_helper`. This is gap analysis §0.25's posture applied one level up:
    refuse and say where the work belongs, never a silent stage-and-compute
    fallback.

    `repair_root=False` (HEAL1) makes this whole call READ-ONLY: the
    root-validation leg answers without repairing and no fire-start marker
    is written (that one is already `scheduled`-only). It is what
    `catch_up_plan` passes, because that function is reachable through the
    access layer's helper verb, which allows reads and computes and nothing
    else. The default is True and every existing caller is unchanged.

    A job registered `partitioned` (CATCHUP1) carries two more keys:
    `periods` — every unserved nominal slot since its last receipt, ISO,
    OLDEST FIRST, one deliverable owed per entry — and `periods_capped`,
    True when more periods were missed than `catchup.DEFAULT_PERIOD_CAP` and
    the oldest were dropped. The list always contains at least the slot the
    job is due for, so the prompt can iterate `periods` unconditionally for
    a partitioned job.

    `fire_id` (cr1#772) is this fire's name, answered on the plan: a retry by
    the same fire hands it back (`--fire-id`) and is not taken for a second
    fire. A marker for this slot under another id is `min_gap.in_flight`, and
    the fire stands down exactly as it does on a min-gap skip.

    ONLY AN EXPLICIT `scheduled` IS A FIRE (cr1#772). `fired_via` left out is
    a READ: the same plan under the same gap guard, with no marker and no
    claim on the slot and no `fire_id`, so a skill asking what is due can
    never stand the real fire down. Before this the default was the word
    `scheduled`, and a plain `due_jobs` from End of Day stamped the marker.
    """
    now = _coerce_now(now)
    is_fire = fired_via == "scheduled"
    fired_via = fired_via or "scheduled"
    named = _named_fire(fire_id)  # handed in by the fire, before minting
    fire_id = _fire_id(fire_id) if is_fire else None

    root_repair = _check_and_repair_root(workspace_root, now=now,
                                         machine=machine, repair=repair_root)
    if root_repair.get("blocked"):
        return {
            "now": now.isoformat(),
            "due": [],
            "skipped_disabled": [],
            "root_repair": root_repair,
            "min_gap": {"skipped": False, "gap_minutes": None,
                       "predecessor_slot": None, "this_slot": None},
            "mode": mode,
            "refused_container": [],
            "refused_line": "",
            "refused_reason": "",
            "refused_next": "",
        }

    min_gap = _check_min_gap(workspace_root, now=now, fired_via=fired_via,
                             fire_id=fire_id)
    if min_gap.get("skipped"):
        return {
            "now": now.isoformat(),
            "fire_id": fire_id,
            "due": [],
            "skipped_disabled": [],
            "root_repair": root_repair,
            "min_gap": min_gap,
            "mode": mode,
            "refused_container": [],
            "refused_line": "",
            "refused_reason": "",
            "refused_next": "",
        }

    if is_fire:
        # FIREGAP2 §0 ruling 1 — THIS fire has now cleared both gates and is
        # genuinely about to dispatch: stamp its own start BEFORE due-ness
        # is evaluated, so the next fire's guard can see this one from its
        # first second rather than only at completion. Never for a `manual`
        # fire (ruling 2) and never for a fire the guard above just skipped
        # (write_fire_start_marker's own docstring — that would ratchet the
        # recorded predecessor forward every 15 minutes, forever).
        claim = write_fire_start_marker(workspace_root, now=now, fire_id=fire_id,
                                        named=named)
        if claim.get("in_flight"):
            # cr1#772: another fire marked this slot between the guard and
            # this write. It holds the slot; this one stands down.
            this_slot = expected_fires(
                DEFAULT_SCHEDULES[MAINTENANCE_TASK_ID]["cron"], now=now, count=1)[0]
            return {
                "now": now.isoformat(),
                "fire_id": fire_id,
                "due": [],
                "skipped_disabled": [],
                "root_repair": root_repair,
                "min_gap": {"skipped": True, "gap_minutes": 0.0,
                            "predecessor_slot": this_slot.isoformat(),
                            "this_slot": this_slot.isoformat(), "in_flight": True,
                            "predecessor_marker": claim["predecessor_marker"]},
                "mode": mode,
                "refused_container": [],
                "refused_line": "",
                "refused_reason": "",
                "refused_next": "",
            }

    overrides = _job_overrides(workspace_root)
    lasts = last_receipts(workspace_root, _all_job_ids())

    def _due_dict(job_id: str, spec: dict) -> Optional[dict]:
        try:
            # expected_fires_multi accepts a plain cron string OR a tuple of
            # them (CAPSLOT1) — identical to expected_fires for every job
            # whose nominal_cron is still a single string.
            slots = expected_fires_multi(spec["nominal_cron"], now=now, count=1)
        except CronParseError:
            return None  # unparseable registry cron — never crash a fire
        if not slots:
            return None
        slot = slots[0]
        last = lasts.get(job_id)
        voided_at = None
        if last is not None and last >= slot:
            voided_at = _skip_rearm(workspace_root, job_id, spec, last)
            if voided_at is None:
                return None  # already served this slot
        if voided_at is not None:
            reason = (f"skipped at {last.isoformat()} — "
                      f"{spec.get('voided_reason') or 'the reason it skipped no longer applies'} "
                      f"(recorded {voided_at})")
        else:
            reason = ("no run recorded yet" if last is None else
                      f"last ran {last.isoformat()}, its {slot.isoformat()} slot has passed")
        d = {
            "job_id": job_id,
            "skill": spec["skill"],
            "description": spec["description"],
            "reason": reason,
            "last_receipt": last.isoformat() if last else None,
            "slot": slot.isoformat(),
        }
        if job_id in READ_PROOF_JOBS:
            d["read_proof"] = READ_PROOF_RULE
        if voided_at is not None:
            # Named on the due dict so the fire's own receipt can say WHY this
            # job ran outside its slot — a job appearing off-cadence with no
            # recorded cause is the next reader's mystery.
            d["skip_voided_at"] = voided_at
        # cr1#663: the window this job reads on this fire, computed HERE,
        # before any job runs: once a job's own receipt for this fire lands,
        # its newest receipt is this fire's and the window would read as
        # empty. Best-effort like the rest of the plan: the helper never
        # raises, and a failure to compute it must not cost the fire.
        try:
            from catchup import maintenance_window

            d["window"] = maintenance_window(workspace_root, job_id, now=now)
        except Exception:  # noqa: BLE001, never crash a fire
            d["window"] = None
        if spec.get("partitioned"):
            # Each period is its own deliverable — enumerate every one that
            # went unserved, oldest first. Best-effort like everything the
            # dispatcher does: if the enumeration fails, fall back to the one
            # slot the due rule already computed, so a partitioned job never
            # loses its normal fire to a catch-up failure.
            try:
                from catchup import DEFAULT_PERIOD_CAP, missed_periods

                # Ask for one MORE than the cap so `periods_capped` is exact:
                # a gap of exactly cap periods dropped nothing, and flagging
                # it would have the prompt report a shortfall on a clean
                # sweep. Only a cap+1-th period proves something fell off.
                periods = missed_periods(spec["nominal_cron"], last, now=now,
                                         cap=DEFAULT_PERIOD_CAP + 1)
                capped = len(periods) > DEFAULT_PERIOD_CAP
                if capped:
                    periods = periods[-DEFAULT_PERIOD_CAP:]
            except Exception:  # noqa: BLE001 — never crash a fire
                periods, capped = [], False
            if not periods:
                periods = [slot]
                capped = False
            d["periods"] = [p.isoformat() for p in periods]
            d["periods_capped"] = capped
        return d

    due: list[dict] = []
    skipped_disabled: list[str] = []
    # Core silent jobs — always considered (opt-OUT via {"enabled": false}).
    for job_id, spec in MAINTENANCE_JOBS.items():
        override = overrides.get(job_id)
        if isinstance(override, dict) and override.get("enabled") is False:
            skipped_disabled.append(job_id)
            continue
        d = _due_dict(job_id, spec)
        if d is not None:
            due.append(d)
    # Opt-IN jobs — considered ONLY when the workspace turned them on; they run
    # after the core jobs and never appear in the order-is-the-contract pin.
    for job_id, spec in OPTIONAL_JOBS.items():
        if not _optin_enabled(overrides, job_id):
            continue  # never auto: no confirmation => not registered => not due
        d = _due_dict(job_id, spec)
        if d is not None:
            due.append(d)
    # night 11b trial merge (merged-tree review): the composer's nothing-due
    # line says "Next up: <job> at <slot>" and read a key nobody wrote. The
    # next slot is the earliest expected fire strictly after `now` across
    # every enabled job (a week of fires is enough for any registered cron).
    next_up = None
    try:
        horizon = now + _dt.timedelta(days=8)
        cands = []
        for job_id, spec in list(MAINTENANCE_JOBS.items()) + [
                (j, s) for j, s in OPTIONAL_JOBS.items()
                if _optin_enabled(overrides, j)]:
            if job_id in skipped_disabled:
                continue
            try:
                fires = expected_fires_multi(spec["nominal_cron"], now=horizon,
                                             count=64)
            except CronParseError:
                continue
            future = [f for f in fires if f > now]
            if future:
                cands.append((min(future), job_id))
        if cands:
            slot, job_id = min(cands)
            next_up = {"job_id": job_id, "slot": slot.isoformat()}
    except Exception:  # pragma: no cover - never crash a fire over a hint
        next_up = None
    # HEAL1 — the container refusal, applied AFTER due-ness so the plan still
    # says what is owed and only says where it cannot be paid. A refused job
    # is NOT marked served anywhere: it keeps its receipt-less state and is
    # due again the moment the same plan is asked for from a host that holds
    # the data.
    refused_container: list[str] = []
    refused_line = ""
    if mode == CONTAINER_MODE:
        write_class = apply_class_jobs()
        kept = []
        for d in due:
            if d["job_id"] in write_class:
                refused_container.append(d["job_id"])
            else:
                kept.append(d)
        due = kept
        if refused_container:
            refused_line = CONTAINER_REFUSAL_LINE
    return {
        "now": now.isoformat(),
        "fire_id": fire_id,
        "due": due,
        "skipped_disabled": skipped_disabled,
        "root_repair": root_repair,
        "min_gap": min_gap,
        "next_up": next_up,
        "mode": mode,
        "refused_container": refused_container,
        "refused_line": refused_line,
        # FIX ROUND 1, REVIEW M-3 — the machine half of the refusal, ON the
        # plan. It was two exported constants with no caller, which is a
        # sentence about an envelope nobody reads; a caller that already
        # reads the access layer's envelopes now reads these off the plan
        # exactly as it reads `reason` / `next` off a refusal there.
        "refused_reason": CONTAINER_REFUSAL_REASON if refused_container else "",
        "refused_next": CONTAINER_REFUSAL_NEXT if refused_container else "",
    }


def due_jobs(workspace_root, now: Optional[_dt.datetime] = None,
            *, machine: Optional[str] = None,
            fired_via: Optional[str] = None,
            mode: Optional[str] = None) -> list[dict]:
    """The jobs due at this fire, in execution order (see MAINTENANCE_JOBS —
    order is the contract, never parallelize). A fire with nothing due is a
    fast no-op: write the maintenance_receipt with empty lists and exit.
    `fired_via` — see `dispatch_plan` (MAINTGAP1 min-gap guard exemption);
    left out, this is a READ and claims no slot (cr1#772).
    `mode` — see `dispatch_plan` (HEAL1's container refusal).

    IT IS DELIBERATELY *NOT* ON `workspace_access.RUN_HELPER_ALLOWLIST`, and
    this sentence used to claim the opposite (REVIEW M-1's class, caught in
    the same pass). `catch_up_plan` is the listed name: both reach
    `dispatch_plan`, whose root-validation leg repairs and whose `scheduled`
    path stamps a fire-start marker, and only `catch_up_plan` refuses both
    branches by construction. On that list the caller is whatever a model
    pasted, so a helper that takes a gated write on an argument does not
    belong there."""
    return dispatch_plan(workspace_root, now=now, machine=machine,
                         fired_via=fired_via, mode=mode)["due"]


def _job_ids(jobs: Optional[Iterable]) -> list[str]:
    """Normalize a jobs argument (ids or due-dicts) to a clean id list."""
    out: list[str] = []
    for j in jobs or ():
        if isinstance(j, dict):
            jid = j.get("job_id")
        else:
            jid = j
        if isinstance(jid, str) and jid.strip():
            out.append(jid.strip())
    return out


def _collect_windows(explicit: Optional[dict], *job_lists) -> dict:
    """`{job_id: window}` for the run-level receipt (cr1#663): the windows
    carried on any due dict in `job_lists`, then `explicit` on top (an
    explicit entry wins). Only dict-shaped windows count; an id-only list
    contributes nothing."""
    out: dict = {}
    for jobs in job_lists:
        for j in jobs or ():
            if isinstance(j, dict) and isinstance(j.get("window"), dict):
                jid = j.get("job_id")
                if isinstance(jid, str) and jid.strip():
                    out.setdefault(jid.strip(), j["window"])
    for jid, win in (explicit or {}).items():
        if isinstance(jid, str) and jid.strip() and isinstance(win, dict):
            out[jid.strip()] = win
    return out


def _utc_iso(value: _dt.datetime) -> str:
    """An aware instant as UTC ISO with a `Z`, seconds precision."""
    return (value.astimezone(_dt.timezone.utc).replace(microsecond=0)
            .isoformat().replace("+00:00", "Z"))


def _clean_instant(value) -> Optional[str]:
    """A handed completion time as UTC ISO, or None when it does not parse.
    A naive value is machine-local, the convention of this module."""
    if isinstance(value, _dt.datetime):
        when = value
    elif isinstance(value, str) and value.strip():
        try:
            when = _dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if when.tzinfo is None:
        when = when.astimezone()
    return _utc_iso(when)


#: How far back before the fire's finish a job's own receipt may sit and
#: still name that job's completion on this fire (cr1#666). A fire runs its
#: jobs one at a time under `RUN_JOB_TIMEOUT_S` each, so a whole fire fits.
OWN_RECEIPT_LOOKBACK = _dt.timedelta(hours=4)


#: cr1#760. The words on a job's own receipt that say it did its run.
#: `degraded` is the chat leg's real read over narrower cover: its validator
#: answers ok and ran, and the receipt carries the coverage note.
COMPLETE_RECEIPT_STATUSES = frozenset({"complete", "degraded"})


#: cr1#1000, cr1#1001. The skip reasons that say the workspace declares no
#: connector the job reads, word for word as each writer says it: tasks-capture
#: and tasks-close (`tasks_leg`), connector-proposals (`connector_proposals`),
#: reconcile-chat (`chat_reconcile`) and inbound-mail
#: (`inbound_mail_leg.NO_MAIL_REASON`). Such a job did all it can do until a
#: connector is added, so its skip is complete, not owed: scored due it was
#: due on every fire forever, and filed failed it sat on the Hub as a standing
#: alarm. Exact words, not a pattern: a skip for any other reason (a dial
#: turned away, a reason joined to another) stays due.
#: `run_undeclared_skip_test.py` pins each writer's words to this set.
NOT_DECLARED_SKIP_REASONS = frozenset({
    "no tasks connector is declared for this workspace",
    "no documents, deals or contracts connector is declared for this workspace",
    "no chat backend is declared for this workspace",
    "no mail connector is declared for this workspace",
})
NOT_DECLARED_WHY = "not_declared"


def _skip_reason_of(row) -> Optional[str]:
    """The `skip_reason` on one `receipts.iter_receipts` row, or None."""
    raw = row.get("raw") if isinstance(row, dict) else None
    data = raw.get("data") if isinstance(raw, dict) else None
    reason = data.get("skip_reason") if isinstance(data, dict) else None
    return reason if isinstance(reason, str) else None


def _skipped_not_declared(status, skip_reason) -> bool:
    """A `skipped` receipt whose reason is that no such connector is declared
    (cr1#1000)."""
    return (status == SKIPPED_STATUS
            and isinstance(skip_reason, str)
            and skip_reason in NOT_DECLARED_SKIP_REASONS)


def _receipt_outcome(status, skip_reason=None) -> str:
    """`completed`, `due` or `failed`: what a job's own receipt says about its
    run (cr1#760). `skipped` is a run that had nothing it could read, so it is
    owed and not failing (the validators' own word: a mail-less workspace must
    not read as a failing one). A skip whose `skip_reason` says the workspace
    declares no such connector (cr1#1000) is complete: nothing is owed until a
    connector is added. `blocked`, and any word this module does not know, is
    a run that did not do its work. A row with no status at all
    (`value_receipt_generated`, older shapes) cannot say that, and counts."""
    if not status or (isinstance(status, str)
                      and status in COMPLETE_RECEIPT_STATUSES):
        return "completed"
    if _skipped_not_declared(status, skip_reason):
        return "completed"
    return "due" if status == SKIPPED_STATUS else "failed"


def _book_readable(workspace_root) -> bool:
    """Does every file of the book open? (cr1#760.) `receipts.iter_receipts`
    cannot say: its reader takes a locked or unreadable `events.jsonl` for an
    empty one, and an empty answer is what a book with no receipts gives too.
    A missing active file is not a readable book either."""
    try:
        import events_io

        # cr1#1061: a per-computer log is part of the book too.
        for path in {events_io.active_path(workspace_root),
                     *events_io.log_files(workspace_root)}:
            with open(path, "rb") as fh:
                fh.read(1)
    except Exception:  # noqa: BLE001 - whatever stopped it, nothing was read
        return False
    return True


def _fire_start_slot(workspace_root, *, now: _dt.datetime, finish_slot,
                     fired_via, skipped_min_gap) -> Optional[str]:
    """The slot a finished scheduled fire belongs to: the one it STARTED in,
    the marker's. `finish_slot` is the slot of the receipt's own instant, and
    a fire longer than the gap between two slots finishes in the next one:
    stamped with that, the next slot's real fire finds its own slot taken
    and is skipped (cr1#762's evening, by another road).

    The marker is this fire's only when it is recent enough for a whole fire
    to fit (`OWN_RECEIPT_LOOKBACK`) and no finished fire's receipt already
    names its slot, else it is an older fire's and `finish_slot` stands. A
    manual fire writes no marker, and a skipped fire's is another fire's."""
    if fired_via != "scheduled" or skipped_min_gap or not finish_slot:
        return finish_slot
    marker = _read_fire_marker(workspace_root, now=now,
                               stale_after=OWN_RECEIPT_LOOKBACK)
    if marker is None or marker["slot"].isoformat() >= finish_slot:
        return finish_slot
    served = _newest_fired_at_slot(workspace_root)
    if served is not None and served >= marker["slot"]:
        return finish_slot
    return marker["slot"].isoformat()


def _stands_behind_marker(workspace_root, fired_at_slot) -> bool:
    """A fire writing a skipped receipt: is it standing down behind another
    fire's marker for this very slot (cr1#772)? Measured here, at write time,
    from the marker, rather than claimed by a caller: only a fire that lost
    to another fire's id skips with a same-slot id marker on the file (a
    twin behind an earlier slot sees that slot's marker)."""
    try:
        marker = json.loads(_marker_path(workspace_root).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - no marker, no fire to stand behind
        return False
    return (isinstance(marker, dict) and bool(marker.get("fire_id"))
            and marker.get("fire_id_named") is True
            and bool(fired_at_slot) and marker.get("fired_at_slot") == fired_at_slot)


def _this_fire_start(workspace_root, since_iso, fired_via,
                     fired_at_slot) -> Optional[_dt.datetime]:
    """When THIS fire began, the window `score_door_job` reads, or None when
    it cannot be established (cr1#760).

    `since_iso` is a start the caller measured. Failing that, the start
    marker, but only a marker that is this fire's: only a scheduled fire
    writes one and nothing clears it, so a manual fire would otherwise read
    an earlier fire's, and a scheduled fire whose write was lost would too.
    The marker names its slot, and this receipt names the same slot or it is
    another fire's. Answers an aware instant. A start that will not convert
    is no window: a corrupt time must never stop the receipt landing."""
    try:
        if not since_iso:
            if fired_via != "scheduled" or not fired_at_slot:
                return None
            marker = json.loads(_marker_path(workspace_root).read_text(
                encoding="utf-8"))
            if (not isinstance(marker, dict)
                    or marker.get("fired_at_slot") != fired_at_slot):
                return None
        start = _score_since(workspace_root, since_iso)
        return start.astimezone() if start is not None else None
    except Exception:  # noqa: BLE001 - no marker or a bad time, no window
        return None


def _own_fire_receipts(workspace_root, job_ids, finished: str,
                       start: Optional[_dt.datetime] = None) -> Optional[dict]:
    """`{job_id: (status, UTC ISO, named, window, skip_reason)}`: each job's own newest
    receipt on THIS fire (cr1#666), for the callers that hand no per-job times
    (the scheduled prompt's step 4, the merged M3 line, the typed surfaces'
    receipt lines). `named` is `(firm, unconfirmed)`, the connectors that
    receipt says it did not read, and the ones it says nobody vouched for
    (cr1#743). `window` is the window that receipt says it read (cr1#746).

    `start` is the fire's start (`_this_fire_start`), and a receipt at or
    after it counts: the scorer's window, so a `maintenance_run` landing
    mid-fire hides nothing. With no start, a receipt counts when it is newer
    than the previous `maintenance_run` and inside `OWN_RECEIPT_LOOKBACK` of
    `finished`, so a quiet job's old receipt never stands in for this fire.
    A receipt found that way is evidence; not finding one proves nothing
    (`_settle_completed`).

    A book that cannot be read answers None, which says nothing either way
    (cr1#760). A readable book with no receipts answers {}."""
    ids = list(job_ids or [])
    if not ids:
        return {}
    if not _book_readable(workspace_root):
        return None
    try:
        from receipts import iter_receipts, normalize_task_id

        end = _dt.datetime.fromisoformat(finished.replace("Z", "+00:00"))
        wanted = {normalize_task_id(j): j for j in ids}
        prev = None
        newest: dict = {}
        for r in iter_receipts(workspace_root):
            at = r.get("dt")
            if at is None:
                continue
            if r.get("task_id") == MAINTENANCE_TASK_ID:
                if (r.get("type") == RECEIPT_EVENT_TYPE and not _stood_down(r)
                        and (prev is None or at > prev)):
                    prev = at
                continue
            job = wanted.get(r.get("task_id"))
            # `finished` has whole seconds, and a job can land in that second.
            if (job and at.replace(microsecond=0) <= end
                    and (job not in newest or at >= newest[job][1])):
                newest[job] = (r.get("status"), at, _named_unread(r),
                               _read_window(r), _skip_reason_of(r))
    except Exception:  # noqa: BLE001 - nothing is proved either way
        return None
    floor = end - OWN_RECEIPT_LOOKBACK
    if start is not None:
        floor = start
    elif prev is not None and prev > floor:
        floor = prev
    return {j: (status, _utc_iso(at), named, window, reason)
            for j, (status, at, named, window, reason) in newest.items()
            if at >= floor}


def _read_window(row: dict) -> Optional[dict]:
    """The window a job's own receipt says it read, or None."""
    from catchup import MAINTENANCE_WINDOW_FIELD

    raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    window = data.get(MAINTENANCE_WINDOW_FIELD)
    return window if isinstance(window, dict) else None


def _named_unread(row: dict) -> tuple:
    """`(firm, unconfirmed)` sets off a job's own receipt row: what it says it
    did not read, and the part of that nobody vouched for either way."""
    raw = row.get("raw") if isinstance(row.get("raw"), dict) else {}
    data = raw.get("data") if isinstance(raw.get("data"), dict) else {}

    def names(key) -> set:
        value = data.get(key)
        return {str(c) for c in value if c} if isinstance(value, list) else set()

    unsure = names("connectors_unconfirmed")
    return names("connectors_unreachable") - unsure, unsure


def _handed_completed_at(explicit: Optional[dict], completed) -> dict:
    """`{job_id: UTC ISO}`: the times the caller measured, a due dict's own
    first and `explicit` on top. One that does not parse is no time."""
    handed: dict = {}
    for j in completed or ():
        if isinstance(j, dict) and isinstance(j.get("job_id"), str):
            when = _clean_instant(j.get(COMPLETED_AT_FIELD))
            if when:
                handed.setdefault(j["job_id"].strip(), when)
    for jid, value in (explicit or {}).items():
        when = _clean_instant(value)
        if isinstance(jid, str) and jid.strip() and when:
            handed[jid.strip()] = when
    return handed


def _settle_completed(ids, own: Optional[dict], handed: dict, *,
                      window: bool) -> tuple:
    """`(kept, moved)` for the ids a caller listed completed (cr1#760).

    `moved` is `{job_id: why}`, the jobs that did not complete: the word on
    their own receipt, or `no_receipt`. A job's own receipt decides when it
    has one, on every fire: a word that says it did not run is positive
    evidence. With none, the answer needs `window`, the fire's own start: a
    job's absence means something only over a window that is this fire's,
    because any other floor can hide a real receipt. So with no window the job
    stays as handed. With one it stays only when it leaves no receipt on a
    quiet run by design, or when the caller measured its time (a caller
    holding the job's validator's answer, `run_catch_up`). `own` None is a
    book that could not be read: nothing is proved, and the list stands.

    Moving the job, not only leaving it unstamped, is what keeps it off the
    Hub: `cockpit_helpers._maintenance_history` gives a job in
    `jobs_completed` with no stamp the receipt's own time."""
    if own is None:
        return list(ids), {}
    kept: list = []
    moved: dict = {}
    for jid in ids:
        if jid in own:
            status = own[jid][0]
            if _receipt_outcome(status, own[jid][4]) == "completed":
                kept.append(jid)
            else:
                moved[jid] = str(status)
        elif not window or jid in QUIET_BY_DESIGN_JOBS or jid in handed:
            kept.append(jid)
        else:
            moved[jid] = "no_receipt"
    return kept, moved


def _collect_completed_at(handed: dict, own: Optional[dict], completed,
                          finished: str) -> dict:
    """`{job_id: UTC ISO}` for the jobs that completed (cr1#666): the time of
    the job's own receipt on this fire when that receipt says it ran, with a
    time the caller handed on top.

    A job with neither has no completion time (cr1#760), with one exception:
    a job in `QUIET_BY_DESIGN_JOBS` wrote nothing on purpose, so the fire's
    own finish instant is its time ("completed by then"). Without a stamp it
    would read as run only through the Hub's fallback for old receipts."""
    out: dict = {}
    for jid in completed:
        row = (own or {}).get(jid, ("", None, None, None, None))
        status, at = row[:2]
        when = handed.get(jid) or (
            at if _receipt_outcome(status, row[4]) == "completed" else None)
        if not when and jid in QUIET_BY_DESIGN_JOBS:
            when = finished
        if when:
            out[jid] = when
    return out


#: DOORS1 1.5 (record B2.9 / B2.7) — JOBS THAT DELIBERATELY LEAVE NO RECEIPT
#: ON A QUIET RUN.
#:
#: THE PHANTOM. The scoring rule every maintenance caller follows is "a job
#: counts as completed only when its OWN validator confirmed its OWN receipt;
#: an unreceipted job goes in `jobs_failed` and stays due." For most jobs that
#: is exactly right and is what makes the fire self-healing. For these two it
#: produces a lie: both write a receipt only on a run that CHANGED something,
#: on purpose (`question-expiry` because a day with no question old enough
#: should leave no trace; `binding-gauge` because a quiet receipt would
#: advance the very high-water mark whose standstill made the run quiet). So a
#: correct, complete, nothing-to-do run was scored FAILED — the attended test
#: watched `question-expiry` marked failed in SEVEN of nine scheduled runs
#: between 09-10 and 09-12, and the maintenance report carried those seven
#: phantom failures to the customer.
#:
#: THE FIX IS THE SCORER, NOT THE RECEIPT. Writing a quiet receipt would undo
#: the posture each job has a stated reason for — and for `binding-gauge` it
#: would actively corrupt the measurement. `job_counts_as_complete` below is
#: the one predicate; the registered prompt and `cleanup/SKILL.md` Step 0 both
#: route it instead of judging by receipt presence alone.
QUIET_RUN_JOBS = frozenset({"question-expiry", "binding-gauge",
                            "schedule-realign"})

#: HISTORY (until cr1#948, which emptied the set; see below):
#: T2 FIRE1 MUST 3 (FIX-7; the second computer's walk, 2026-09-26). The jobs
#: RULED skill-class on the merged fire: the fire may try them, but one that
#: does not finish there is left honestly DUE (in `jobs_due`, in neither
#: `jobs_completed` nor `jobs_failed`, D-6), never reported failed for not
#: running - the walk's meeting-capture fetched twelve meetings, was
#: abandoned, and the End of Day's close captures the same meetings. The
#: watchdog reads this set: a job here that the newest `maintenance_run`
#: left due is never "hasn't recorded any work"; it gets the existing
#: waiting sentence (`CONTAINER_REFUSAL_LINE`) once.
#:
#: cr1#948: EMPTY. Its one member, meeting-capture, was left due on the
#: merged fire "because the End of Day's close captures the same meetings";
#: a Hub seat has no End of Day close (#618), so nothing captured meetings
#: at all. Meeting capture now runs on the merged fire one page of its window
#: at a time (`catchup.paged_window`) and is scored like every door job. The
#: set and its readers stay, for a job ruled into it later.
MERGED_SKILL_CLASS_JOBS: frozenset = frozenset()


def job_counts_as_complete(job_id, *, receipt_validated: bool,
                           run_reported_nothing_due: bool = False) -> bool:
    """Did this job finish? THE scoring predicate for one maintenance job.

    `receipt_validated` is the job's own validator answering about its own
    receipt — unchanged, and still the only way an ordinary job passes.

    `run_reported_nothing_due` is the job's OWN RETURN saying it found nothing
    to do. It is a second measurement, not a second opinion: the caller has
    just run the job and holds its result, so this never infers "probably
    quiet" from an absent receipt. A job outside `QUIET_RUN_JOBS` is scored on
    its receipt whatever it reported, because for those an absent receipt IS
    the failure signal that keeps the fire self-healing.
    """
    if receipt_validated:
        return True
    return bool(run_reported_nothing_due) and str(job_id) in QUIET_RUN_JOBS


# ---------------------------------------------------------------------------
# HEAL1 — maintenance catches up from the surfaces people type
# (SPEC_MERGEFIX1 §4 HEAL1, amended by SPEC_NIGHTM2_LANES §4)
# ---------------------------------------------------------------------------
#
# WHY. On a merged seat a scheduled fire reaches a cloud container with no
# folder attached, so the one `maintenance` task that keeps a book healthy
# stops running and nothing on any customer surface says so. The surfaces the
# customer still types — `morning briefing`, `end of day`, `weekly recap` —
# are the only moments the workspace is reliably open. So they carry the
# upkeep: ask the dispatcher what is due, run it FIRST, receipt it ONCE, and
# say nothing about it.
#
# R-M1 (M's standing commitment ruling 2026-09-03, taken as the default
# 2026-09-19): RUN IT, do not ask. Every job's writes are already undoable by
# door, and a reversible action beats a question.
#
# R-M2: the Sunday family never runs from a weekday surface. A Monday brief
# that opens with a multi-minute cleanup pass is the wrong first surface of
# the day; `weekly recap` and `run maintenance` are the two doors it keeps.
#
# NOTHING HERE NARRATES. NUMBER1 3.9 / HEALTH1 took the plumbing's own
# condition off every customer surface, and a catch-up is the plumbing. What
# the catch-up's jobs DID to the reader's own rows still reaches them, through
# the CHANGED strip's machine-batch partition, credited by door with its undo
# — that is `surface_drivers.CHANGED_MACHINE_BATCH_CATEGORIES`, unchanged by
# this build and re-pinned on the new receipt shape.

#: The surfaces that may run due jobs, and WHICH family each may run.
#: `weekday` = everything except the Sunday family; `all` = the whole
#: registry. The two `all` doors are R-M2's two doors, and this dict is the
#: only place that rule is written down.
CATCH_UP_SURFACES: dict = {
    "morning-brief": "weekday",
    "end-of-day": "weekday",
    "friday-wrap": "all",
    "run-maintenance": "all",
}

#: Spellings a caller may hand in, mapped to the task ids above. The product's
#: own vocabulary for these surfaces is `schedule_config.DEFAULT_SCHEDULES`'s
#: task ids, and the receipt's `triggered_by` carries THOSE — one spelling on
#: the ledger, whatever the caller typed.
CATCH_UP_SURFACE_ALIASES: dict = {
    "morning-briefing": "morning-brief",
    "morning briefing": "morning-brief",
    "brief": "morning-brief",
    "end of day": "end-of-day",
    "eod": "end-of-day",
    "weekly-recap": "friday-wrap",
    "weekly recap": "friday-wrap",
    "wrap": "friday-wrap",
    "run maintenance": "run-maintenance",
    "maintenance": "run-maintenance",
    # FIX ROUND 1, REVIEW L-1 — THE READ SURFACES HAD NO SPACED SPELLINGS.
    # Every RUN surface above carries the words a person types; the two read
    # surfaces carried only their task ids, so `catch_up_surface("staff
    # meeting")` — the exact phrase the spec's fifth pass line types — came
    # back `None` and the caller was told the surface was unknown. Harmless
    # while every production caller passes a canonical id, and a wrong
    # answer to a question this module exposes, on the eve of a migration
    # that hands these helpers words a model typed.
    "staff meeting": "staff-meeting",
    "what's on my plate": "my-plate",
    "whats on my plate": "my-plate",
    "my plate": "my-plate",
}

#: RUNNOW1's door, and the one surface here that is a PERSON ASKING.
#:
#: `run maintenance` is in the dict above so R-M2's rule — which surfaces may
#: run the Sunday family — has exactly one home. But it is not a catch-up: it
#: is somebody typing the words, and MAINTGAP1 ruling 2 has always exempted
#: that from the gap guard for the reason a Run Now press exists at all. The
#: staleness gate is exempted with it, and for the same reason: a person who
#: asks for their upkeep to run gets a fire, not a sentence explaining that
#: the last slot was served. The three TYPED SURFACES are the opposite case —
#: nobody asked for the upkeep there, it rides in front of something else —
#: which is why both gates bind them.
CATCH_UP_ALWAYS_SURFACES = frozenset({"run-maintenance"})

#: HEAL1 behaviour 4 — the READ surfaces. They never run a job: they are the
#: two surfaces a reader opens to look at their own rows, and a multi-minute
#: pass in front of a glance is not an upkeep win. They print TRUTH1's line
#: when maintenance is more than one weekday stale and that is all they do.
CATCH_UP_READ_SURFACES = frozenset({"staff-meeting", "my-plate", "plate"})

#: `workspace_access`'s host-mode word for "this process is in the cloud
#: container and no workspace is on this host". Carried as a literal rather
#: than imported so this module never depends on the access layer at import
#: time (it runs in three environments, one of which has neither).
CONTAINER_MODE = "container"

#: The machine half of the container refusal — the access layer's own
#: vocabulary, so a caller that already reads envelopes reads this the same
#: way (gap analysis §0.25: refuse and name where the work belongs).
#:
#: FIX ROUND 1, REVIEW M-3: these two ride ON THE PLAN (`refused_reason` /
#: `refused_next`, beside `refused_line`) and are read from there. They were
#: exported constants with no caller and a pin that compared two literals,
#: which proved nothing about what any caller sees.
CONTAINER_REFUSAL_REASON = "no_workspace_on_this_host"
CONTAINER_REFUSAL_NEXT = "device_bash"

#: The customer half. One plain sentence, no product part named, no count —
#: it says the upkeep is waiting for the machine that holds the folder. It is
#: NOT printed on a brief, an end of day or a weekly recap (those surfaces
#: stay silent about plumbing, behaviour 2); it is what `run maintenance`
#: and the health check have to say when someone asks directly.
CONTAINER_REFUSAL_LINE = (
    "Some of that upkeep has to run on the computer that holds your files, "
    "so it is waiting for the next time this runs there.")

#: The four jobs SPEC_NIGHTM2 §4 names as the write class. The live set is
#: DERIVED (see `apply_class_jobs`) so a job added to the registry with an
#: apply leg is fenced the day it lands instead of the day someone remembers
#: this tuple; these four are the non-vacuity floor the suite pins against
#: that derivation, exactly the "pin against the producing constant" trap
#: inverted — the spec's names are carried as literals here.
CONTAINER_REFUSED_JOBS_NAMED = ("dedup-apply", "review-expiry",
                                "question-expiry", "calendar-close")

#: The registry's own marker for an APPLY leg: the job's `skill` string names
#: an `--apply` flag. It marks a job that changes the reader's own rows — not
#: a job that writes (nearly every job writes its own receipt; REVIEW M-1).
_APPLY_MARKER = "--apply"


def apply_class_jobs(jobs: Optional[dict] = None) -> frozenset:
    """The job ids WITH AN `--apply` LEG — derived from the registry's own
    `skill` strings, never a hand-kept list.

    FIX ROUND 1, REVIEW M-1 — THIS IS NOT "EVERY JOB THAT WRITES", AND THE
    NAME NOW SAYS SO. It was called `write_class_jobs` and its docstring
    claimed every writer was refused in the container. That was wider than
    the code by a long way: `cleanup`, `reconcile-sent`,
    `reconcile-chat`, `meeting-capture`, `weekly-insights`, `learning`,
    `deal-signals` and `schedule-realign` all write at minimum their own
    substrate receipt — `job_counts_as_complete` REQUIRES one — and every
    one of them is kept, not refused.

    What the derivation really picks out is the jobs whose own CLI leg
    carries an apply flag: the ones that change the reader's OWN rows
    (expire a question, close a calendar item, apply a dedup). Those are the
    ones it is worth refusing far from the data, because a refused one stays
    owed and nothing of the reader's is half-changed. A job that only
    receipts its own run is left planned: refusing it would stop the upkeep
    from recording that it happened, which is the failure this lane exists
    to end.

    THE DEEPER ANSWER IS A CLASS ON THE REGISTRY, not a string search —
    recorded as the seam it is (R-HEAL1-3 default: keep the derivation,
    rename it, correct the sentences).
    """
    registry = jobs if jobs is not None else dict(MAINTENANCE_JOBS)
    out = set()
    for job_id, spec in registry.items():
        skill = str((spec or {}).get("skill") or "")
        if _APPLY_MARKER in skill:
            out.add(job_id)
    return frozenset(out)


def _cron_is_sunday_only(cron) -> bool:
    """True when EVERY cron string in `cron` fires on Sunday and no other day.

    `cron` is a plain string or a tuple of them (CAPSLOT1). These are
    five-field crons (minute hour day-of-month month day-of-week), the shape
    `schedule_config`'s parser takes, so the day-of-week field is the FIFTH
    and `0` alone is Sunday. A `*` or any other day makes the job a weekday
    job for this purpose, which is the safe direction: the Sunday family is
    the set that gets HELD BACK, so a misread widens what a weekday brief
    runs rather than silently dropping work.
    """
    crons = cron if isinstance(cron, (tuple, list)) else [cron]
    saw = False
    for c in crons:
        fields = str(c or "").split()
        if len(fields) < 5:
            return False
        if fields[4].strip() != "0":
            return False
        saw = True
    return saw


#: The six jobs SPEC_MERGEFIX1 §4 names as the Sunday family. Same posture as
#: `CONTAINER_REFUSED_JOBS_NAMED`: the live set is derived from the registry's
#: own crons, and these names are the floor the suite holds that derivation to.
SUNDAY_FAMILY_NAMED = ("cleanup", "weekly-insights", "learning", "deal-signals",
                       "identity-reconcile", "lifecycle")


def sunday_family(jobs: Optional[dict] = None) -> frozenset:
    """The jobs whose own cadence is Sunday-only — R-M2's held-back family,
    derived from `MAINTENANCE_JOBS`' own `nominal_cron` values.

    Derived rather than listed so a seventh Sunday job is held back from a
    Monday brief the day it is registered. The suite pins that this set
    CONTAINS `SUNDAY_FAMILY_NAMED` and contains no weekday job, so the
    derivation can grow but cannot drift off the spec's six.
    """
    registry = jobs if jobs is not None else dict(MAINTENANCE_JOBS)
    return frozenset(job_id for job_id, spec in registry.items()
                     if _cron_is_sunday_only((spec or {}).get("nominal_cron")))


def catch_up_surface(surface) -> Optional[str]:
    """The canonical task id for a caller-supplied surface word, or None."""
    # A curly apostrophe is the same word (L-1: the phrases above are typed,
    # and every editor that autocorrects turns `what's` into `what’s`).
    key = str(surface or "").strip().lower().replace("’", "'")
    if not key:
        return None
    key = CATCH_UP_SURFACE_ALIASES.get(key, key)
    if key in CATCH_UP_SURFACES or key in CATCH_UP_READ_SURFACES:
        return key
    return None


def catch_up_family(surface) -> Optional[str]:
    """`weekday` | `all` for a surface that may run jobs; None otherwise."""
    return CATCH_UP_SURFACES.get(catch_up_surface(surface) or "")


def _newest_maintenance_receipt_dt(workspace_root) -> Optional[_dt.datetime]:
    """The newest `maintenance_run` receipt's own instant, machine-local
    naive — ANY `fired_via`, deliberately.

    `_newest_fired_at_slot` skips manual receipts because a Run Now press
    must never become the predecessor a SCHEDULED fire's gap is measured
    against. This reader answers a different question: "when did this book
    last get its upkeep, by any route". A catch-up twenty minutes ago did
    the work whoever typed it was owed, so it counts here, and the second
    surface of the morning finds nothing to do.

    Best-effort like every other read in this module: an unreadable
    substrate returns None, which reads as "never" and lets the catch-up
    run. A redundant pass is the safe direction; a silently skipped one is
    the failure this lane exists to end.
    """
    try:
        from receipts import iter_receipts

        rows = iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID])
    except Exception:  # noqa: BLE001
        return None
    newest = None
    for r in rows or []:
        if r.get("type") != RECEIPT_EVENT_TYPE or _stood_down(r):
            continue
        dt = r.get("dt")
        if dt is None:
            continue
        if newest is None or dt > newest:
            newest = dt
    return _to_local_naive(newest) if newest is not None else None


def _weekdays_between(earlier: Optional[_dt.datetime],
                      later: _dt.datetime) -> Optional[int]:
    """Whole weekdays (Mon–Fri) strictly between two dates, or None when
    `earlier` is None. Saturday and Sunday are not days the upkeep was
    expected, so a Friday receipt read on Monday is ONE weekday old."""
    if earlier is None:
        return None
    a, b = earlier.date(), later.date()
    if b <= a:
        return 0
    n = 0
    cur = a + _dt.timedelta(days=1)
    while cur <= b:
        if cur.weekday() < 5:
            n += 1
        cur += _dt.timedelta(days=1)
    return n


def maintenance_failing_jobs(workspace_root) -> list:
    """The jobs whose newest word on the book is `failed`, READ ONLY (cr1#760).

    `[{job_id, fires, since, last_failed}]` in run order: `fires` is how many
    `maintenance_run` receipts filed the job in `jobs_failed` since it last
    completed, `since` and `last_failed` the first and newest of them (UTC
    ISO).

    `connectors_unread` (cr1#743) rides a row when the job keeps completing
    with a connector unread: `[{category, fires, since, last_unread}]`, the
    connector's own run of fires, ended by a fire that completed the job with
    it read. A `degraded` run scores as completed, so without this a connector
    that died behind one that still answers would never show. It is data and
    scores nothing: a job with only this has `fires` 0 and `since` and
    `last_failed` None, so a reader asking what is FAILING reads `fires`.

    A fire that left the job out says nothing about it: a daily job is due at
    one fire of the day, so the fires between do not end its run of failures.
    A fire that completed it, or that lists it switched off, does. An
    unreadable book answers [], a malformed list counts as empty, and it
    never raises. Only jobs still in the registry are named.

    Its own read on purpose, for the Hub to call: `maintenance_staleness`
    says whether a fire served the slot, and a fire serves it whatever its
    jobs did, but `catch_up_plan` carries that dict and its answer is pinned.
    """
    def ids(value) -> set:
        return set(_job_ids(value)) if isinstance(value, (list, tuple)) else set()

    try:
        from receipts import iter_receipts

        rows = iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID])
    except Exception:  # noqa: BLE001
        return []
    failing: dict = {}
    settled: set = set()
    gaps: dict = {}  # {job: {category: its row}}
    alive: dict = {}  # {job: categories whose run of fires has not ended}
    for r in reversed(rows or []):  # newest fire first
        if r.get("type") != RECEIPT_EVENT_TYPE or r.get("dt") is None:
            continue
        raw = r.get("raw") if isinstance(r.get("raw"), dict) else {}
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        try:
            at = _utc_iso(r["dt"])
        except (OverflowError, ValueError, OSError):  # a date past the calendar
            continue
        failed_here = ids(data.get("jobs_failed"))
        for job in failed_here - settled:
            row = failing.setdefault(job, {"job_id": job, "fires": 0,
                                           "since": at, "last_failed": at})
            row["fires"] += 1
            row["since"] = at
        done_here = ids(data.get("jobs_completed")) - failed_here
        settled |= (done_here | ids(data.get("skipped_disabled"))) - failed_here
        left = _left_unread_map(data)
        for job in ids(data.get("skipped_disabled")):
            alive[job] = set()
        for job in done_here:
            here = left.get(job, set())
            alive[job] = alive.get(job, here) & here
            for category in alive[job]:
                row = gaps.setdefault(job, {}).setdefault(
                    category, {"category": category, "fires": 0, "since": at,
                               "last_unread": at})
                row["fires"] += 1
                row["since"] = at
    out = []
    for job in MAINTENANCE_JOBS:
        row = failing.get(job)
        if job in gaps:
            row = dict(row or {"job_id": job, "fires": 0, "since": None,
                               "last_failed": None},
                       connectors_unread=[gaps[job][c] for c in sorted(gaps[job])])
        if row:
            out.append(row)
    return out


def _left_unread_map(data: dict) -> dict:
    """`{job_id: {category, ...}}` off a run's `connectors_left_unread`, with
    anything malformed read as nothing."""
    left = data.get("connectors_left_unread")
    out: dict = {}
    for job, cats in (left.items() if isinstance(left, dict) else ()):
        if isinstance(job, str) and isinstance(cats, list):
            named = {c for c in cats if isinstance(c, str) and c.strip()}
            if named:
                out[job] = named
    return out


def maintenance_staleness(workspace_root,
                          now: Optional[_dt.datetime] = None) -> dict:
    """Has this book's maintenance fallen behind? READ/COMPUTE ONLY.

    Returns `{"stale": bool, "slot": iso|None, "last_receipt": iso|None,
    "weekdays_stale": int|None, "hours_behind": float|None,
    "grace_minutes": int, "reason": str}`.

    THE RULE, and the reading it takes (recorded because the spec's sentence
    admits two). SPEC_MERGEFIX1 §4 says the surface catches up when "the
    newest `maintenance_run` receipt is older than the most recent nominal
    maintenance slot + `_FIRE_GRACE`". Read literally — receipt < slot +
    grace — every book on earth is stale ninety minutes after every slot,
    including one whose fire landed on time, and the spec's own pass line
    ("a copy whose newest `maintenance_run` is 30 minutes old: NO catch-up")
    would fail. The reading taken here is the one that makes both sentences
    true at once and is what `_FIRE_GRACE` means everywhere else in the
    product (dispatch jitter + long fires, `task_watchdog:207`): the receipt
    is stale when it is older than the most recent nominal slot BY MORE THAN
    the grace. A slot served late still served it; a slot never served at
    all falls behind by the whole interval.

    No slot (an unparseable or absent maintenance cron) is never stale — a
    book with no cadence has nothing to be behind.
    """
    now = _coerce_now(now)
    slot = None
    try:
        task_cron = DEFAULT_SCHEDULES[MAINTENANCE_TASK_ID]["cron"]
        slots = expected_fires(task_cron, now=now, count=1)
        slot = slots[0] if slots else None
    except (KeyError, CronParseError):
        slot = None
    last = _newest_maintenance_receipt_dt(workspace_root)
    weekdays = _weekdays_between(last, now)
    # cr1#666: how long ago the newest receipt landed, in hours (two
    # decimals, never negative), None with no receipt. The Hub's Go runs
    # Maintenance on every press (cr1#682); the slot rule below is the one
    # the typed surfaces use and is unchanged.
    hours_behind = (round(max(0.0, (now - last).total_seconds()) / 3600.0, 2)
                    if last is not None else None)
    if slot is None:
        return {"stale": False, "slot": None,
                "last_receipt": last.isoformat() if last else None,
                "weekdays_stale": weekdays,
                "hours_behind": hours_behind,
                "grace_minutes": int(_FIRE_GRACE.total_seconds() // 60),
                "reason": "no nominal maintenance slot on this book"}
    if last is None:
        return {"stale": True, "slot": slot.isoformat(), "last_receipt": None,
                "weekdays_stale": None,
                "hours_behind": None,
                "grace_minutes": int(_FIRE_GRACE.total_seconds() // 60),
                "reason": "no maintenance run recorded yet"}
    behind = slot - last
    stale = behind > _FIRE_GRACE
    return {
        "stale": bool(stale),
        "slot": slot.isoformat(),
        "last_receipt": last.isoformat(),
        "weekdays_stale": weekdays,
        "hours_behind": hours_behind,
        "grace_minutes": int(_FIRE_GRACE.total_seconds() // 60),
        "reason": ("the most recent upkeep slot went unserved"
                   if stale else "the most recent upkeep slot was served"),
    }


# ---------------------------------------------------------------------------
# The rendered LEG (FIX3 F3-6, ruling R-RW-5)
# ---------------------------------------------------------------------------
#: For every job that HAS a command line, the command line — as argv parts,
#: with `{root}` where the workspace goes. The registry's `skill` field is
#: prose written for a reader; this is the string a fire pastes. They are kept
#: apart on purpose: the 2026-09-21 re-walk ran four upkeep jobs inside a
#: hand-typed brief and all four stamped themselves `scheduled`, because the
#: surface's instruction was "execute each job's skill end to end" and a skill
#: has no place to put a flag.
#:
#: A job with no row here is a SKILL, not a script. Its `leg` comes back empty
#: and the `env` below is what carries the answer instead — which is why the
#: environment exists at all rather than every caller being asked to thread a
#: flag it may have nowhere to put.
JOB_LEGS: dict = {
    "review-expiry": ("python3 shared/scripts/commitment_backlog_sweep.py "
                      "review-expiry --workspace {root} --apply"),
    # cr1#164 - pure Python, no connector: a script job like the rest.
    "chat-pointer-sweep": ("python3 shared/scripts/chat_pointer_sweep.py "
                           "--workspace {root} --apply"),
    "question-expiry": ("python3 shared/scripts/question_ttl.py "
                        "--workspace {root} --apply"),
    "calendar-close": ("python3 shared/scripts/calendar_close.py "
                       "--workspace {root} --apply"),
    "exit-doors": ("python3 shared/scripts/exit_doors.py "
                   "--workspace {root} --apply"),
    "binding-gauge": ("python3 shared/scripts/binding_gauge.py "
                      "{root} --job --apply"),
    "daily-measure": ("python3 shared/scripts/flow_measure.py "
                      "{root} --apply"),
    "dedup-apply": ("python3 shared/scripts/commitment_dedup.py "
                    "--workspace {root} --apply"),
    "learning": ("python3 shared/scripts/learning_pass.py "
                 "--workspace {root} --apply"),
    "identity-reconcile": ("python3 shared/scripts/identity_reconcile.py "
                           "--workspace {root} --apply"),
    # MAINTJOBS1 MUST 3 - pure Python, no connector: a script job, so the
    # merged fire runs it through `run_job` like the rest of this map.
    "deal-signals": ("python3 shared/scripts/deal_signal_detector.py "
                     "--workspace {root} --apply"),
    "lifecycle": ("python3 shared/scripts/lifecycle_pass.py "
                  "--workspace {root} --apply"),
    # cr1#665: the daily siblings. No `--since` here: the script reads the
    # one maintenance window itself, at the moment it runs and before its
    # own receipt lands, the same answer the plan's `window` gives.
    "people-update": ("python3 shared/scripts/identity_reconcile.py "
                      "--workspace {root} --apply --daily"),
    "project-update": ("python3 shared/scripts/lifecycle_pass.py "
                       "--workspace {root} --apply --daily"),
    # cr1#1018: pure Python, no connector.
    "number-ledgers": ("python3 shared/scripts/ledgers.py "
                       "{root} rebuild --apply"),
    # cr1#1073: pure Python, no connector.
    "decision-list": ("python3 shared/scripts/decision_list.py "
                      "{root} rebuild --apply"),
    # cr1#1012: pure Python, no connector.
    "open-list": ("python3 shared/scripts/open_list.py "
                  "{root} rebuild --apply"),
}


def job_leg(job_id: str, workspace_root, surface: str, fired_via: str = "manual"):
    """`(leg, env)` for ONE job run by a typed surface.

    `leg` is the whole command, ending in the two flags that make the receipt
    say what actually happened; `env` is the same two answers as variables, for
    a job whose runner is a skill rather than a script and for any composer the
    leg reaches in a process of its own.
    """
    if surface is None:
        # MAINTJOBS1 MUST 1 - a SCHEDULED fire's plan (`catch_up_plan` with
        # the scheduled word) is asked by nobody: its legs end
        # `--fired-via scheduled` and carry no `--triggered-by`, exactly the
        # flags the legacy prompt's own CLI call has always passed.
        env = {"CR_FIRED_VIA": fired_via}
        template = JOB_LEGS.get(job_id)
        if not template:
            return "", env
        return (template.format(root=_quoted(workspace_root))
                + " --fired-via " + fired_via), env
    env = {"CR_FIRED_VIA": fired_via, "CR_TRIGGERED_BY": surface}
    template = JOB_LEGS.get(job_id)
    if not template:
        return "", env
    leg = template.format(root=_quoted(workspace_root))
    return (leg + " --fired-via " + fired_via
            + " --triggered-by " + surface), env


#: How long ONE job's own run may take through the write door before the
#: door reports it as a failure. Generous: the longest leg (the learning pass)
#: reads the whole book.
RUN_JOB_TIMEOUT_S = 600


def run_job(workspace_root, job_id: str, *, fired_via: Optional[str] = None,
            triggered_by: Optional[str] = None) -> dict:
    """Run ONE script-class maintenance job — the write door's single entry
    for the whole registry (ORCH2, Night M3 §4 "the scheduled chains").

    WHY ONE ENTRY. On the Require-this-computer shape the maintenance fire
    cannot run a job's CLI in its own shell: the files are on the customer's
    machine. So the job runs through `plan run_writer`, and the writer list
    names THIS function rather than one entry per script — the registry
    (`JOB_LEGS`) is the list, so a new job needs a row there and nothing on
    the door.

    WHAT IT RUNS is exactly the job's own leg: the command `job_leg` renders,
    as an argument list (never through a shell), from the plugin root this
    module ships in. The two answers that make the job's own receipt honest
    come from the environment the door sets — `CR_FIRED_VIA` (the bootloader
    exports `scheduled`; `plan` forwards it) and `CR_TRIGGERED_BY` when a typed
    surface caused the run — unless the caller names them. A scheduled fire
    therefore records `scheduled`, and a job run with nothing forwarded passes
    no flag at all, which is what the legacy CLI path has always done.

    A job with no leg is a SKILL, not a script: it is refused here by name
    (`not_a_script_job`) and runs through its own skill instead. Never raises
    for a job's own failure — the return says what happened.
    """
    import subprocess

    template = JOB_LEGS.get(str(job_id or ""))
    if not template:
        return {"job_id": job_id, "ran": False, "reason": "not_a_script_job"}
    via = (fired_via or os.environ.get("CR_FIRED_VIA") or "").strip() or None
    trig = (triggered_by or os.environ.get("CR_TRIGGERED_BY") or "").strip() or None
    argv = []
    for part in template.split():
        argv.append(str(workspace_root) if part == "{root}" else part)
    if argv and argv[0] == "python3":
        argv[0] = sys.executable
    if via:
        argv += ["--fired-via", via]
    if trig:
        argv += ["--triggered-by", trig]
    plugin_root = Path(__file__).resolve().parent.parent.parent
    try:
        # cr1#1413: the job inherits PYTHONIOENCODING=utf-8 from a door's
        # writer child, so it is read in UTF-8 too, never the code page.
        job_env = dict(os.environ)
        job_env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.run(argv, cwd=str(plugin_root), capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=RUN_JOB_TIMEOUT_S, env=job_env)
    except subprocess.TimeoutExpired:
        return {"job_id": job_id, "ran": False, "reason": "timeout",
                "timeout_s": RUN_JOB_TIMEOUT_S}
    output = None
    for line in reversed((proc.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                output = json.loads(line)
            except ValueError:
                output = None
            break
    return {"job_id": job_id, "ran": True, "returncode": proc.returncode,
            "fired_via": via, "triggered_by": trig, "output": output,
            "stdout_tail": (proc.stdout or "")[-1500:],
            "stderr_tail": (proc.stderr or "")[-1500:]}


#: The rendered command head every merged-branch step below starts with — the
#: form `workspace_access.py plan <verb>` prints, with `$RT` the installed
#: runtime `discover` answered. Spelled once so the three steps cannot drift.
_PLAN_HEAD = 'python3 "$RT/shared/scripts/workspace_access.py"'

#: cr1#663: the M3 placeholder the fire fills with each M1 job entry's
#: `window`, keyed by job id, so the run-level receipt names every window.
#: One spelling, so a driver that fills the M3 line can name it.
M3_WINDOWS_PLACEHOLDER = "<each M1 job entry's window, keyed by its job_id>"

#: The canonical v6 Access preamble's home and its sentinels. The maintenance
#: prompt is registered standalone — not through the bootloader — so nothing
#: else resolves the plugin root, the environment or the device hand-off for
#: it (review F-4, ORCH2 fix pass 1). The block is READ from its one source at
#: compose time, never retyped here, so it cannot drift from the 66 carriers
#: `propagate_access_preamble.py` keeps byte-identical.
_ACCESS_DOC = Path(__file__).resolve().parent.parent / "WORKSPACE_ACCESS.md"
_PREAMBLE_BEGIN = "# >>> CR ACCESS PREAMBLE v6"
_PREAMBLE_END = "# <<< CR ACCESS PREAMBLE v6 <<<"

#: The one sentence that says WHERE every access-layer line is rendered on the
#: merged shapes (IDENT1 I-11's rule, for this prompt): in this session, where
#: the account lives, and only the printed line crosses to the device.
def _merged_render_rule(pair: str = "",
                        run_vars: str = "CR_FIRED_VIA=scheduled") -> str:
    """`MERGED_RENDER_RULE` with the registering seat's writer pair in front
    of `python3` on its render form (MF-26); an empty `pair` is the constant,
    byte for byte. `run_vars` is the run mode the render form carries: the
    scheduled fire's by default, a typed run's (`TYPED_RUN_VARS`, cr1#929)
    on the typed branch."""
    return (
    "WHERE EACH LINE IS RENDERED. On a merged seat resolve with "
    "`workspace_access.py discover` exactly as the preamble's rule 1 says "
    "(its block through `mcp__remote-devices__device_bash` when that tool is "
    "in this run; in this shell when the folder is mounted here), and keep "
    "WS and RT from its answer. Every access-layer line below is RENDERED IN "
    "THIS SESSION - `cd \"$PLUGIN_ROOT\" && " + run_vars + " "
    + pair + "python3 "
    "shared/scripts/workspace_access.py plan <verb> --json '...'` - and the "
    "ONE line it prints runs in this shell when the folder is mounted here, "
    "or is pasted into `mcp__remote-devices__device_bash` unchanged when the "
    "folder is on the customer's computer. Never run `plan` on the device: "
    "the account this task runs under lives in this session, so a line "
    "rendered on the device carries no writer identity and every write it "
    "names is refused.\n"
    )


MERGED_RENDER_RULE = _merged_render_rule()


def _pair_vars() -> str:
    """MF-26 (merge-fix 2; the merge-fix reader's R-1 HIGH). The two variables
    the REGISTERING seat's writer pair rides on, in front of `python3` on
    every M-branch line - variables on the line, never an `export` (an export
    has the same survival problem as the folder export it replaces). They are
    placeholders here; `writer_identity.bake_pair` substitutes and
    shape-checks them, the same function the chats' bootloaders are baked by.
    """
    from writer_identity import (WRITER_DERIVATION_PLACEHOLDER,
                                 WRITER_ID_PLACEHOLDER)
    return (f"CR_WRITER_ID={WRITER_ID_PLACEHOLDER} "
            f"CR_WRITER_DERIVATION={WRITER_DERIVATION_PLACEHOLDER} ")


#: The one sentence a baked prompt adds after the render rule (MF-26): the
#: values are the task's identity, handed in at registration, and they stay on
#: every line.
BAKED_PAIR_RULE = (
    "The CR_WRITER_ID and CR_WRITER_DERIVATION values on these lines were "
    "baked in when this task was registered: they are who this task writes "
    "as, so keep them in front of python3 on every line exactly as written.\n"
)


def access_preamble_block() -> str:
    """The canonical v6 Access preamble, sentinel to sentinel, read from
    `shared/WORKSPACE_ACCESS.md`. Raises ValueError when the source is
    missing or its sentinels are not a single pair — a registration must
    never compose a maintenance prompt with no way to reach the files."""
    try:
        text = _ACCESS_DOC.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"the Access preamble source is unreadable: {exc}")
    if text.count(_PREAMBLE_BEGIN) != 1 or text.count(_PREAMBLE_END) != 1:
        raise ValueError("the Access preamble source does not carry exactly "
                         "one pair of v6 sentinels")
    start = text.index(_PREAMBLE_BEGIN)
    end = text.index(_PREAMBLE_END) + len(_PREAMBLE_END)
    return text[start:end]


#: MAINTJOBS1 MUST 4 (ruling R-RW3-4) - the maintenance fire's ONE permitted
#: final message. A fire's final response is what the phone shows for the
#: task; the 2026-09-23 fire closed its silent contract with a paragraph
#: naming `staleness.stale`, the dispatcher and the receipt it wrote. The
#: contract is now: the last message is EMPTY; when the app requires one, it
#: is exactly this and nothing else - no variable, file, count or mechanism.
#: Validated by `chat_output_validator` with the fire families on (pinned);
#: the run-log audit's silent-fire check reads this same constant.
SILENT_CLOSE_LINE = "Done."


def final_response_rule() -> str:
    """The one FINAL RESPONSE sentence both branches of the maintenance prompt
    end with (MUST 4), composed from `SILENT_CLOSE_LINE`.

    T2 FIRE1 MUST 1 (R-WALK-4): `Done.` closes ONLY a run that reached its
    workspace. On the second computer (2026-09-26) two fires found no folder,
    asked for none, and closed `Done.` - SUCCEEDED on the app, nothing on the
    book. So the rule names the condition, and F0's stop sentence is the
    close of a run that reached nothing (`fire_close_line` is the same rule
    in code)."""
    return (
        "FINAL RESPONSE. The last message of this run is empty; if the app "
        "requires a message, it is exactly `" + SILENT_CLOSE_LINE + "` and "
        "nothing else - never a sentence that names a field, a file, a "
        "count, a step, a tool or what ran, and never a summary of this "
        "run. `" + SILENT_CLOSE_LINE + "` closes only a run that reached "
        "its workspace (an access-layer line answered `ok: true`, or the "
        "files were on this filesystem); a run that reached no workspace "
        "ends on F0's sentence, never on `" + SILENT_CLOSE_LINE + "`.\n")


# ---------------------------------------------------------------------------
# T2 FIRE1 MUST 1 (FIX-1, F-OFF-5/6, ruling R-WALK-4) - reach the folder
# first, and never close a run that reached nothing with `Done.`
# ---------------------------------------------------------------------------
#
# THE WALK. A task the product registers on a merged seat starts WITHOUT the
# app's per-task folder permission. The visible chats' bootloaders carry a
# Step 0 that asks for the folder (`get_device_info`, then ONE
# `device_request_folder_access`); the maintenance body, registered
# standalone, carried none. Its fire hit "No folders are connected", never
# asked, and closed `Done.` - twice, SUCCEEDED on the app, nothing on the
# book. Ruling R-WALK-4: request once, and when there is still no workspace
# stop with the ONE Trusted-folders sentence; `Done.` never closes a run
# that reached no workspace.

#: The reason the folder request names - the chat's own display name, the
#: bootloaders' form ("Command Room's <CHAT_DISPLAY_NAME> needs its workspace
#: folder"); a customer reads it on the Allow card.
FOLDER_REQUEST_REASON = "Command Room's Maintenance needs its workspace folder"

#: The two refusal reasons that mean "this run cannot see the folder" - the
#: access layer's own spellings (`workspace_access.R_NOT_ATTACHED` /
#: `R_NO_WORKSPACE`), pinned equal by the lane suite.
NO_FOLDER_REASONS = ("folder_not_attached", "no_workspace_on_this_host")

_UNSAFE_PATH_CHARS = ('"', "'", "`", "$", "\n", "\r", "\x00")
_ABSOLUTE_PATH_RE = re.compile(r"^(?:/|[A-Za-z]:[\\/])")


def no_workspace_line() -> str:
    """The ONE sentence a maintenance fire that reached no workspace stops
    with: `schedule_config.TRUSTED_FOLDERS_PARAGRAPH`, read from its one
    home and never retyped (R-WALK-4)."""
    from schedule_config import TRUSTED_FOLDERS_PARAGRAPH

    return TRUSTED_FOLDERS_PARAGRAPH


def workspace_reached(envelopes) -> bool:
    """Did this run reach its workspace? True when ANY access-layer envelope
    it received answered `ok: true` with the folder attached - the one fact
    `Done.` is allowed to stand on. A refusal, a missing envelope, or no
    access-layer line at all is False."""
    for env in envelopes or ():
        if (isinstance(env, dict) and env.get("ok") is True
                and env.get("folder_attached") is True):
            return True
    return False


def fire_close_line(envelopes, reenabled=None) -> str:
    """The maintenance fire's final message, decided from what it received.

    No workspace reached -> `no_workspace_line()` (never `Done.`). Reached
    -> `SILENT_CLOSE_LINE`, unless the fire switched its own chat back on
    (MUST 4), when it is that ONE line instead."""
    if not workspace_reached(envelopes):
        return no_workspace_line()
    said = reenabled_line(reenabled) if reenabled else ""
    return said or SILENT_CLOSE_LINE


# ---------------------------------------------------------------------------
# T2 FIRE1 MUST 4 (ruling R-WALK-1) - a fire that finds its own chat switched
# off by the app after a missed slot switches it back on, and SAYS so
# ---------------------------------------------------------------------------
#
# THE WALK (laptop, 2026-09-25): the Claude app switched Maintenance and the
# Morning Brief OFF after one morning with the computer closed; nothing in the
# product said so. R-WALK-1: a fire MAY re-enable its own chat, and it says so
# in ONE plain line - never silent, never twice. A chat the CUSTOMER paused
# (`schedule_config` carries `enabled: false` for it) is never switched on.

#
# CHATSON1 (hotfix, 2026-10-06, chaletteholdings/cr1#98): the same walk showed the
# Morning Brief off too, and this path only ever looked at the fire's own
# chat - every other registered chat stayed off until somebody noticed. The
# fire now checks EVERY chat on the live roster (`chats_state`), under the
# same guards: the scheduler's listing must show the trigger off, a chat the
# customer paused is never touched, a retired or superseded id is never
# touched, and it is still said in ONE line - naming every chat it switched on.

#: The one line, with the chat's display name in the one slot. It names the
#: chat and nothing about tools or ids; validated with the fire families on.
REENABLED_LINE_FORM = ("Your {chat} chat had been switched off by the Claude "
                       "app after a missed run; it is back on now.")

#: CHATSON1 - the same line for several chats at once, their display names
#: joined ("Morning Brief, Inbox and Maintenance") in the one slot.
REENABLED_LINES_FORM = ("Your {chats} chats had been switched off by the "
                        "Claude app after a missed run; they are back on now.")


def _join_names(names) -> str:
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def reenabled_line(task_ids) -> str:
    """The ONE line for the chats this fire switched back on, or "".

    `task_ids` is one chat id (a string) or an iterable of the ids it switched
    on; the line is rendered ONCE, naming each distinct chat once in the
    order handed in, however many times an id was handed in (R-WALK-1: once,
    never twice). An id with no display name is left out of the line."""
    if isinstance(task_ids, str):
        ids = [task_ids]
    else:
        ids = [t for t in (task_ids or ()) if isinstance(t, str) and t]
    if not ids:
        return ""
    from schedule_config import DISPLAY_NAMES

    names = []
    for task_id in ids:
        chat = DISPLAY_NAMES.get(task_id)
        if chat and chat not in names:
            names.append(chat)
    if not names:
        return ""
    if len(names) == 1:
        return REENABLED_LINE_FORM.format(chat=names[0])
    return REENABLED_LINES_FORM.format(chats=_join_names(names))


#: T3 FIRE3 MUST 1 - the re-enable's ONE receipt: its writer (on the write
#: door) and its reason (in `schedule_config.CONFIG_CHANGE_REASONS`).
REENABLE_WRITER = "schedule_config:log_schedule_config_change"
REENABLE_REASON = "reenabled_after_missed_run"


def own_chat_state(workspace_root, task_id: str = "maintenance",
                   listed=None) -> dict:
    """What this fire needs to switch its OWN chat back on - READ ONLY.

    `{task_id, trigger_id, paused_by_customer, reenable, check_listing}`:
    `trigger_id` from the stored trigger map
    (`schedule_backend.read_trigger_map`); a chat the customer paused
    (`schedule_config` says `enabled: false`) or one with no stored trigger
    has `reenable: None` and `check_listing: False`.

    T2B FIRE3B MUST 1 (F-T2-13): `reenable` is never offered on the stored
    trigger alone. The walk's 12:45 plan carried the switch-on call and the
    "it is back on now" line while the chat was ON and firing; one fire that
    obeyed it would have told the customer a false thing. So:
      * `listed` omitted (the plan's own answer): `reenable: None` and
        `check_listing: True` when there is a trigger to look for - the fire
        lists the scheduler's chats once and asks again with `listed`;
      * `listed` given (the scheduler's raw rows, `id` / `trigger_id` and
        `enabled`): `reenable` is the call, the receipt it then owes through
        the write door and the one line, ONLY when `needs_reenable` finds
        THIS chat's trigger reading `enabled: False`; else None."""
    out = {"task_id": task_id, "trigger_id": None,
           "paused_by_customer": False, "reenable": None,
           "check_listing": False}
    try:
        from schedule_backend import CLOUD_TOOL_MAP, read_trigger_map
        from schedule_config import load_schedule_config
    except Exception:  # noqa: BLE001 - an older tree: nothing to offer
        return out
    try:
        row = read_trigger_map(workspace_root).get(task_id) or {}
    except Exception:  # noqa: BLE001
        row = {}
    trigger_id = row.get("trigger_id") if isinstance(row, dict) else None
    out["trigger_id"] = str(trigger_id) if trigger_id else None
    try:
        config = load_schedule_config(
            Path(workspace_root) / "_hq" / "data" / "entities.json")
        paused = (config.get(task_id) or {}).get("enabled") is False
    except Exception:  # noqa: BLE001
        paused = False
    out["paused_by_customer"] = bool(paused)
    if not out["trigger_id"] or paused:
        return out
    # T3 FIRE3 MUST 1 (D-T2-3, D-T3-3): an ENABLE is a config change, and the
    # lateness ledger reads `schedule_config_changed` only (SCHED1), so the
    # one receipt is that row through its one writer, with its own reason;
    # the `schedule_refreshed` row (stamped `origin: bridge`) is dropped here.
    # T2B FIRE3B MUST 1 gates WHEN it is offered (the `listed` check below);
    # Train 3 decides WHAT it owes (this one row).
    offer = {
        "call": {"tool": CLOUD_TOOL_MAP["update"],
                 "args": {"trigger_id": out["trigger_id"], "enabled": True}},
        "receipts": [{"name": REENABLE_WRITER,
                      "args": {"changes": [{"task_id": task_id, "cron": None,
                                            "enabled": True}],
                               "source_skill": "maintenance",
                               "extra_data": {"reason": REENABLE_REASON}}}],
        "line": reenabled_line(task_id),
    }
    if listed is None:
        out["check_listing"] = True
        return out
    # LOWS2 row 5 (FIRE3B N-1): a listing that is not a list is no listing,
    # answered as a plain no rather than a raise through the read door.
    if not isinstance(listed, (list, tuple)):
        listed = []
    if needs_reenable({"trigger_id": out["trigger_id"], "reenable": offer},
                      listed):
        out["reenable"] = offer
    return out


def needs_reenable(own_chat, listed) -> bool:
    """True only when the scheduler's own listing shows THIS chat's trigger
    switched off and the plan offered to switch it on. `listed` is the
    scheduler's raw rows (`id` / `trigger_id`, `enabled`).

    LOWS2 row 5 (FIRE3B N-2): EVERY row naming this chat's trigger must read
    `enabled: False` (and at least one must); a second row reading on, or a
    row with no `enabled` at all, is not a switched-off chat."""
    if not isinstance(own_chat, dict) or not own_chat.get("reenable"):
        return False
    want = own_chat.get("trigger_id")
    if not want:
        return False
    matched = [row for row in (listed or ()) if isinstance(row, dict)
               and str(row.get("id") or row.get("trigger_id")) == str(want)]
    return bool(matched) and all(row.get("enabled") is False for row in matched)


def reenable_candidates(workspace_root) -> list:
    """CHATSON1 - the chat ids a maintenance fire may switch back on.

    Every id with a stored trigger (`schedule_backend.read_trigger_map`) that
    is on the live roster (`schedule_config.DEFAULT_SCHEDULES`) - and so never
    a retired, renamed or superseded id, which the roster does not carry: a
    retired chat is the customer's to switch off (LIFECYCLE1) and a superseded
    one was switched off on purpose (MAINT1). The fire's own chat comes first;
    the rest in roster order. A customer's pause is applied by `own_chat_state`
    per id, not here."""
    try:
        from schedule_backend import read_trigger_map
        from schedule_config import DEFAULT_SCHEDULES, RETIRED_TASKS, SUPERSEDED_BY
    except Exception:  # noqa: BLE001 - an older tree: nothing to offer
        return []
    try:
        stored = read_trigger_map(workspace_root)
    except Exception:  # noqa: BLE001
        return []
    superseded = {t for ids in SUPERSEDED_BY.values() for t in ids}
    out = []
    for task_id in ["maintenance"] + [t for t in DEFAULT_SCHEDULES
                                      if t != "maintenance"]:
        if task_id in RETIRED_TASKS or task_id in superseded:
            continue
        row = stored.get(task_id)
        if isinstance(row, dict) and row.get("trigger_id"):
            out.append(task_id)
    return out


def chats_state(workspace_root, listed=None) -> dict:
    """CHATSON1 - `own_chat_state` for EVERY chat on the roster - READ ONLY.

    `{chats, reenable, check_listing, line}`: `chats` is one `own_chat_state`
    answer per candidate id (`reenable_candidates`, each carrying its
    `task_id`); `reenable` is the list of the offers among them that are not
    null - each with the `task_id` it switches on - and is EMPTY until the
    scheduler's rows are handed in as `listed` (the plan's own answer offers
    nothing and sets `check_listing` true when there is anything to look
    for, exactly as `own_chat_state` does); `line` is the ONE line naming
    every chat in `reenable`, "" when there are none. The guards are the
    per-id ones: the listing must show that chat's trigger off, and a chat
    the customer paused is never offered."""
    out = {"chats": [], "reenable": [], "check_listing": False, "line": ""}
    for task_id in reenable_candidates(workspace_root):
        state = own_chat_state(workspace_root, task_id, listed)
        out["chats"].append(state)
        if state.get("check_listing"):
            out["check_listing"] = True
        offer = state.get("reenable")
        if offer:
            out["reenable"].append(dict(offer, task_id=task_id))
    out["line"] = reenabled_line([o["task_id"] for o in out["reenable"]])
    return out


def _own_chat_steps(pair: str) -> str:
    """M1b - the fire's own chat (MUST 4, R-WALK-1), on every verdict.

    T2B FIRE3B MUST 1 (F-T2-13): the plan never carries the switch-on call.
    The step lists the scheduler's chats ONCE, hands those rows to ONE read
    of `chats_state` with `listed`, and acts only on the entries of
    `reenable` in THAT answer.

    CHATSON1 (#98): the read is `chats_state`, every chat on the roster, not
    `own_chat_state`, the fire's own; the answer's `reenable` is a list, one
    entry per chat the listing showed off, and the line names them all."""
    return (
        "    ITS OWN CHAT AND THE OTHERS (M1b), before the verdict below and "
        "on every verdict but `root_blocked`: the plan's `chats.reenable` is "
        "always empty; act on nothing in the plan itself. When "
        "`chats.check_listing` is true, list the scheduler's chats ONCE, "
        "then ask ONE question beside the data "
        "with those rows, each as {\"id\": <its id>, \"enabled\": <true or "
        "false>} and nothing else -\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"listed": [<the rows>], "workspace_root": '
                  '"<WS>"}, "name": "maintenance_dispatcher:chats_state"}') +
        "    For EACH entry of THAT answer's `reenable` (one per Command Room "
        "chat the listing showed switched off by the app after a missed run "
        "- this chat, the Morning Brief, the Inbox, any of them; never one "
        "the customer paused): make its `call` exactly, and only when that "
        "call succeeded write each of its `receipts` through the write door "
        "with the arguments it carries plus \"workspace_root\" -\n"
        + _m_line(pair, "run_writer",
                  '{"args": {<the receipt args>, "workspace_root": "<WS>"}, '
                  '"name": "' + REENABLE_WRITER + '"}') +
        "    - and, when every call succeeded, this run's final message is "
        "the answer's `line`, once, instead of `" + SILENT_CLOSE_LINE
        + "`; when only some succeeded, it is the `line` of the first entry "
        "whose call did, once; a call that failed writes no receipt and says "
        "nothing about it. `reenable` empty (every chat is on, the customer "
        "paused the rest, or none is stored) or `check_listing` false -> "
        "never switch anything on and say nothing about it.\n")


def _checked_workspace_path(workspace_path) -> Optional[str]:
    """The workspace folder's absolute path on the customer's computer, as
    the folder request names it, or None. A path with a quote, a backtick, a
    `$` or a line break is refused (`ValueError`): it is pasted into a tool
    call verbatim, so a mangled value is a stop, never an escape."""
    if workspace_path is None:
        return None
    text = str(workspace_path).strip()
    if not text:
        return None
    if any(ch in text for ch in _UNSAFE_PATH_CHARS):
        raise ValueError("workspace_path carries a character that cannot be "
                         "pasted into the folder request")
    if not _ABSOLUTE_PATH_RE.match(text):
        raise ValueError("workspace_path must be an absolute path")
    return text


def folder_step(workspace_path: Optional[str] = None) -> str:
    """F0 - the folder-request step, the visible bootloaders' Step 0 for the
    maintenance body (MUST 1). It opens the baked branch, so it comes before
    the Access preamble and before any access-layer line.

    `workspace_path` is the folder's absolute path on the customer's computer
    as the registering seat saw it (`CR_DEVICE_WORKSPACE`), handed in by the
    composer. Without it this body has no path to ask for: F0 still refuses
    to go on with no folder and stops on the same sentence (R-WALK-4 (b)),
    but it cannot make the request (a); the callers that compose the
    registered body are named in the lane record's seams."""
    path = _checked_workspace_path(workspace_path)
    stop = no_workspace_line()
    head = (
        "F0. REACH THE WORKSPACE FOLDER FIRST - before the preamble below and "
        "before any access-layer line. A scheduled run can start with no "
        "folder attached, and a run that never reaches the folder has done "
        "nothing.\n"
        "    Call `mcp__remote-devices__get_device_info`. Not in your tool "
        "list -> an older app, whose folder is mounted here: skip F0.\n")
    if path:
        ask = (
            "    Its `connectedFolders` already holds `" + path + "` -> go on "
            "to the preamble and request nothing. Otherwise call, exactly "
            "ONCE in this run:\n"
            "    `mcp__remote-devices__device_request_folder_access(paths=[\""
            + path + "\"], reason=\"" + FOLDER_REQUEST_REASON + "\")`\n"
            "    Granted -> go on. Anything else - no answer yet, a refusal, "
            "or still no folder -> post EXACTLY this as the whole final "
            "message and STOP (write nothing, read nothing, never ask a "
            "second time):\n")
    else:
        ask = (
            "    Its `connectedFolders` already holds this workspace's folder "
            "-> go on to the preamble. Otherwise this body names no folder "
            "path to request, so post EXACTLY this as the whole final "
            "message and STOP (write nothing, read nothing):\n")
    return (head + ask + "    > " + stop + "\n"
            "    The same stop, word for word, when any access-layer line in "
            "this run answers `" + NO_FOLDER_REASONS[0] + "` or `"
            + NO_FOLDER_REASONS[1] + "`: never a second request, and never "
            "the `" + SILENT_CLOSE_LINE + "` close.\n")


#: MAINTJOBS1 MUST 2 - the DOOR jobs: neither a bare script leg nor
#: prose-only. Each is run on the merged shape by three sub-steps: a READ
#: helper that plans it beside the data, the model's connector step in this
#: session, and a WRITER on the write door that lands its rows and its own
#: receipt. `job_id -> {"plan": helper, "writer": writer}`; rows are added
#: one job at a time as each is driven end to end.
#: WAVE 2 MAINTHARD2 MUST 2 (the EODHARD3 shape): the two reconcile jobs
#: hand the connector's batch AS IT CAME, staged as bytes by `args_file` in
#: the maintenance fire's own folder (`fire: maintenance`, D-W2-3), and the
#: writer reads it by `rel` and keeps the plan's fields in code. Nothing that
#: grows with the mail crosses the door as a walked argument, and nothing
#: depends on the chat trimming. The staged writers and the clear.
MAINT_FIRE = "maintenance"
#: cr1#955: the fire name a typed `run maintenance` stages under, its own
#: folder in `eod_helpers.STAGE_DIRS`, so a typed run and a scheduled fire
#: never share staged inputs. The typed run's surface word.
TYPED_FIRE = "run-maintenance"
MAINT_STAGE_WRITER = "eod_helpers:stage_fire_input"
MAINT_SENT_WRITER = "eod_helpers:reconcile_sent_staged"
MAINT_CHAT_WRITER = "eod_helpers:reconcile_chat_staged"
MAINT_CLEAR_WRITER = "eod_helpers:clear_fire_staging"
MAINT_INBOUND_WRITER = "eod_helpers:inbound_mail_staged"  # cr1#664


def _stage_recipe(kind_words: str, file_name: str) -> str:
    """The shared STAGE sentence of both reconcile legs: the batch whole, one
    list, the plan's names, the portable base64 recipe (never a python body,
    G69), and the count."""
    return (
        "STAGE the batch as the connector's answer came: ONE JSON list "
        "holding every " + kind_words + ", one object per message, in ONE "
        "stage (a batch is never split). Each object carries the plan's "
        "`message_fields` under the plan's names (where the connector spells "
        "one differently, add it under the plan's name); those fields are "
        "enough, so write nothing more: anything else an object carries is "
        "dropped in code. Write that list to a file in this session's own scratch with "
        "your own file-writing tool, then build the stage's file from it in "
        "the same scratch with `{ printf '{\"content_base64\": \"'; base64 < "
        "<the list file> | tr -d '\\n'; printf '\"}'; } > <your scratch>/"
        + file_name + "` (never a python body), and stage it with "
        "`n_returned` how many messages the connector returned (0 when it "
        "returned none):\n")


#: cr1#742, cr1#827. The two words every connector read passes its writer:
#: why no read answered, and whether the read that did answer reached the
#: end of its window. Spelled once, pasted into the Sent, chat and inbound
#: WRITE lines, so a fetch that errored lands a blocked receipt (the window
#: stays) and one page of several lands as partial (the marker holds the
#: window) instead of as a complete read.
_READ_OUTCOME_FIELDS = (
    "\"fetch_blocked\": <null, or why no read answered, in plain words>, "
    "\"read_complete\": <true when every fetch reached the end of its "
    "window: the connector returned no more pages, or fewer than its page "
    "size; false when more remained unread>, ")


def _drain_rule() -> str:
    """cr1#742: one page is not the window. The read goes on to the next
    pages while the connector says more remain; a run that still stops
    before the end says so with `read_complete` false, and the same span is
    read again next fire. There is no page cursor: a mailbox too big for one
    fire re-reads from the window's start, so on a newest-first connector
    the oldest pages wait until a fire reaches them or they age out of the
    30-day bound. The receipt says the read was partial every time."""
    return (", and when the connector says more pages remain, the next pages "
            "too, until the window is covered (a run that stops before the "
            "end of the window passes `read_complete` false below)")


def _errored_read_rule(rel_name: str) -> str:
    """The sentence that keeps an errored read off the quiet-day path
    (cr1#827): the stage is skipped, the writer gets `fetch_blocked`."""
    return ("A fetch that errored is not an empty answer: stage nothing and "
            "run WRITE below with `" + rel_name + "` null and `fetch_blocked` "
            "saying why in plain words (the receipt lands blocked and the "
            "same window is read next time). ")


#: cr1#941: what an inbound-mail run that could not read says on its receipt.
#: A scheduled fire reported email unreachable on every run for days while
#: the same fire's sent leg read the same connector, and left no inbound
#: receipt at all, so nothing said why. The rule below makes "unreachable"
#: mean one thing (no mail tool loaded) and makes every run that read nothing
#: land a blocked receipt that names what it searched and what came back.
#: cr1#1002. One fire read mail for one job and, minutes later, named `email`
#: unreachable for the next: each job loaded its connector with its own tool
#: search, and one empty search (a connector still connecting) was enough.
#: A connector is loaded once a run and reused, an empty search is repeated
#: once, and the searches that still found nothing ride the run's receipt.
CONNECTOR_ONCE_RULE = (
    "Each connector is loaded once in this run: when a later job reads the "
    "same category and its plan lists the same `connector_queries` as a "
    "search this run already made, every later job in this run reuses it "
    "(the tools that search loaded, and that search's words wherever a step "
    "quotes its searches) instead of searching again; any other job runs "
    "its own search as its steps say. A tool search that loads no tool: "
    "repeat that search once, before any of the steps below leaves a job "
    "due or blocked or names a connector unreachable for it, and if it "
    "still loads nothing, keep the search, quoted, for `searches_empty` in "
    "M3.")
#: cr1#1002: the run receipt's field for the searches that loaded no tool.
SEARCHES_EMPTY_FIELD = "connector_searches_empty"


def _searches_empty(value) -> dict:
    """`{category: [search, ...]}` off a caller's `searches_empty`, keeping
    only non-empty text; anything malformed reads as nothing (cr1#1002)."""
    out: dict = {}
    if not isinstance(value, dict):
        return out
    for cat, searches in value.items():
        if not isinstance(cat, str) or not cat.strip():
            continue
        if not isinstance(searches, (list, tuple)):
            continue
        kept = [s.strip() for s in searches if isinstance(s, str) and s.strip()]
        if kept:
            out[cat.strip()] = kept
    return out

INBOUND_UNREACHABLE_PREFIX = "the mail connector did not load in this run"
INBOUND_ERRORED_PREFIX = "the mail read failed"


def _inbound_unreachable_rule() -> str:
    """The inbound-mail step's two no-read cases (cr1#941), each landing a
    blocked receipt with its reason instead of leaving the job silently due."""
    return (
        "No mail tool loaded by those searches -> stage nothing, run WRITE "
        "below with `inbound_rel` null and `fetch_blocked` \"" + INBOUND_UNREACHABLE_PREFIX
        + ": searched <each search, quoted>, found <the tool names they "
        "returned, or nothing>\", and name `email` under "
        "`connectors_unreachable` in M3. A mail tool that loaded is never "
        "unreachable: when its FIRST read errors, refuses or times out (no "
        "message returned at all), stage "
        "nothing and run WRITE with `inbound_rel` null and `fetch_blocked` "
        "\"" + INBOUND_ERRORED_PREFIX + ": <the tool you called>: <the first "
        "200 characters of its error, verbatim>\" (the receipt lands blocked "
        "and the same window is read next time). The two cases are told "
        "apart by those first words. Either way the run leaves an "
        "inbound-mail receipt that says why (cr1#941). "
        + INBOUND_STOPPED_RULE)


#: cr1#941, the corrected cause. A scheduled fire read 2 pages of a 30-day
#: first run (about 600 threads), judged the rest too big, stopped, and named
#: `email` unreachable although the connector had answered. The window is now
#: one page a fire (`inbound_mail_leg.plan_inbound_mail`), and a read that
#: stops early is what it is: a partial read, staged and written.
INBOUND_STOPPED_RULE = (
    "A read that STOPPED before the end of the plan's page after returning "
    "messages (pages left, a later page that errored or timed out, or time "
    "or volume ran short) is a partial read, not an unreachable "
    "connector and never a blocked receipt: stage every message it did read, run WRITE with "
    "`read_complete` false, and never name `email` under "
    "`connectors_unreachable` for it; the receipt lands and the next fire "
    "reads that page again in a smaller piece. `email` is unreachable only "
    "when no mail tool loaded. ")


def _stage_refused_rule() -> str:
    return (
        "      The stage answered `ok` false (more than one pass can read, or "
        "the batch did not reach it) -> leave the job due and post nothing "
        "(its `line` says why in this fire's own words; the FINAL RESPONSE "
        "rule stands): run nothing more for it except the clear below, "
        "never stage it again and never hand the batch any other way. ")


def _clear_line(pair: str, fire: str = MAINT_FIRE) -> str:
    return (
        "      Then, whatever the stage and the write answered, clear this "
        "fire's staged files ONCE, so no mail rests in the folder between "
        "fires:\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "workspace_root": '
                  '"<WS>"}, "name": "' + MAINT_CLEAR_WRITER + '"}'))


def _stale_typed_clear_line(pair: str) -> str:
    """cr1#955 review: the one line that clears a typed run's batch left by
    a run that stopped before its own clear. Only files older than a run's
    longest life go (`stale_only`, `eod_helpers.STALE_STAGE_MINUTES`), so a
    typed run in flight keeps its batch. Said by the scheduled fire's M2b and
    by the typed run after its jobs."""
    return (
        "    Then clear any mail or chat a typed run left staged when it "
        "stopped early (only files older than a run's longest life; a typed "
        "run still going keeps its own):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + TYPED_FIRE + '", "stale_only": '
                  'true, "workspace_root": "<WS>"}, "name": "'
                  + MAINT_CLEAR_WRITER + '"}'))


def _sent_steps(pair: str, fire: str = MAINT_FIRE) -> str:
    """M2's reconcile-sent sub-steps (MAINTJOBS1 MUST 2; WAVE 2 MAINTHARD2
    MUST 2: staged by file, trimmed in code). `fire` names the staging
    folder (cr1#955: a typed run's own); the default is the scheduled text."""
    return (
        "    reconcile-sent - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"reconcile_sent_commitments:plan_sent_window"}') +
        "      The plan reads the connector's dials and lists first "
        "(`connector_reads.for_job`), before any source. "
        "`ready` false -> leave it due. `skip_reason` set -> fetch "
        "nothing and run WRITE below with an empty batch (it lands the skip "
        "receipt; say nothing). CONNECTOR (here): load the mail "
        "connector with the host's tool search for each of the plan's "
        "`connector_queries`; for each of the workspace's mail accounts, a "
        "Sent fetch with the plan's `intent` (Sent mail after `after`; `ts` "
        "is the connector's own send time, `recipient_emails` the To/CC "
        "addresses verbatim, `labels` its labels or folders), reading only "
        "the plan's `include` labels or "
        "folders when it lists any and never its `exclude` ones"
        + _drain_rule() + ". No "
        "connector in this run -> leave it due and name its category under "
        "`connectors_unreachable` in M3. " + _errored_read_rule("sent_rel")
        + _stage_recipe("message every account returned",
                        "cr_maint_stage_sent.json")
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "kind": '
                  '"sent_messages", "n_returned": <how many messages the '
                  'connector returned>, "workspace_root": "<WS>"}, '
                  '"args_file": "<your scratch>/cr_maint_stage_sent.json", '
                  '"name": "' + MAINT_STAGE_WRITER + '"}')
        + _stage_refused_rule() +
        "WRITE by the rel the stage answered (the plan's values in a JSON "
        "file in this session's own scratch, named by `args_file`):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "sent_rel": "<the '
                  'rel the stage answered>", "workspace_root": "<WS>"}, '
                  '"args_file": "<your scratch>/cr_reconcile_sent.json", '
                  '"name": "' + MAINT_SENT_WRITER + '"}') +
        "      the file holds {\"exclude_captured_since\": <the plan's "
        "fire_start>, " + _READ_OUTCOME_FIELDS + "\"provider\": <the plan's>, "
        "\"source_skill\": \"reconcile-sent\", \"user_person_id\": <the "
        "plan's>}. Score it with score_door_job (SCORE below).\n"
        + _clear_line(pair, fire)
    )


def _chat_steps(pair: str, fire: str = MAINT_FIRE) -> str:
    """M2's reconcile-chat sub-steps (MAINTJOBS1 MUST 2; WAVE 2 MAINTHARD2
    MUST 2: staged by file, trimmed in code). `fire` as `_sent_steps`."""
    return (
        "    reconcile-chat - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"chat_reconcile:plan_chat_scan"}') +
        "      `ready` false -> leave it due. `provider` null, or "
        "`skip_reason` set (the connector's dials, read first) -> stage "
        "nothing and run WRITE below with `chat_rel` null (it "
        "lands the skip receipt; say nothing). Otherwise CONNECTOR (here): "
        "load the chat connector with the host's tool search for the plan's "
        "`connector_queries`, then read the messages after `after` as the "
        "plan's `scan_plan` says (its `mode`; a `per_chat_scan` is partial "
        "and its note rides the receipt; when its `oldest_first` is true, "
        "oldest first, e.g. Slack search `sort=timestamp`, `sort_dir=asc`, "
        "staged in the order the search returned them; a date-only `after:` "
        "returns messages at or before `after`'s own time first: drop them "
        "and page past them, they do not count toward when the read stops), "
        "only the plan's `include` channels "
        "when it lists any and never its `exclude` ones, `channel_name` the "
        "channel's own name and `chat_name` the group chat's own name, never "
        "a person's" + _drain_rule() + ". No connector in "
        "this run -> leave it due and name its category under "
        "`connectors_unreachable` in M3. " + _errored_read_rule("chat_rel")
        + _stage_recipe("message the read returned",
                        "cr_maint_stage_chat.json")
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "kind": '
                  '"chat_messages", "n_returned": <how many messages the '
                  'connector returned>, "workspace_root": "<WS>"}, '
                  '"args_file": "<your scratch>/cr_maint_stage_chat.json", '
                  '"name": "' + MAINT_STAGE_WRITER + '"}')
        + _stage_refused_rule() +
        "WRITE by the rel the stage answered (the plan's values in a JSON "
        "file in this session's own scratch, named by `args_file`):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"chat_rel": "<the rel the stage answered>", '
                  '"fire": "' + fire + '", "workspace_root": "<WS>"}, '
                  '"args_file": "<your scratch>/cr_reconcile_chat.json", '
                  '"name": "' + MAINT_CHAT_WRITER + '"}') +
        "      the file holds {\"exclude_captured_since\": <the plan's "
        "fire_start>, " + _READ_OUTCOME_FIELDS + "\"provider\": <the plan's>, "
        "\"read_oldest_first\": <true only when the read went oldest first "
        "because the plan's `scan_plan` `oldest_first` is true>, "
        "\"scan_plan\": <the "
        "plan's>, \"source_skill\": \"reconcile-chat\", \"user_chat_ids\": "
        "[<the user's own ids on that chat backend>], \"user_names\": [<the "
        "user's own names there>], \"user_person_id\": <the plan's>} (a "
        "`per_chat_scan` plan's own limits are its cover, not a partial read: "
        "`read_complete` stays true for them; without "
        "the user's own ids the leg cannot tell the user's messages from "
        "anyone else's). Score it with score_door_job (SCORE below).\n"
        + _clear_line(pair, fire)
    )


def _inbound_steps(pair: str, fire: str = MAINT_FIRE) -> str:
    """M2's inbound-mail sub-steps (cr1#664): the chat leg's shape, the
    inbox batch staged by file and read beside the data, the Phase 4b
    capture judgement made here in the session per message. `fire` as
    `_sent_steps`."""
    return (
        "    inbound-mail - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"inbound_mail_leg:plan_inbound_mail"}') +
        "      The plan reads the connector's dials and lists first "
        "(`connector_reads.for_job`), before any source. "
        "`ready` false -> leave it due. `skip_reason` set (no mail "
        "connector, no account files into the business book, or both its "
        "open and close dials off) -> stage "
        "nothing and run WRITE below with `inbound_rel` null (it lands the "
        "skip receipt; say nothing). Otherwise CONNECTOR (here): load the "
        "mail connector with the host's tool search for each of the plan's "
        "`connector_queries`; for each entry in `accounts`, an inbox fetch "
        "with the plan's `query` (inbox mail on or after `after` and, when "
        "the plan names a `before`, before it: ONE PAGE of the window, a first "
        "run's 30 days read a few days per fire, never the whole window at "
        "once; read or unread: never only unread), addressed to the entry's "
        "`acting_email` when it names one, reading only the plan's "
        "`include` labels or folders when it lists any and never its "
        "`exclude` ones" + _drain_rule() + ". "
        + _inbound_unreachable_rule() +
        "For each "
        "message fill the plan's `message_fields` (`labels` its labels or "
        "folders): "
        "`body` the message's own text as the connector's message read "
        "returns it (cr1#1275: never a search result's snippet or preview "
        "in its place; when the fetch answered only previews, read each "
        "message for its text), `sender_email` the sender's address as the "
        "connector returned it, "
        "`account` the address that fetch was addressed to (the entry's "
        "`acting_email`; cr1#755: a message with no account, or from an "
        "account that does not file into the business book, is refused by "
        "the writer and counted on its receipt), "
        "`from_me` true when the newest message is the CEO's own, "
        "`has_attachment` the connector's own flag, `attachment_names` the "
        "connector's own name for each attached file (a list; a file with no "
        "name on the message is only ever a proposal, so read the names "
        "even when the flag alone is cheaper), `sender_person_id` when "
        "the sender is a person on file, and `captures`, the commitments "
        "the message carries, judged exactly as skills/enable-command-room-"
        "schedules/references/orchestrator-inbox.md Phase 4b says (each "
        "with the plan's `capture_fields`; one below the floor goes in with "
        "`below_bar` true and its reason, never dropped). "
        + _stage_recipe("message every account returned",
                        "cr_maint_stage_inbound.json")
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "kind": '
                  '"inbound_messages", "n_returned": <how many messages the '
                  'connector returned>, "workspace_root": "<WS>"}, '
                  '"args_file": "<your scratch>/cr_maint_stage_inbound.json", '
                  '"name": "' + MAINT_STAGE_WRITER + '"}')
        + _stage_refused_rule() +
        "WRITE by the rel the stage answered (the plan's values in a JSON "
        "file in this session's own scratch, named by `args_file`):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "inbound_rel": '
                  '"<the rel the stage answered>", "workspace_root": "<WS>"}, '
                  '"args_file": "<your scratch>/cr_inbound_mail.json", '
                  '"name": "' + MAINT_INBOUND_WRITER + '"}') +
        "      the file holds {\"accounts\": <the plan's>, \"close_mode\": "
        "<the plan's>, \"exclude_captured_since\": <the plan's fire_start>, "
        + _READ_OUTCOME_FIELDS +
        "\"page_until\": <the plan's>, "
        "\"provider\": <the plan's>, \"source_skill\": \"inbound-mail\", "
        "\"user_person_id\": <the plan's>}. Score it with score_door_job "
        "(SCORE below).\n"
        + _clear_line(pair, fire)
    )


def _capture_steps(pair: str, fire: str = MAINT_FIRE) -> str:
    """M2's meeting-capture sub-steps (MAINTJOBS1 MUST 2). The capture leg is
    the End of Day's Phases 3-4.8, already on the door in that file's merged
    lines (ORCH2): this job runs THOSE lines, verbatim, over its own window,
    and ends with its own receipt - never a second, relaxed capture path.

    cr1#948: it runs here and is not deferred. A Hub seat has no End of Day
    close (#618), so a pass left for "the close" was a pass nothing ran. The
    window is one PAGE of the maintenance window (`catchup.paged_window`), so
    a 30-day first run is read a few days per fire, and a pass that stops
    short lands a partial receipt the next fire continues from. cr1#978: the
    newest page first, so a meeting held today is not read last.

    cr1#993: `fire` names the folder the pass stages its meeting batch in
    (the scheduled fire's by default, a typed run's own), as cr1#955 did
    for the mail and chat jobs."""
    return (
        "    meeting-capture - PLAN (the window):\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"task_id": "meeting-capture", "workspace_root": '
                  '"<WS>"}, "name": "eod_helpers:catchup_window"}') +
        "      Its `start` and `end` are ONE PAGE of the job's window (newest "
        "first: after a first run or a long gap the newest few days are "
        "read first, then the older days a page per fire; its "
        "`maintenance_window` carries the page under `window_page`): read "
        "only that span, never the whole window. "
        # cr1#979: the meeting leg answers like the mail legs.
        "`meetings_unreachable_reason` set (a cloud fire, and the meetings "
        "connection is attached only in the desktop app) -> fetch nothing, "
        "run no phase, write no receipt and score nothing for this job: "
        "leave it due and name `meetings` under `connectors_unreachable` in "
        "M3; a run that can reach the connection reads this window. "
        "Otherwise CONNECTOR (here): load the meetings connector with the "
        "host's tool search for each of the plan's `connector_queries` "
        # cr1#1877 slice 3a, 155h (M3, S1): the plain search stays for a seat
        # with no meetings row; a declared row is searched by its server id
        "(with no meetings connector declared it is a plain `meeting notes` "
        "search; with one declared it is every server id it routes on, then its label). "
        "No meetings tool loaded by those searches -> the same: "
        "fetch nothing, no receipt, leave it due and name `meetings` under "
        "`connectors_unreachable` in M3. A meetings tool that loaded is "
        "never unreachable: when its FIRST read errored, refused or timed "
        "out (nothing returned at all), that is not an empty answer: run no "
        "phase and run the receipt line below with `n_meetings` 0, "
        "`connectors_read` [] and `fetch_blocked` saying why in plain words "
        "(the receipt lands blocked and the same window is read next time). "
        # cr1#1838: the pass reads the calendar for its own window, so the
        # write-ups are tied to their calendar events in code, not by judgment
        "CALENDAR (cr1#1838): read the calendar for this page's `start` to "
        "`end`, two hours either side, from the calendar connector and, when "
        "the seat has one, the personal calendar. STAGE each read as it came "
        "back, as its own JSON list, one object per event, each with `id`, "
        "`title`, `start` and `end` (each with its zone, as the read gave "
        "it), `attendees` (their addresses) and `series_id`: for a recurring "
        "event its series' id, as the read gave it, and for an event that is "
        "not recurring the word `\"none\"` (leave it out only when the read "
        "does not say which); anything else an object "
        "carries is dropped in code, and which read an event came from is "
        "its business or personal mark, set in code. Write each list to a "
        "file in this session's own scratch with your own file-writing tool, "
        "build each stage's file from it with `{ printf '{\"content_base64\": "
        "\"'; base64 < <the list file> | tr -d '\\n'; printf '\"}'; } > <your "
        "scratch>/<the stage file>` (never a python body), and stage the "
        "calendar connector's read with `n_returned` how many events it "
        "returned (0 when it returned none):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "kind": "capture_calendar", '
                  '"n_returned": <how many events the calendar connector returned>, '
                  '"workspace_root": "<WS>"}, "args_file": "<your scratch>/'
                  'cr_capture_calendar.json", "name": "' + MAINT_STAGE_WRITER + '"}') +
        "      then, when the personal calendar was read, its read the same way "
        "(never an event of one read in the other's list):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire": "' + fire + '", "kind": "capture_calendar_personal", '
                  '"n_returned": <how many events the personal calendar returned>, '
                  '"workspace_root": "<WS>"}, "args_file": "<your scratch>/'
                  'cr_capture_calendar_personal.json", "name": "' + MAINT_STAGE_WRITER + '"}') +
        "      The first stage's `rel` is this pass's `calendar_rel`, passed to "
        "the two row builders (Phase 4 steps 8 and 9); the personal read is "
        "found beside it in code. No calendar connector, or a calendar "
        "connector read that failed: stage nothing and pass no "
        "`calendar_rel`; the row builders then work as before. "
        "CONNECTOR and WRITES: run skills/enable-command-room-schedules/"
        "references/orchestrator-past-meetings.md Phases 3 through 4.8 "
        "exactly as that file's merged-seat lines spell them - every line "
        "through the door, the same writers and admission gates "
        "(`meeting_capture:route_meeting_captures` and its rows through "
        "`append_jsonl`) - over THIS window instead of the close's, "
        "SILENTLY: no chat, no widget, no push; Phase C, Phase 5's day-close "
        "receipt and Phase 6 do not run here. This pass is the seat's "
        "meeting capture: never leave it for an End of Day close, which a "
        "seat may not have. A "
        "connector that answered is never unreachable: a list or transcript "
        "read that stopped before the end of the page is a partial pass, "
        "written below with `read_complete` false (the receipt then holds "
        "the page's start, whatever the batch cap reached, because a short "
        "listing never saw the older meetings). "
        # cr1#1745: each meeting written up also gets its follow-up drafted,
        # kept in the book for the owner's one press on the Hub, never sent.
        "FOLLOW-UP (cr1#1745), for each meeting this pass processed that is "
        "on a business calendar, not a block of the owner's own time, and has "
        "someone else on it: first read which emails the owner's plan wants "
        "(cr1#1787) with:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"meeting_id": "<its id>", "meeting_key": "<the '
                  'meeting_key redrafts_due gave for a redraft, else empty>", '
                  '"ref": "<the meeting_processed row\'s source_ref>", '
                  '"start": "<its start, with its zone>", "workspace_root": '
                  '"<WS>"}, "name": "followup_draft:drafts_wanted"}') +
        "      `ok` false: draft nothing for that meeting (its plan could not "
        "be read or matched); when it also says `held` true, record the hold "
        "once with:\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"meeting_id": "<its id>", "meeting_key": "<as '
                  'above>", "ref": "<the meeting_processed row\'s '
                  'source_ref>", "start": "<its start, with its zone>", '
                  '"workspace_root": "<WS>"}, "name": "followup_draft:record_held"}') +
        # cr1#2068 (ruling 130c): the voice is read before the words are
        # written, and its stamp rides on each draft, so the Hub can say
        # "In your voice"; record_draft keeps a stamp only where it is the
        # stamp of the rules on disk now, so a wrong copy shows no badge
        "      Else, before the first email of this pass, read the voice "
        "once with:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"skill": "follow-up-ritual", "workspace_root": '
                  '"<WS>"}, "name": "draft_constraints:load_draft_constraints"}') +
        "      and compose with its `lines` and its voice block. Then, for "
        "each entry of its `emails`, draft "
        "that email in the owner's voice through email-writer's rules, "
        "exactly as the follow-up-ritual skill composes one (the calibrated "
        "voice block, length, sign-off and review rules; never composed any "
        "other way), to exactly its `to` people, of its `kind` (`own`: as "
        "its `instruction` says), and keep it with the voice read's "
        "`voice_source`, `voice_rules_sha256` and `voice_block_sha256` "
        "copied as they came, and `voice` \"learned\" when that "
        "`voice_source` is learned_block or both and `voice_block_sha256` "
        "is set, else \"main\" when it is brand_voice or both, else empty:\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"body": "<the email\'s words>", "calendar": '
                  '"<the meeting\'s calendar>", "email_id": "<the entry\'s '
                  'email_id>", "kind": "<the entry\'s kind>", "meeting_id": '
                  '"<its id>", "meeting_key": "<as above>", '
                  '"recurring": <true when the calendar says it recurs, else '
                  'false>, "ref": "<the meeting_processed row\'s source_ref>", '
                  '"solo": <true when nobody else is on it, else false>, '
                  '"start": "<its start, with its zone>", "subject": "<the '
                  'subject>", "title": "<its title>", "to_person_ids": [<the '
                  'entry\'s to>], "voice": "<learned, main or empty>", '
                  '"voice_block_sha256": "<as the voice read gave>", '
                  '"voice_rules_sha256": "<as the voice read gave>", '
                  '"voice_source": "<as the voice read gave>", '
                  '"workspace_root": "<WS>"}, "name": '
                  '"followup_draft:record_draft"}') +
        "      That only keeps the words in the book: nothing is called on "
        "the mailbox, no mailbox draft is made and nothing is sent; the owner's "
        "press on the Hub's wrap-up page does that. A refused or held answer "
        "(a personal or solo meeting, a skip rule, someone off limits or on "
        "the personal side, a plan that could not be matched) is final for "
        "that email this pass: note nothing and go on. "
        # review 2 of #1814: a plan changed after its follow-up was drafted
        "REDRAFTS: then read the follow-ups the owner's plan changed after "
        "they were drafted, and the meetings held earlier whose hold has "
        "since ended (review 4 of #1814), with:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"followup_draft:redrafts_due"}') +
        "      For each of its `meetings` (at most three), read that "
        "meeting's notes once by its `ref`, and draft and keep each of its "
        "`emails` exactly as above, with that meeting's `ref`, `meeting_id`, "
        "`meeting_key`, `start` and `title`. "
        "Then the pass's ONE "
        "receipt (a pack_run under meeting-capture, never under "
        "past-meetings), whatever it got through:\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"capture_leg_start": "<the plan\'s '
                  'capture_leg_start>", "connectors_read": <["meetings"] '
                  'when a meetings read answered, even with no meeting, else '
                  '[]>, "fetch_blocked": <null, or why the first meetings '
                  'read errored>, "maintenance_window": '
                  '<the plan\'s maintenance_window>, "followup_rules": <{"ref": n, "none": n, '
                  '"bound-unrelated": n, "bound-one": n, "held": n}: how many of this pass\'s '
                  'drafts_wanted answers named each `rule`, numbers only>, "n_meetings": <n>, '
                  '"n_processed": <n>, "n_skipped": <n>, "read_complete": '
                  '<false when a meetings read stopped before the end of the '
                  'page, else true>, "window": <the plan\'s>, '
                  '"window_incomplete_before": <the marker the batch cap '
                  '(Phase 3) or the capture fence (Phase 4) computed THIS '
                  'pass, else null: never the plan window_incomplete_before '
                  'handed back>, '
                  '"workspace_root": "<WS>"}, "name": '
                  '"eod_incremental:log_capture_pass_receipt"}') +
        "      An answer with `left_due` true wrote no receipt: leave the "
        "job due and name `meetings` under `connectors_unreachable` in M3. "
        "`n_meetings` is always a number, 0 when the read returned none; a "
        "receipt with no meeting counted and no `connectors_read` lands "
        "blocked: nothing proves the meetings were read (cr1#979).\n"
        "      The receipt moves the window to where this pass stopped and "
        "says so when the pass was partial; the next fire carries on from "
        "there until the window reaches the present. Score it with "
        "score_door_job (SCORE below). "
        "The window carries the meetings connector's "
        "dials (`connector_read`, read first): its "
        "`commitment_capture_skip_reason` set (the commitment dial is off) "
        "-> fetch and process every "
        "meeting exactly as the phases say (its record, people, projects, "
        "transcript closes) but hand `meeting_capture:route_meeting_captures` "
        "an empty `items` list, so no commitment is captured; the receipt's "
        "window carries the skip. `meetings_skip_reason` set (the "
        "owner called the meetings source personal, cr1#1163) -> the "
        "window is empty: fetch no meeting at all.\n"
        # cr1#993: the phases' staging lines name no fire, so they stage in
        # the End of Day's folder; this run stages and reads in its own.
        "      THIS RUN'S OWN FOLDER: in those phases, every "
        "`eod_helpers:stage_fire_input`, `eod_helpers:dedup_meetings`, "
        "`eod_helpers:decision_rows` and `eod_helpers:run_shadow_lane` call "
        "carries one more argument, `\"fire\": \"" + fire + "\"`, beside its "
        "others, so this pass stages and reads its meeting batch only in "
        "this run's folder and never in the End of Day's or another run's. "
        "Never run the phases' own `eod_helpers:clear_fire_staging` line "
        "here; once the receipt above has landed, clear this run's folder "
        "with the line below instead.\n"
        + _clear_line(pair, fire)
    )


def _realign_steps(pair: str) -> str:
    """M2's schedule-realign sub-steps (MAINTJOBS1 SHOULD 6)."""
    return (
        "    schedule-realign - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"maintenance_dispatcher:plan_schedule_realign"}') +
        "      `nothing_due` true -> a quiet job: write nothing and count it "
        "complete. `tasks` empty and `refused` not -> leave it due (a chat "
        "the scheduler would not move). Otherwise CONNECTOR (here): for each "
        "entry in `tasks`, "
        "make its `call` with the scheduler tool it names, exactly those "
        "arguments. No scheduler tool in this run -> leave it due. Only for "
        "a call that succeeded, WRITE each of its `receipts`, in order, "
        "through the write door with the arguments it carries plus "
        "\"workspace_root\":\n"
        + _m_line(pair, "run_writer",
                  '{"args": {<the receipt args>, "workspace_root": "<WS>"}, '
                  '"name": "schedule_refresh:log_schedule_refreshed"}') +
        _m_line(pair, "run_writer",
                '{"args": {<the receipt args>, "workspace_root": "<WS>"}, '
                '"name": "schedule_backend:record_trigger_map"}') +
        "      A call that failed writes nothing (the drift is seen again "
        "tomorrow). A record_trigger_map answer with reason "
        "config_unreadable wrote nothing (the folder's schedule record "
        "could not be read): leave this job due and put that answer's line "
        "in the run's report, verbatim.\n"
    )


def _tasks_steps(pair: str, *, job_id: str, plan: str, writer: str,
                 intents: str, args_file: str, also: str = "") -> str:
    """M2's tasks-capture / tasks-close sub-steps (cr1#668)."""
    return (
        f"    {job_id} - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": "' + plan + '"}') +
        "      `ready` false -> leave it due. No `connectors`, or every "
        "connector's `skip_reason` set (its dials, read first) and its "
        "people and project skips set too -> read nothing and run WRITE "
        "below with `items` empty (it lands the skip receipt; say nothing). "
        "Otherwise CONNECTOR (here): load the tasks connector with the "
        "host's tool search for the plan's `connector_queries`, then for "
        "each connector entry run its `intents` (" + intents + ") for "
        "items changed after `after`, only on its `include` boards when it "
        "lists any and never on its `exclude` ones, one item per result "
        "with the plan's `item_fields` and the entry's `category`. " + also +
        "No connector in this run -> leave it due and name its category under "
        "`connectors_unreachable` in M3. A read that errored is not an empty "
        "answer: leave that connector out of `connectors_read` below, and "
        "when no read answered run WRITE with `items` empty and "
        "`fetch_blocked` saying why in plain words. WRITE (the items in a "
        "JSON file in this session's own scratch):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "args_file": "<your '
                  'scratch>/' + args_file + '", "name": "' + writer + '"}') +
        "      the file holds {\"connectors_read\": [<the `category` of each "
        "connector whose read answered, an empty answer included>], "
        "\"fetch_blocked\": <null, or why no read answered>, "
        "\"items\": [...], \"maintenance_window\": "
        "<the plan's>, \"owner_ids\": [<the user's own ids on that task "
        "tool>], \"owner_names\": [<the user's own names there>], "
        "\"user_person_id\": <the plan's>}. Score it with score_door_job "
        "(SCORE below).\n"
    )


def _tasks_capture_steps(pair: str) -> str:
    return _tasks_steps(pair, job_id="tasks-capture",
                        plan="tasks_leg:plan_tasks_capture",
                        writer="tasks_leg:capture_tasks_and_receipt",
                        intents="assigned_to_me, created_by_me",
                        args_file="cr_tasks_capture.json",
                        also="Then the plan's `tracked_read`, for an entry with "
                             "`tracked_items`. ")


def _tasks_close_steps(pair: str) -> str:
    return _tasks_steps(pair, job_id="tasks-close",
                        plan="tasks_leg:plan_tasks_close",
                        writer="tasks_leg:close_tasks_and_receipt",
                        intents="done_since",
                        args_file="cr_tasks_close.json")


def _proposals_steps(pair: str) -> str:
    """M2's connector-proposals sub-steps (cr1#668)."""
    return (
        "    connector-proposals - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"connector_proposals:plan_connector_proposals"}') +
        "      `ready` false -> leave it due. No `connectors` -> run WRITE "
        "below with `items` empty (it lands the skip receipt; say nothing). "
        "Otherwise CONNECTOR (here): for each entry, load its documents "
        "connector, deals connector or contracts connector (by the entry's "
        "`kind`) with the host's tool search for the plan's "
        "`connector_queries`, and read the items changed after `after`, "
        "only in its `include` folders or pipelines when it lists any and "
        "never in its `exclude` ones, one item per result with the plan's "
        "`item_fields` and the entry's `category`. No connector in this run "
        "-> leave it due and name its category under `connectors_unreachable` "
        "in M3. A read that errored is not an empty answer: leave that "
        "connector out of `connectors_read` below, and when no read answered "
        "run WRITE with `items` empty and `fetch_blocked` saying why in plain "
        "words. WRITE (the items in a JSON file in this session's own "
        "scratch):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "args_file": "<your '
                  'scratch>/cr_connector_proposals.json", "name": '
                  '"connector_proposals:propose_from_connectors_and_receipt"}') +
        "      the file holds {\"connectors_read\": [<the `category` of each "
        "connector whose read answered, an empty answer included>], "
        "\"exclude_captured_since\": <the plan's fire_start>, "
        "\"fetch_blocked\": <null, or why no read answered>, "
        "\"items\": [...], \"maintenance_window\": <the plan's>, "
        "\"owner_names\": [<the user's own names>], \"user_person_id\": "
        "<the plan's>}. It never closes: every match is a proposal. Score it "
        "with score_door_job (SCORE below).\n"
    )


def _cleanup_steps(pair: str) -> str:
    """M2's cleanup sub-steps (cr1#928). No connector and nothing to compose:
    the writer runs the skill's code passes beside the data."""
    return (
        "    cleanup - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"skill_jobs_door:plan_cleanup"}') +
        "      `ready` false -> leave it due. Otherwise nothing is read here "
        "and nothing is asked: the writer runs the cleanup passes that are "
        "code (the plan's `passes`) beside the data and lands the job's own "
        "cleanup_run receipt; the passes in the plan's `not_run` are not run "
        "on this shape, and never call one of the passes' own functions "
        "yourself (cr1#1277): a pass that did not run is named in the "
        "writer's `passes_failed`. WRITE (in a JSON file in this session's "
        "own scratch):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "args_file": "<your '
                  'scratch>/cr_cleanup.json", "name": '
                  '"skill_jobs_door:cleanup_and_receipt"}') +
        "      the file holds {\"maintenance_window\": <the plan's>}. Score it "
        "with score_door_job (SCORE below).\n"
    )


def _insights_steps(pair: str) -> str:
    """M2's weekly-insights sub-steps (cr1#928). The middle step composes
    sentences in this session from the plan's projections; no connector."""
    return (
        "    weekly-insights - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"skill_jobs_door:plan_weekly_insights"}') +
        "      `ready` false -> leave it due. `enough_history` false -> run "
        "WRITE below with `items` empty (it lands the skip receipt; say "
        "nothing). Otherwise COMPOSE (here, no connector): from the plan's "
        "`projections` and nothing else, write at most `max_items` plain "
        "sentences about the person's business and relationships - who has "
        "gone quieter than usual, which commitments are past their date, "
        "which projects have stopped moving, what keeps coming up - each "
        "naming only what a projection names, never a file, a record or the "
        "system. WRITE (the sentences in a JSON file in this session's own "
        "scratch):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "args_file": "<your '
                  'scratch>/cr_weekly_insights.json", "name": '
                  '"skill_jobs_door:insights_and_receipt"}') +
        "      the file holds {\"items\": [<your sentences>], "
        "\"maintenance_window\": <the plan's>}. The writer recomputes the "
        "projections beside the data, writes the five views and the insights "
        "document, and lands the job's own pack_run. Score it with "
        "score_door_job (SCORE below).\n"
    )


def _monthly_steps(pair: str) -> str:
    """M2's monthly-report sub-steps (cr1#928). The middle step composes one
    paragraph per owed month in this session from the plan's digest."""
    return (
        "    monthly-report - PLAN:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"skill_jobs_door:plan_monthly_report"}') +
        "      `ready` false or `months` empty -> leave it due. Otherwise "
        "COMPOSE (here, no connector): for each entry in `months`, one "
        "paragraph of three to five sentences on what that month meant, from "
        "its `digest` and nothing else - the anchor moment (its busiest "
        "project or a decision), the theme it set, one or two things that "
        "followed; a digest with no clear anchor gets one sentence saying "
        "the period was steady-state. Never a number the digest does not "
        "carry. WRITE (the paragraphs in a JSON file in this session's own "
        "scratch):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "args_file": "<your '
                  'scratch>/cr_monthly_report.json", "name": '
                  '"skill_jobs_door:monthly_report_and_receipt"}') +
        "      the file holds {\"maintenance_window\": <the plan's>, "
        "\"months\": [{\"period\": <the entry's period>, \"synthesis_lead\": "
        "<your paragraph>}, ...]}. Every number, the value receipt and both "
        "documents are computed beside the data; one operator_report_generated "
        "receipt lands per month. Score it with score_door_job (SCORE "
        "below).\n"
    )


DOOR_JOBS: dict = {
    "schedule-realign": {
        "plan": "maintenance_dispatcher:plan_schedule_realign",
        "writer": "schedule_backend:record_trigger_map",
        "writers": ("schedule_refresh:log_schedule_refreshed",
                    "schedule_backend:record_trigger_map"),
        "validator": None,
        "steps": _realign_steps,
    },
    "meeting-capture": {
        "plan": "eod_helpers:catchup_window",
        "writer": "eod_incremental:log_capture_pass_receipt",
        # cr1#993: stages its meeting batch in this run's own folder
        "writers": (MAINT_STAGE_WRITER,
                    "eod_incremental:log_capture_pass_receipt",
                    MAINT_CLEAR_WRITER),
        "validator": "receipts:iter_receipts",
        "steps": _capture_steps,
    },
    # cr1#664: the inbound-mail job, staged like the two reconcile legs
    "inbound-mail": {
        "plan": "inbound_mail_leg:plan_inbound_mail",
        "writer": MAINT_INBOUND_WRITER,
        "writers": (MAINT_STAGE_WRITER, MAINT_INBOUND_WRITER,
                    MAINT_CLEAR_WRITER),
        "validator": "inbound_mail_leg:validate_inbound_mail_ran",
        "steps": _inbound_steps,
    },
    "tasks-capture": {
        "plan": "tasks_leg:plan_tasks_capture",
        "writer": "tasks_leg:capture_tasks_and_receipt",
        "validator": "receipts:iter_receipts",
        "steps": _tasks_capture_steps,
    },
    "tasks-close": {
        "plan": "tasks_leg:plan_tasks_close",
        "writer": "tasks_leg:close_tasks_and_receipt",
        "validator": "receipts:iter_receipts",
        "steps": _tasks_close_steps,
    },
    "connector-proposals": {
        "plan": "connector_proposals:plan_connector_proposals",
        "writer": "connector_proposals:propose_from_connectors_and_receipt",
        "validator": "receipts:iter_receipts",
        "steps": _proposals_steps,
    },
    "reconcile-chat": {
        "plan": "chat_reconcile:plan_chat_scan",
        # WAVE 2 MAINTHARD2 MUST 2: the staged writer, fed by a stage
        "writer": MAINT_CHAT_WRITER,
        "writers": (MAINT_STAGE_WRITER, MAINT_CHAT_WRITER,
                    MAINT_CLEAR_WRITER),
        "validator": "chat_reconcile:validate_chat_reconcile_ran",
        "steps": _chat_steps,
    },
    "reconcile-sent": {
        "plan": "reconcile_sent_commitments:plan_sent_window",
        # WAVE 2 MAINTHARD2 MUST 2: the staged writer, fed by a stage
        "writer": MAINT_SENT_WRITER,
        "writers": (MAINT_STAGE_WRITER, MAINT_SENT_WRITER,
                    MAINT_CLEAR_WRITER),
        "validator": "reconcile_sent_commitments:validate_reconcile_ran",
        "steps": _sent_steps,
    },
    # cr1#928: the three jobs that were skill-class, so a merged-only seat
    # (which has no fire on a seat that holds the files) runs them at all.
    # Each is narrower than its skill and says so on its own receipt
    # (`skill_jobs_door`, `scope: "door"`).
    "cleanup": {
        "plan": "skill_jobs_door:plan_cleanup",
        "writer": "skill_jobs_door:cleanup_and_receipt",
        # scored by score_door_job from its own receipt; no validator
        "validator": None,
        "steps": _cleanup_steps,
    },
    "weekly-insights": {
        "plan": "skill_jobs_door:plan_weekly_insights",
        "writer": "skill_jobs_door:insights_and_receipt",
        # scored by score_door_job from its own receipt; no validator
        "validator": None,
        "steps": _insights_steps,
    },
    "monthly-report": {
        "plan": "skill_jobs_door:plan_monthly_report",
        "writer": "skill_jobs_door:monthly_report_and_receipt",
        # scored by score_door_job from its own receipt; no validator
        "validator": None,
        "steps": _monthly_steps,
    },
}


def _plain_plan(value):
    """A dataclass plan (`CallPlan` / `Refusal`) as plain JSON - the door
    stringifies anything that is not a dict, list or scalar."""
    import dataclasses

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {k: _plain_plan(v) for k, v in dataclasses.asdict(value).items()}
    if isinstance(value, dict):
        return {str(k): _plain_plan(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain_plan(v) for v in value]
    return value


def plan_schedule_realign(workspace_root, on_date=None) -> dict:
    """The schedule-realign job PLANNED beside the data - READ ONLY
    (MAINTJOBS1 SHOULD 6; on `workspace_access.RUN_HELPER_ALLOWLIST`).

    `schedule_backend.plan_realign` over the STORED trigger map, answered as
    plain JSON the fire can act on: one `tasks` entry per drifted chat with
    the scheduler `call` to make (`tool` + `args`) and, in order, the
    `receipts` it then owes - each a write-door name and its arguments
    (`schedule_refresh:log_schedule_refreshed`, then
    `schedule_backend:record_trigger_map`). `refused` names a drifted chat
    whose cron cannot be re-projected (left alone, never rewritten).
    `nothing_due` is true when no stored offset drifted: a quiet job, so the
    fire writes nothing and counts it complete. Writes nothing."""
    import schedule_backend as sb

    day = on_date
    if isinstance(day, str) and day:
        day = _dt.date.fromisoformat(day[:10])
    out = sb.plan_realign(workspace_root=workspace_root, on_date=day)
    plans = [_plain_plan(p) for p in out.get("plans") or []]
    receipts = [_plain_plan(r) for r in out.get("receipts") or []]
    tasks = []
    for plan in plans:
        task_id = plan.get("task_id")
        owed = []
        for name, kwargs in receipts:
            if (kwargs or {}).get("task_id") != task_id:
                continue
            args = dict(kwargs)
            if name == "schedule_refresh.log_schedule_refreshed":
                args.setdefault("source_skill", "maintenance")
            owed.append({"name": name.replace(".", ":", 1), "args": args})
        tasks.append({"task_id": task_id,
                      "call": {"tool": plan.get("tool"), "args": plan.get("args")},
                      "receipts": owed})
    refused = [_plain_plan(d) for d in out.get("drifted") or []
               if isinstance(d, dict) and d.get("refusal") is not None]
    return {"job_id": "schedule-realign", "tasks": tasks, "refused": refused,
            "nothing_due": not tasks and not refused, "ready": True}


def job_class(job_id: str) -> str:
    """`script` (a `JOB_LEGS` row, run by `run_job`), `door` (a `DOOR_JOBS`
    row) or `skill` (prose only - left due on the merged shape)."""
    if job_id in JOB_LEGS:
        return "script"
    if job_id in DOOR_JOBS:
        return "door"
    return "skill"


def skill_jobs_left_due() -> list:
    """The maintenance jobs with NO script leg — skills, run by a model on a
    seat that holds the files. The merged branch cannot run them from here,
    so on that shape they stay due (the maintenance chain is PARTIAL there:
    ORCH2 fix pass 1, ruling R-ORCH2-2). Derived from the registry, never
    typed, so the record's list is the code's list.

    cr1#928: EMPTY today. Cleanup, weekly-insights and the monthly report
    were the last three; a merged-only seat has no fire on a seat that holds
    the files, so they never ran there. Each is a `DOOR_JOBS` row now
    (`skill_jobs_door`). A new job with no leg and no door row lands here,
    and the merged branch's `skill` rule still says what happens to it."""
    return [job for job in MAINTENANCE_JOBS if job_class(job) == "skill"]


# ---------------------------------------------------------------------------
# T3 FIRE3 MUST 4 (FIRE1 S-6, MAINTJOBS1 S-4) - a job run through the door is
# scored beside the data, never by whether a receipt showed up in the chat
# ---------------------------------------------------------------------------
#
# THE WALK. The merged fire listed `dedup-apply` as FAILED: it ran, found
# nothing stamped and - by its registry's own words - left no trace. The M2
# text told the fire to score "by its own validator", a read it cannot make
# through the door (no validator is on the read list), so the fire scored by
# receipt presence and called a correct quiet run a failure.

#: The three answers `score_door_job` gives, and the lists M3 files them in:
#: `completed` -> jobs_completed, `due` -> jobs_due only, `failed` ->
#: jobs_failed.
DOOR_JOB_OUTCOMES = ("completed", "due", "failed")

#: Jobs whose run with nothing to do leaves NO receipt by design and says so
#: in the registry (`dedup-apply`: "leaves NO trace on a run with nothing
#: stamped"). With no receipt and no refusal they are `completed`.
NOTHING_STAMPED_JOBS = frozenset({"dedup-apply"})


def _envelope_refused(envelope) -> bool:
    """A door envelope (or a `run_job` answer inside it) that says the job
    did not run: `ok: false`, `ran: false`, or a non-zero exit."""
    if not isinstance(envelope, dict):
        return False
    if envelope.get("ok") is False:
        return True
    result = envelope.get("result", envelope)
    if isinstance(result, dict):
        if result.get("ran") is False:
            return True
        code = result.get("returncode")
        if isinstance(code, int) and not isinstance(code, bool) and code != 0:
            return True
    return False


def _score_since(workspace_root, since_iso) -> Optional[_dt.datetime]:
    """The fire's start as a local naive datetime: `since_iso` when given,
    else the FIREGAP2 start marker this fire landed (`mark_fire_start`).
    None when neither parses - then no receipt can be proven to be THIS
    run's, and none is counted (the safe direction)."""
    text = since_iso
    if not text:
        try:
            marker = json.loads(_marker_path(workspace_root).read_text(
                encoding="utf-8"))
            text = marker.get("started_at") if isinstance(marker, dict) else None
        except Exception:  # noqa: BLE001
            text = None
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        parsed = _dt.datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return _to_local_naive(parsed)


def _realign_landed_since(workspace_root, since) -> bool:
    """T3 FIRE3 fix round 1 (REVIEW N-1): schedule-realign's door path writes
    no `pack_run`; what it owes after a call that succeeded is a
    `schedule_refreshed` row (`data.field == "cron_utc"`, `source_skill`
    `maintenance`, `plan_schedule_realign`) plus the trigger-map re-stamp.
    That row, landed at or after the fire's start, is the job's receipt.
    Read through `events_io` (`iter_receipts` skips the type)."""
    try:
        import events_io
        from receipts import event_dt
        from schedule_refresh import SCHEDULE_REFRESHED
        for ev in events_io.iter_events(workspace_root):
            if not isinstance(ev, dict) or ev.get("type") != SCHEDULE_REFRESHED:
                continue
            data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
            skill = ev.get("source_skill") or data.get("source_skill")
            if data.get("field") != "cron_utc" or skill != "maintenance":
                continue
            when = _to_local_naive(event_dt(ev))
            if when is not None and when >= since:
                return True
    except Exception:  # noqa: BLE001 - an unreadable ledger proves nothing
        return False
    return False


#: W2 SCORE2 MUST 2 (REVIEW_T3_FIRE3 N-4). The SCRIPT jobs whose registry
#: rows say they leave no trace on a quiet run (`question-expiry` 490,
#: `binding-gauge` 614, `daily-measure` 665). As script entries they have no
#: plan, so the M2 text's `nothing_due` is never true for them and a correct
#: quiet run scored `failed / no_receipt`. With no receipt and a call that
#: ran clean they are `completed / quiet_run`. A sibling of `QUIET_RUN_JOBS`,
#: not that set: it names `schedule-realign` (whose door path owes a
#: `schedule_refreshed` row, FIRE3 L-1) and not `daily-measure`, and DOORS1
#: pins its membership.
QUIET_SCRIPT_JOBS = frozenset({"question-expiry", "binding-gauge",
                               "daily-measure"})

#: cr1#760. Every job that leaves no receipt on a quiet run by design: a job
#: here listed completed with no receipt of its own stays completed. The one
#: exception to "a job with no receipt has no completion time".
QUIET_BY_DESIGN_JOBS = NOTHING_STAMPED_JOBS | QUIET_SCRIPT_JOBS | QUIET_RUN_JOBS


def _ran_clean(refused, envelope, nothing_due) -> bool:
    """The call is known to have run and not been refused: its plan said
    `nothing_due`, the fire said `refused: false` in so many words (the M2
    text's own field), or an envelope reads `ran: true` with returncode 0.
    An omitted `refused` proves nothing (a malformed call stays failed)."""
    if nothing_due or refused is False:
        return True
    if not isinstance(envelope, dict) or _envelope_refused(envelope):
        return False
    result = envelope.get("result", envelope)
    if not isinstance(result, dict) or result.get("ran") is not True:
        return False
    code = result.get("returncode")
    return isinstance(code, int) and not isinstance(code, bool) and code == 0


def score_door_job(workspace_root, job_id="", since_iso=None, *,
                   refused: Optional[bool] = None, envelope=None,
                   nothing_due: bool = False) -> dict:
    """Score ONE maintenance job the merged fire ran through the door - READ
    ONLY (on `workspace_access.RUN_HELPER_ALLOWLIST`).

    Answers `{job_id, outcome, why}`, `outcome` one of `DOOR_JOB_OUTCOMES`:
      * `due` / `skill_class_left_due` with `detail: "refused"` - W2 SCORE2
        MUST 1 (D-T2B-8, REVIEW_T2B_REBASE3 N-3): a `MERGED_SKILL_CLASS_JOBS`
        job the door refused or that crashed, on a merged seat (this
        process's environment; through the door the child carries the merged
        env), unless its own receipt landed since the start. The receipt
        writer (`merged_rescore`) would move it to due anyway; the scorer now
        says so first, so the fire's answer and its receipt agree. `detail`
        keeps the true refusal visible. On a legacy seat: as below;
      * `failed` / `refused` - the door refused the job or it did not run
        (`refused` true, or an `envelope` with `ok: false` / `ran: false` /
        a non-zero exit);
      * `completed` / `receipt` - the newest receipt of the job's OWN types
        (`receipts.RECEIPT_TYPES`) since the fire's start (`since_iso`, else
        the fire's start marker) says the job did its run
        (`_receipt_outcome`, cr1#760);
      * `failed` / `receipt_<status>` - that receipt says it did not
        (`blocked`, or a word this module does not know);
      * `due` / `receipt_skipped` - that receipt says it had nothing it could
        read: owed, not failing. A `MERGED_SKILL_CLASS_JOBS` job on a merged
        seat is left due either way: `due` / `skill_class_left_due` with the
        word in `detail`;
      * `completed` / `not_declared` - that receipt is a skip whose reason is
        that the workspace declares no such connector
        (`NOT_DECLARED_SKIP_REASONS`, cr1#1000): nothing is owed until one is
        added;
      * `completed` / `nothing_stamped` - a `NOTHING_STAMPED_JOBS` job with
        no receipt and no refusal (the registry's own words);
      * `completed` / `quiet_run` - a `QUIET_RUN_JOBS` job whose own plan or
        return said nothing was due (`nothing_due`), through
        `job_counts_as_complete`; or (W2 SCORE2 MUST 2) a `QUIET_SCRIPT_JOBS`
        job with no receipt whose call ran clean (`_ran_clean`);
      * `due` / `skill_class_left_due` - a `MERGED_SKILL_CLASS_JOBS` job with
        no receipt (D-6: never failed for not finishing here);
      * `failed` / `no_receipt` - anything else with no receipt, including a
        call that names no job (`job_id` defaults to "" so a malformed call
        answers the safe direction instead of raising through the door).
    Writes nothing."""
    job = str(job_id or "")
    out = {"job_id": job, "outcome": "failed", "why": "no_receipt"}
    did_refuse = bool(refused) or _envelope_refused(envelope)
    # SCORE2 MUST 1: a skill-class job on a merged seat is left due whatever
    # the door answered, so its refusal falls through to the receipt read.
    left_due_anyway = (did_refuse and job in MERGED_SKILL_CLASS_JOBS
                       and merged_seat())
    # cr1#1801: a capture refused while a one-meeting write-up held its
    # receipt is owed, not failed: its cursor stayed, and the next pass reads
    # the same meetings again (each one processed is skipped).
    if did_refuse and job == "meeting-capture":
        try:
            import task_timings as _tt

            # the refusal itself, read exactly (review of #2466, NIT): the
            # newest capture-receipt call since this fire's start was the
            # door's held refusal, never "a hold is open now"
            import time as _time

            start = _score_since(workspace_root, run_start_iso(since_iso) or since_iso)
            lo = start.timestamp() if start is not None else _time.time() - _tt.writeup_hold_s()
            held = _tt.capture_held_between(workspace_root, lo, _time.time() + 60)
        except Exception:  # noqa: BLE001 - no hold seen, scored as before
            held = False
        if held:
            out.update(outcome="due", why=_tt.HELD_FOR_WRITEUP_WHY)
            return out
    if did_refuse and not left_due_anyway:
        out["why"] = "refused"
        return out
    # cr1#1276: the plan's `run_start` token is read for the run's start. On
    # a typed run any other `since_iso` is a cutoff the caller chose: it is
    # refused, no receipt is counted by it, and the job is left due (owed,
    # never booked failed for work it may have done).
    token_iso = run_start_iso(since_iso)
    if token_iso is not None:
        since_iso = token_iso
    elif since_iso and _typed_run_env():
        out.update(outcome="due", why="refused", detail=SINCE_REFUSED_DETAIL)
        return out
    since = _score_since(workspace_root, since_iso)
    if since is not None:
        try:
            from receipts import RECEIPT_TYPES, iter_receipts
            types = (RECEIPT_TYPES.get(job) or {}).get("types") or frozenset()
            rows = iter_receipts(workspace_root, task_ids=[job])
        except Exception:  # noqa: BLE001 - an unreadable ledger proves nothing
            types, rows = frozenset(), []
        newest = None
        for row in rows:  # oldest first, so the last match is the newest
            when = _to_local_naive(row.get("dt"))
            if row.get("type") in types and when is not None and when >= since:
                newest = row
        if newest is not None:
            status = newest.get("status")
            reason = _skip_reason_of(newest)
            outcome = _receipt_outcome(status, reason)
            if _skipped_not_declared(status, reason):
                # cr1#1000: no such connector is declared, so nothing is owed.
                out.update(outcome="completed", why=NOT_DECLARED_WHY)
            elif outcome == "completed":
                out.update(outcome="completed", why="receipt")
            elif (outcome == "failed" and job in MERGED_SKILL_CLASS_JOBS
                  and merged_seat()):
                out.update(outcome="due", why="skill_class_left_due",
                           detail=str(status))
            else:
                out.update(outcome=outcome, why=f"receipt_{status}")
            return out
        if job == "schedule-realign" and _realign_landed_since(workspace_root,
                                                               since):
            out.update(outcome="completed", why="receipt")
            return out
    if left_due_anyway:
        out.update(outcome="due", why="skill_class_left_due", detail="refused")
        return out
    if job in NOTHING_STAMPED_JOBS:
        out.update(outcome="completed", why="nothing_stamped")
    elif job in QUIET_SCRIPT_JOBS and _ran_clean(refused, envelope,
                                                 nothing_due):
        # SCORE2 MUST 2: a quiet script run is not a phantom failure.
        out.update(outcome="completed", why="quiet_run")
    elif job_counts_as_complete(job, receipt_validated=False,
                                run_reported_nothing_due=bool(nothing_due)):
        out.update(outcome="completed", why="quiet_run")
    elif job in MERGED_SKILL_CLASS_JOBS:
        out.update(outcome="due", why="skill_class_left_due")
    return out


def _score_steps(pair: str, since: Optional[str] = None) -> str:
    """M2's scoring rule for every `script` and `door` entry (MUST 4).

    `since` (cr1#929) is the placeholder for the run's start on a fire that
    lands no start marker - the typed run, scored from its plan's `now`, so
    a scheduled fire's older receipts are never counted as this run's. None
    is the scheduled text, byte for byte (the scorer reads the marker)."""
    since_arg = ('"since_iso": "' + since + '", ') if since else ""
    return (
        "    SCORE each `script` and `door` entry the same way, after its "
        "write, by this answer - never by whether a receipt appeared in "
        "this chat:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"job_id": "<the entry\'s job_id>", '
                  '"nothing_due": <true only when its plan said nothing_due>, '
                  '"refused": <true when its write answered ok false, ran '
                  'false, or a non-zero returncode>, ' + since_arg +
                  '"workspace_root": '
                  '"<WS>"}, "name": '
                  '"maintenance_dispatcher:score_door_job"}') +
        "      `outcome` completed -> jobs_completed; due -> jobs_due only; "
        "failed -> jobs_failed.\n"
        # W2 SCORE2 MUST 1 (D-T2B-8): the scorer answers `due` for this class
        # itself, so the fire's lists and its receipt agree. cr1#948: no job
        # is in the class today, so the sentence is not said.
        + (("      A skill-class job ("
            + ", ".join(sorted(MERGED_SKILL_CLASS_JOBS)) +
            ") on this shape is left due whatever the door answered: its "
            "answer is due, and it is filed in jobs_due, never in "
            "jobs_failed.\n") if MERGED_SKILL_CLASS_JOBS else "")
    )


#: R8 S3 (cr1#2446) is OFF in 6.12.22: the registered Maintenance prompt does
#: not try the script first until a person has checked it on the owner's seat.
#: Turn it on by setting this True in its own release. MAINTSCRIPT1 pins it.
SCRIPT_FIRST_ON = False


def merged_branch_steps(writer_id: Optional[str] = None,
                        writer_derivation: Optional[str] = None, *,
                        workspace_path: Optional[str] = None,
                        script_first: Optional[bool] = None) -> str:
    """The maintenance prompt's MERGED-SEAT branch, rendered (ORCH2).

    On the Require-this-computer shape the maintenance fire runs where the
    files are NOT: every in-process step of the legacy prompt opens nothing
    there. This branch is the same fire through the access layer — the
    due-jobs question through the read door (`catch_up_plan`, HEAL1's), each
    script job through the write door (`run_job`, one entry for the whole
    registry), and the ONE `maintenance_run` receipt composed beside the data
    by its own writer and landed through `append_jsonl`. Composed into the
    registered prompt by `schedule_config.compose_silent_task_prompt`; the
    legacy steps below it are untouched and remain the legacy seat's path.

    Its HEAD is the canonical v6 Access preamble and the rendering rule
    (`MERGED_RENDER_RULE`): this prompt is registered standalone, so without
    them the branch below named a `CR_ENV` nothing had resolved and a device
    shell nothing had said how to reach (review F-4). The branch is PARTIAL
    by design: script jobs run through the door; the skill jobs
    (`skill_jobs_left_due()`) are left due for a seat that holds the files.

    THE PAIR IS BAKED IN (MF-26, the merge-fix reader's R-1). `plan` derives
    the writer pair in this session only while `CR_DEVICE_WORKSPACE` is still
    exported in the same shell - and "no earlier export survived" is a real
    shape. With no pair every writer refuses, no `maintenance_run` lands and
    the chain goes receipt-dark. So the REGISTERING seat's pair (handed in by
    the caller from `schedule_config.silent_prompt_pair` - never read from the
    synced identity file here, D-1) goes in front of `python3` on the render
    form and on every M line, through `writer_identity.bake_pair`. Both or
    neither: a half or malformed pair is `ValueError(BAD_PAIR_LINE)`. No pair
    -> today's text, byte for byte (every seat with no pair to hand).

    T2 FIRE1 MUST 1: a baked branch opens with `folder_step(workspace_path)`
    (F0). `workspace_path` is ignored with no pair: the pair-less text stays
    today's, byte for byte.

    R8 S3: the baked branch tries the Maintenance script first
    (`_script_first_steps`, between M0 and M1) and falls back to M1-M3,
    which follow it unchanged. `script_first=False` is the branch without
    that block, byte for byte (MAINTSCRIPT1 pins it); the pair-less text
    never carries it. Unset, `script_first` follows `SCRIPT_FIRST_ON`.
    """
    if script_first is None:
        script_first = SCRIPT_FIRST_ON
    baked = writer_id is not None or writer_derivation is not None
    if baked:
        # MAINTJOBS1 - the merged shape's branch is the BAKED one (a pair is
        # handed in only by a registering merged seat); every change below
        # is gated on it, and the pair-less text is today's, byte for byte.
        # T2 FIRE1 MUST 1: the baked branch OPENS with F0 (the folder
        # request), before the preamble and every access-layer line.
        from writer_identity import bake_pair
        return bake_pair(folder_step(workspace_path)
                         + _baked_branch_text(_pair_vars(), script_first=script_first),
                         writer_id, writer_derivation)
    pair = ""
    text = (
        "ACCESS PREAMBLE (CONTRACT Rule 22 v6) - run this block first, on "
        "every seat; it resolves PLUGIN_ROOT and CR_ENV, and WORKSPACE on a "
        "seat whose files are on this filesystem:\n"
        "```bash\n" + access_preamble_block() + "\n```\n"
        + _merged_render_rule(pair) + (BAKED_PAIR_RULE if baked else "") +
        "WHERE THE FILES ARE decides which branch runs. When the Access "
        "preamble resolves CR_ENV=merged_cloud, or the workspace is reached "
        "through the device tools, the files are on the customer's machine "
        "and steps 0-4 below open nothing here: run THIS branch (M1-M3) "
        "instead, every verb rendered by `workspace_access.py plan <verb>` "
        "and pasted verbatim, INCLUDING the variables in front of python3 "
        "(they carry the writer identity and CR_FIRED_VIA=scheduled to the "
        "host that holds the data). Never run a job's command in this "
        "session's own shell, never `python3 -c` against the workspace, "
        "never compose a receipt by hand.\n"
        "M1. Ask what is due, beside the data:\n"
        f"    {pair}{_PLAN_HEAD} run_helper --json "
        "'{\"args\": {\"surface\": \"maintenance\", \"workspace_root\": "
        "\"<WS>\"}, \"name\": \"maintenance_dispatcher:catch_up_plan\"}'\n"
        "    `reason` root_blocked -> step 1's registration sentence, no "
        "maintenance receipt; write this fire's one stop record (cr1#1466 "
        "F-8), then "
        "STOP:\n"
        f"    {pair}{_PLAN_HEAD} run_writer --json "
        "'{\"args\": {\"abort_code\": \"root_blocked\", \"task_id\": "
        "\"maintenance\", \"workspace_root\": \"<WS>\"}, \"name\": "
        "\"receipts:log_fire_stopped\"}'\n"
        "    If this write is refused, STOP anyway.\n"
        "    Otherwise ONE field decides, `verdict`: `skip_served` "
        "-> this slot was already served or another fire holds it: run M3 "
        "with empty lists and \"skipped_min_gap\": true, then exit silently. "
        "`nothing_due` -> run M3 with empty lists and \"skipped_min_gap\": "
        "false, then exit silently. `run` -> M2.\n"
        "M2. For each entry in `jobs`, in order, one at a time: an entry "
        "whose `leg` is non-empty runs through the WRITE door -\n"
        f"    {pair}{_PLAN_HEAD} run_writer --json "
        "'{\"args\": {\"job_id\": \"<the entry's job_id>\", "
        "\"workspace_root\": \"<WS>\"}, \"name\": "
        "\"maintenance_dispatcher:run_job\"}'\n"
        "    The job writes its own receipt through its own writer; score it "
        "exactly as step 3 says (job_counts_as_complete over its own "
        "validator's answer). An entry whose `leg` is empty is a SKILL: it is "
        "not run from here on this shape - leave it due (in jobs_due, in "
        "neither jobs_completed nor jobs_failed) for a fire on a seat that "
        "holds the files. `refused_container` entries stay due the same "
        "way.\n"
        "M3. ONE maintenance_run receipt, composed beside the data by its "
        "own writer, then landed through the one door:\n"
        f"    {pair}{_PLAN_HEAD} run_helper --json "
        "'{\"args\": {\"fired_via\": \"scheduled\", \"jobs_completed\": "
        "[<ids>], \"jobs_due\": [<ids>], \"jobs_failed\": [<ids>], "
        "\"skipped_disabled\": [<from the plan>], \"skipped_min_gap\": false, "
        "\"triggered_by\": null, \"windows\": " + M3_WINDOWS_PLACEHOLDER + ", "
        "\"workspace_root\": \"<WS>\"}, \"name\": "
        "\"morning_brief_helpers:plan_maintenance_receipt\"}'\n"
        "    When a job was left due for want of its connector in this run, "
        "add `connectors_unreachable` to those args: the list of those "
        "connectors' categories. When a tool search loaded no tool even on "
        "its retry, add `searches_empty` to those args: {<category>: [<each "
        "such search, quoted>]}.\n"
        f"    {pair}{_PLAN_HEAD} append_jsonl --json "
        "'{\"holder\": \"maintenance\", \"rel\": \"_hq/data/events.jsonl\", "
        "\"rows\": [<every row in rows from the receipt answer above, in "
        "order>]}'\n"
        "Otherwise - a legacy or local seat, whose files are on this "
        "filesystem - run steps 0-4 below exactly as written.\n\n"
    )
    return text


def _m_line(pair: str, verb: str, payload: str) -> str:
    """One M-branch verb line: four spaces, the pair, the rendered head."""
    return f"    {pair}{_PLAN_HEAD} {verb} --json '{payload}'\n"


#: cr1#977 - the registered task's run mode, decided at M0 (`_run_mode_step`)
#: and written where the legacy steps write it: `<fired_via>`.
FIRE_RUN_MODE = "<fired_via>"
FIRE_RUN_VARS = "CR_FIRED_VIA=" + FIRE_RUN_MODE


#: cr1#977 (owner ruling 2026-11-19, fork C): the words M0 uses for a press.
#: A press of the task's Run button or the Hub's Go reaches the session as
#: the same prompt with no message (cr1#651 took the only text away: a fire
#: that carries text starts without the device tools), so no run can tell a
#: press from the scheduler's fire. The label is not claimed: a run with no
#: person's message is this task's own fire, `scheduled`, and the receipt's
#: slot fields say where it landed against its slot. A fire more than 20
#: minutes after its slot is never that slot's twin (`_check_min_gap`), so a
#: press then runs; inside the window it stands down behind the served slot,
#: and behind a fire still in flight, until the in-flight ruling on cr1#1464.
PRESS_UNTOLD = (
    "A press of this task's Run button or the Hub's Go sends no message, "
    "so this run cannot tell it from the scheduler's fire and never guesses "
    "one: it is `scheduled`, this task's own fire, and the receipt's "
    "`fired_at_slot` and `slot_delta_minutes` (measured when the receipt "
    "lands) say where it landed against its slot.")


def _run_mode_step() -> str:
    """M0 - the run mode, before any line is rendered (cr1#977). On the
    merged branch, which skips steps 0-4: `manual` only for a session with a
    person's message in it; otherwise this task's own fire (`PRESS_UNTOLD`)."""
    return (
        "M0. THE RUN MODE, before any line below is rendered (this prompt is "
        "not evidence of it either way): `manual` only if a person's own "
        "message exists anywhere in this session (typed in this chat); "
        "otherwise `scheduled`. " + PRESS_UNTOLD + " Hold the word as `"
        + FIRE_RUN_MODE
        + "` and write it wherever `" + FIRE_RUN_MODE + "` stands below: in "
        "front of python3 on every rendered line, in M1's args and on M3's "
        "receipt.\n"
    )


#: R8 S3: the script's own render line. The runtime root is named in full on
#: it (cr1#2157: a fresh device shell defines no variable for it).
SCRIPT_RENDER = ('cd "$PLUGIN_ROOT" && ' + FIRE_RUN_VARS + ' CR_STAGED_ROOT="<the discovery\'s '
                 'staged_root>" {pair}python3 shared/scripts/workspace_access.py plan script '
                 'maintenance_script <verb> --json \'<args>\'')


def _script_first_steps(pair: str) -> str:
    """R8 S3: the script path, tried before M1. It does in code, on the
    computer, what M1-M3 say for every job but those only a model can run,
    which it hands back one at a time as parts run by their own M2 blocks
    below. Any doubt is a fallback: M1-M3 below, as written, with the
    fire's id carried into M1 so the fallback holds this fire's slot.
    The turn list's longer form is
    references/orchestrator-maintenance-script.md."""
    line = SCRIPT_RENDER.replace("{pair}", pair)
    return (
        "S. THE SCRIPT FIRST (R8). Before M1, run this fire through "
        "`maintenance_script.py` on the computer. Each step is ONE line "
        "rendered in this session, then pasted into "
        "`mcp__remote-devices__device_bash` unchanged:\n"
        "    " + line + "\n"
        "    It prints the line for the computer, or `DEVICE_REFUSED`. The "
        "computer answers ONE line, `SCRIPT maintenance <verb> {...}`: do "
        "what its `next` says, and nothing else.\n"
        "    S1. `boot`, args {}. `next` claim -> S2.\n"
        "    S2. `claim`, args {\"nonce\": \"<boot's nonce>\"}. When its "
        "`check_listing` is true, do M1b below (ITS OWN CHAT AND THE OTHERS) "
        "now, exactly as written. `next` done -> the fire is over (the script "
        "landed its stop record or its skip receipt); end. `next` finish -> "
        "S5. `next` run -> S3.\n"
        "    S3. `run`, args {\"run_id\": \"<claim's run_id>\"}, again while "
        "it answers `run`. `next` part -> S4; `next` finish -> S5.\n"
        "    S4. For each entry of the last `run` answer's `parts`, in order: "
        "follow that job's block in M2 below, with the part's `plan` as its "
        "PLAN answer (when `plan` is null, run its PLAN line), its CONNECTOR "
        "or COMPOSE step and its WRITE lines exactly as written; where the "
        "block says \"Score it with score_door_job (SCORE below)\", do not "
        "go to SCORE or M3: come back here and render `part`. Render `part` with {\"arg\": \"<its code>__<word>\", "
        "\"run_id\": \"<run_id>\"}, the word one of: `wrote` (its writer ran, "
        "a skip receipt included), `refused` (its write answered ok false, "
        "ran false or a non-zero returncode), `quiet` (its plan said "
        "nothing_due), `due` (its block left it due). `next` part -> the "
        "next entry; `next` finish -> S5.\n"
        "    S5. `finish`, args {\"run_id\": \"<run_id>\"}: it lands the ONE "
        "maintenance_run receipt; `next` done -> end. When a part's block "
        "said to name a category under `connectors_unreachable` or a search "
        "under `searches_empty`, render it with {\"m3\": true, \"run_id\": "
        "\"<run_id>\"} instead: it lands nothing and answers `next` m3 with "
        "`m3_args`; run M3 below with exactly those args plus those two, "
        "then end. When M3's own line is refused or its append answers ok "
        "false, end all the same and render nothing more: the script's run "
        "is over, each job's receipt stands, and the next fire's M1 plans "
        "what is still owed.\n"
        "    `next` retry -> render the same step once more. `next` fallback, "
        "`DEVICE_REFUSED`, or an answer that is not that one line -> end the "
        "script: when an answer of this run carried a `run_id`, render "
        "`fail` with {\"arg\": \"stopped\", \"run_id\": \"<run_id>\"} (when that "
        "answers `next` done, the fire's receipt already landed: end; `next` "
        "m3 -> M3 as in S5 with its `m3_args`); else, when `boot` answered a "
        "`nonce`, `stop` with {\"arg\": \"stopped\", \"nonce\": \"<boot's nonce>\"}; "
        "when `boot` never answered (a runtime without the script refuses its "
        "line), neither. "
        "Then run M1 below and on, as written, carrying the `fire_id` of the "
        "last script answer that had one as \"fire_id\" in M1's args. "
        "Nothing the script did is undone or done twice: each job it ran "
        "wrote its own receipt, so M1 plans only what is still owed.\n"
    )


def _baked_branch_text(pair: str, *, script_first: bool = False) -> str:
    """The merged branch as a registering merged seat bakes it (MAINTJOBS1).

    Differences from the pair-less text, each gated on the pair:
      * M1 keys on ONE field, `verdict` (MUST 1, R-RW3-7), and lands the
        fire-start marker the read door held (`mark_fire_start`);
      * M2 runs each job by its `class` - `script` through `run_job`, `door`
        through its own plan helper, connector step and writer (MUST 2),
        `skill` left due;
      * M3 composes with `skipped_min_gap` from the verdict.

    cr1#977: the run mode is decided first (M0) and rides every line - in
    front of python3, in M1's args and on M3's receipt - instead of a fixed
    `scheduled`. A run with a person's own message in it is `manual`; a
    press of the Run button or the Hub's Go sends none and is this task's
    own fire (`PRESS_UNTOLD`, owner ruling 2026-11-19). A manual run lands no
    start marker, so its scorer reads the plan's now.
    """
    return (
        "ACCESS PREAMBLE (CONTRACT Rule 22 v6) - run this block first, on "
        "every seat; it resolves PLUGIN_ROOT and CR_ENV, and WORKSPACE on a "
        "seat whose files are on this filesystem:\n"
        "```bash\n" + access_preamble_block() + "\n```\n"
        + _merged_render_rule(pair, FIRE_RUN_VARS) + BAKED_PAIR_RULE +
        "WHERE THE FILES ARE decides which branch runs. When the Access "
        "preamble resolves CR_ENV=merged_cloud, or the workspace is reached "
        "through the device tools, the files are on the customer's machine "
        "and steps 0-4 below open nothing here: run THIS branch (M1-M3) "
        "instead, every verb rendered by `workspace_access.py plan <verb>` "
        "and pasted verbatim, INCLUDING the variables in front of python3 "
        "(they carry the writer identity and this run's mode, "
        + FIRE_RUN_VARS + ", to the "
        "host that holds the data). Never run a job's command in this "
        "session's own shell, never an improvised python body against the "
        "workspace, "
        "never compose a receipt by hand.\n"
        + _run_mode_step()
        + (_script_first_steps(pair) if script_first else "") +
        "M1. Ask what is due, beside the data:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"fired_via": "' + FIRE_RUN_MODE + '", '
                  '"surface": "maintenance", "workspace_root": '
                  '"<WS>"}, "name": "maintenance_dispatcher:catch_up_plan"}') +
        _own_chat_steps(pair) +
        "    ONE field decides: `verdict`. Never decide from `staleness`, "
        "`min_gap` or `catch_up` - they explain the verdict and never "
        "overrule it.\n"
        "    `skip_served` -> this slot was already served or another fire "
        "holds it: run M3 with empty "
        "lists and \"skipped_min_gap\": true, then end.\n"
        "    `root_blocked` -> run nothing; write this fire's one stop record "
        "(cr1#1466 F-8: system health then names the reason, not only that "
        "the task is late), then end:\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"abort_code": "root_blocked", "task_id": '
                  '"maintenance", "workspace_root": "<WS>"}, "name": '
                  '"receipts:log_fire_stopped"}') +
        "    `nothing_due` or `run` -> when `fire_marker.held` is true, land "
        "this fire's start marker first, carrying the plan's `fire_id` (a "
        "repeat of M1 by this same fire carries it too, as \"fire_id\" in "
        "its args):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"fire_id": "<the plan\'s fire_id>", '
                  '"workspace_root": "<WS>"}, "name": '
                  '"maintenance_dispatcher:mark_fire_start"}') +
        "    Its answer `claimed` false -> another fire holds this slot: run "
        "M3 with empty lists and \"skipped_min_gap\": true, then end. "
        "Otherwise `nothing_due` -> run M3 with empty lists and "
        "\"skipped_min_gap\": false, then end; `run` -> M2.\n"
        + _m2_jobs_block(pair) +
        "    On a `manual` run (M0) no start marker is landed, so add "
        "\"since_iso\": \"" + TYPED_SINCE_PLACEHOLDER + "\" to the args "
        "of every SCORE call above.\n"
        "M2b. On `run`, after the jobs, sweep the lock litter (moves only, "
        "never a delete; a file it cannot move is named in its `left`):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"cleanup_actions:sweep_lock_litter"}')
        + _stale_typed_clear_line(pair) +
        "M3. ONE maintenance_run receipt, composed beside the data by its "
        "own writer, then landed through the one door:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"fired_via": "' + FIRE_RUN_MODE + '", '
                  '"jobs_completed": '
                  '[<ids>], "jobs_due": [<ids>], "jobs_failed": [<ids>], '
                  '"skipped_disabled": [<from the plan>], "skipped_min_gap": '
                  'false, "triggered_by": null, "windows": '
                  + M3_WINDOWS_PLACEHOLDER + ', '
                  '"workspace_root": "<WS>"}, '
                  '"name": "morning_brief_helpers:plan_maintenance_receipt"}') +
        "    When a job was left due for want of its connector in this run, "
        "add `connectors_unreachable` to those args: the list of those "
        "connectors' categories. When a tool search loaded no tool even on "
        "its retry, add `searches_empty` to those args: {<category>: [<each "
        "such search, quoted>]}. When the plan carries a `fire_id`, add "
        "\"fire_id\": \"<the plan's fire_id>\" to those args too (cr1#977: it "
        "names this fire's receipt, so a later fire in the same slot can "
        "tell this fire finished).\n" +
        _m_line(pair, "append_jsonl",
                '{"holder": "maintenance", "rel": "_hq/data/events.jsonl", '
                '"rows": [<every row in rows from the receipt answer above, in '
                'order>]}') +
        "    Then the run ends.\n"
        + final_response_rule() +
        "Otherwise - a legacy or local seat, whose files are on this "
        "filesystem - run steps 0-4 below exactly as written.\n\n"
    )


def _m2_jobs_block(pair: str, since: Optional[str] = None,
                   fire: str = MAINT_FIRE) -> str:
    """M2 itself - every job by its `class`, each `door` job's plan,
    connector step and writer, and the scorer - shared by the scheduled
    branch and the typed one (cr1#929), so a typed `run maintenance` runs
    every job exactly as the fire does. `since` goes to `_score_steps`;
    `fire` names the staging folder (cr1#955: the typed run's own)."""
    return (
        "M2. For each entry in `jobs`, in order, one at a time, by its "
        "`class`. `script` runs through the WRITE door -\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"job_id": "<the entry\'s job_id>", '
                  '"workspace_root": "<WS>"}, "name": '
                  '"maintenance_dispatcher:run_job"}') +
        "    The job writes its own receipt through its own writer; score it "
        "with score_door_job (SCORE below). `skill` is not run from here on "
        "this shape - "
        "leave it due (in jobs_due, in neither jobs_completed nor "
        "jobs_failed) for a fire on a seat that holds the files. "
        "`refused_container` entries stay due the same way.\n"
        + _door_job_steps(pair, fire) + _score_steps(pair, since)
    )


#: cr1#929 - the run mode a typed `run maintenance` renders every line with:
#: a person asked (`manual`), through this surface. The device child reads
#: both, so each job's own receipt says a typed run caused it.
TYPED_SURFACE = "run-maintenance"
TYPED_RUN_VARS = "CR_FIRED_VIA=manual CR_TRIGGERED_BY=" + TYPED_SURFACE

#: cr1#929 - the placeholder the typed branch's scorer is handed: the plan's
#: own `now`, the run's start. A typed run lands no start marker.
TYPED_SINCE_PLACEHOLDER = "<the plan's run_start>"

#: cr1#1276: a manual plan's `run_start` is this run's start as a token the
#: scorer can tell from a time a caller typed (`catchup.run_start_token`). A
#: typed run's scorer refuses any other `since_iso`, so no cutoff is chosen.
#: The scorer's `detail` when it refuses one.
SINCE_REFUSED_DETAIL = "since_iso_not_from_plan"


def run_start_token(iso: str) -> str:
    """The plan's `run_start` for a manual run (cr1#1276)."""
    from catchup import run_start_token as _token
    return _token(iso)


def run_start_iso(token) -> Optional[str]:
    """The start a `run_start` token carries, or None (`catchup.
    run_start_iso`: not minted by a plan, edited, or too old)."""
    from catchup import run_start_iso as _iso
    return _iso(token)


def _typed_run_env() -> bool:
    """A typed `run maintenance` (cr1#1276), by `CR_TRIGGERED_BY`."""
    try:
        from receipts import _triggered_by_env
        return _triggered_by_env() == TYPED_SURFACE
    except Exception:  # noqa: BLE001
        return False


def _typed_branch_text() -> str:
    """The typed `run maintenance` on a merged seat (cr1#929): the
    registered task's merged branch adapted for a manual fire.

    On 2026-11-08 a typed run on a merged seat called no connector at all:
    the cleanup skill said "under identical rules to the registered task
    prompt" and carried none of that prompt's per-job steps, so the chat ran
    job scripts in a shell, set the writer identity by hand and scored jobs
    by exit code. This text is that prompt's M2 (`_m2_jobs_block`, the same
    function) with three differences, each because a person asked:
      * M1 asks `catch_up_plan` with surface `run-maintenance` and the
        manual run mode: no verdict, no fire-start marker, no gap guard
        (`_check_min_gap` exempts manual), and nothing to switch back on;
      * the scorer reads the plan's `now` as the run's start;
      * M3 composes a `manual` receipt naming the plan's `triggered_by`,
        writes none when nothing ran, and hands it to the skill's composer
        instead of closing silently.
    The writer identity is this chat's own, derived where it is rendered
    (no baked pair: a typed chat has its account)."""
    pair = ""
    return (
        "TYPED RUN ON A MERGED SEAT (cr1#929). A person typed the words and "
        "the files are on their computer, so this run is the registered "
        "Maintenance task's own merged branch, adapted for a manual fire: "
        "run T1-T3 below and nothing else, every verb rendered by "
        "`workspace_access.py plan <verb>` and pasted verbatim, INCLUDING the "
        "variables in front of python3 (they carry this chat's writer "
        "identity and " + TYPED_RUN_VARS + " to the host that holds the "
        "data). Never run a job's command in this session's own shell or on "
        "the device by hand, never an improvised python body against the "
        "workspace, never set a writer identity yourself, never score a job "
        "by its exit code, never compose a receipt by hand.\n"
        + _merged_render_rule(pair, TYPED_RUN_VARS) +
        "T1. Ask what is due, beside the data, as a manual fire - a person "
        "asked, so no gap guard binds and no fire-start marker is landed:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"surface": "' + TYPED_SURFACE + '", '
                  '"workspace_root": "<WS>"}, "name": '
                  '"maintenance_dispatcher:catch_up_plan"}') +
        "    Hold the answer as `plan`; its `fired_via` is `manual`. "
        "`refused_line` set -> say it once, plainly, in step 5. `catch_up` "
        "false (`reason` nothing_due, root_blocked or a refusal) -> run "
        "nothing and write NO receipt: step 5 with `receipt` None. "
        "`catch_up` true -> T2, keeping the plan's `run_start` (this run's "
        "start, a token; the scorer reads it, copied exactly, never a time "
        "of your own).\n"
        "T2. The registered task's M2, exactly as it runs there, but every "
        "staged batch lands in this run's own folder (`\"fire\": \""
        + TYPED_FIRE + "\"` on each stage, write and clear line, as "
        "written), so a scheduled fire at the same time never clears or "
        "overwrites it:\n"
        + _m2_jobs_block(pair, TYPED_SINCE_PLACEHOLDER, TYPED_FIRE) +
        "    After the jobs, sweep the lock litter (moves only, never a "
        "delete; a file it cannot move is named in its `left`):\n"
        + _m_line(pair, "run_writer",
                  '{"args": {"workspace_root": "<WS>"}, "name": '
                  '"cleanup_actions:sweep_lock_litter"}')
        + _stale_typed_clear_line(pair) +
        "T3. ONE maintenance_run receipt, composed beside the data by its "
        "own writer, then landed through the one door:\n"
        + _m_line(pair, "run_helper",
                  '{"args": {"fired_via": "manual", "jobs_completed": '
                  '[<ids>], "jobs_due": [<ids>], "jobs_failed": [<ids>], '
                  '"skipped_disabled": [<from the plan>], "skipped_min_gap": '
                  'false, "triggered_by": "' + TYPED_SURFACE + '", "windows": '
                  + M3_WINDOWS_PLACEHOLDER + ', '
                  '"workspace_root": "<WS>"}, '
                  '"name": "morning_brief_helpers:plan_maintenance_receipt"}') +
        "    When a job was left due for want of its connector in this run, "
        "add `connectors_unreachable` to those args: the list of those "
        "connectors' categories (only a connector that did not load; a read "
        "that answered is never unreachable). When a tool search loaded no "
        "tool even on its retry, add `searches_empty` to those args: "
        "{<category>: [<each such search, quoted>]}.\n" +
        _m_line(pair, "append_jsonl",
                '{"holder": "maintenance", "rel": "_hq/data/events.jsonl", '
                '"rows": [<every row in rows from the receipt answer above, in '
                'order>]}') +
        "    Hold the first of those rows as `receipt` and go on to step 5: "
        "the reply comes from the composer, never a `" + SILENT_CLOSE_LINE
        + "` and never this text read back.\n"
    )


def typed_maintenance_branch(workspace_root=None) -> dict:
    """The steps a typed `run maintenance` follows on a merged seat
    (cr1#929) - READ ONLY, on `workspace_access.RUN_HELPER_ALLOWLIST`.

    The cleanup skill's Step 0 asks this through the read door and follows
    `text` verbatim, so the steps come from the runtime that will run them
    and cannot drift from the registered prompt's: M2 is the same function
    (`_m2_jobs_block`). `workspace_root` is accepted for the door's shape
    and not read. Writes nothing."""
    return {"surface": TYPED_SURFACE, "fired_via": "manual",
            "text": _typed_branch_text()}


def _door_job_steps(pair: str, fire: str = MAINT_FIRE) -> str:
    """M2's `door` entries, one sub-step block per `DOOR_JOBS` row, in
    registry order (MAINTJOBS1 MUST 2). Empty until a door job exists.

    cr1#955: a job that stages its batch (`MAINT_STAGE_WRITER` among its
    `writers`) is handed `fire`, the folder it stages in; the default is
    the scheduled fire's text, byte for byte, and a typed run passes
    `TYPED_FIRE`.

    cr1#979: a typed run left mail, meetings and chat due with their
    connectors loaded ("I chose to leave these three for later"). The header
    now makes a loaded connector's step mandatory, and says a job left due
    makes the run partial (`PARTIAL_RUN_STATUS`)."""
    if not DOOR_JOBS:
        return ""
    out = ("    `door` runs in three sub-steps, each job its own: its PLAN "
           "beside the data (a read), its CONNECTOR step here in this "
           "session, and its WRITER through the write door, which lands the "
           "job's rows and its own receipt under this task's identity. A "
           "`door` job whose connector is not in this run stays due exactly "
           "like a `skill` entry. A due `door` job whose connector IS in this "
           "run runs its CONNECTOR step now, every time: it is never left due "
           "for later, for a later run, for time or by choice (cr1#979). It "
           "is left due only when its tool search found no tool loaded or its "
           "read errored, as its own steps say. A connector job left due with "
           "no receipt of its own means the run is recorded partial, not "
           "complete. " + CONNECTOR_ONCE_RULE + "\n")
    for job_id in MAINTENANCE_JOBS:
        spec = DOOR_JOBS.get(job_id)
        if spec:
            if MAINT_STAGE_WRITER in (spec.get("writers") or ()):
                out += spec["steps"](pair, fire)
            else:
                out += spec["steps"](pair)
    return out


def _quoted(value) -> str:
    """A workspace path as one shell word. A basename with a space in it is
    the ordinary case here, not the exotic one."""
    text = str(value)
    return text if (text and " " not in text) else '"' + text + '"'


#: MAINTJOBS1 MUST 1 (R-RW3-7, "one answer"). The ONE field a scheduled
#: maintenance fire obeys. Every other field on a scheduled plan explains it
#: and never contradicts it: `jobs` is empty on every verdict but `run`, and
#: `catch_up` is true exactly when the verdict is `run`.
VERDICT_RUN = "run"
VERDICT_SKIP_SERVED = "skip_served"
VERDICT_ROOT_BLOCKED = "root_blocked"
VERDICT_NOTHING_DUE = "nothing_due"
SCHEDULED_VERDICTS = (VERDICT_RUN, VERDICT_SKIP_SERVED, VERDICT_ROOT_BLOCKED,
                      VERDICT_NOTHING_DUE)

#: The surface a scheduled fire's plan is asked for. Only the maintenance
#: task's own question becomes a SCHEDULED plan; a typed brief, an end of day
#: or a weekly recap stays a catch-up whatever run mode its own fire carries.
SCHEDULED_PLAN_SURFACES = frozenset({"run-maintenance"})


def _plan_fired_via(explicit) -> Optional[str]:
    """`scheduled` when the fire says so - the argument, else the run mode
    the door forwards (`CR_FIRED_VIA`); None otherwise (today's answer).
    cr1#977: an argument that names no run mode (a placeholder left unfilled)
    is not an answer, and the environment's word decides."""
    word = explicit if _named_run_mode(explicit) else os.environ.get("CR_FIRED_VIA")
    return "scheduled" if str(word or "").strip().lower() == "scheduled" else None


def _named_run_mode(explicit) -> Optional[str]:
    """`scheduled` or `manual` when the argument names one, else None."""
    word = str(explicit or "").strip().lower()
    return word if word in ("scheduled", "manual") else None


def catch_up_plan(workspace_root, surface,
                  now: Optional[_dt.datetime] = None,
                  mode: Optional[str] = None,
                  machine: Optional[str] = None,
                  *,
                  fired_via: Optional[str] = None,
                  fire_id: Optional[str] = None) -> dict:
    """WHAT a typed surface owes the plumbing before it gathers. READ/COMPUTE
    ONLY — this decides, it never runs a job and never writes a receipt.

    ONE ANSWER ON A SCHEDULED FIRE (MAINTJOBS1 MUST 1, ruling R-RW3-7). The
    maintenance task's own fire asks this with surface `maintenance` and the
    run mode `scheduled` (the argument, or `CR_FIRED_VIA` forwarded by the
    door). That is not a person asking, so it gets `_scheduled_catch_up_plan`:
    `fired_via: scheduled`, the staleness AND min-gap gates both bind, and ONE
    field - `verdict` - decides. On 2026-09-23 this function answered such a
    fire `catch_up: true` with six jobs AND `staleness.stale: false`, labelled
    it `manual`, and the fire obeyed the second half. Every other call - the
    typed `run maintenance`, every catch-up surface - is today's answer, byte
    for byte.

    A PERSON'S PRESS OF THE REGISTERED TASK (cr1#977). The registered task's
    merged branch names its run mode in the args: `fired_via` `manual` when a
    person's own message is in the run (a press of the Run button or the
    Hub's Go sends none and records `scheduled`, `PRESS_UNTOLD`). That
    fire gets the same one-verdict plan under
    the manual rules: no gap guard and no served gate (a person who asks gets
    a fire, as on the typed run), no fire-start marker (FIREGAP2 ruling 2),
    and `manual` on every job's leg. A run mode carried only by the
    environment (`CR_FIRED_VIA=manual`, the typed `run maintenance`) gets the
    typed answer, unchanged.

    It is on `workspace_access.RUN_HELPER_ALLOWLIST` for that reason: on a
    merged seat the model asks this question through the access layer with
    one `plan run_helper` line, executes the returned jobs' own legs the same
    way, and writes the single receipt with `plan append_jsonl`.

    THE THREE GATES, in order, each of which alone stops the catch-up:

      1. The surface. A read surface (`staff meeting`, `what's on my plate`)
         never runs a job; an unknown word never runs a job.
      2. Staleness (`maintenance_staleness`). A book whose most recent
         upkeep slot was served is not caught up again, however much a
         long-cadence job says it is due.
    Gates 2 and 3 do not bind `run maintenance` — see
    `CATCH_UP_ALWAYS_SURFACES`: that one is a person asking, and a person who
    asks gets a fire.

      3. The min-gap guard, ASKED AS A SCHEDULED FIRE ON PURPOSE. MAINTGAP1
         ruling 2 exempts `manual` unconditionally, because a Run Now press
         is a person asking for a fire and must always get one. A catch-up
         is not that: nobody asked for it, it rides in front of a surface
         they DID ask for, and running the Sunday family twice in fifteen
         minutes because two surfaces were opened in a row is exactly the
         pair-overlap MAINTGAP1 exists to prevent. So first-fire-wins holds
         here and the guard is asked with the word that makes it answer.

    Then the family filter (R-M2) and, in `container` mode, the write-class
    refusal — both inside `dispatch_plan`, so there is one home for each.

    `mode` is normally RESOLVED for the caller by
    `surface_drivers.resolved_host_mode`, which asks the access layer about
    the book this call was handed (fix round 1, REVIEW H-1 — nothing used to
    pass a mode at all). Two container shapes, and they are different
    answers:

      * THE REAL ONE — a cloud container with no folder attached. The root
        this call names is not on this host, the root check blocks, and the
        plan comes back with the access layer's own `refused_reason` /
        `refused_next` plus one sentence, never `root_blocked` (which would
        tell a customer their workspace is broken when it is simply
        elsewhere).
      * THE BELT — a container that somehow does hold the book. Then the
        write-class jobs are refused one by one and named. The access layer
        refuses a container-mode `run_helper` / `append_jsonl` before this
        code is reached, so that branch is a second fence and is recorded as
        one; it is not the thing standing between a container and a write.
    """
    now = _coerce_now(now)
    canonical = catch_up_surface(surface)
    if (canonical in SCHEDULED_PLAN_SURFACES
            and _plan_fired_via(fired_via) == "scheduled"):
        return _scheduled_catch_up_plan(workspace_root, canonical, now=now,
                                        fire_id=fire_id,
                                        mode=mode, machine=machine)
    if (canonical in SCHEDULED_PLAN_SURFACES
            and _named_run_mode(fired_via) == "manual"):
        # cr1#977: the registered task's own fire, started by a person.
        return _scheduled_catch_up_plan(workspace_root, canonical, now=now,
                                        mode=mode, machine=machine,
                                        run_mode="manual")
    family = CATCH_UP_SURFACES.get(canonical or "")
    base = {
        "surface": canonical,
        "triggered_by": canonical,
        "read_surface": canonical in CATCH_UP_READ_SURFACES,
        "family": family,
        "mode": mode,
        "fired_via": "manual",
        "now": now.isoformat(),
        # cr1#1276: the run's start, as the token the scorer reads.
        "run_start": run_start_token(now.isoformat()),
        "catch_up": False,
        "jobs": [],
        "held_sunday": [],
        "refused_container": [],
        "refused_line": "",
        "refused_reason": "",
        "refused_next": "",
        "host_mode": mode,
        "skipped_disabled": [],
        "staleness": None,
        "min_gap": None,
        "reason": "",
    }
    if canonical is None:
        base["reason"] = "unknown_surface"
        return base
    if canonical in CATCH_UP_READ_SURFACES:
        base["reason"] = "read_surface"
        base["staleness"] = maintenance_staleness(workspace_root, now=now)
        return base
    staleness = maintenance_staleness(workspace_root, now=now)
    base["staleness"] = staleness
    asked_for = canonical in CATCH_UP_ALWAYS_SURFACES
    if not asked_for and not staleness["stale"]:
        base["reason"] = "not_stale"
        return base
    if not asked_for:
        min_gap = _check_min_gap(workspace_root, now=now,
                                 fired_via="scheduled")
        base["min_gap"] = min_gap
        if min_gap.get("skipped"):
            base["reason"] = "min_gap"
            return base
    plan = dispatch_plan(workspace_root, now=now, machine=machine,
                         fired_via="manual", mode=mode, repair_root=False)
    base["skipped_disabled"] = list(plan.get("skipped_disabled") or [])
    base["refused_container"] = list(plan.get("refused_container") or [])
    base["refused_line"] = plan.get("refused_line") or ""
    base["refused_reason"] = plan.get("refused_reason") or ""
    base["refused_next"] = plan.get("refused_next") or ""
    if plan.get("root_repair", {}).get("blocked"):
        # FIX ROUND 1, REVIEW H-1 — THE ONE CONTAINER CASE THAT IS REAL.
        # A cloud container has no folder attached, so the root this call was
        # handed is not on this host and the root check blocks. Answering
        # `root_blocked` there says "your workspace is broken", which is
        # false and unactionable; the true answer is the access layer's own
        # one — the work belongs on the machine that holds the files — and
        # it is the state the merged seat is actually in tonight.
        if mode == CONTAINER_MODE:
            base["reason"] = CONTAINER_REFUSAL_REASON
            base["refused_line"] = CONTAINER_REFUSAL_LINE
            base["refused_reason"] = CONTAINER_REFUSAL_REASON
            base["refused_next"] = CONTAINER_REFUSAL_NEXT
            return base
        base["reason"] = "root_blocked"
        return base
    held = sunday_family() if family == "weekday" else frozenset()
    jobs, held_ids = [], []
    for d in plan.get("due") or []:
        if d["job_id"] in held:
            held_ids.append(d["job_id"])
        else:
            jobs.append(d)
    # FIX3 F3-6: every job comes back with the command that runs it and the
    # two variables that make its own receipt honest. A surface that pastes
    # `job["leg"]` cannot accidentally record a person's typed brief as a
    # scheduled fire, which is what all four upkeep receipts did on
    # 2026-09-21.
    for job in jobs:
        leg, leg_env = job_leg(job.get("job_id", ""), workspace_root,
                               canonical, fired_via="manual")
        job["leg"] = leg
        job["env"] = leg_env
        if canonical == TYPED_SURFACE:
            # cr1#929: the typed branch's M2 runs each job by its `class`,
            # exactly as the scheduled fire's plan names it.
            job["class"] = job_class(job.get("job_id", ""))
    base["jobs"] = jobs
    # The family filter outranks the container refusal for anything it holds
    # back: a weekday surface neither RUNS a Sunday job nor REFUSES one, it
    # holds it for the two doors that own it. `dispatch_plan` has no surface
    # and so cannot make that distinction — it refuses every write job in the
    # container — and a refused list carrying jobs this surface was never
    # going to run would read as "the container is why cleanup did not run",
    # which is false.
    #
    # Gated on `held` (the FAMILY), never on `held_ids` (what happened to be
    # left in `due`): in container mode a Sunday job that writes has already
    # been moved out of `due` into the refused list, so it never reaches the
    # loop above. Today four of the six Sunday jobs are read-class and the
    # distinction is invisible; on a registry where every Sunday job writes,
    # gating on `held_ids` would put the whole family on a weekday brief's
    # refused list and name none of them as held.
    if held:
        for j in base["refused_container"]:
            if j in held and j not in held_ids:
                held_ids.append(j)
        base["refused_container"] = [j for j in base["refused_container"]
                                     if j not in held]
        if not base["refused_container"]:
            base["refused_line"] = ""
            base["refused_reason"] = ""
            base["refused_next"] = ""
    base["held_sunday"] = held_ids
    if not jobs:
        base["reason"] = "nothing_due"
        return base
    base["catch_up"] = True
    base["reason"] = "ok"
    return base


def _scheduled_catch_up_plan(workspace_root, canonical: str, *,
                             now: _dt.datetime, mode: Optional[str] = None,
                             machine: Optional[str] = None,
                             fire_id: Optional[str] = None,
                             run_mode: str = "scheduled") -> dict:
    """The maintenance task's own scheduled fire, planned. READ/COMPUTE ONLY
    under the helper door (the fire-start marker is HELD there - see below).

    The gates, in order, and the verdict each gives:
      1. the root  - the registration check (read-only) blocks ->
                     `root_blocked` (in `container` mode the access layer's
                     own refusal rides `refused_*`, as on a catch-up);
      2. served    - nothing this seat can run is due (a job left to a seat
                     that holds the files is not a job for this fire) AND
                     the most recent slot was served -> `skip_served`
                     (`not_stale`);
      3. min-gap   - a predecessor fire started under MIN_GAP_MINUTES before
                     this slot (marker or receipt), or another fire's marker
                     for this very slot (cr1#772, `in_flight`) ->
                     `skip_served`, jobs due or not;
      4. due-ness  - nothing runnable due on a stale book -> `nothing_due`;
                     any runnable job due at this slot -> `run`, whatever
                     the staleness says
                     (cr1#762, under the :45 cron of the time, since
                     moved to :15 by cr1#2419: the 16:45 and 17:45 slots are 60 minutes
                     apart and the staleness grace is 90, so the 17:45 legs
                     never ran after a 16:45 fire, and on Sunday the whole
                     weekly family slid to Monday).

    `fire_id` (cr1#772) is this fire's name when a repeat of the plan hands
    it back; the answer always carries it, for the mark that follows. A
    `nothing_due` fire still lands the marker and with it the sync sweep.
    `jobs` is empty on every verdict but `run`; each job's `leg` ends
    `--fired-via scheduled` with no `--triggered-by` (nobody asked), and its
    `class` says how the fire runs it (`job_class`).

    THE FIRE-START MARKER (FIREGAP2) is written here exactly as a scheduled
    `dispatch_plan` writes it - once both gap gates and the root gate have
    cleared, whatever is due. Off the door (a legacy seat's in-shell call)
    it lands in this call. Under the helper door `write_fire_start_marker`
    HOLDS it (a read door writes nothing), `fire_marker.held` says so, and
    the fire lands it through the write door (`mark_fire_start`) before its
    first job.

    `run_mode` `manual` (cr1#977) is the same task's fire with a person's own
    message in it (a press sends none, `PRESS_UNTOLD`): `fired_via: manual`,
    gates 2 and 3 do
    not bind (`_check_min_gap` exempts manual; nothing runnable is
    `nothing_due`, never `skip_served`), no fire-start marker is held or
    written and no `fire_id` is minted (FIREGAP2 ruling 2), and each job's
    leg ends `--fired-via manual`. The verdict is still the one field.
    """
    manual = run_mode == "manual"
    named = _named_fire(fire_id)  # handed in by the fire, before minting
    fire_id = None if manual else _fire_id(fire_id)
    base = {
        "surface": canonical,
        "triggered_by": None,
        "read_surface": False,
        "family": CATCH_UP_SURFACES.get(canonical),
        "mode": mode,
        "fired_via": "manual" if manual else "scheduled",
        "now": now.isoformat(),
        "verdict": VERDICT_SKIP_SERVED,
        "catch_up": False,
        "jobs": [],
        "held_sunday": [],
        "refused_container": [],
        "refused_line": "",
        "refused_reason": "",
        "refused_next": "",
        "host_mode": mode,
        "skipped_disabled": [],
        "staleness": None,
        "min_gap": None,
        "fire_marker": None,
        "fire_id": fire_id,
        "reason": "",
        # T2 FIRE1 MUST 4 (R-WALK-1): the fire's own chat, on every verdict.
        "own_chat": own_chat_state(workspace_root),
        # CHATSON1 (#98): every roster chat, the same way; M1b reads this one.
        "chats": chats_state(workspace_root),
    }
    if manual:
        # cr1#1276: the run's start, as the token the scorer reads.
        base["run_start"] = run_start_token(base["now"])
    staleness = maintenance_staleness(workspace_root, now=now)
    base["staleness"] = staleness
    min_gap = _check_min_gap(workspace_root, now=now,
                             fired_via="manual" if manual else "scheduled",
                             fire_id=fire_id)
    base["min_gap"] = min_gap
    # Read-only (`repair_root=False`) and exempt from the min-gap guard,
    # which is applied below once the due jobs are known; the marker is this
    # function's own write below.
    plan = dispatch_plan(workspace_root, now=now, machine=machine, mode=mode,
                         repair_root=False, fired_via="manual")
    base["skipped_disabled"] = list(plan.get("skipped_disabled") or [])
    base["refused_container"] = list(plan.get("refused_container") or [])
    base["refused_line"] = plan.get("refused_line") or ""
    base["refused_reason"] = plan.get("refused_reason") or ""
    base["refused_next"] = plan.get("refused_next") or ""
    if plan.get("root_repair", {}).get("blocked"):
        base["verdict"] = VERDICT_ROOT_BLOCKED
        base["skipped_disabled"] = []
        if mode == CONTAINER_MODE:
            base["reason"] = CONTAINER_REFUSAL_REASON
            base["refused_line"] = CONTAINER_REFUSAL_LINE
            base["refused_reason"] = CONTAINER_REFUSAL_REASON
            base["refused_next"] = CONTAINER_REFUSAL_NEXT
            return base
        base["reason"] = "root_blocked"
        return base
    jobs = list(plan.get("due") or [])
    # What this seat can run decides, not what is owed somewhere: a `skill`
    # job stays due for a seat that holds the files, and a fire with only
    # those has nothing to do here (cr1#762's "any job due" is a job THIS
    # fire can run). When something runnable is due they ride along in `jobs`
    # and are left due, as ever.
    runnable = [j for j in jobs if job_class(j.get("job_id", "")) != "skill"]
    if not runnable and not staleness["stale"] and not manual:
        # cr1#762: due-ness first. A served slot with nothing to run keeps
        # its `skip_served` verdict and its reason.
        base["reason"] = "not_stale"
        return base
    if min_gap.get("skipped"):
        # A twin fire under MIN_GAP_MINUTES behind its predecessor, or
        # (cr1#772) another fire still in flight in this very slot, named as
        # the reason: this fire stands down and writes no marker, jobs due
        # or not. The fire's receipt says so (`maintenance_receipt`).
        base["reason"] = "in_flight" if min_gap.get("in_flight") else "min_gap"
        return base
    if not manual:
        base["fire_marker"] = write_fire_start_marker(workspace_root, now=now,
                                                      fire_id=fire_id, named=named)
    if (base["fire_marker"] or {}).get("in_flight"):
        # cr1#772: the claim was lost between the guard and the write.
        base["reason"] = "in_flight"
        base["min_gap"] = dict(min_gap, skipped=True, in_flight=True,
                               predecessor_marker=base["fire_marker"]["predecessor_marker"])
        return base
    if not runnable:
        base["verdict"] = VERDICT_NOTHING_DUE
        base["reason"] = "nothing_due"
        return base
    for job in jobs:
        leg, leg_env = job_leg(job.get("job_id", ""), workspace_root, None,
                               fired_via=base["fired_via"])
        job["leg"] = leg
        job["env"] = leg_env
        job["class"] = job_class(job.get("job_id", ""))
        # T2B FIRE3B MUST 3 (D-T2B-6): meeting-capture keeps `class: door`
        # (the merged fire does run it through the door); the flag says what
        # the receipt does when it does not finish (`merged_rescore`), so the
        # plan and the receipt writer agree. Absent on every other job.
        if job.get("job_id") in MERGED_SKILL_CLASS_JOBS:
            job["left_due_if_unfinished"] = True
    base["jobs"] = jobs
    base["verdict"] = VERDICT_RUN
    base["catch_up"] = True
    base["reason"] = "ok"
    return base


def mark_fire_start(workspace_root, fire_id: Optional[str] = None) -> dict:
    """The WRITE door's half of a scheduled plan (MAINTJOBS1 MUST 1): land
    this fire's FIREGAP2 start marker, which `catch_up_plan` held because a
    read door writes nothing. On `workspace_access.RUN_WRITER_ALLOWLIST`.
    The writer is named first (`receipts.require_writer_identity`): a merged
    seat with no forwarded identity refuses in one sentence and writes
    nothing. Returns `write_fire_start_marker`'s answer.

    `fire_id` is the plan's (cr1#772), and this write is the claim: of two
    fires that both planned before either marked, the second is answered
    `claimed` false, the first's marker stands, and the fire stands down."""
    from receipts import require_writer_identity

    require_writer_identity(workspace_root=workspace_root)
    return write_fire_start_marker(workspace_root, now=_coerce_now(None),
                                   fire_id=fire_id)


def run_catch_up(workspace_root, surface, *, runner,
                 now: Optional[_dt.datetime] = None,
                 mode: Optional[str] = None,
                 machine: Optional[str] = None) -> dict:
    """Run what `catch_up_plan` returned, in registry order, then receipt ONCE.

    `runner(job_dict)` executes one job exactly as `cleanup/SKILL.md` Step 0
    and the registered maintenance prompt do — this module has never executed
    a job and does not start here; it is handed the executor. The runner's
    return is read for the two facts the scorer needs, in either of the two
    shapes a caller naturally has:

      * a dict: `{"receipt_validated": bool, "reported_nothing_due": bool}`
      * a bool: the job's own validator's answer, nothing quiet claimed.

    Scoring goes through `job_counts_as_complete` — the one predicate, never
    widened here (DOORS1 1.5: seven phantom `question-expiry` failures rode
    a caller that judged by receipt presence alone).

    THE RECEIPT IS ONE, AND IT IS ONLY WRITTEN WHEN JOBS RAN. A plan that
    caught nothing writes nothing: the watchdog reads `maintenance_run` for
    task freshness, and an empty receipt from a surface that did no upkeep
    would make a dead scheduler look alive — the same reason cleanup Step 0
    writes no receipt for a nothing-due manual poke, and the same shape as
    M's own book on 2026-09-19.
    """
    plan = catch_up_plan(workspace_root, surface, now=now, mode=mode,
                         machine=machine)
    plan["ran"] = []
    plan["completed"] = []
    plan["failed"] = []
    plan["receipt"] = None
    if not plan.get("catch_up"):
        return plan
    # cr1#666: the real instant each job's runner returned, for the jobs
    # that count as completed (the receipt's `completed_at`).
    completed_at: dict = {}
    # cr1#760: a catch-up writes no start marker, and it knows when it began.
    started = _dt.datetime.now().replace(microsecond=0).isoformat()
    for job in plan["jobs"]:
        job_id = job["job_id"]
        plan["ran"].append(job_id)
        try:
            result = runner(job)
        except Exception:  # noqa: BLE001 — a job that blew up stays due
            plan["failed"].append(job_id)
            continue
        if isinstance(result, dict):
            validated = bool(result.get("receipt_validated"))
            quiet = bool(result.get("reported_nothing_due"))
        else:
            validated, quiet = bool(result), False
        if job_counts_as_complete(job_id, receipt_validated=validated,
                                  run_reported_nothing_due=quiet):
            plan["completed"].append(job_id)
            completed_at[job_id] = _utc_iso(_dt.datetime.now(_dt.timezone.utc))
        else:
            plan["failed"].append(job_id)
    plan["receipt"] = maintenance_receipt(
        workspace_root,
        jobs_due=plan["ran"],
        jobs_completed=plan["completed"],
        jobs_failed=plan["failed"],
        skipped_disabled=plan.get("skipped_disabled"),
        fired_via="manual",
        triggered_by=plan["triggered_by"],
        now=now,
        # cr1#663 (review finding c): a catch-up fire's receipt names each
        # job's window exactly as the scheduled fire's does; the plan's
        # dicts carried them, the id lists above do not.
        windows={j["job_id"]: j.get("window") for j in plan["jobs"]},
        completed_at=completed_at,
        since_iso=started,
    )
    # cr1#760: the receipt has the last word, so this answer says what it says.
    landed = plan["receipt"].get("data") or {}
    plan["completed"] = list(landed.get("jobs_completed") or [])
    plan["failed"] = list(landed.get("jobs_failed") or [])
    return plan


def _effective_fired_via(explicit):
    """The seat's answer for a composer whose default claims a slot (M-3).
    Import-tolerant: a receipt never fails over its run mode."""
    try:
        from receipts import effective_fired_via
        return effective_fired_via(explicit)
    except Exception:  # noqa: BLE001
        return explicit


def merged_seat(env: Optional[dict] = None) -> bool:
    """True on a merged seat: the sandbox VM (`receipts._is_vm_seat`) or an
    environment ENV1 reads as `merged_cloud`. Import-tolerant: a receipt
    never fails over this question, and an unreadable seat is not merged."""
    try:
        from receipts import _is_vm_seat

        if _is_vm_seat(env):
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        from writer_identity import detected_mode

        environ = dict(os.environ) if env is None else dict(env)
        return detected_mode(environ) == "merged_cloud"
    except Exception:  # noqa: BLE001
        return False


def merged_rescore(jobs_due, jobs_failed, *, env: Optional[dict] = None,
                   jobs_completed=None):
    """`(jobs_due, jobs_failed, rescored)` as the receipt records them.

    T2B FIRE3B MUST 2 (F-T2-12, the receipt half). FIX-7 ruled
    `MERGED_SKILL_CLASS_JOBS` skill-class on the merged fire: one it does not
    finish is left DUE, in neither completed nor failed. The walk's 12:45
    fire fetched fifteen meetings, landed nothing, and handed
    `meeting-capture` in `jobs_failed`; the receipt took it as handed. So on
    a merged seat such a job is moved out of `jobs_failed`, kept (or put) in
    `jobs_due`, and named in `rescored`. Every other job, and every job on a
    legacy or local seat, is recorded exactly as handed.

    W2 SCORE2 MUST 1: `score_door_job` now answers `due` for this class on a
    merged seat, so a fire that follows it hands nothing to move and
    `rescored` stays empty; this move is the belt. `jobs_completed` (FIRE3B
    N-5): a job handed in BOTH completed and failed still leaves failed and
    is still named in `rescored`, but is not added to due."""
    due = list(jobs_due or [])
    failed = list(jobs_failed or [])
    completed = set(_job_ids(jobs_completed))
    moving = [j for j in failed if j in MERGED_SKILL_CLASS_JOBS]
    if not moving or not merged_seat(env):
        return due, failed, []
    rescored = []
    for job in moving:
        if job not in rescored:
            rescored.append(job)
        if job not in due and job not in completed:
            due.append(job)
    return due, [j for j in failed if j not in MERGED_SKILL_CLASS_JOBS], \
        rescored


def _fire_unread(workspace_root, listed, done_ids, own: Optional[dict]) -> tuple:
    """`(said, unsure)`: the connectors this fire's jobs did not read
    (cr1#743), from the book and the declarations, with nothing handed in.
    This is what stops the names resting on the fire's own words: on the
    merged shape a job whose tool is absent runs no writer, and the local
    prompt has no step for these jobs.

    `said` is what a job's own receipt says it did not read. `unsure` is what
    nobody vouched for: a read may have worked and its writer died, so it is
    never called failed.

    `listed` is every job the fire's lists name, so a job that was not due is
    never asked about, and a job that reads no connector has nothing to name
    (`job_connectors`). Per job:
      * its own receipt's names always count, as it words them;
      * a receipt that says it did not run (`_receipt_outcome` failed) and
        names nothing read nothing, so all it was meant to read is `said`;
      * a `door` job with no receipt that nobody calls completed is `unsure`;
      * a skip is a dial or a seat with no such connector, and names only what
        its receipt names.
    No receipt says nothing for a job that is not `door`-class, or that is
    left due on purpose (`MERGED_SKILL_CLASS_JOBS`: a pass that does not finish
    cannot be told from a tool that is not there). `own` None is a book that
    could not be read, which proves nothing."""
    said: set = set()
    unsure: set = set()
    if own is None:
        return said, unsure
    from connector_reads import job_connectors

    for job in listed:
        got = own.get(job)
        if got is None:
            if (job not in done_ids and job_class(job) == "door"
                    and job not in MERGED_SKILL_CLASS_JOBS):
                unsure.update(job_connectors(workspace_root, job))
            continue
        firm, soft = got[2]
        said |= firm
        unsure |= soft
        if _receipt_outcome(got[0]) == "failed" and not (firm or soft):
            said.update(job_connectors(workspace_root, job))
    return said, unsure


def _standing_blocked(workspace_root, listed) -> set:
    """cr1#827: the connectors behind a job that is not on this fire but whose
    newest receipt says its read was blocked. Without this a blocked read is
    named only by the fire that wrote it, so a `run maintenance` that lands
    between that fire and the job's next run says nothing. It clears itself:
    the job's next receipt that is not blocked ends the naming."""
    from connector_reads import job_connectors
    from receipts import iter_receipts

    newest: dict = {}
    jobs = [j for j in MAINTENANCE_JOBS if j not in set(listed)
            and job_connectors(workspace_root, j)]
    for r in iter_receipts(workspace_root, task_ids=jobs):
        newest[r.get("task_id")] = r  # oldest first: the last one stands
    out: set = set()
    for job, r in newest.items():
        if r.get("status") == "blocked":
            data = (r.get("raw") or {}).get("data") or {}
            out.update(data.get("connectors_unreachable")
                       or job_connectors(workspace_root, job))
    return out


#: cr1#1843: the jobs whose input a refused stage stands for, by the kind it
#: stages. A refused stage leaves its job due with no receipt, and without
#: this the owner read "not confirmed as read" for a connection that worked.
STAGE_KIND_JOBS = {"chat_messages": "reconcile-chat", "sent_messages": "reconcile-sent",
                   "inbound_messages": "inbound-mail"}
#: The receipt field naming them, omitted when none refused.
STAGES_REFUSED_FIELD = "stages_refused"
#: The plain words for each of the stage's four refusals.
STAGE_REFUSAL_WORDS = {
    "too_large": "the messages were more than one pass can read",
    "no_content": "no messages reached it",
    "no_count": "the number of messages read was not given",
    "count_mismatch": "the messages did not match the number read",
    "not_landed": "the messages could not be read",
}


def _stages_refused(workspace_root, start: Optional[_dt.datetime], fire: str = MAINT_FIRE) -> list:
    """cr1#1843: `[{job, kind, reason}]`, one per kind, for each input whose
    stage refused on THIS fire, read from the door's own step rows: the
    stage's row is keyed `<fire>:<kind>` and its word is the row's code
    (measured by code, never handed in). Only rows of this fire's own folder
    (`fire`: the scheduled fire's, or a typed run's `TYPED_FIRE`) and since
    its start count (review of fa78b9be0: another run's landed stage never
    hides this fire's refusal). With no start (a typed run's receipt), the
    run's own start is its newest opening step in the step log, bounded by
    `eod_helpers.STALE_STAGE_MINUTES`; with none, nothing is named. Never
    raises."""
    try:
        import time as _time

        import task_timings
        from eod_helpers import STAGE_MARKER_WORDS, STALE_STAGE_MINUTES

        steps = task_timings.read_steps(workspace_root)
        if start is not None:
            floor = start.timestamp()
        else:
            # review of 8cfc04142 (SHOULD 1): a typed run's floor is its OWN
            # start, the newest opening step of a Maintenance run in the
            # step log, bounded by STALE_STAGE_MINUTES; never another run's
            # receipt, which a scheduled fire may land mid-run
            opener = task_timings.TASKS[MAINTENANCE_TASK_ID]["opener"][0]
            now_s = _time.time()
            starts = [task_timings._epoch(r.get("at")) for r in steps if r.get("name") == opener]
            starts = [x for x in starts if x is not None and x <= now_s]
            if not starts:
                return []
            floor = max(max(starts), now_s - STALE_STAGE_MINUTES * 60)
        newest: dict = {}
        for r in steps:
            if r.get("name") != task_timings.STAGE_STEP:
                continue
            at = task_timings._epoch(r.get("at"))
            r_fire, _sep, kind = str(r.get("key") or "").partition(":")
            if at is None or at < floor or r_fire != fire or kind not in STAGE_KIND_JOBS:
                continue
            newest[kind] = r  # oldest first: the last stage of a kind stands
        return [{"job": STAGE_KIND_JOBS[kind], "kind": kind, "reason": r.get("code")}
                for kind, r in sorted(newest.items())
                if r.get("ok") is False and r.get("code") in STAGE_MARKER_WORDS]
    except Exception:  # noqa: BLE001 - a receipt never fails over this read
        return []


def stages_refused_line(refused) -> str:
    """The owner's sentence for the inputs a stage refused (cr1#1843), "" for
    none. It says the step refused what it was given, and why, never that
    the connection was not read: the read may well have worked."""
    try:
        from schedule_config import task_display_name
    except Exception:  # noqa: BLE001
        def task_display_name(job):  # type: ignore[no-redef]
            return job
    out = []
    for r in refused or []:
        why = STAGE_REFUSAL_WORDS.get(r.get("reason"), STAGE_REFUSAL_WORDS["no_content"])
        out.append(f"{task_display_name(r.get('job'))} refused the messages it was handed "
                   f"because {why}, so it was not run. It stays due for the next run.")
    return " ".join(out)


def _connector_fields(workspace_root, connectors_unreachable, env, *,
                      listed=(), done_ids=(), own: Optional[dict] = None,
                      refused_jobs=()) -> dict:
    """cr1#667: `{connectors_unreachable, connector_scope}` for the receipt.

    cr1#743: the field is the caller's list, the fire's own (`_fire_unread`)
    and the declarations a cloud fire cannot reach. Two more ride it, omitted
    when empty: `connectors_left_unread`, `{job_id: [category]}` for a job that
    completed with a gap (`maintenance_failing_jobs` reads it), and `summary`,
    the owner's line. The line is narrower than the field on purpose: it names
    only what a job on THIS fire reads with a dial on, so a handed name or a
    desktop-only declaration no job here asked for never reaches the owner,
    and what a job's newest receipt says was blocked (`_standing_blocked`).

    Import-tolerant: a receipt never fails over the connector reader; with
    the reader absent the caller's list stands and the scope reads off
    `merged_seat` alone."""
    handed = sorted({str(c) for c in (connectors_unreachable or []) if c})
    left: dict = {}
    try:
        from connector_reads import (connector_scope, job_connectors, unread_line,
                                     unreachable_declared)
        said, unsure = _fire_unread(workspace_root, listed, done_ids, own)
        if refused_jobs:
            # cr1#1843: a job whose stage refused its input is said by its own
            # sentence, so its connection is not "not confirmed as read",
            # unless another job left unread on this fire reads it too
            others = {c for job in listed if job not in set(refused_jobs) and job not in set(done_ids)
                      for c in job_connectors(workspace_root, job)}
            unsure -= {c for job in refused_jobs
                       for c in job_connectors(workspace_root, job)} - others
        standing = _standing_blocked(workspace_root, listed)
        said |= standing
        names = set(handed) | set(unreachable_declared(workspace_root, env=env))
        names |= said | unsure
        scope = connector_scope(env)
        reads = {c for job in listed for c in job_connectors(workspace_root, job)}
        reads |= standing
        line = unread_line(workspace_root, said & reads, (names - said) & reads)
        for job in done_ids:
            firm, soft = (own or {}).get(job, (None, None, (set(), set())))[2]
            if firm or soft:
                left[job] = sorted(firm | soft)
    except Exception:  # noqa: BLE001
        names, line = set(handed), ""
        scope = "container" if merged_seat(env) else "computer"
    out = {"connectors_unreachable": sorted(names), "connector_scope": scope}
    if left:
        out["connectors_left_unread"] = left
    if line:
        out["summary"] = line
    return out


#: cr1#979: the `maintenance_run` status of a fire that left a due connector
#: job unread. Not `complete`: a typed run on a merged seat left mail, meetings
#: and chat due with their connectors loaded ("I chose to leave these three
#: for later") and every receipt still read complete. The fire did run and
#: did serve its slot, so the watchdog counts the word as served
#: (`task_watchdog.SERVED_RECEIPT_STATUSES`) and no reader of freshness or of
#: the slot reads it as a missed fire.
PARTIAL_RUN_STATUS = "partial"

#: cr1#979: the receipt field naming those jobs, omitted when none was left.
LEFT_UNREAD_FIELD = "jobs_left_unread"


def _left_unread_jobs(workspace_root, due_ids, own: Optional[dict], *,
                      done=(), failed=()) -> list:
    """The due jobs this fire left unread (cr1#979), sorted: a `door` job
    that reads a connector the seat declares with a dial on
    (`connector_reads.job_connectors`), filed in `jobs_due` and in neither
    `done` nor `failed` (a caller may list a job it ran as due too: the
    catch-up surfaces do), with no receipt of its own on this fire. A job
    that wrote one (a skip, a blocked read) has
    its own word on the book and is not named here, and neither is a job left
    due on purpose (`MERGED_SKILL_CLASS_JOBS`). Whatever the reason a job was
    left (no tool loaded, or the run chose not to read), the run is not a
    clean complete. A book that could not be read (`own` None) proves
    nothing, and a reader that fails names nothing."""
    if own is None:
        return []
    try:
        from connector_reads import job_connectors

        settled = set(done or ()) | set(failed or ())
        return sorted(
            job for job in dict.fromkeys(due_ids or [])
            if job not in settled
            and job_class(job) == "door" and job not in MERGED_SKILL_CLASS_JOBS
            and own.get(job) is None and job_connectors(workspace_root, job))
    except Exception:  # noqa: BLE001 - a receipt never fails over this read
        return []


def left_unread_line(job_ids) -> str:
    """The owner's sentence for the jobs a fire left unread (cr1#979), "" for
    none. Names each job as the schedule does. It says only what the book
    shows, no record of the job running on this fire, never that a read
    failed (cr1#743: the read may have worked and its writer died)."""
    try:
        from schedule_config import task_display_name
    except Exception:  # noqa: BLE001
        def task_display_name(job):  # type: ignore[no-redef]
            return job
    names = [task_display_name(j) for j in job_ids or []]
    if not names:
        return ""
    if len(names) == 1:
        return (f"{names[0]} was due and has no record of running, so this "
                "run is not complete. It stays due for the next run.")
    joined = ", ".join(names[:-1]) + " and " + names[-1]
    return (f"{joined} were due and have no record of running, so this run is "
            "not complete. They stay due for the next run.")


def _newest_run_data(workspace_root) -> Optional[dict]:
    """The `data` of the newest `maintenance_run` that ran jobs, or None.
    A fire that stood down behind another (cr1#772) ran nothing and is read
    past. So is a fire that skipped for the minimum gap or found nothing due
    (`skipped_min_gap`, cr1#1464 P3): it ran nothing either, and reading it
    as the newest run erased what the run before it left unread. Raises
    when the book cannot be read; each caller answers its own empty."""
    from receipts import iter_receipts

    newest = None
    for r in iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID]) or []:
        if (r.get("type") != RECEIPT_EVENT_TYPE or r.get("dt") is None
                or _stood_down(r)):
            continue
        raw = r.get("raw") if isinstance(r.get("raw"), dict) else {}
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        if data.get("skipped_min_gap") is True:
            continue
        if newest is None or r["dt"] >= newest[0]:
            newest = (r["dt"], data)
    return newest[1] if newest else None


def maintenance_left_unread(workspace_root) -> list:
    """The jobs the newest `maintenance_run` left unread (cr1#979), READ
    ONLY, for the Hub. A run that ran nothing is read past
    (`_newest_run_data`). An unreadable book answers [], never raises."""
    try:
        data = _newest_run_data(workspace_root)
    except Exception:  # noqa: BLE001
        return []
    left = (data or {}).get(LEFT_UNREAD_FIELD)
    return [j for j in left if isinstance(j, str) and j] if isinstance(left, list) else []


def maintenance_searches_empty(workspace_root) -> list:
    """The connector categories whose tool searches loaded no tool on the
    newest run that ran jobs (`connector_searches_empty`, cr1#1002), sorted,
    READ ONLY, for the Hub (cr1#1464 P3: the field had no reader). An
    unreadable book answers [], never raises."""
    try:
        data = _newest_run_data(workspace_root)
    except Exception:  # noqa: BLE001
        return []
    return sorted(_searches_empty((data or {}).get(SEARCHES_EMPTY_FIELD)))


#: cr1#1007: how many completed runs in a row must read nothing before a source
#: that usually brings items in is flagged. The one place this number lives.
SOURCE_SILENT_RUNS = 5

#: cr1#1007: how many runs before the zero streak say what the source usually
#: reads (their median). Fewer than `SOURCE_SILENT_RUNS` earlier runs is too
#: little history to say, and the source is not flagged.
SOURCE_SILENT_BASELINE_RUNS = 20

#: cr1#1007: each source job and the field its own receipt counts what it read
#: in, as each writer names it: inbound mail `n_fetched`
#: (`inbound_mail_leg`), sent mail `sent_scanned_count`
#: (`reconcile_sent_commitments`), meetings `n_meetings`
#: (`eod_incremental.log_capture_pass_receipt`), chat `n_scanned`
#: (`chat_reconcile`).
SOURCE_COUNT_FIELDS = {
    "inbound-mail": "n_fetched",
    "reconcile-sent": "sent_scanned_count",
    "meeting-capture": "n_meetings",
    "reconcile-chat": "n_scanned",
}

#: cr1#1007: the owner's words per source: what it is called, and the
#: connection to check.
SOURCE_SILENT_WORDS = {
    "inbound-mail": ("Mail", "mail"),
    "reconcile-sent": ("Sent mail", "mail"),
    "meeting-capture": ("Meetings", "meeting notes"),
    "reconcile-chat": ("Chat", "chat"),
}

#: cr1#1007: the `maintenance_run` field naming the silent sources, omitted
#: when none is.
SOURCES_SILENT_FIELD = "sources_silent"


def silent_sources(history, *, runs: int = SOURCE_SILENT_RUNS,
                   baseline: int = SOURCE_SILENT_BASELINE_RUNS) -> list:
    """The sources that usually bring items in and have read nothing on their
    last `runs` completed runs (cr1#1007). PURE: reads only `history`.

    `history` is `{job_id: [count, ...]}`, each source's items read per
    completed run, oldest first (`source_count_history`). A source is flagged
    when its trailing run of zero reads is at least `runs` long and the
    `baseline` runs before that streak (at least `runs` of them) have a
    median above zero. So a streak far longer than the window stays flagged,
    and the first run that reads something clears it. Never flagged: a
    source with too little earlier history, one whose earlier runs mostly
    read nothing, and a job quiet by design (`QUIET_BY_DESIGN_JOBS`).

    Answers `[{job_id, runs, usual}]` in the registry's order (`runs` the
    length of the zero streak, `usual` the earlier median)."""
    import statistics

    out = []
    known = list(MAINTENANCE_JOBS) + sorted(
        j for j in (history or {}) if j not in MAINTENANCE_JOBS)
    for job in known:
        if job in QUIET_BY_DESIGN_JOBS:
            continue
        counts = [c for c in ((history or {}).get(job) or [])
                  if isinstance(c, int) and not isinstance(c, bool) and c >= 0]
        streak = 0
        for c in reversed(counts):
            if c:
                break
            streak += 1
        if streak < runs:
            continue
        earlier = counts[:len(counts) - streak][-baseline:]
        if len(earlier) < runs:
            continue
        usual = statistics.median(earlier)
        if usual <= 0:
            continue
        out.append({"job_id": job, "runs": streak, "usual": usual})
    return out


def source_count_history(workspace_root) -> dict:
    """`{job_id: [count, ...]}`, oldest first: each source in
    `SOURCE_COUNT_FIELDS`, the items its own completed runs read, READ ONLY
    (cr1#1007). A run counts when its own receipt (one of the job's own
    receipt types) says it did its run (`_receipt_outcome` completed) and
    carries the count as a whole number; a skipped or blocked run already
    says why and is left out. A source with no such run is absent. An
    unreadable book answers {}, never raises."""
    try:
        from receipts import RECEIPT_TYPES, iter_receipts

        rows = iter_receipts(workspace_root, task_ids=list(SOURCE_COUNT_FIELDS))
    except Exception:  # noqa: BLE001
        return {}
    out: dict = {}
    for r in rows or []:
        job = r.get("task_id")
        field = SOURCE_COUNT_FIELDS.get(job)
        if not field:
            continue
        types = (RECEIPT_TYPES.get(job) or {}).get("types") or frozenset()
        if r.get("type") not in types:
            continue
        if _receipt_outcome(r.get("status")) != "completed":
            continue
        raw = r.get("raw") if isinstance(r.get("raw"), dict) else {}
        data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        n = data.get(field)
        if isinstance(n, int) and not isinstance(n, bool) and n >= 0:
            out.setdefault(job, []).append(n)
    return out


def maintenance_silent_sources(workspace_root) -> list:
    """`silent_sources` over this book's history (cr1#1007), READ ONLY, for
    the run receipt and the Hub. Never raises."""
    try:
        return silent_sources(source_count_history(workspace_root))
    except Exception:  # noqa: BLE001
        return []


def silent_sources_line(rows) -> str:
    """The owner's sentences for the silent sources (cr1#1007), "" for none."""
    out = []
    for row in rows or []:
        job = row.get("job_id") if isinstance(row, dict) else None
        name, conn = SOURCE_SILENT_WORDS.get(job, (str(job or ""), "its"))
        if not name:
            continue
        out.append(f"{name} has read nothing on the last {int(row.get('runs') or 0)} "
                   f"runs, though it usually brings in some. Check the {conn} "
                   "connection.")
    return " ".join(out)


#: cr1#1590: what a silent source's note offers: a new chat with the health
#: check typed in, never sent. It reads each connector's runs; the connector
#: walk (cr1#1235) sets roles and would not check the connection.
SILENT_SOURCES_ACT = {"label": "Is everything running?", "chat": "is everything running"}


def silent_sources_note(rows) -> dict:
    """cr1#1590: the Hub's note row for the silent sources, `{kind, short,
    act, line}`, or `{}` for none: a few words ("Mail read nothing, 3 runs"),
    the one thing to do, and `silent_sources_line`'s sentences, word for
    word, for behind the note's icon."""
    line = silent_sources_line(rows)
    if not line:
        return {}
    named = []
    for row in rows or []:
        job = row.get("job_id") if isinstance(row, dict) else None
        name = SOURCE_SILENT_WORDS.get(job, (str(job or ""), "its"))[0]
        if name:
            named.append((name, int(row.get("runs") or 0)))
    if len(named) == 1:
        short = f"{named[0][0]} read nothing, {named[0][1]} {'run' if named[0][1] == 1 else 'runs'}"
    elif len(named) == 2:
        short = f"{named[0][0]}, {named[1][0]} read nothing"
    else:
        short = f"{len(named)} sources read nothing"
    return {"kind": "look", "short": short, "act": dict(SILENT_SOURCES_ACT), "line": line}


#: The jobs whose window comes from a cursor at their newest MESSAGE, not from
#: their last run: a quiet seat's cursor ages with nothing unread (cr1#746).
CURSOR_WINDOW_JOBS = frozenset({"reconcile-sent", "reconcile-chat"})


def _fire_gap_unread(workspace_root, own: Optional[dict]) -> Optional[dict]:
    """`{"from", "to", "days", "line"}`, or None: the days this fire's own
    receipts show were not read, long gap or given-up hold (cr1#746).

    A gap gives one answer per fire, the widest span among the jobs that read
    a capped window (a run that read nothing cut nothing, and is capped again
    when it does read). A hold that passed its grace gives one sentence per
    job, under `held_dropped`, naming the job and the days: that is not a gap,
    and a held window inside its grace says nothing. Each span is said once:
    the jobs of one long gap come due across several fires. Best effort: a
    line that cannot be worked out never costs the receipt."""
    try:
        from catchup import (gap_capped_line, gap_unread_span,
                             hold_dropped_line, hold_dropped_span)
        from receipts import iter_receipts
        from schedule_config import DISPLAY_NAMES

        best = None
        dropped = []
        for job, row in (own or {}).items():
            if job in CURSOR_WINDOW_JOBS or _receipt_outcome(row[0]) != "completed":
                continue
            span = gap_unread_span(row[3])
            if span and (best is None or span["from"] < best[0]["from"]):
                best = (span, row[3])
            held = hold_dropped_span(row[3])
            if held:
                dropped.append(dict(
                    held, job=job,
                    line=hold_dropped_line(row[3], DISPLAY_NAMES.get(job, job))))
        if best is None and not dropped:
            return None
        said_gaps, said_holds = [], set()
        for r in iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID]):
            raw = r.get("raw") if isinstance(r.get("raw"), dict) else {}
            data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
            said = data.get(GAP_UNREAD_FIELD)
            if not isinstance(said, dict):
                continue
            if said.get("gap", True):
                said_gaps.append((str(said.get("from")), str(said.get("to"))))
            for d in said.get("held_dropped") or []:
                if isinstance(d, dict):
                    said_holds.add((str(d.get("job")), str(d.get("from"))))
        if best is not None and any(
                lo <= best[0]["from"] <= hi for lo, hi in said_gaps):
            best = None
        dropped = [d for d in dropped if (d["job"], d["from"]) not in said_holds]
        if best is None and not dropped:
            return None
        out = (dict(best[0], gap=True, line=gap_capped_line(best[1])) if best
               else dict({k: dropped[0][k] for k in ("from", "to", "days")},
                         gap=False, line=""))
        if dropped:
            out["held_dropped"] = dropped
            out["line"] = " ".join(
                x for x in [out["line"]] + [d["line"] for d in dropped] if x)
        return out
    except Exception:  # noqa: BLE001
        return None


def maintenance_receipt(
    workspace_root,
    jobs_due: Optional[Iterable] = None,
    jobs_completed: Optional[Iterable] = None,
    jobs_failed: Optional[Iterable] = None,
    *,
    skipped_disabled: Optional[Iterable] = None,
    # NOT `"scheduled"` (re-verify M-3). A literal default here is an
    # EXPLICIT value by the time the resolver sees it, so it short-circuits
    # the merged-seat branch and this composer records a slot nobody claimed.
    # `effective_fired_via(None)` answers `"scheduled"` on every non-VM seat,
    # so a legacy caller that omits the argument is byte-identical.
    fired_via: Optional[str] = None,
    now: Optional[_dt.datetime] = None,
    root_repair_state: Optional[str] = None,
    skipped_min_gap: bool = False,
    triggered_by: Optional[str] = None,
    env: Optional[dict] = None,
    windows: Optional[dict] = None,
    completed_at: Optional[dict] = None,
    connectors_unreachable: Optional[Iterable] = None,
    since_iso: Optional[str] = None,
    fire_id: Optional[str] = None,
    searches_empty: Optional[dict] = None,
) -> dict:
    """Append THE one `maintenance_run` audit event for this fire, via the
    locked append gate (receipts.log_receipt -> event_gate.append_event).

    `searches_empty` (cr1#1002): `{category: [search, ...]}`, the tool
    searches that loaded no tool even on their one retry. Kept under
    `SEARCHES_EMPTY_FIELD` with only non-empty text; omitted when none, so
    every other receipt is unchanged.

    `completed_at` (cr1#666): `{job_id: ISO}`, when each job finished, read
    like `windows` (a due dict's own `completed_at`, then this map on top).
    The receipt carries `COMPLETED_AT_FIELD` for the jobs in `jobs_completed`
    and no other; a completed job nobody handed a time takes its own
    receipt's time on this fire (`_own_fire_receipts`), and a job quiet by
    design (`QUIET_BY_DESIGN_JOBS`) with no such receipt this receipt's own
    finish instant. Omitted when nothing completed.

    cr1#760: `jobs_completed` is a claim, and this receipt checks it
    (`_settle_completed`) over the scorer's window, the fire's start: the
    fire's own start marker, or `since_iso` from a caller that measured it. A
    job listed there whose own receipt on this fire says it did not run, or
    with no receipt, does not stay: it is left due when skipped and goes to
    `jobs_failed` otherwise, and `data.rescored_completed` (`{job_id: why}`,
    omitted when nothing moved) names the move. With no window it can trust
    (a manual fire hands none in), a job's newest own receipt since the
    previous `maintenance_run` still moves it when it says blocked or skipped,
    and only the absence of a receipt moves nothing. A book it cannot read
    leaves the lists as handed.
    Then ONE `HEARTBEAT_EVENT_TYPE` row follows the receipt, every fire, a
    no-op fire included: `{finished_at, fired_via, jobs_completed,
    jobs_failed}` (the two counts), plus `triggered_by` when a surface asked.
    A heartbeat that cannot be written never takes the receipt back.

    `windows` (cr1#663): `{job_id: window}` as `dispatch_plan` computed it
    for each job BEFORE the jobs ran. Any due dict handed in through the
    three job lists that carries `window` is collected too, so a caller that
    passes the plan's dicts through needs no second argument; an explicit
    entry wins over a dict's. The map lands under
    `catchup.MAINTENANCE_WINDOWS_FIELD`, omitted when nothing was handed in
    (an older caller's receipt is byte-identical).

    cr1#667: the receipt ALWAYS carries `connectors_unreachable` (the
    declared connectors this run did not read, never one a dial turned away:
    the caller's list, every `desktop_only` declaration on a cloud fire and,
    cr1#743, what this fire's own receipts show, `_fire_unread`) and
    `connector_scope` (`container` on a cloud fire, where the connectors are
    the container's, else `computer`). Both read `connector_reads`.
    `summary`, omitted when there is nothing to say, is the owner's line, which
    `run maintenance` relays, and `connectors_left_unread` feeds
    `maintenance_failing_jobs` (`_connector_fields`).

    cr1#746: a fire whose jobs read a window cut to the 30-day bound says which
    days were not read: the sentence joins `summary` and `GAP_UNREAD_FIELD`
    keeps it with its dates, which the brief's CHANGED strip reads
    (`change_feed`), so a scheduled fire that says nothing still reaches the
    owner. Said once (`_fire_gap_unread`). Omitted otherwise.

    cr1#979: a fire that leaves a due connector job unread (`_left_unread_jobs`:
    a `door` job reading a declared connector, filed due, with no receipt of
    its own on this fire) is written with status `PARTIAL_RUN_STATUS`, names
    the jobs under `LEFT_UNREAD_FIELD`, and joins `left_unread_line` to
    `summary`. Every other fire keeps the writer's default status and gains
    no field.

    cr1#1007: a source that usually brings items in and has read nothing on
    its last `SOURCE_SILENT_RUNS` completed runs (`maintenance_silent_sources`)
    is named under `SOURCES_SILENT_FIELD`, and `silent_sources_line` joins
    `summary`. The status is unchanged; omitted when no source is silent.

    T2B FIRE3B MUST 2 (F-T2-12, the receipt half): on a merged seat a job in
    `MERGED_SKILL_CLASS_JOBS` handed in `jobs_failed` is left DUE instead
    (`merged_rescore`), and `data.rescored` names what moved. `env` is the
    seat's environment for that one question (None reads this process's);
    legacy and local seats are unchanged.

    This is the dispatcher's own receipt — it records what was due and what
    landed, and the watchdog reads it for task freshness. It is NOT a job
    receipt: a job counts as completed only when its own validator confirmed
    its own receipt; never list a job in jobs_completed without that.

    `root_repair_state` (SPEC PATHREPAIR1 v2 item 2) rides this SAME
    receipt as `root_repair.get("state")` — "ALIVE" / "DEAD" / "UNKNOWN" —
    when the caller supplies one. This is the "one diagnostic count on the
    maintenance receipt, zero-written" ruling 1/2/3 asks for on an UNKNOWN
    fire: the vantage's own verdict is durably visible on the audit trail
    without a NEW event ever being written and without alarming anyone.
    Omitted (never `None` on the record) when the caller doesn't pass one —
    a receipt written outside the dispatcher preamble (or by an older
    caller) never gains a field it has no opinion about.

    `skipped_min_gap` (MAINTGAP1 §0 ruling 1) — True when this fire's
    dispatch was refused by `_check_min_gap` (the predecessor maintenance
    fire's own start landed under MIN_GAP_MINUTES ago). Unlike
    `root_repair_state`, this field is ALWAYS written (default False, never
    omitted): `_newest_fired_at_slot` — one of the guard's two OWN detectors
    for the next fire, the other being FIREGAP2's fire-start marker
    (`_marker_predecessor_slot`, a separate sidecar file, not this receipt)
    — reads THIS field's sibling `fired_at_slot`, not this field itself, so
    there is no back-compat reason to hide it on an ordinary fire, and an
    explicit `False` is what lets a reader tell "checked, not skipped" apart
    from "an old receipt with no opinion" at a glance.
    """
    now = _coerce_now(now)
    try:
        task_cron = DEFAULT_SCHEDULES[MAINTENANCE_TASK_ID]["cron"]
        slots = expected_fires(task_cron, now=now, count=1)
        fired_at_slot = slots[0].isoformat() if slots else None
    except (KeyError, CronParseError):
        fired_at_slot = None

    from receipts import log_receipt

    finished = _utc_iso(_dt.datetime.now(_dt.timezone.utc))
    handed = _handed_completed_at(completed_at, jobs_completed)
    via = _effective_fired_via(fired_via)
    fired_at_slot = _fire_start_slot(workspace_root, now=now,
                                     finish_slot=fired_at_slot, fired_via=via,
                                     skipped_min_gap=skipped_min_gap)
    start = _this_fire_start(workspace_root, since_iso, via, fired_at_slot)
    due_in, failed_in = _job_ids(jobs_due), _job_ids(jobs_failed)
    listed = list(dict.fromkeys(_job_ids(jobs_completed) + due_in + failed_in))
    own = _own_fire_receipts(workspace_root, listed, finished, start)
    done_ids, moved = _settle_completed(_job_ids(jobs_completed), own, handed,
                                        window=start is not None)
    # cr1#1000: a job handed in as due or failed whose own receipt on this fire
    # is a skip for want of any such connector is complete, not owed. A job
    # the caller listed on `jobs_due` (the fire's roster) stays there, like
    # every completed job; one handed only as failed is not added to it.
    not_declared = [j for j in dict.fromkeys(due_in + failed_in)
                    if j not in done_ids and own and j in own
                    and _skipped_not_declared(own[j][0], own[j][4])]
    done_ids += not_declared
    failed_in = [j for j in failed_in if j not in not_declared]
    due_in += [j for j in moved if j not in due_in]
    failed_in += [j for j, why in moved.items()
                  if why != SKIPPED_STATUS and j not in failed_in]
    due_ids, failed_ids, rescored = merged_rescore(
        due_in, failed_in, env=env, jobs_completed=done_ids)
    extra_data = {
        "fired_at_slot": fired_at_slot,
        "jobs_due": due_ids,
        "jobs_completed": done_ids,
        "jobs_failed": failed_ids,
        "skipped_disabled": _job_ids(skipped_disabled),
        # CHATSCAN1 V1b — computed at WRITE time from the live registry,
        # never handed in by the caller. A caller-supplied value would be
        # a claim; this is a measurement, and it is the difference between
        # a fire that is genuinely complete and one that is missing a
        # closure leg nobody noticed had gone.
        "roster_gap": roster_gap(),
        "reconcile_legs": list(RECONCILE_LEGS),
        "skipped_min_gap": bool(skipped_min_gap),
    }
    if skipped_min_gap and _stands_behind_marker(workspace_root, fired_at_slot):
        extra_data["in_flight"] = True  # cr1#772, see `_stood_down`
    refused = [r for r in _stages_refused(workspace_root, start,
                                          TYPED_FIRE if via == "manual" else MAINT_FIRE)
               if r["job"] in set(listed) and r["job"] not in set(done_ids)]
    extra_data.update(_connector_fields(workspace_root, connectors_unreachable, env,
                                        listed=listed, done_ids=done_ids, own=own,
                                        refused_jobs=[r["job"] for r in refused]))
    gap_unread = _fire_gap_unread(workspace_root, own)
    if gap_unread:
        extra_data[GAP_UNREAD_FIELD] = gap_unread
        extra_data["summary"] = " ".join(
            x for x in (extra_data.get("summary"), gap_unread["line"]) if x)
    left_unread = _left_unread_jobs(workspace_root, due_ids, own,
                                    done=done_ids, failed=failed_ids)
    if left_unread:
        # cr1#979: due connector jobs this fire left unread. The run is
        # recorded partial, the jobs are named, and the owner's line says so.
        extra_data[LEFT_UNREAD_FIELD] = left_unread
        extra_data["summary"] = " ".join(
            x for x in (extra_data.get("summary"),
                        left_unread_line([j for j in left_unread
                                          if j not in {r["job"] for r in refused}])) if x)
    if refused:
        # cr1#1843: the inputs a stage refused, named with the stage's own
        # word, and the owner's line says the step refused them (the job is
        # still left due, so the run stays partial as before)
        extra_data[STAGES_REFUSED_FIELD] = refused
        extra_data["summary"] = " ".join(
            x for x in (extra_data.get("summary"), stages_refused_line(refused)) if x)
    silent = maintenance_silent_sources(workspace_root)
    if silent:
        # cr1#1007: a source that usually brings items in has read nothing on
        # its last runs. The run's status is unchanged; the owner is told.
        extra_data[SOURCES_SILENT_FIELD] = silent
        extra_data["summary"] = " ".join(
            x for x in (extra_data.get("summary"),
                        silent_sources_line(silent)) if x)
    if root_repair_state is not None:
        extra_data["root_repair_state"] = root_repair_state
    empty_searches = _searches_empty(searches_empty)
    if empty_searches:
        # cr1#1002: which tool search found no tool, per connector category.
        extra_data[SEARCHES_EMPTY_FIELD] = empty_searches
    if rescored:
        # T2B FIRE3B MUST 2 - the correction is on the book: which jobs the
        # caller handed in as failed and this receipt left due instead.
        # Omitted when nothing moved, so no other receipt gains the field.
        extra_data["rescored"] = rescored
    if moved:
        # cr1#760 - the same posture: what the caller listed completed and
        # this receipt did not take, and why. Omitted when nothing moved.
        extra_data["rescored_completed"] = moved
    if not_declared:
        # cr1#1000 - what the caller listed due or failed and this receipt
        # filed completed, because no such connector is declared. Omitted when
        # nothing moved.
        extra_data["rescored_not_declared"] = not_declared
    named = _receipt_fire_id(fire_id)
    if named:
        # cr1#977: the fire this receipt closes, by the id its plan and its
        # start marker carry, so `_marker_finished` can tell this fire's own
        # receipt from another fire's in the same slot. Omitted when no fire
        # id was handed in (a manual run, a typed surface, the legacy steps).
        extra_data["fire_id"] = named
    if triggered_by:
        # HEAL1 (SPEC_NIGHTM2 §4 amendment b) — ADDITIVE, and omitted on every
        # fire that was not triggered by a typed surface, so no existing
        # reader gains a field it has no opinion about. `fired_via` still says
        # HOW the fire ran (`manual`); this says WHO asked for it, and it is
        # the only way a later reader can tell a catch-up in front of a brief
        # apart from someone typing `run maintenance`.
        extra_data["triggered_by"] = str(triggered_by)
    named = _collect_windows(windows, jobs_due, jobs_completed, jobs_failed)
    if named:
        from catchup import MAINTENANCE_WINDOWS_FIELD

        extra_data[MAINTENANCE_WINDOWS_FIELD] = named
    done_at = _collect_completed_at(handed, own, done_ids, finished)
    if done_at:
        extra_data[COMPLETED_AT_FIELD] = done_at

    # cr1#979: a fire that left a due connector job unread is not a clean
    # complete. Any other fire keeps the writer's default word.
    status_kw = {"status": PARTIAL_RUN_STATUS} if left_unread else {}
    receipt = log_receipt(
        workspace_root,
        MAINTENANCE_TASK_ID,
        receipt_type=RECEIPT_EVENT_TYPE,
        # M-3: the parameter above defaults to `scheduled`, which is a
        # CLAIM on a seat where nothing said so. A merged seat reads
        # its environment instead; every other seat is unchanged.
        fired_via=via,
        extra_data=extra_data,
        **status_kw,
    )
    _append_heartbeat(workspace_root, receipt, finished)
    return receipt


def _append_heartbeat(workspace_root, receipt: dict, finished: str) -> None:
    """The heartbeat row that follows `receipt` (cr1#666), through the same
    locked gate. Best effort: the receipt has already landed, and the Hub's
    `status/maintenance` reads its hours from the receipt, so a lost
    heartbeat costs only the page's finish time until the next fire."""
    data = receipt.get("data") if isinstance(receipt.get("data"), dict) else {}
    beat = {
        "finished_at": finished,
        "fired_via": data.get("fired_via"),
        "jobs_completed": len(data.get("jobs_completed") or []),
        "jobs_failed": len(data.get("jobs_failed") or []),
    }
    if data.get("triggered_by"):
        beat["triggered_by"] = data["triggered_by"]
    try:
        from event_gate import append_event

        events_path = Path(workspace_root) / "_hq" / "data" / "events.jsonl"
        append_event(events_path, {"type": HEARTBEAT_EVENT_TYPE,
                                   "source_skill": MAINTENANCE_TASK_ID,
                                   "data": beat},
                     holder=f"receipt:{MAINTENANCE_TASK_ID}")
    except Exception:  # noqa: BLE001 - never takes the receipt back
        pass


def validate_maintenance_ran(
    workspace_root,
    since: Optional[_dt.datetime] = None,
) -> dict:
    """Read the newest `maintenance_run` audit event back and confirm the
    dispatcher actually ran (the Bug #98-v3 posture: enforcement binds to the
    substrate artifact, never a narrated sentence).

    `since` (naive = machine-local) restricts ok to an event newer than that
    instant — pass the pre-fire clock to confirm THIS fire's receipt landed.
    Returns {"ok": bool, "reason": str|None, "dt": iso|None, plus the payload
    lists when an event exists}.
    """
    from receipts import iter_receipts

    if since is not None and since.tzinfo is not None:
        since = _to_local_naive(since)

    newest = None
    newest_dt = None
    for r in iter_receipts(workspace_root, task_ids=[MAINTENANCE_TASK_ID]):
        if r["type"] != RECEIPT_EVENT_TYPE:
            continue
        dt_local = _to_local_naive(r["dt"]) if r["dt"] is not None else None
        if newest is None or (
            dt_local is not None and (newest_dt is None or dt_local > newest_dt)
        ):
            newest, newest_dt = r, dt_local
    if newest is None:
        return {"ok": False, "dt": None,
                "reason": "no maintenance_run audit event — the dispatcher did not run"}
    if since is not None and (newest_dt is None or newest_dt <= since):
        return {"ok": False, "dt": newest_dt.isoformat() if newest_dt else None,
                "reason": "newest maintenance_run audit event predates this fire"}
    data = newest["raw"].get("data") if isinstance(newest["raw"].get("data"), dict) else {}
    gap = data.get("roster_gap") or []
    out = {
        "ok": True,
        "reason": None,
        "dt": newest_dt.isoformat() if newest_dt else None,
        "fired_at_slot": data.get("fired_at_slot"),
        "jobs_due": data.get("jobs_due") or [],
        "jobs_completed": data.get("jobs_completed") or [],
        "jobs_failed": data.get("jobs_failed") or [],
        "skipped_disabled": data.get("skipped_disabled") or [],
        # HEAL1 — the surface that asked for this fire, when one did.
        "triggered_by": data.get("triggered_by"),
        # CHATSCAN1 V1b — a closure leg missing from the roster is reported
        # every time this receipt is read back, not only at the fire that
        # wrote it.
        "roster_gap": list(gap),
        "reconcile_legs": data.get("reconcile_legs") or list(RECONCILE_LEGS),
        # cr1#663: the window each job read on that fire, keyed by job id;
        # empty on a receipt written before the windows existed.
        "maintenance_windows": (data.get("maintenance_windows")
                                if isinstance(data.get("maintenance_windows"), dict)
                                else {}),
        # cr1#667: what the run could not reach, and whose connectors they
        # were. An older receipt carries neither and reads as unknown.
        "connectors_unreachable": data.get("connectors_unreachable"),
        "connector_scope": data.get("connector_scope"),
    }
    if gap:
        # NOT ok. A run that closed commitments through some of its declared
        # channels and silently not the others is the "visibly incomplete vs
        # silently partial" distinction this whole check exists to draw — and
        # a validator that answered True here would be the thing making it
        # silent.
        out["ok"] = False
        out["reason"] = (
            "this maintenance run reconciled only part of what it is supposed "
            "to: no leg is registered for " + ", ".join(gap))
    return out


def main(argv: Optional[list[str]] = None) -> int:
    """CLI: print the due-jobs plan for a workspace as JSON.

    python3 maintenance_dispatcher.py <workspace_root> [--now ISO]
    """
    import argparse

    parser = argparse.ArgumentParser(description="Command Room maintenance due-jobs plan")
    parser.add_argument("workspace_root", help="absolute path to the workspace root")
    parser.add_argument("--now", default=None,
                        help="frozen machine-local ISO datetime (testing/simulation)")
    parser.add_argument("--triggered-by", default=None,
                        dest="triggered_by",
                        help="the surface that asked for this run")
    # This CLI IS the scheduled task's own body, and that prompt says the
    # word (`--fired-via <fired_via>`) and exports CR_FIRED_VIA=scheduled, so
    # either one makes this call a fire; a catch-up reaches the dispatcher
    # through `catch_up_plan` rather than through here. With neither it is a
    # READ (cr1#772): the plan, under the guard, and no claim on the slot.
    parser.add_argument("--fired-via", default=None, dest="fired_via",
                        help="'scheduled' (cron) or 'manual' (a person asked) — MAINTGAP1: "
                             "manual fires are exempt from the min-gap guard. Left "
                             "out, CR_FIRED_VIA answers; with neither, a read")
    parser.add_argument("--fire-id", default=None, dest="fire_id",
                        help="the plan's own `fire_id`, on a retry by the same "
                             "fire (cr1#772): another id's fresh marker for this "
                             "slot is a second fire and stands down")
    # T2 FIRE1 SHOULD (F-OFF-8 second half): step 0's mount-freshness
    # preflight as a plugin command, so the baked body carries no improvised
    # `python3 -c` body for a fire to copy.
    parser.add_argument("--preflight", action="store_true",
                        help="print substrate_health.preflight_freshness as JSON")
    # cr1#827: one script job by id, the same `run_job` the merged fire uses,
    # as a plugin command, so the local prompt carries no `python3 -c` body.
    parser.add_argument("--run-job", default=None, dest="run_job", metavar="JOB_ID",
                        help="run one script job with its own --apply leg and "
                             "print the outcome as JSON")
    args = parser.parse_args(argv)
    if args.preflight:
        import substrate_health as _sh

        print(json.dumps(_sh.preflight_freshness(args.workspace_root)))
        return 0
    if args.run_job:
        print(json.dumps(run_job(args.workspace_root, args.run_job,
                                 fired_via=args.fired_via), default=str))
        return 0
    # FIX3 F3-6: export what this run was asked by, so every composer
    # below reads it from one place instead of being threaded through
    # a dozen signatures.
    if getattr(args, "triggered_by", None):
        os.environ["CR_TRIGGERED_BY"] = str(args.triggered_by)
    now = None
    if args.now:
        try:
            now = _dt.datetime.fromisoformat(args.now)
        except ValueError:
            print(json.dumps({"error": f"unparseable --now value: {args.now!r}"}))
            return 2
    fired_via = args.fired_via or os.environ.get("CR_FIRED_VIA") or None
    if str(args.fire_id or "").strip().lower() == "new":
        # cr1#772: the local prompt's first call names its fire, so a second
        # fire in this slot stands down behind it (an unnamed marker would
        # not: see `_named_fire`). The retry hands back the id printed here.
        args.fire_id = uuid.uuid4().hex
    plan = dispatch_plan(args.workspace_root, now=now, fired_via=fired_via,
                         fire_id=args.fire_id)
    print(json.dumps(plan, indent=2))
    return 0


__all__ = [
    "MAINTENANCE_JOBS",
    "OPTIONAL_JOBS",
    "MAINTENANCE_TASK_ID",
    "RECEIPT_EVENT_TYPE",
    "RECONCILE_LEGS",
    "FIRE_MARKER_RELPATH",
    "FIRE_MARKER_STALE_MINUTES",
    "roster_gap",
    "dispatch_plan",
    "due_jobs",
    "maintenance_receipt",
    "merged_seat",
    "merged_rescore",
    "QUIET_RUN_JOBS",
    "QUIET_BY_DESIGN_JOBS",
    "MERGED_SKILL_CLASS_JOBS",
    "DOOR_JOB_OUTCOMES",
    "NOTHING_STAMPED_JOBS",
    "REENABLE_REASON",
    "REENABLE_WRITER",
    "score_door_job",
    "job_counts_as_complete",
    "CATCH_UP_SURFACES",
    "CATCH_UP_SURFACE_ALIASES",
    "CATCH_UP_READ_SURFACES",
    "CATCH_UP_ALWAYS_SURFACES",
    "CONTAINER_MODE",
    "CONTAINER_REFUSAL_LINE",
    "CONTAINER_REFUSAL_REASON",
    "CONTAINER_REFUSAL_NEXT",
    "CONTAINER_REFUSED_JOBS_NAMED",
    "SUNDAY_FAMILY_NAMED",
    "apply_class_jobs",
    "sunday_family",
    "catch_up_surface",
    "catch_up_family",
    "maintenance_staleness",
    "maintenance_failing_jobs",
    "PARTIAL_RUN_STATUS",
    "LEFT_UNREAD_FIELD",
    "left_unread_line",
    "maintenance_left_unread",
    "maintenance_searches_empty",
    "SOURCE_SILENT_RUNS",
    "SOURCE_SILENT_BASELINE_RUNS",
    "SOURCE_COUNT_FIELDS",
    "SOURCES_SILENT_FIELD",
    "silent_sources",
    "source_count_history",
    "maintenance_silent_sources",
    "silent_sources_line",
    "catch_up_plan",
    "run_catch_up",
    "run_job",
    "merged_branch_steps",
    "FOLDER_REQUEST_REASON",
    "NO_FOLDER_REASONS",
    "folder_step",
    "no_workspace_line",
    "workspace_reached",
    "fire_close_line",
    "REENABLED_LINE_FORM",
    "reenabled_line",
    "own_chat_state",
    "needs_reenable",
    "reenable_candidates",
    "chats_state",
    "validate_maintenance_ran",
    "write_fire_start_marker",
]


if __name__ == "__main__":
    sys.exit(main())
