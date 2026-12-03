# Event-Type Registry (Phase 1 Foundation, 2026-07)

**Enum home (decided once, final):** the event-type enum lives in
`shared/data-schemas/events.schema.json` — nowhere else. It is machine-read by
two enforcers, so there is no second copy to drift:

1. **Write time** — `shared/scripts/event_gate.py` (the `append_event()`
   gatekeeper, wired inside `atomic_append_jsonl`'s events.jsonl branch)
   validates every appended event's `type` against the enum via
   `shared/scripts/event_types.py`. Strict (reject) on BOTH entries since
   Phase 4, 2026-07-02 — the burn-in warn-only posture is over.
2. **Static guard** — `tests/run_source_of_truth_test.py` Check 4 fails the
   battery when any documented `"type": "<name>"` literal in skill prose or
   shared scripts is absent from the enum.

> Corrected 2026-07-25: this list used to name a third enforcer — "weekly-audit
> validates live events against the same schema." There is no weekly-audit
> skill in core (`skills/` has `cleanup` and `system-health`), and
> `is_known_type` has exactly one caller: the write gate. **Nothing validates
> event types on the read side.** The same stale claim is echoed in
> `event_types.py`'s module docstring. Do not rely on a read-side check that
> does not exist; see the fossil section below for what real substrate holds.

## Registering a new event type

1. Add the name to the `type` enum in `shared/data-schemas/events.schema.json`.
2. Add a row to the table below naming the **writer** and at least one
   **named consumer** (no consumer-less writes — Writes-checklist item 5,
   enforced at review). If the payload has a required shape, also add it to
   `shared/data-schemas/event-payloads.schema.json`.
3. Never write a type that isn't registered; never spell-variant an existing
   type (the gate normalizes known drift — e.g. `commitment_update` →
   `commitment_updated` — but new drift is a defect).

## Pre-registry fossils — read-tolerated, never writable (2026-07-25)

Real substrate contains event types that are NOT in the enum and are not
going to be. A survey of a live workspace found **52 unregistered types across
216 rows** (of 5,689 total); every one predates the gate going strict, and the
newest fossil write is dated **2026-07-02** — the very day Phase 4 closed the
write path. Nothing has written an unregistered type since, because nothing
can.

**They stay unregistered on purpose.** Three reasons, in order of weight:

1. The enum is the **write permission list**. `is_known_type` has exactly one
   caller — `event_gate`, on append. Registering 52 dead types would
   re-legalize writing every one of them and undo the drift fix this registry
   exists for.
2. Registration requires a **writer and a named consumer** (rule 2 above — no
   consumer-less writes). These have neither. Registering them would break the
   registry's own admission rule 52 times over.
3. `run_source_of_truth_test.py` Check 4 is **green**, which proves no current
   skill prose or shared script declares any of them as a write. They are
   historical rows, not a live code path.

The machine-readable list lives in
`shared/scripts/event_types.py::PRE_REGISTRY_FOSSILS`, with
`is_pre_registry_fossil()` as the read-side classifier. Its job is to let an
auditor distinguish **an expected historical row** from **a new unregistered
type, which is a defect**. It is never consulted on the write path.
`tests/run_event_fossils_test.py` keeps the set honest (disjoint from the
enum; no fossil declared as a write by current code) and — since 2026-07-25 —
anchors it to substrate: `tests/fixtures/event_fossils/_hq/data/events.jsonl`
carries one real-shaped row per fossil, and the suite asserts the fixture's
unregistered types and this list are the same 52 in **both** directions. So a
brand-new unregistered type shows up as a defect instead of being quietly
appended here, and a deleted fossil goes red too. That guard exists because
the whole DOCUMENT-not-register ruling rests on an eight-minute margin — the
newest unregistered write is `2026-07-02T13:54:43Z`, the commit that made the
legacy append path strict is `14:02:43Z`.

Notes on the families, for anyone reading old rows:

| Family | Types | Rows | What it was |
|---|---|---|---|
| `apply_choices_*` (4 spellings), `apply_dispatch`, `chat_action`, `probe_click` | 7 | 54 | Pre-gate widget/dispatch telemetry. The surviving lane is `triage_feedback` + the receipt contract. |
| `pending_review`, `pending_review_resolved`, `pending_review_skipped`, `decision_pending`, `person_review_pending`, `org_review_pending`, `pending_enrichment` | 7 | 55 | The pre-LB1 proposal queue. Superseded by `brain_proposal` / `brain_proposal_resolved`. |
| `cracks_watch_*` | 3 | 11 | The retired "cracks watch" pass. Its role was inherited by the Pulse chat, which LIFECYCLE1 retired in turn; what survives is `brain_proposal` + the weekly `lifecycle` job. |
| `org_added`, `org_archived`, `org_deleted`, `org_membership`, `org_proposal_confirmed` | 5 | 9 | Pre-`org_writer` prose org lifecycle. Superseded by `org_created` / `org_updated`. |
| `person_context_*`, `person_enrichment_pending`, `person_merge_proposed`, `person_record_review_queued` | 5 | 9 | Pre-`people_writer` prose person lifecycle. Superseded by the PID1 lane. |
| `session_close`, `session_end`, `scan_completed`, `substrate_cleanup`, `schedule_updated` | 5 | 14 | Assorted pre-receipt-contract run markers. Superseded by `shared/RECEIPT_CONTRACT.md`. (The row count still includes the one pre-gate `schedule_skipped` row: COPY1 registered that spelling 2026-09-19 — it has a writer row below and is no longer a fossil.) |
| everything else (one-off prose writes: `follow_up`, `artifact_*`, `correction`, `owner_remap`, …) | 19 | 64 | Individually hand-written by pre-gate skill prose; no family, no successor lane. |

Seven fossils are near-misses of a registered name — read them as the
registered type, never re-mint the fossil spelling:
`commitment_update` → `commitment_updated` (the gate already normalizes this
one on append), `corruption-recovery` → `corruption_recovery` (hyphen; the
underscore form is what `recover_corruption.py` writes — the hyphenated
spelling in `RELIABILITY.md` refers to a `_hq/CONFLICTS.md` log line, a
different artifact), `apply_choices_audit` → `apply_choices_applied`,
`meeting_reprocessed` → `meeting_processed`, `reclassification_batch` →
`reclassification`, `pending_review` → `person_pending_review`,
`schedule_updated` → `schedule_created`.

## 2026-07 wave vocabulary (registered up front, Phase 1)

These types are registered once, here, so every later phase's
source-of-truth check passes without re-opening the enum. A type listed
below with a future phase is registered-but-not-yet-written; that is
expected until its phase lands.

| Type | Writer (phase) | Named consumers |
|---|---|---|
| `skill_customization_added` | skill_custom_writer.py (Phase 7, SCL1) | usage-report, coach, cleanup |
| `skill_customization_removed` | skill_custom_writer.py (Phase 7, SCL1) | usage-report, coach, cleanup, update-bridge (re-promotes never re-impose removed seeds) |
| `skill_customization_updated` | skill_custom_writer.py (Phase 7, SCL1) | usage-report, coach, cleanup |
| `skill_customization_reset` | skill_custom_writer.py (Phase 7, SCL1) | usage-report, coach, cleanup |
| `skill_customization_review` | insight-generator Pass 12 distiller (Phase 7, SCL1) | insight-generator (28-day review gate), usage-report |
| `onboarding_seed_ingested` | command-room-onboarding seed hook (Phase 7, Spec 3) | coach, usage-report, update-bridge |
| `explain_once_armed` | `explain_once.arm` — written once per (workspace, surface) by `command-room-onboarding` Phase 6a2 at the end of onboarding (SPEC_SURFACES2 §9, ONBOARD2). `{surface}` | `explain_once.is_armed` / `explain_once.consume` (the only readers — the arm is consumed, not surfaced directly) |
| `explain_once_shown` | `explain_once.consume` — written once per (workspace, surface), the first time the named surface actually renders the line (currently `morning-briefing`, wired at its Step 5 close). `{surface}` | `explain_once.is_shown` / `explain_once.consume` (idempotency check — a second render must return `None`) |
| `schedule_config_healed` | reliability watchdog / change-schedule heal path (Phase 3) — registered for the heal path; R2 landed FLAG-ONLY under sparse-config semantics (no safe additive heal identified: the only orphan-override remedy is a removal, which cleanup never does), so nothing writes it yet | cleanup (Monday note), insight-generator |
| `schedule_parity_checked` | cleanup schedule-parity check (Phase 3, R2) — one audit event per weekly check with ghost/orphan mismatch counts; detect + report, NO config writes | cleanup (Monday note), insight-generator, usage-report |
| `schedule_add_proposed` | cleanup Monday note via schedule_proposals.py (Phase 3, R3) — one event per surfaced later-add proposal; the suppression record (no re-propose for 6 weeks) | schedule_proposals (suppression check), usage-report |
| `schedule_skipped` | `schedule_config.write_schedule_skipped` (SPEC_NIGHTM1_LANES §7, COPY1, 2026-09-19) — ONE row per workspace-local day on a seat where Command Room will not set schedules up: `{reason: scheduler_unavailable|registration_blocked}` — the writer REFUSES any other reason and writes nothing (the schema carries no per-type `data` rules, so the writer is where that enum lives). Written by the scheduler-availability guard that `enable-command-room-schedules` (Phase 0) and `change-schedule` (change mode) call FIRST (the update bridge called it too until cr1#970, when it stopped touching scheduled chats); the same guard is the reason nothing else is written on that path — no registration, no `schedule_created`, no config write. The spelling predates the append gate (14 pre-gate rows carry it as a run marker), which is why it reads as a fossil in old substrate and as this event from 2026-09-19 on. | usage-report / system-health (read-tolerated: how long a seat has been without a scheduler); nothing is wired yet |
| `acting_account_named` | `schedule_config.name_acting_account` (cr1#1139, ruling A5) — ONE row when the owner names a second account as acting for them: `{account_mark, named_by}`. `account_mark` is the org-free `ac-` mark (`schedule_holder.account_mark`), never the account uuid. Written beside the `workspace.acting_accounts` key in `entities.json`, which `connector_config.acting_account_marks` reads; consumer: the audit of who named the account, and system health's accounts line (`task_watchdog.writing_accounts`), which counts that account's rows. |
| `scheduled_writer_declared` | `schedule_config.declare_scheduled_writer` (SPEC_NIGHTM3_LANES §3 R-2, RETIRE1 / SAFETY0, 2026-09-22) — ONE row each time the workspace's declared scheduled writer CHANGES: `{writer_id, previous, declared_by}` (`previous` is the id it replaced, or null). Written beside the `workspace.scheduled_writer` block in `entities.json`; the writer is idempotent, so a re-declaration of the same id writes no row. Called from `enable-command-room-schedules` (before the first registration), through the `run_writer` door on a merged seat (the update bridge's Phase 4.7 called it too until cr1#970). cr1#1138 adds, when known: `account_mark` and `computer_mark` (the holder's marks); on a hand-over (`schedule_config.hand_over_schedules`) `handed_over: true`, `effective_at` and the holder it was taken from as `previous_writer_id` / `previous_account_mark` / `previous_computer_mark` / `previous_device` / `previous_device_digest`; on a holder's own re-declaration after a renamed folder or another organisation `refreshed: true`. | history only — the live declaration is read from `entities.json` by `schedule_config.scheduled_writer` (`fire_guards.scheduled_writer`, `task_watchdog.foreign_writer_count`); this row is the audit trail of who claimed the schedule and when |
| `schedule_changes_applied` | `schedule_handoff.log_schedule_changes_applied` ONLY (cr1#970, the owner's ruling 2026-11-09), through the write door: ONE row per installed version, `{plugin_version, applied_by, fingerprint}` (`fingerprint` is `schedule_handoff.schedule_fingerprint()`, a digest of Maintenance's registered stub (cr1#972) and the shelved, retired and superseded sets), written as the last step of `enable-command-room-schedules/references/schedule-changes.md`, which `enable-command-room-schedules` (Phase 5.95) and `cockpit-setup` (Step 2b) run every time they run. The writer refuses every other `source_skill` (the update bridge included) and writes nothing for a version that already has its row, nor on a computer below the newest row's version (a newer computer's on the same synced folder; `reason: newer_marker`, cr1#991). | `schedule_handoff.pending_line` (the update bridge's Phase 4.7 and FS-01: the one line naming `set up command room schedules` goes quiet once the newest row covers the installed version's schedule work, and comes back when its `fingerprint` differs from today's `schedule_fingerprint()` on a seat at or above its version) |
| `deliverable_landed` | `deliverables.export_claude_doc` composes it and the calling skill appends it through `append_jsonl` (DOCS1 D-2, 2026-09-24) — ONE per document landed in the folder from outside the render chokepoint: `{source: "claude_doc", doc_id, doc_ref, rel, kind, title, format, refreshed}`. Written only when a Claude Doc was produced despite the document-routing rule and the customer (or the owning skill) exported it into the folder; a second export of the same doc within the window refreshes the file in place and writes no second row | `deliverables.export_claude_doc` (the refresh-in-place lookup by `doc_id`), usage-report / value-receipt (how often the built-in docs skill still wins the routing question — the DOCSLEAK1 signal) |
| `schedule_refreshed` | `schedule_refresh.log_schedule_refreshed` (SPEC BRIDGESIL1, 2026-08-27) — one event per FIELD a core plugin upgrade silently re-anchored on a task the customer never customized. `cron` rows are written by `enable-command-room-schedules` Step 1.C2 (and by the Hub through `schedule-changes.md` step 6) from the `landing` of `schedule_backend.plan_default_cron_moves`, whose classify is `schedule_refresh.plan_schedule_refresh` (cr1#967; never a hand-rolled write, Rule 2's one-writer discipline), after the time-only update landed; `old`/`new` carry the literal cron/label value. `prompt` rows are written by Step 1.C directly on a genuine (post-stamp-normalization) content diff; `old`/`new` carry a short `schedule_refresh.prompt_fingerprint` digest, never the full bootloader body (events.jsonl is additive-forever). `command-room-update-bridge` reaches neither since cr1#970 (it touches no scheduled chat); it has no separate writer. Shape: `{task_id, field: cron\|label\|prompt, old, new, origin: "bridge"}`. Undoable via the existing `change-schedule` override path exactly like any other cron edit — this writer never touches `workspace.schedule_config` itself, so "customized" reverts to true the moment the customer changes it back. A CUSTOMIZED field never reaches this writer (`plan_schedule_refresh` classifies it `preserve`, not `silent_apply`) — see the mutation fence in `schedule_refresh.py`. | morning-briefing (`schedule_refresh.announce_lines` — one render-once line per `cron`/`label` row since the last brief, Ruling §0.3; `prompt` rows are never announced, plumbing only) — the only wired reader as of this build; `prompt`/system-health/usage-report are read-tolerated future consumers of the raw event, not yet wired |
| `late_fire` | `late_fire.check_lateness` on scheduled-context fires ONLY, against an unserved slot (Phase 3 R4; served-slot ledger + run-mode gate v4.5.2 R2 — manual fires and schedule-change re-anchors never write it; carries `data.fired_via: catchup`) | cleanup (chronic-lateness detection), insight-generator (better-default-time proposals), system-health (R3 cadence truth) |
| `fire_stopped` | `receipts.log_fire_stopped` ONLY (cr1#603), through the write door (`receipts:log_fire_stopped`) from the scheduled-task bootloader, before any STOP line it posts once the workspace is reachable: `data: {task_id, kind: fire_stopped, abort_code, fired_via, forwarded_writer, declared_writer, foreign, detail?, machine?}`. `abort_code` is the stop path's own name (`receipts.FIRE_STOP_REASONS` holds the plain words); `foreign` is `writer`, `device` or null. NOT a receipt type of any task: a stopped fire did no work, so the watchdog still reads the chat as late, and this row is what lets it say why. The one row a foreign fire may write (the door skips the foreign leg for this writer only). | `receipts.last_fire_stop` (the newest per task), `task_watchdog.plain_english_lines` (the late sentence gains the last recorded reason), system-health and the morning brief through the verdict |
| `clock_untrusted` | `late_fire._clock_field` via `trusted_now`, ONCE PER PROCESS, only when the machine clock is provably wrong (SPEC CLOCK1) — `{direction: stale|ahead, source, skew_seconds, machine_now, corroborated_now}`. Telemetry only: it never blocks a fire, and a workspace with a healthy clock never writes one | cleanup (chronic-skew detection), insight-generator |
| `pulse_run` | Pulse orchestrator (Phase 3/6 quick win B) | insight-generator (cadence baseline), usage-report, value-receipt |
| `triage_feedback` | apply-choices, on every inbox action at dispatch (Phase 6, Loop 1) — `{sender, domain, bucket_assigned, action_taken, draft_offered}` via `triage_feedback.build_triage_feedback_event` | insight-generator Pass 13 (sender-priority proposals), usage-report |
| `voice_block_updated` | the `learning` job's voice leg (`learning_pass.run_voice_leg`) after merging a learned line into `_hq/voice/voice-block-<skill>.md`, and `learning_pass.land_answered_rules` for a rule the owner said yes to — `{skill, op, section, phrases, target_blocks, delta, rule, effect, rests_on, corrections (references to the rows, no draft text), item_fingerprints, item_counts, learned_line, previous_markdown (the whole prior FILE, or null), had_override, fingerprint, proposal_id, confirmed_by (a yes only), evidence_rows, brain_batch_id, parent_batch_id and undo_group (a job's change is its own group under the run), brain_change_class, detector}`. Written by these two only, through `_write_voice_change` (the onboarding style seed writes `onboarding_seed_ingested`, never this type); the class stamp is what `change_feed` keys on | `change_feed` (the learned line in the morning brief's CHANGED section, and each change's `rule`, `effect`, `rests_on` and Undo), `brain_undo` (`_reverse_voice_block_update` reads `skill`, `op`, `section`, `delta`, `learned_line`, `previous_markdown`, `had_override`; the undo list and receipt read `rule`), `learning_pass.learned_rules` (the rule's own record) |
| `voice_block_reverted` | `brain_undo._reverse_voice_block_update` — `{skill, restored, had_override, change_ref, partial (some of the rule still stands), removed_line, archived_to, undone_by}` | `change_feed` (`changes_undone`), `brief_gates` staleness (it re-reads the override file, whose absence after a revert is the answer), `brain_undo` (a retry reads `change_ref` to finish a reversal whose marker failed, and `restored` to tell whether the file went) |
| `voice_correction_logged` | `voice_corrections.log_in_passing`, the ONE entry every in-passing correction lane calls (`correction_turn._record_correction` and the composers' contract paragraph) — `{skill, domain, recipient_id, said (the person's own words, truncated), correction_type, correction_fingerprint, brain_batch_id, brain_change_class: voice_correction}`. The row itself lands in `_hq/voice/corrections-<skill>.jsonl`; this is what makes the act findable, narratable and undoable | `brain_undo` (`_reverse_voice_correction` reads `skill` + `correction_fingerprint`), any surface narrating the batch |
| `voice_correction_retracted` | `brain_undo._reverse_voice_correction`, after `voice_corrections.retract_correction` APPENDS the retraction row (nothing is ever removed from a corrections log — M's ruling R-20) | `change_feed` (`changes_undone`), the operator reading what an undo took back |
| `prep_weights_updated` | the `learning` job's prep leg (`learning_pass.run_prep_leg`) after writing call-prep's `section_weights` — `{changes:[{meeting_type, section, from, to}], fingerprint, brain_batch_id, brain_change_class, detector}` | `change_feed` (the learned line), `brain_undo` (`_reverse_prep_section_weight` reads each row's `from`) |
| `prep_weights_reverted` | `brain_undo._reverse_prep_section_weight` | `change_feed` (`changes_undone`), the operator reading what an undo put back |
| `exemplar_promoted` | the `learning` job's exemplar leg (`learning_pass.run_exemplar_leg`) — `{kind, direction, previous_text|null, fingerprint, brain_batch_id, brain_change_class, detector}` | `change_feed` (the learned line), `brain_undo` (`_reverse_exemplar_promotion` reads `previous_text` and `kind`) |
| `exemplar_reverted` | `brain_undo._reverse_exemplar_promotion` | `change_feed` (`changes_undone`), the operator reading the archive |
| `learned_line_deleted` | the profile page, when the reader deletes a learned line - `profile.delete_learned_line` via `profile._write_deletion_event`, one row per join key; and the Hub's Settings tab, when the owner deletes one learned rule - `cockpit_helpers._delete_rule_items`, one row per item fingerprint of that rule (cr1#781): `{key, skill, op}` for a voice line (one per proposing op), `{key, meeting_type, section, fingerprint}` for a prep-section line, `{key}` alone for a line no learning job derives | the `learning` job (`learning_pass.deleted_learned_fingerprints`, unioned into `_excluded_fingerprints`, so a deleted line is never re-derived on the next fire) |
| `prep_feedback` | orchestrator-past-meetings grades the prep brief against the transcript after meeting-notes runs (Phase 6, Loop 3) — `{meeting_id, meeting_type, sections_hit, sections_rendered, sections_missed, unpredicted_topics}` via `prep_grading.build_prep_feedback_event` | the `learning` job's prep leg (`learning_pass.run_prep_leg` — section weights), value-receipt |
| `meeting_summary` | `meeting_substance.record_meeting_substance` ONLY (cr1#1014, train 4), through the write door (`meeting_substance:record_meeting_substance`) from meeting-notes Step 5j, which the Maintenance capture fire also runs: one row per processed meeting, and one more per teammate's note on it. `data: {source_ref, title, summary (what was said, at most 400 words), topics: [{topic, said}], notes_from: transcript\|owner_notes\|teammate_notes, notes_author?, meeting_ts?, clipped?, display_only: true}`; `primary_thread_id` and `person_ids` on the row. For display only (ruling C3): an ask that needs the exact words goes back to the transcript by `source_ref`. A second row for the same meeting from the same notes is never written. Not a substance family in `substance_events` (it restates the meeting, so it must not count twice in the binding gauge). | `meeting_substance.meeting_summaries` (workspace-manager's what-was-said asks, through the read door) |
| `feedback_captured` | `meeting_substance.record_meeting_substance` ONLY (cr1#1014, train 4), beside the meeting's `meeting_summary`: one row per piece of feedback someone gave in the meeting. `data: {source_ref, said (their words, at most 80), about, kind: request\|complaint\|praise\|other, from_person_id?, from_name?, title, meeting_ts?, clipped?}`. The same words from the same meeting are never written twice. | `meeting_substance.feedback_entries` and `meeting_substance.meeting_summaries` (workspace-manager, through the read door) |
| `prep_brief` | BOTH prep paths — the morning-brief fire's prep leg (SPEC BRIEFMERGE Phase 2.95, `generated_by="morning-brief"`; before that, the retired upcoming-meetings chat) AND call-prep on-demand 'prep me' — one per Call_Prep brief saved, via `receipts.log_prep_receipt` ONLY (v4.5.2 S1; F-29/F-29b) — `{meeting_id, slug, artifact, generated_by, fired_via, refreshed, meeting_start?, attendee_person_ids?}` (`attendee_person_ids`, cr1#1304: the attendees' resolved ids, so the Hub's month dashboard files the prep under its people). NOT a task-run receipt: five briefs in one fire are five prep_brief events and ONE pack_run | morning-briefing no-prep detection (`receipts.prep_exists_for_meeting` — the "no prep" flag may only render when NO receipt exists for that meeting id), the prep leg's / call-prep's refresh-in-place check, value-receipt |
| `prep_weight_proposal` | **the RETIRED interactive Pass 15** (Phase 6, Loop 3) — one per user decision on a proposed call-prep section-weight change. Nothing writes this any more: the `learning` job applies the weight itself and writes `prep_weights_updated`. Rows already on disk still read; the weight they recorded landed in the call-prep skill config (`_hq/data/skill_config/call-prep.json`), which is where the `learning` job writes it too. | call-prep (reads section weights before rendering), usage-report |
| `extraction_hint_proposal` | insight-generator Loop 5 pass (Phase 6, Round 3) — one per user decision on a proposed extraction hint; the applied hint appends to `_hq/data/extraction-hints.md` | meeting-notes (extraction prompt), cru_match (resolution language), usage-report |
| `exemplar_update_proposal` | **the RETIRED interactive Pass 16** (SPEC OUT8) — one per user decision on a proposed workspace-exemplar update (`{user_action, fingerprint, kind}`). Nothing writes this any more: the `learning` job promotes automatically and writes `exemplar_promoted`. Rows already on disk still read. | every STANDARD_KINDS composer (reads the exemplar at render time via `exemplars.get_exemplar`), usage-report |
| `sender_priority_proposal` | insight-generator Pass 13 (Phase 6, Loop 1) — one per user decision on a proposed sender/domain priority rule (`user_action` applied/edited/declined/skipped, `fingerprint`); the applied rule lands in `_hq/data/sender-priority-rules.json` | insight-generator (60-day fingerprint cooldown via `proposal_ledger`), usage-report |
| `surface_preference_proposal` | insight-generator Pass 14 (Phase 6, Loop 2) — one per user decision on a proposed suppression; the applied rule lands in `_hq/data/surface-preferences.json` | insight-generator (60-day cooldown), every widget orchestrator (reads the store to filter), usage-report |
| `confidence_override_proposal` | insight-generator Loop 4 calibration (Phase 6, Round 2) — one per user decision on a proposed match-score threshold change; the applied value lands in `_hq/data/confidence-overrides.json` | `confidence.py` accessors (read the override), cru_match (thresholds), usage-report |
| `chase_policy_proposal` | insight-generator Pass 7b propose-and-apply (Phase 6, Loop 6) — one per user decision on a per-relationship-type chase window; the applied rule lands in `_hq/data/chase-policy.json` | orchestrator-commitments (chase cadence), email-writer (follow-up drafts), usage-report |
| `commitment_noise_proposal` | insight-generator S3 rider (Phase 6, Round 2) — one per user decision on a proposed never-track rule; the applied rule appends to `_hq/config/commitment-rules.md` | every commitment producer (capture floor reads the rules file), usage-report |
| `dont_forget_feedback` | Pulse `resolved` on a person-dormancy item ("expected" / "just busy") writes it with `{person_id, feedback}` (Phase 6 Loop 2/quick win B made the writer explicit — it drives the existing 14-day suppression the dormancy pass already reads at Phase 3 step 6, and Quick Win B ALSO widens `cadence_override_days`) | Pulse dormancy pass (14-day suppression skip), insight-generator Pass 14 (dismissal mining, BOTH families), usage-report |
| `session_sweep_run` | HISTORICAL (cr1#2186, 2026-12-01: the session-sweep skill is retired; no writer now, old rows still read) — was one audit event per nightly run: sessions scanned, events recovered | cleanup (R10 scheduled-output self-audit), value-receipt, weekly-recap |
| `session_backfill_run` | HISTORICAL (cr1#2186, 2026-12-01: the session-backfill skill is retired; no writer now, old rows still read) — was one audit event per confirmed backfill batch | cleanup, value-receipt, usage-report |
| `maintenance_run` | `maintenance_dispatcher.maintenance_receipt` (MAINT1) — exactly one per `maintenance` task fire: `{fired_at_slot, jobs_due, jobs_completed, jobs_failed, skipped_disabled}`. The dispatcher's own receipt; each job's success stays its own receipt type. Status `partial` (cr1#979) when a due connector job was left unread, named under `jobs_left_unread`; `sources_silent` (cr1#1007) names a source that usually brings items in and read nothing on its last runs; `connector_searches_empty` (cr1#1002) names, by connector category, the tool searches that loaded no tool even on their retry; `stages_refused` (cr1#1843) names each input whose stage refused it on this fire, `{job, kind, reason}` with the stage's own word (`too_large`, `no_content`, `no_count`, `count_mismatch`, or `not_landed` for a stage that raised), read from this fire's own step rows (keyed `<fire>:<kind>`; a typed run's since the previous `maintenance_run`), and the owner's `summary` then says the step refused what it was handed instead of that the connection was not confirmed as read; each omitted when empty. `not_on_this_seat` (cr1#1844), on a cloud fire only, names each job a cloud fire can never run (the session sweep), `[{job, last_read, days_since_read}]` with the day of its last read that happened and how many days ago that is, both null with none: it is not counted due there, its writer is not called and its cursor holds; Chalette's record only, never a line to the owner (cr1#1489's ruling): the health check hides a job named here only while its own newest record is not an error | `maintenance_dispatcher.validate_maintenance_ran`, task_watchdog (task freshness + `check_maintenance_jobs` gate), usage-report, `cockpit_helpers.maintenance_status` (`jobs_left_unread`, through `maintenance_dispatcher.maintenance_left_unread`) cr1#1602: carries `timings` like the Hub tasks' and the brief's `pack_run` (see `pack_run`). |
| `maintenance_heartbeat` | `maintenance_dispatcher.maintenance_receipt` (cr1#666) - exactly one right after every `maintenance_run`, a no-op fire included: `{finished_at, fired_via, jobs_completed, jobs_failed}` (the two are counts), plus `triggered_by` when a surface asked. Not a receipt type, so task freshness still reads the receipt alone | `cockpit_helpers.maintenance_status` (the Command Room Hub's `status/maintenance` document: the fire's finish time) |
| `path_repair` | `path_repair.repair` / `path_repair.undo` (SPEC PATHREPAIR1 v2) — written ONLY on a SUCCESSFUL repair or undo, never on an unrepairable finding AND never on an UNKNOWN vantage (ruling 1/2: ambiguous, zero-candidate, ephemeral-only-candidate, or "can't be probed from here at all" — session mount / another machine's registration / disconnected drive — are all NO-WRITE, and UNKNOWN is additionally never alarm-worthy; `task_alarm.classify_dark_surfaces` recomputes the DEAD-and-unrepairable verdict live from the registration record every render, exactly like the `late`/`receipt_gap`/`never_authorized` classes it sits beside, so no event is needed to surface it and none is spammed per fire). `data.status` is `repaired` or `undone`; carries `old_root`, `new_root`, `task_ids` (the registered bindings the repointed `workspace_root` now serves), `trusted` (true when the caller supplied its own live root rather than this module discovering one), and — present only when `data.status` is `repaired` — `pre_repair_config` (the workspace_root/workspace_basename/root_fingerprint triple as they read immediately before this repair, ruling 5's durable-undo record) | `path_repair.undo` (reads the LATEST `path_repair` event for a root straight off `events.jsonl` — no in-memory receipt required — and restores `pre_repair_config` when the event's `data.status` is `repaired`), any future audit/diagnostic read of a workspace's move history |
| `m1_voice_proof_shown` | command-room-onboarding Phase 5b voice proof (shipped v4.4.0; registered here retroactively — it was written without enum registration, the exact drift this registry stops) | usage-report, coach (onboarding-beat telemetry) |
| `commitment_reclassified` | `commitment_state.promote_task_to_commitment` (Phase 2 Stage D — triage `make task`/`promote` verbs) + `shared/scripts/migrate_commitment_kinds.py` (S6 one-time partition, dry-run default) | the projector (`load_open_commitments` kind-override fold), `commitment_counts` by_kind, commitment-triage, `stale_tasks` |
| `commitment_reopened` | `commitment_state.reopen_commitment` (Phase 2 Stage D — S4 triage undo; also the reconcile-sent `undo` affordance may migrate here) | the projector (`load_open_commitments` order-aware closure state), `close_commitment` idempotency (a reopened item may be re-closed), commitment-triage |
| `commitment_reassigned` | `commitment_state.reassign_commitment` (v4.6.0 S4 — the `reassign to [name]` verb + the "that's actually [name]'s" chat phrase; W4b's Theirs→[name] confirm verb dispatches it with `confirmed: true`) | the projector (`load_open_commitments` reassignment fold — latest event wins; unconfirmed reassignments stamp `pending_review` so the item sits in the unconfirmed bucket and never enters chase), `commitment_counts` direction buckets, commitment-triage, the daily Waiting On / My Plate chats (CTS1; pre-split: the Commitments chat) |
| `commitment_partial_received` | `commitment_state.mark_partial_received` (v4.6.0 MC1 — the per-person `mark received from [name]` verb on a multi-counterparty commitment; records "counterparty X delivered" WITHOUT closing the item) | the projector (`load_open_commitments` receipt fold — accumulates `data.received_from` / `data.received_from_names`, stamps `data.all_counterparties_received` when the roster is complete), the daily Commitments chase fan-out (drops received counterparties from the per-person nudge set), the closure PROPOSAL (all-received → propose close, never auto-close) |
| `chat_dismissal_cleared` | `mute_ledger.clear_dismissal` / `clear_dismissals` (v4.6.0 S4 — the Unmute verb on the `show muted` ledger + the triage batch-undo's mute reversal, F-20 P3a; an undo's clear carries `seq_only: true` and lifts only the dismissal at `dismissal_seq`, cr1#1364) | `mute_ledger.live_mutes` / `active_dismissal_target_ids` (THE dismissal-liveness readers — every surface that filters on an active `chat_dismissal` honors the clear), show-my-list render filter, relationship_moves exclusion pass, the Commitments/Pulse/Inbox orchestrator dismissal filters |
| `person_proposal_resolved` | apply-choices confirm-section dispatch via `confirm_flow.build_person_proposal_resolved_event` (v4.6.1 W4b — the proposal tombstone: `Add person` writes it with `resolution: person_added` after `people_writer.create_person`; `Same as [existing]` with `resolution: same_as` after `people_writer.add_person_alias`; `Not relevant` with `resolution: not_relevant`, nothing else written; cr1#1222: the Hub's Someone else on an identity row, `cockpit_helpers._person_link_someone_else`, writes `resolution: same_as` with the named person and NO alias, stamped `brain_change_class: person_proposal_tombstone` under one `hub_` batch so one undo reopens the sightings) | `confirm_flow.load_open_person_proposals` (adjudicated proposals stop re-surfacing — the F-46 P2b stranding fix), usage-report |
| `visual_gate` | `visual_gate.log_visual_gate` (SPEC OUT2 §3 — one per STANDARD_KINDS .docx the render-then-critique pass examined: `{doc, rendered, findings, fixed}`, plus `skipped_reason` when the preview ladder returned None; WARN-ONLY FOREVER at the code layer — the gate is judgment, not schema) | usage-report / insight-generator (mine it to prove the gate fires and to spot recurring visual defects; audit-trail type per the pack_run precedent — no code-shaped reader by design) |

## Connector-agnostic lane (connector-agnostic-v1, 2026-07-11)

Registered up front (Phase 1) so every later phase's source-of-truth check
passes without re-opening the enum. Each is registered-but-not-yet-written
until its phase lands (writer phase noted). Contract: `shared/ACCOUNT_SCOPE.md`
(Layer B/C). Owner of the `workspace.connectors` / `workspace.accounts` blocks
these describe = `workspace-manager` (WORKSPACE_API ownership map); onboarding
and update-bridge write only as declared delegates through the
`connector_config.py` setter.

| Type | Writer (phase) | Named consumers |
|---|---|---|
| `connector_detected` | drift-detect in workspace-manager / a silent maintenance task (Phase 4, C2) — one event when a new MCP server-id or account address first appears; carries `{server_id, provider?, fingerprint_matched?}`. Silent/scheduled fires only FLAG (R13), never prompt | command-room-onboarding (classify-before-use gate), workspace-manager (drift reconcile + fingerprint re-pair confirm), usage-report |
| `fire_delivery_changed` | `fire_delivery.set_artifact_publish` (SPEC_NIGHTM3_LANES §2 I-12 (8), IDENT1, 2026-09-23) — ONE row each time the workspace's "publish my scheduled pages" setting CHANGES: `{artifact_publish, previous}`; the same value again writes nothing. Written by workspace-manager through the `run_writer` door on the customer's own words (`publish my scheduled pages` / `stop publishing my scheduled pages`). | history only — the live setting is read from `entities.json` (`workspace.fire_delivery`) by `fire_delivery.artifact_publish_enabled` |
| `fire_delivery_flag` | a scheduled fire that was ALLOWED to republish its page and did not (`fire_delivery.flag_row`, IDENT1 I-12 (8)): `{task_id, reason: no_stored_page|tool_absent|republish_refused|page_not_landed}` (`page_not_landed` whenever the page did not land, whatever the tool or the stored address), appended through `append_jsonl`. A fire never asks about it (I-16). | the next interactive chat (workspace-manager), which can offer to publish the page once |
| `connector_backend_changed` | workspace-manager `set my email backend to [connector]` verb via the `connector_config.py` setter (Phase 4, C1); update-bridge additive migration writes it through the same delegated setter (N1) | `connector_config` readers (declared-backend resolution), command-room-update-bridge (migration idempotency), usage-report |
| `connector_job_set` | `connector_config.set_connector_job`, the one writer of a declared connector's `job` block (cr1#1877); also written when `set_declared_backend` puts a confirmed job back to draft (reason `server_changed`). Carries `{category, state, origin, provider_key, shape_sha, reason}` only: never a shape body, a display name or an address. | none yet (the Hub's Connectors panel reads the record itself, slice 1) |
| `connector_job_drafted` | `connector_config.draft_from_seat`, through the update bridge's `connector_jobs_draft_v1` (cr1#1877 slice 0): one per declared row given a draft block. Also `connector_config.draft_meetings_from_tools`, through `connector_jobs_meetings_v1` (slice 3a, decision 152m): one when a meetings row is drafted from the session's tools. Same fields as `connector_job_set`. | none yet (narration of the migration) |
| `connector_job_tested` | `connector_setup.apply_setup` through `connector_config.set_connector_job` (cr1#1877 slice 1): a Hub Connectors panel test applied to a job, its result and shape hash only. Same fields as `connector_job_set`. | none yet (the panel reads the record itself) |
| `connector_job_approval` | `connector_setup.apply_setup` (cr1#1877 slice 1): the page's approval of a job as the panel saw it, `reason` `page_<state>`. Same fields as `connector_job_set`. | none yet |
| `connector_job_cleared` | `connector_setup.apply_setup` through `connector_config.set_connector_job` (cr1#1877 slice 1): a job skipped on the panel. Same fields as `connector_job_set`. | none yet |
| `account_classified` | command-room-onboarding account-enumeration gate (Phase 4, R11) + workspace-manager classify verbs, both via the `connector_config.py` setter — `{address, role, surface, write_to_business, binding_verified}` | the writer wall (`account_scope_gate.enforce_scope` at the `atomic_append_jsonl` chokepoint in atomic_write.py + `account_scope_gate.enforce_record_scope` in `people_writer`/`org_writer` — R2/R3), `connector_config` scope readers, usage-report |
| `account_role_changed` | workspace-manager reclassify verbs (`[address] is my personal account`, `mark [account] out of scope`) via the setter (Phase 4, R10/C6) — `{address, old_role, new_role, old_dials, new_dials}`; a business→personal transition also emits `account_scope_masked` for the silent window | `connector_config` scope readers, the tombstone machinery (R5), usage-report, cleanup (misclassification audit trail) |
| `account_scope_masked` | the tombstone machinery on a business→personal reclassification (Phase 4, R5/R10) — an IN-PLACE scope mask (never a row move): `{address, masked_account_id, from_seq?, reason}`. Readers honor it; events.jsonl rows are never physically moved (seq/source_event_seq chains, closure refs, dedup idempotency, `.source_refs.idx` all depend on them) | every substrate reader's scope-mask honor pass (people-view, CRU projector, dormancy, relationship-moves), cleanup, usage-report |
| `account_scope_restored` | the tombstone machinery on a personal→business restore (Phase 4, R10) — un-masks previously masked rows + offers a rescan: `{address, masked_account_id, reason}` | the same scope-mask readers (restore path), command-room-onboarding (rescan offer), cleanup, usage-report |

## Reminder lane (v4.6.0 W4a)

| Type | Writer | Named consumers |
|---|---|---|
| `reminder` | `shared/scripts/reminders.py` builders, routed from the user's "remind me about X on [day]" (show-my-reminders owns the phrase family), appended via `event_gate.append_event` | morning-briefing (Pinned + Upcoming reminders sections), show-my-reminders, `reminders.active_reminders` |
| `reminder_updated` | `reminders.build_reminder_updated_event` — "push it to Friday" (push), "keep" (acknowledged touch, resets the escalation clock), wording fixes (edit) | morning-briefing, show-my-reminders (the reader folds pushes into the effective pin date) |
| `reminder_deleted` | `reminders.build_reminder_deleted_event`: "delete the reminder", or a Hub Delete press (`cockpit_helpers.apply_hub_choices`, cr1#1221). Carries its undo handle (`brain_batch_id` + `brain_change_class`); the owner's `undo` appends a `reminder_updated` with action `restore` (`reminders.restore_reminder`, via `brain_undo`) | morning-briefing, show-my-reminders, the Hub Today feed (`reminders.active_reminders` drops the id on every surface; a repeat never re-arms) |
| `reminder_cleared` | `reminders.build_reminder_cleared_event` — "done with the reminder" | morning-briefing, show-my-reminders (one-shots deactivate; repeating reminders re-arm to the next occurrence — derive-next-on-read, NO scheduler) |

Hard rules (gate-enforced in `event_gate.py`, unconditional — both entries,
strict or legacy):

- **`data.origin` must be `user_explicit`.** No skill, sweep, or scheduled
  task may ever mint or mutate a reminder. The builders reject any other
  origin, the gate rejects it again at append, and the reader ignores any
  reminder-family event without it (a gate bypass never renders).
- `reminder` gets `data.id` minted `rem_<ulid>` when absent;
  `reminder_updated` / `reminder_cleared` / `reminder_deleted` without
  `data.reminder_id` reject
  (dead letters).
- **Reminders are NOT commitments.** Never a commitment kind, never in
  buckets/counts/chase/triage — separate types keep them out structurally.
  `data.ref` may point at a commitment for context; clearing one side never
  touches the other.
- **Recurrence lives here, not on commitments** (M decision 2026-07-09):
  `data.repeat` = `weekly` | `monthly` | `{"every_days": N}`.
- `personal: true` (default when no tracked business entity is referenced)
  renders ONLY in M-facing surfaces; `reminders.active_reminders` excludes
  personal rows unless called with `surface="m_facing"`.

The commitments/decisions/interactions the session sweep RECOVERS are written
as the existing `commitment` / `decision` / `interaction` types through
`append_event()` (dedup via `source_ref = "session:{session_id}"` in
`.source_refs.idx`) — no parallel "swept" variants of existing families.

## Session chapter lane (SPEC SESSSTORY1, 2026-08-27)

The raw material session-sweep's NARRATIVE leg composes from. Facts
(commitment/decision/interaction/note) were already end-session-proof; the
human-readable session-notes BLOCK was not — it wrote only inside the "end
session" ritual, which most sessions never run. This lane is the one new
registered type SESSSTORY1 adds; the narrative leg itself introduces no
second one (see the hard rule below).

| Type | Writer | Named consumers |
|---|---|---|
| `session_chapter` | `shared/scripts/session_chapter.py::log_chapter` — an OPTIONAL, one-line marker a session may append at a natural work boundary (a deliverable produced, a decision logged, a topic closed); `data.text` is exactly one line (embedded newlines reject at the writer), `data.source_ref = "session:<id>"` | `shared/scripts/session_chapter.py::load_chapters` / `chapter_lines_for` — read by `shared/scripts/session_narrative.py` (the sweep's narrative leg) to compose that session's notes-file block without re-reading the transcript |

Hard rules:

- **One line, always.** `log_chapter` raises `SessionChapterError` on empty
  or multi-line text — a chapter marker is a pointer into a moment, not a
  paragraph. Full detail belongs in the ordinary commitment/decision/
  interaction/note capture, which already exists for it.
- **Advisory, never mandatory (SPEC SESSSTORY1 §0 Ruling 1).** A session that
  writes zero chapters is not a defect: the narrative leg falls back to the
  session-sweep SKILL's own transcript summarization at sweep time, exactly
  as it already does for the other three recovered families.
- **No mid-chat .md write, ever.** `session_chapter` is the ONLY substrate
  this lane touches during a live session. The composed session-notes block
  itself is written later — overnight by the sweep, or on-the-spot by "end
  session" — never from inside a chapter-marker append (§0 rationale: sync
  churn + the bundling rule).
- **The compose-dedup marker rides the EXISTING `note` family — no second new
  type.** Both the sweep (`origin: "swept"`) and the "end session" ritual
  (`origin: "ritual"`) that successfully compose a session's block land the
  SAME kind of row: a `note` event, `data.recovered_kind: "session_narrative"`,
  `data.source_ref` = `session:<id>:narrative` (session_narrative.py's
  `narrative_source_ref` — deliberately NOT the plain `session:<id>` ref the
  table above already uses per-item, since that string is shared across every
  capture of one session and is explicitly not a valid whole-session dedup
  key). Indexed through the ordinary `.source_refs.idx` sidecar; whichever
  writer lands first wins and the other skips via
  `session_narrative.already_composed`.
- **Counts-only, never transcript content.** The composed .md block itself
  may (and should) read as real prose — it is literally the session notes —
  but it is built ONLY from a session's own chapter one-liners plus
  structural counts of recovered items (`"Captured: 2 commitments, 1
  decision."`), never from a fresh raw-transcript read inside the write-side
  module. The substrate marker event above carries no text from the block at
  all, just bookkeeping — same discipline as every other sweep receipt.
- **Never creates a notes file (§0 Ruling 4).** `session_narrative.
  compose_and_append` appends only to an ALREADY-EXISTING
  `SESSION_NOTES*.md`; a project with no notes convention gets `session_chapter`
  / recovered-item events only, same as any other silent-skip fence in this
  codebase.
- **Swept narrative is quarantined until confirmed (SPEC SESSQUAR1,
  2026-08-28).** A swept compose lands in a SIDECAR next to the notes file
  (the notes file's own name with `.swept.md`, e.g.
  `SESSION_NOTES_<folder name>.swept.md`, created only when the notes file itself
  exists), never inline — composing surfaces that load `SESSION_NOTES` at
  fire time therefore never see unconfirmed narrative. The "end session"
  ritual is the confirming touch: `mark_composed(origin="ritual", ...)`
  promotes the sidecar's entries inline (headings re-marked
  `origin: swept, confirmed`) via `session_narrative.promote_swept`. The
  sweep's own `origin="swept"` marker never promotes.

## Balance lane (SPEC BAL1, 2026-07-19) — personal, m_facing only

| Type | Writer | Named consumers |
|---|---|---|
| `balance_nudge_suggested` | `shared/scripts/balance.py::compute_balance` (the Balance skill is RETIRED, cr1#552: no surface calls it; rows on disk stay readable) — ≤1 per Sunday fire, `data.personal: true` always; payload `{tie_person_id, kind, evidence[], gap_days, baseline_days, open_slots[], proposed_action{kind, venue, draft_event_seq}}` | the balance skill's own dedupe pass (7-day per-tie window), `personal_leak.is_personal` (classifies the lane). **NO org-facing surface reads it** — the org-scoped reader (`events_io.load_events_org_scoped`) drops it by design, and Pulse's cadence math excludes it (never counts as an interaction). |
| `balance_nudge_actioned` | **`balance.record_actioned`** (RETIRED with the skill, cr1#552: apply-choices no longer calls it; rows on disk stay readable) — the single gated writer for the apply-choices `balance` dispatch `book` confirm path (OI-3 B-1 2026-07-26; was a prose writer, which is the Gate 3 / Gate 17 defect it closed). Balance SKILL Step 4 confirm item 3 and apply-choices both name the helper and carry the same pinned type; `run_fu_pretest_pins_test` asserts the two stay equal. `data.personal: true` always; payload `{tie_person_id, source_nudge_seq, kind, personal, proposed_action{kind, venue, draft_event_seq}}` (+ optional `hold_start`) — `source_nudge_seq` is the seq of the `balance_nudge_suggested` row this confirm answers (`compute_balance`'s returned `nudge_seq`), so the linkage joins back by id rather than by tie-plus-time proximity; `draft_event_seq` links to the queued draft. **Idempotent on `(tie_person_id, source_nudge_seq)` — identity, never a clock** (OI3FIX 2026-07-26): the same card re-clicked is a permanent NO-OP that reports what is on disk and what diverged, while a NEW card writes a new linkage immediately. `DEDUPE_WINDOW_DAYS` governs the SUGGEST side only and is not read here | `personal_leak.is_personal` (type-classified via `_PERSONAL_EVENT_TYPES` — org-scoped readers drop it). **NO org-facing surface reads it** — same lane rules as `balance_nudge_suggested`. |

Hard rules: personal-lane end to end — renders only at `surface="m_facing"`;
excluded from every cadence/interaction computation; the `tie: "personal"`
marker on person records partitions the entity set (every dormancy emitter, both
secondary dormancy emitters, and relationship-moves all skip personal ties —
BAL1 D1.1). The reservation path is propose-and-confirm only: the nudge event
never books, sends, or spends; `proposed_action.draft_event_seq` is populated
by a follow-on append after the user's explicit `book` click.

## Deal lane (SPEC PIPE1, 2026-07-13)

The deal-tracking vocabulary. All five Part 1 types are written ONLY by
`shared/scripts/deal_state.py` — the single writer/closure path for `deal.*`
fields (mirrors the commitment_state doctrine: one closer, loud failures,
idempotent terminal writes). Payload shapes in `event-payloads.schema.json`.
The two Part 2 types are registered up front per the wave pattern
(registered-but-not-yet-written until the deal-signal detector ships).

| Type | Writer | Named consumers |
|---|---|---|
| `deal_created` | deal_state.create_deal / adopt_deal | pipeline-tracker (open-set + digest deltas) |
| `deal_updated` | deal_state.update_deal | pipeline-tracker (digest deltas) |
| `deal_stage_changed` | deal_state.set_stage | pipeline-tracker (days-in-stage, digest moved-list) |
| `deal_won` | deal_state.close_deal(outcome='won') | value-receipt, operator-report, pipeline-tracker (won-rate tile, won-cycle median), `deal_signal_retire.settled_orgs` (DEALNAG1 — a paid-or-signed fact: settles the org for the deal-signals creation lane and qualifies a prospect for the "looks like a client" nudge; `close_deal` also retires the org's / thread's open deal-signal proposals in the same turn via `brain_proposal_resolved` with `user_action: superseded`, `resolved_by: system`, `note: deal_won|deal_lost`; the prospect -> client flip in `org_writer.update_org` does the same with `note: converted`) |
| `deal_won_reversed` | `brain_undo._reverse_org_promotion` — CUTB item 4 (2026-09-06): written ONCE per thread when a person undoes a promotion whose deal was MANUFACTURED by the same act (`deal_state.win_org_without_deal`, the `mark [org] won`-with-nothing-on-file path; the `org_promoted` receipt carries `deal_thread_id` + `won_seq` + `deal_manufactured`). Add-beside (the `promotion_reversed` precedent): the `deal_won` event and the deal object stay as written, the thread is archived through `thread_archive.archive_thread`, and this marker names the thread + the won event's seq. A win the person closed by hand on a real deal is never marked — undoing that promotion restores exactly the state before the automatic act | `deal_state.won_reversals` / `list_closed_deals` (the reversed win is not a closed deal), `deal_state.load_deal_events` -> `pipeline_math.won_rate_90d` (not in the 90-day rate; the pipeline-tracker / operator-report / board-pack tiles read that), `deal_signal_retire.settled_orgs` (not a paid-or-signed fact) |
| `deal_lost` | deal_state.close_deal(outcome='lost') | pipeline-tracker (loss-pattern readout, won-rate tile) |
| `deal_update_proposed` | `brain_proposals.propose()` on `kind: deal_update`/`deal_creation` (LB1 — written alongside the generic `brain_proposal` for the consumers named here; detector = `shared/scripts/deal_signal_detector.py`) | pipeline-tracker, cleanup |
| `org_promoted` | `org_promotion.promote_org` — the automatic prospect -> client promotion on a paid or signed fact (DEALNAG1, M ruling 4 of 2026-09-03: promotions apply themselves, they are not decisions to route to a chat). THE RECEIPT for that promotion (the event is the receipt) and the undo anchor: it carries `brain_batch_id` + `brain_change_class: org_promotion`, plus the prior engagement label / kind / active flag the registered reverser puts back. Written only after the org flip and the engagement edge have landed | change_feed (the morning brief's ONE CHANGED line, with the standing `undo`), brain_undo (`recent_auto_batches` grouping + `_changes_for_brain_batch` -> the `org_promotion` reverser), `org_promotion.undone_promotions` (an undone promotion is a standing answer: never promoted or asked again) |
| `deal_update_dismissed` | `brain_proposals.resolve_proposal()` on a declined deal-kind proposal (LB1 — written alongside `brain_proposal_resolved`) | proposal_ledger carries the decline cooldown (resolve_proposal appends the ledger row; propose() reads active_cooldowns) — this event is the substrate record + usage-report signal |

Hard rules:

- **`deal.stage` is never won/lost** — won/lost are the terminal `outcome`,
  written only by `close_deal` (a `deal_lost` without a valid `loss_reason`
  is rejected at the writer).
- **Observed signals never auto-flip.** Part 2 detector output is
  propose-and-confirm only (`deal_update_proposed` → user confirm →
  deal_state). User-EXPLICIT declarations ("Acme signed") mutate directly —
  the never-auto-flip rule applies to what the system infers, not what the
  user says (D6).
- **No estimation.** `data.value` appears only when user-stated/confirmed;
  absent value never becomes a guessed figure (quantify.py discipline).

## Objective lane (SPEC OBJ1, DRAFT — under review)

The standing-objectives vocabulary. All six types are written ONLY by
`shared/scripts/objective_state.py` — the single writer/closure path for
`objective.*` fields (mirrors the deal_state / commitment_state doctrine: one
closer, loud failures, idempotent terminal writes). Payload shapes in
`event-payloads.schema.json`. Directional status is never stored on the
entity — every surface derives it from these events via
`shared/scripts/objective_math.py`, branching on the objective's binding type.

| Type | Writer | Named consumers |
|---|---|---|
| `objective_created` | objective_state.create_objective (always a new thread; existing work is linked via anchor_thread_id, never kind-mutated) | objectives (the show-my-objectives readout), morning-briefing (focus line), weekly-recap (objectives section) |
| `objective_updated` | objective_state.update_objective | objectives (readout deltas, rebind trail) |
| `objective_review` | objective_state.record_review (called from the meeting-notes extraction step — the meeting-path harvest) | objectives (derived status + drift), morning-briefing (latest context line), weekly-recap |
| `objective_report` | objective_state.record_report (the weekly objectives touch in Friday Wrap) | objectives (derived status + drift), morning-briefing, weekly-recap, value-receipt (drift-flag count) |
| `objective_completed` | objective_state.complete_objective | objectives, weekly-recap, value-receipt, operator-report |
| `objective_archived` | objective_state.archive_objective | objectives, weekly-recap, usage-report |

Hard rules:

- **Status honesty follows the binding.** A directional status
  (`on_track|at_risk|off_track|blocked`) may come ONLY from a stated meeting
  review (`objective_review`), the owner's own report (`objective_report`),
  or an unambiguous activity signal (a linked deal's stage/outcome). Anything
  looser derives as "moving" or "quiet since [date]" — a fabricated
  directional status is the bug class this lane exists to prevent.
- **No parallel scanner.** The meeting-path harvest lives INSIDE the
  meeting-notes extraction pipeline (a builder in `meeting_capture.py` + one
  sub-step); relevance capture rides the existing classification envelope
  (`related_thread_ids` + `classification_confidence`) — objectives are one
  more attributable thread, corrected via the existing `reclassification`
  path. Nothing re-reads transcripts, sent mail, or sessions for objectives.
- **Topic over party.** Auto-attribution to an objective requires TOPICAL
  evidence (explicit mention / alias match, or membership in a linked
  thread or deal). Shared people or orgs are party overlap — propose-only,
  never auto-attach.
- **One weekly touch.** `objective_report` asks are batched into the single
  weekly objectives touch; no per-objective pings, no ad-hoc interruptions.
  The morning brief only surfaces (read-only per FB-20) — it never asks.

## Living Brain lane (SPEC LB1, 2026-07-14)

The unified propose → confirm → narrate → undo layer. `brain_proposal` is the
ONE generic proposal event every NEW detector writes through
`shared/scripts/brain_proposals.py::propose()`. LB2 (2026-07) migrated the
org / project / dormancy / schedule_add WRITERS onto this rail — their legacy
types are now written by nothing and adapter-read as permanent fossils
(pre-migration rows render until they resolve or age out); person and
commitment_review still write their legacy types (LB3), adapter-read into the
same queue. The `deal_update_proposed`/`deal_update_dismissed` pair
above finally gets its writer in this lane: the deal-signal detector emits
through `propose()` (a `brain_proposal` with `kind: "deal_update"` /
`"deal_creation"`), and `propose()` writes the reserved legacy type alongside
for the consumers PIPE1 already named.

| Type | Writer | Named consumers |
|---|---|---|
| `brain_proposal` | `brain_proposals.propose()` (the single entry point for every new detector; consults `proposal_ledger.active_cooldowns` + dedups on fingerprint before emitting; `tier: auto` is refused without a registered reverser in `brain_undo.REVERSERS` + an `AUTO_ALLOWED` change class) | morning-briefing (the "Needs your eyes" card), command-room-coach (Phase 2A′), weekly-recap (Phase 4 roll-up), system-health / Staff Meeting (full queue), apply-choices (`cr-brain` dispatch), cleanup (expiry sweep + card-health line) |
| `brain_proposal_resolved` | `brain_proposals.resolve_proposal()` (via apply-choices `cr-brain` handlers; also appends the decision to `proposal_ledger` so cooldown math is shared with the learning loops) | `brain_proposals.load_open_proposals` projector (tombstone), change_feed, value-receipt (confirm taps = engagement) |
| `brain_proposal_expired` | cleanup expiry sweep via `brain_proposals.expire_stale()` (silent TTL expiry — logged, never nagged) | `brain_proposals.load_open_proposals` projector (tombstone), cleanup (Monday-note card-health counts), usage-report |
| `brain_proposal_reopened` | `brain_undo`'s `brain_proposal_expiry` reverser ONLY (TTL1 / SPEC_FLOW1 Lane G) — the additive mirror of an expiry tombstone the question-expiry engine wrote. `data: {proposal_id, reopened_by, reason, question_class?}`. Never a way to un-resolve a proposal a person answered: the reverser is registered against the engine's own change class and nothing else stamps it. | `brain_proposals._open_brain_proposals` (last writer wins on the tombstone fold, and the reopen restarts the proposal's own TTL clock so the put-back is not undone by the next read) |
| `brain_change_undone` | `brain_undo.undo_batch()` (one per reversed change; the reversal itself is the class's additive reversing event — this is the narration-trail marker) | change_feed ("undid N changes" — counts a PERSON's undo only, ATTRIB2), system-health |

**ATTRIB2 (M's ruling 2026-09-07) — `data.actor_kind`.** Every act the sanctioned writers write (`commitment_reopened`, `commitment_resolved`, `brain_change_undone`) carries `actor_kind: "person" | "machine"` beside its actor field, resolved by `event_types.resolve_actor` from the call site's `actor` and its `source_skill`. Additive and absent on every row written before that date, which is why the reader (`event_types.is_customer_act`) also answers from `user_confirmed` and from the background-source list. A reversal written under a background source ALSO takes that rail's own name as its actor value — the customer's person id is never written by a fire. Consumers: change_feed (the brief's CHANGED feed and, through `quiet.wrap_sections`, the wrap's "Decided for you"), `end_of_day.closures_since` → `compute_ledger.n_dropped_by_you` → eod_synthesis ("N things you let go"). CONTRACT Rule 32.

Hard rules:

- **Auto-apply is a class table, not a confidence score.** `tier: "auto"` is
  legal ONLY for change classes in `brain_proposals.AUTO_ALLOWED` AND with a
  reverser registered in `brain_undo.REVERSERS` — `propose()` raises
  otherwise. Identity- and money-shaped changes are always `confirm`
  (Bug #92 / PIPE1 D9). The one R1 exception: person/org creation from a
  STRUCTURED CONNECTOR FACT (full name + address from mail/calendar, zero
  same-name collision, past the noise gate) is `auto` — additive only,
  archive reverser registered, narrated in the change feed. Prose-inferred
  identities stay `confirm`; merges stay `confirm` permanently.
- **Undo is additive.** Reversers append reversing events
  (`commitment_reopened`, `chat_dismissal_cleared`, a status→archived
  `person_updated`/`org_updated`) — never edit or delete prior events.
- **Narration is never the enforcement artifact.** `change_feed.py` is a
  READER over audit events + these tombstones; enforcement binds to the
  audit events themselves (the reconcile-sent doctrine).
- **Anti-fatigue is contract:** `DAILY_CONFIRM_CAP = 5` on daily surfaces,
  max 2 slots per detector per render, TTL default 14d with silent expiry,
  declined ⇒ 60d fingerprint cooldown via the shared ledger, and a proposal
  whose `action_tuples` map to no registered verb is rejected at `propose()`
  (no-consumer proposals never enter the queue).
- **A connector read brings up no more than
  `DAILY_CONNECTOR_QUESTION_CAP = 7` new questions a day, people and projects
  in one count (cr1#773).** Every one is kept:
  `identity_reconcile.propose_seen_people` writes each `person_proposal`, and
  `lifecycle_pass.note_seen_projects` each `project` `brain_proposal`, with
  `data.surface_on`, the workspace-local date it may come up.
  `confirm_flow.load_open_person_proposals(surfacing_at=...)` and the named
  surfaces of `brain_proposals.load_open_proposals` hold it back until that
  date, and its question clock starts that day, not at capture. A row with no
  `surface_on` comes up at once.

## Thread-binding lane (SPEC THREADBIND1, 2026-08-28)

Write-time thread resolution (`shared/scripts/thread_resolve.py`) rides the
Living Brain lane above for its below-floor queue row (a `brain_proposal`
with `data.kind: "thread_binding"` — no new event type, the existing rail).
These three types exist for the one gap the Living Brain lane cannot cover:
`prep_brief` receipts are append-only (§ Receipt contract below), so binding
one AFTER it was written — the 30-day backfill one-shot,
`scripts/backfill_prep_briefs.py` — cannot mutate the receipt in place and
instead appends an additive marker, exactly the `commitment_reclassified`
precedent (Phase 2 Stage D S6) applied to a different append-only record.

| Type | Writer | Named consumers |
|---|---|---|
| `prep_brief_thread_backfilled` | `backfill_prep_briefs.apply_backfill()` (propose-first, `thb_`-batch, `brain_undo`-reversible) | `thread_resolve._meeting_bound_thread_id` (folds it in as an already-resolved binding, same as a `meeting` event's `primary_thread_id` or a `prep_brief`'s own `data.thread_id` — minus any later `prep_brief_thread_backfill_undone` for the same meeting) |
| `prep_brief_thread_backfill_undone` | `brain_undo`'s registered `prep_brief_thread_backfill` reverser (`undo_batch`, additive tombstone — the backfill marker stays in history) | `thread_resolve._meeting_bound_thread_id` (a tombstoned backfill reads as absent again) |
| `prep_brief_backfill_run` | `backfill_prep_briefs.apply_backfill()` (ONE receipt per apply run — rows walked, deltas found, applied, unadjudicable; same receipt discipline `exchange_backfill_run` uses) | usage-report, cleanup (Monday-note card-health counts) |
| `binding_backfill_run` | `backfill_bindings.apply()` (SPEC_BACKFILL1 R3 — ONE receipt per adjudication sitting: applied rows + REJECTED rows with evidence tiers, refused-by-reason counts, and before/after gauge READY; the rejected rows are the hand-labeled precision dataset the §V auto-tier gate is computed from) | `backfill_bindings._rejected_pairs` (re-run idempotency — a rejected (seq, thread) pair is never re-proposed); the §V precision measurement (per-tier accept rates read off receipts) |

The R3 binding backfill's ACCEPTED re-binds are NOT a new type: they ride
the existing `reclassification` rail (SPEC_BACKFILL1 §0.3 — one hop,
`supersedes_seq` = the original event, corrected envelope), distinguishable
forever by `data.origin: "backfilled"` + `data.bind_basis` (the evidence
string, THREADBIND1's `thread_basis` idiom). Named consumers of the write:
`binding_gauge.build_gauge` (folds `thread_activity.apply_reclassifications`
before its walk — the seam landed with BACKFILL1; GAUGEJOB1 adopts the same
fold) and every `honor_reclassifications=True` reader. Bound-elsewhere rows
only ever gain an additive `related_thread_ids` entry — the primary is
never replaced (§0.4, enforced by `backfill_bindings._validate_composed`).
Undo rides `brain_undo.REVERSERS["binding_backfill"]` (restoring
reclassification, `bkf_` batch, one gesture per sitting).

Doctrine, mirrored from EXCHBACK1 (`exchange_backfill.py`'s own §0):
propose-first (nothing changes state without an explicit confirmed meeting id
or the literal `"all"`), 30-day window only (outputs read recent memory; a
brief older than that is risk without value — EXCHBACK1's own pile-walk
posture), and **honest absence**: a brief whose meeting no longer resolves
(no `meeting` event left to read attendees from) is reported
`unadjudicable`, never guessed at.

## Subject annotation lane (SPEC THREADANN1, 2026-08-28)

Heavy threads get subjects, not surgery (M's standing CLUSTFAM1 ruling —
annotation beats fence). `shared/scripts/thread_subjects.py` detects
evidence-scored subject clusters over a thread's bound events (org +
attendee + commitment-text agreement, riding THREADBIND1's `thread_basis`
machinery) in the weekly cleanup job and ANNOTATES — records never move.
An actual split rides the Living Brain lane above for its propose-only row
(a `brain_proposal` with `data.kind: "thread_split"` — no new event type,
the existing rail, same posture the Thread-binding lane above takes for
`thread_binding`); confirming it fires the two types below.

| Type | Writer | Named consumers |
|---|---|---|
| `thread_annotation` | `thread_subjects.annotate_thread()` (idempotent — a re-detection producing the SAME cluster membership writes nothing) | `thread_subjects.subjects_for()` (the ONE reader every consumer below goes through) |
| `thread_split_executed` | `thread_subjects.execute_split()` (propose-first, `user_confirmed=True` required, `tha_`-batched, `brain_undo`-reversible via the registered `thread_split` reverser) | none yet — a summary receipt (REVIEW THREADANN1 F7: undo resolves the batch from the reclassifications' own `data.brain_batch_id` stamps, never from this receipt; it exists for the audit trail and any future counting surface) |

**`thread_annotation` is GENERIC by design, not a `thread_subjects`-only
type.** `data.annotation_kind` names the content class (`"subjects"` is the
only value this build writes); CLUSTFAM1's capture-dedup consumer is
expected to ride the SAME writer/event shape next train with a different
`annotation_kind` rather than mint a second annotation rail.

Hard rules:

- **Records never move.** `thread_annotation` never edits the annotated
  thread's own record — it is a parallel, additive layer, always reachable
  by `subjects_for(thread_id)` and safely ignorable by every other reader.
- **Splits are re-tagged, never re-written.** A confirmed split's per-event
  moves are `reclassification` events (`supersedes_seq` = the ORIGINAL
  event; SPEC's own re-tag mechanism, the same idiom OBJ2's objective-link
  confirm/dismiss pair and THREADBIND1's decision-event fallback both use)
  — the original event is never edited. Undo (`brain_undo.undo_batch` on
  the `thread_split_executed` receipt's `batch_ref`) appends a RESTORING
  `reclassification` per retagged event (later seq wins the fold) and
  archives the split-created child thread — never deletes it.
- **Consumers opt in.** `subjects_for()` / `scope_events_to_subject()` are
  pure reads; a thread with no annotation returns the caller's input
  UNCHANGED (the byte-identity fence — SPEC §0 ruling 3).
- **One proposal per thread per 30 days, ledgered** — narrower than, and
  checked independently of, `proposal_ledger`'s shared 60d decline-only
  cooldown (SPEC §0 ruling 4's own "never nagged").

## Entity history & lineage lane (SPEC HIST1, 2026-07-18)

The per-person / per-company history vocabulary. Lineage rides the change the
user already confirmed: the two `*_changed` types are emitted by
`people_writer.update_person` at the moment a confirm-gated role/company
change is applied (the before/after snapshot is already in hand at the
`person_updated` emit site) — no new gate, no new prompt; the head field
still updates, the prior value is preserved as history. Facts are additive,
sourced events written by the two `record_*_fact` writers — they NEVER touch
the entity record (D1: history is events + a renderer, never a frozen
field). Consumer column lists ONLY the consumers Part 1 actually wires (no
consumer-inflation); future consumers (dormant-customer-scan, usage-report,
the change-feed spec) are added when they read. Payload shapes in
`event-payloads.schema.json`.

| Type | Writer | Named consumers |
|---|---|---|
| `person_role_changed` | people_writer.update_person (auto, at the before/after diff site; suppressed by `suppress_lineage=True` for migration sets) | render_person_history, render_org_history, call-prep (relationship timeline) |
| `person_org_changed` | people_writer.update_person (auto, same site) | render_person_history, render_org_history (joined/left movement block), call-prep |
| `person_fact_observed` | people_writer.record_person_fact (explicit user statement, confirmed proposal, or — Part 2 — the `entity_fact_structured` auto tier via entity_signal_detector.apply_structured_facts, batch-stamped for undo; auto is limited to preference/contact/personal, S2) | render_person_history, call-prep, change_feed (auto-noted count line) |
| `org_fact_observed` | org_writer.record_org_fact (explicit user statement, confirmed proposal, or the Part 2 structured auto tier — same S2 category limits) | render_org_history, board-pack-assembler (§1/§4 company context), change_feed (auto-noted count line) |
| `entity_fact_retracted` | brain_undo `entity_fact_structured` reverser (Part 2, landed in the SAME commit as the AUTO_ALLOWED entry, closing the wave-pattern registration); also called by `hub_edit` for the Take back of a note the owner added to a person on the Hub (cr1#1383, Add context), a fact with no batch | render_person_history, render_org_history (suppress the retracted fact) |
| `person_renamed` | `people_writer.rename_person` (SWITCH2 5.3, M's ruling 12 — the ONE writer). One row per rename, carrying `{person_id, canonical_name, previous_name, previous_aliases, aliases_added, aliases_dropped, reason}` plus `brain_batch_id` + `brain_change_class: person_renamed`. The class is NEW because its reverser is new too: nothing else puts a canonical name AND the aliases the rename appended back in one act. The previous name is appended to the record's `aliases`, never replaced, so every record already on file still resolves to that person | `brain_undo._changes_for_brain_batch` + the `person_renamed` reverser (the undo listing and the put-it-back), and `brain_undo._rename_new_names` (the undo receipt, which names the spelling going away and the one it goes back to). **A REVERSAL IS NOT A RENAME.** The put-back writes a second `person_renamed` row carrying `reversal_of: <seq of the row it puts back>`, `reason: "undo"`, and NEITHER `brain_batch_id` nor `brain_change_class` — additive, so the original rename stays true beside it. Any reader that counts or narrates renames MUST skip a row carrying `reversal_of`, or it will report one undone rename as two. **No surface reads it for narration yet** — said here plainly rather than claiming a reader this lane did not build |
| `person_field_set` | `people_writer.set_person_field` (train 2 part 3b, cr1#110 parts 1 and 2 and the handle-with-care line), through `people_writer:door_set_person_field`; also a person's `role`, `email` or `primary_org_id` set from the Hub (`hub_edit`, cr1#1433), which the chat's door does not take. One row per change of `category`, `introduced_by` or `handle_with_care`, carrying `{person_id, field, value, prior_value, prior_present}` plus `brain_batch_id` + `brain_change_class: person_field_set`. A put-back writes the same row with `reversal_of` and neither batch key | `brain_undo._changes_for_brain_batch` + the `person_field_set` reverser (puts `prior_value` back, or clears the field when there was none). The person card reads the field off the record, never this row |
| `person_phone_changed` | `people_writer.attach_phone` / `remove_phone` (train 2 part 3b, cr1#110 part 4), through `people_writer:door_attach_phone` / `door_remove_phone`. One row per number attached or removed, carrying `{person_id, phone, phone_action}` plus `brain_batch_id` + `brain_change_class: person_phone_changed`. A put-back writes the same row with `reversal_of` and neither batch key | `brain_undo._changes_for_brain_batch` + the `person_phone_changed` reverser (an attach is undone by removing that number, a removal by attaching it again; numbers added in between are left alone) |
| `person_alias_dropped` | `identity_reconcile.apply_alias_collisions` (SPEC_FLOW1 Lane F rule 4 — the ONE writer). One row per nickname taken back, carrying `{person_id, alias, collides_with}` plus `brain_batch_id` + `brain_change_class: person_alias_dropped`. The class is NEW rather than folded into an existing one because its reverser is new too: `add_person_alias` puts the spelling back, and no other reverser could. The removal itself goes through `people_writer.remove_person_alias`, which is the inverse of `add_person_alias` write for write | `brain_undo._changes_for_brain_batch` + the `person_alias_dropped` reverser (the undo listing and the put-it-back), change_feed (the receipt's `n_aliases_dropped` count line) |

Hard rules:

- **`source_ref` is never null.** Required on the fact events; on the auto
  `*_changed` events, when no connector ref is in hand the writer synthesizes
  `update:<source_skill>:<seq of the triggering person_updated event>` so the
  future change feed (HIST1 D10) always has a handle.
- **No lineage from backfill churn.** A `*_changed` event is emitted only
  when before != after AND both sides are non-empty — filling an empty
  role/org for the first time is enrichment, not a move. Bulk
  re-attributions pass `suppress_lineage=True` and emit nothing.
- **Facts never mutate records.** `record_person_fact` /
  `record_org_fact` append events only; the entity record is untouched.

## People identity lane (SPEC PID1, 2026-07-19)

The three-tier identity reconciler's vocabulary (auto-add on hard
corroboration via the existing `person_org_creation_structured_fact` rail;
identity-clustered confirm rows; merge-propose never auto-merge). Payload
shapes in `event-payloads.schema.json`.

| Type | Writer | Named consumers |
|---|---|---|
| `unidentified_attendee_observed` | `meeting_capture.build_unidentified_attendee_event` (meeting-notes Step 5f / past-meetings Phase 4.5b for unnamed speakers — NEVER a person proposal; the proposal builder raises on empty names by design) + `identity_reconcile.run_identity_reconcile` (backfill conversion of legacy no-name rows) | `identity_reconcile.load_open_annotations` / `count_open_annotations` (the staff meeting's ONE count line — §0-4: otherwise fully silent, never a queue row) |
| `identity_reconcile_run` | `receipts.log_receipt` from `identity_reconcile.run_identity_reconcile(apply=True)` — ONE per pass (Sunday `identity-reconcile` maintenance job + the M-fired one-time backfill) | maintenance_dispatcher due-ness rule, `change_feed.changes_since` (the D6 `people_added` / `people_linked` CHANGED lines — counts from what was WRITTEN, never the plan), `identity_reconcile.load_open_annotations` (`annotations_resolved` fold) |
| `contact_captured` | `contact_capture.capture_contacts` (SPEC CONTACT1). One row per ADJUDICATION or ATTEMPT on an address, discriminated by `data.outcome`: `created` (carries `brain_batch_id` + `brain_change_class: person_org_creation_structured_fact` — the EXISTING R1 class, no new class, no new reverser — plus `person_id`), `needs_confirm` (a same-name collision was asked about once; deliberately carries NO undo stamp, since it created nothing to reverse), `deferred` / `gave_up` (attempt bookkeeping with `attempts` + `reason`). Every row carries the `contact:<address>` fingerprint and the message the identity was observed in. | `contact_capture.already_captured` / `_captured_fingerprints` (THE idempotency ledger — append-only, so it survives an undo and a cursor replay can never re-create an archived record; attempt rows are excluded, because a write that failed is not an answer), `contact_capture.stuck_attempts` (the deferral bound — a permanent failure stops freezing the cursor after three fires), `brain_undo.recent_auto_batches` + `_changes_for_brain_batch` (the undo listing and the archive reverser, both keyed on the batch stamp), provenance trail for the auto-created record |
| `person_candidate_suppressed` | `person_candidates._suppress`, reached only from `person_candidates.resolve_candidate(action="not a person")` — the apply-choices answer on a candidate row (SPEC PERSONLOOP1 §3-2). Payload `{suppression_key, name_key, name, org_id, suppressed_by, scope: "proposal_only"}`; per-name-per-org, additive, idempotent (an already-suppressed name writes nothing and reports `already_suppressed`). Mirrors the `person_proposal_resolved` / `not_relevant` tombstone: an adjudicated question must stop re-surfacing forever, and a candidate has no proposal event to tombstone because it is derived live, never stored. | `person_candidates.load_suppressions` / `is_suppressed` — read by `derive_candidates` and by NOTHING else, which is the fence: the `scope` field says what the record governs, and no capture path imports this module. An ignore silences the PROPOSAL; the commitments that mention the name keep capturing exactly as before |
| `lifecycle_run` | `receipts.log_receipt` from `lifecycle_pass.run_lifecycle_pass(apply=True)` — ONE per pass (the Sunday `lifecycle` maintenance job; SPEC LIFECYCLE1, the fold that replaced Pulse's Phase 4). A dry run writes NOTHING, so the job stays due. | `maintenance_dispatcher` due-ness rule (this job's own success validator — a job vouches for itself), audit trail for the silent active->dormant / revive transitions and the archive questions it asked (`archive_proposed`; the pass archives nothing itself, cr1#845) |
| `note` (pre-registry legacy type; new writer registered MLK1 2026-07-21) | `commitment_state.add_commitment_note` (cr1#1463: the owner's own note on an OPEN commitment, `data.via: "commitment_context"`, naming the item by `data.commitment_id` + `data.commitment_seq`, stamped `brain_batch_id` + `brain_change_class: "commitment_note"` so Take back and a bare `undo` reach it; refused, writing nothing, on an empty note or a closed or unknown item; the same standing note twice writes once) + `orphan_note.reroute_orphan_note` (apply-choices orphan-note re-route — a typed widget note with no action selected lands as a note on its resolved person/thread, `data.via: "orphan_note_capture"`; DECLINED with nothing written when no target resolves, and (cr1#1463 PR 2) when the source row is a commitment the open view does not show, with `why: "not_open"` and the note writer's closed line; IDEMPOTENT on `(target, source_event_seq, text)` since DOGFIX1 2026-07-27 — a re-dispatched apply-choices payload returns `already_noted` and writes nothing, and the dedupe scan is scoped to `data.via == "orphan_note_capture"` so the legacy writers below can never swallow a capture) + `bring_in.accept` (cr1#1586: a linked item a bring-in batch kept in place, `data.via: "bring_in_link"`, a summary written after the off-limits screen and capped, never the item's own text, `source_ref` the pointer to the source (`file:<path>`, `export:<archive>#<member>`), bound to its project, stamped `brain_batch_id` + `brain_change_class: "bring_in_link"`; taken back by `bring_in_item_undone`, which `commitment_state.without_retracted_notes` honours) + legacy writers (session-backfill / session-sweep / historical-backfill / intel-intake prose paths) | `capture_gate` (substantive-candidate types), `entity_signal_detector` / `deal_signal_detector` (signal scans), `session_sweep.SWEEPABLE_TYPES`, update-bridge migration gate (ingest-signal count) |
| `commitment_note_retracted` | `commitment_state.retract_commitment_note`, reached only from the brain_undo `commitment_note` reverser (cr1#1463). The verdict comes first, by seq: refused, writing nothing, when any newer write landed on the item. The note row stays in history | `cru_match.load_open_commitments` (`data.context_notes` leaves the taken-back note out), `commitment_state.commitment_notes` |
| `time_planned` | `commitment_state.plan_time`, from the Apply run's planned move on the Hub's Week (cr1#2210, S7 5.12): time planned for one open item, its own row; the item's due date, hides and lists are never touched. Names the item as `plan_commitment_id`, never `commitment_id` (not a hand on the item). Stamped `brain_batch_id` (`hubplan:<plan>`) and `brain_change_class: time_planned`. A block the bring-over (g118) made also carries `plan_of`, the old plan's batch, so that plan's Put it back takes it too (g112). | `commitment_state.plan_blocks` → `cockpit_helpers.feed_board` (`planned`); `brain_undo` (the plan's Put it back) |
| `time_plan_removed` | `commitment_state.remove_time_plan`, reached only from the brain_undo `time_planned` reverser (the owner's Put it back, cr1#2210). Names the planned row by `removes_seq`; that row stays in history. | `commitment_state.plan_blocks` |
| `week_plans_brought_over` | `plan_bring_over.bring_over` only, from `cockpit_helpers.update_save`, written LAST after the one-time pass (g118): each old dated Week plan on a day not yet past planned again as a `time_planned` row, and its date put back by `plan_bring_over.put_back_date` (a `commitment_updated` of class `plan_over_due`) where that block is planned, or with no block for a plan whose day has passed, and only where nothing newer touched the date, all under one batch (`hubplanover:once`). Carries the two counts and a plain line naming nothing. | `plan_bring_over.done` (the pass runs once) |
| `bring_in_item` | `bring_in.accept` only, after the owner accepted the whole batch's preview (cr1#1586): `data.action: "copied"` (the copy is `dest_rel`, in its project's folder, never over a file that is there) or `"left_at_source"` (no project took it; the bring-in door's own log `_hq/_bring-in.jsonl` gets the pile's `left_at_source` row). Stamped `brain_batch_id` + `brain_change_class` (`bring_in_copy`, `bring_in_left_at_source`). A linked item is a `note` row instead | `bring_in.take_back_item` (the reverser reads the row it takes back), `brain_undo` (the batch's changes) |
| `bring_in_item_undone` | `bring_in.take_back_item`, reached only from the brain_undo `bring_in_link`, `bring_in_copy` and `bring_in_left_at_source` reversers (the owner's undo, cr1#1586). Names the row by `undoes_seq`; that row stays in history. A copy was moved to `archived_to` under `_archive/bring-in-undo-<batch>/`, never deleted; an item left at its source also gets a `bring_in_undone` row in the bring-in log, which takes it off the pile. The source is never touched | `bring_in.taken_back_seqs` (`take_back_item`'s already-undone verdict; `commitment_state.without_retracted_notes` leaves a taken-back link out) |

Hard rules:

- **No merge is ever automatic.** `person_merge` / `person_link` proposals
  ride the bp rail at tier `confirm`; `merge_person_into` has NO registered
  reverser and `person_merge` is never in `AUTO_ALLOWED`.
- **Caps spill narrated** (§0-3): auto-add ≤15/backfill batch, ≤10/week
  steady-state; merge-propose ≤10/Sunday render — overflow is counted in
  the receipt (`spilled`), never silently dropped.
- **D8 fingerprint tombstones**: a `seq: null` proposal resolves via
  `data.proposal_fingerprint` (`confirm_flow.compute_proposal_fingerprint`)
  on the existing `person_proposal_resolved` / `person_proposal_reopened`
  types — int-seq matching stays untouched and preferred.
  A `history[]` / `career[]` field on the entity is the forbidden shape
  (`FORBIDDEN_PERSON_FIELDS` doctrine).
- **The auto fact tier is structured-and-non-identity ONLY (Part 2,
  landed).** Money and identity stay confirm (Bug #92); the
  structured-connector `entity_fact_structured` auto class and its
  `entity_fact_retracted` reverser shipped together (brain_proposals.
  AUTO_ALLOWED + brain_undo.REVERSERS). Auto categories:
  preference/contact/personal — `role`/`company_news` facts ride the
  confirm rail even from a structured source (S2). Auto facts are applied
  directly through the fact writers with `brain_batch_id` stamps and
  narrated in the brief's CHANGED line with a standing `undo` (the PID1
  applied-then-narrated posture) — never an open auto proposal.

## Chart lane (SPEC OUT3B, 2026-07-19)

One on-demand chart answer per ask. Written ONLY by the `chart-on-demand`
skill. Payload shape in `event-payloads.schema.json`.

| Type | Writer | Named consumers |
|---|---|---|
| `chart_render` | chart-on-demand skill (once per ask) | usage-report / insight-generator (mine what gets charted — the ask corpus is empty at ship), check-deliverables / value-receipt / cleanup (see the persisted page via `data.artifact`) |

Hard rules:

- **Refusal logs too (D4).** An ask with no substrate answer emits
  `chart_render` with `refused: true` + `data.reason` (naming the closest
  catalog entry). A refusal is text, not a page — `artifact` is absent. With
  zero recorded chart asks today, refusal receipts are how the closed series
  catalog learns what the CEO actually wants charted.
- **Closed catalog only.** `data.catalog_id` is one of the enumerated series
  (`value_trend` / `pipeline_mix` / `pipeline_by_org`); numbers come from the
  owning helper, never invented (refusal over fabrication).
- **One chart per event.** Compound asks split into sequential asks, one
  `chart_render` each.

## Day-intent lane (SPEC BK1, Daily Bookends, 2026-08-16)

A tiny typed record of what ONE day is about. Written ONLY through
`shared/scripts/day_intent.py` (`write_day_intent` / `reverse_day_intent`);
read ONLY through `day_intent.load_day_intent` — every surface reads through
it, nobody greps. Payload shape in `event-payloads.schema.json`.

| Type | Writer | Named consumers |
|---|---|---|
| `day_intent` | `day_intent.write_day_intent` — BK1 ships ONE caller, the workspace-manager chat path ("tomorrow is about X", `origin="manual"`); the end-of-day chat's one-tap confirm (`origin="wrap"`) and its auto-draft (`origin="proposed"`) are EOD1's callers of the same function, wired by nothing today. `day_intent.reverse_day_intent` appends the additive restore/retraction | `day_intent.load_day_intent` (THE reader — the morning surface's "what today is about" line, composed by `surface_drivers.brief_day_intent_line` and rendered as line two of the morning brief since BRIEF2, 2026-09-14; the end-of-day chat's own read-back; the Hub's today feed, `cockpit_helpers.feed_today` `about`, the first part of Today's one sentence, cr1#1017), `brain_undo` (the `day_intent` reverser + the bare-`undo` batch listing) |

Hard rules:

- **Latest wins, per `for_date`.** Append-only supersession (the OBJ2
  posture): changing your mind appends a NEW record for the same day and the
  reader returns the last one. Nothing is edited, nothing is deleted, and
  every earlier record stays readable as the history of what you thought when.
- **The date is workspace-LOCAL.** `for_date` resolves through
  `shared/scripts/tz.py`, never UTC. At 9pm Pacific the UTC calendar has
  already rolled over — which is exactly when an end-of-day chat fires — so a
  UTC-derived "tomorrow" files the intent under the day after the one the CEO
  meant. An unresolvable timezone RAISES; it never degrades to UTC.
- **A guess never renders as fact.** `origin="proposed"` is an auto-draft
  awaiting a tap. `load_day_intent` SKIPS proposed rows by default, so no
  surface can render one as the CEO's stated intent by forgetting a flag; the
  end-of-day chat asks for it explicitly (`include_proposed=True`) and reads
  the returned `stated` flag. A proposed row never displaces a stated one.
- **Empty means reversed, never stated.** The writer refuses an empty item
  list. The ONLY record carrying `items: []` is the reversal's retraction
  (`data.retracted: true`), which the reader answers as None.
- **Born with provenance + an undo handle.** Every write carries a PROV1
  `source_ref` (a chat write's `session:` receipt) or `provenance_missing`,
  and a `brain_batch_id` + `brain_change_class: day_intent` pair so
  `brain_undo.undo_batch` can reverse it. The reversal itself is unstamped —
  an undo is not its own undoable change class.

## Coach lane (SPEC COACH1 §4.5, 2026-07-24) — coach-pack repos only

The Business Coach Pack's whole vocabulary, **registered in one pass up front**
per the wave pattern above: every type below is in the enum from Phase 1, so
each later phase's source-of-truth check passes without re-opening it. A type
whose writer names a phase later than the one that shipped is
registered-but-not-yet-written — expected until its phase lands.

History: the pack was to ship in `packs/coach/` to the client repos that named
it in `_chalette/clients.json`; the empty scaffold was retired on 2026-11-14
(cr1#1257) and is rebuilt if a coach pack is designed. The types are core-owned
because the enum is core-owned. On a non-coach workspace nothing writes them —
same posture as any other registered-but-unwritten type, no migration, no
reader change.

Derived numbers never appear as stored entity fields: every count, window,
tally, roster occupancy, and flag the pack surfaces is computed from these
events by `shared/scripts/coach_state.py` (the `brief_state.py` / `eos_state.py`
discipline). All writes go through `append_event()` / `atomic_append_jsonl`
(the A1 lock contract) — no exceptions, no second append path.

| Type | Writer (phase) | Named consumers |
|---|---|---|
| `coaching_engagement_started` | coach-intake (Phase 2) — one per coaching relationship opened; carries the thread id, cadence, and stated term | coach-renewal (term watch anchor), coach-practice-review (engagement count + tenure) |
| `engagement_baseline_set` | coach-intake (Phase 2) — the arc's zero point: where the client stood at session one | coach-session-prep (the "since the baseline" read), coach-practice-review (movement against baseline) |
| `session_captured` | coach-session-capture (Phase 2) — one per 1:1 session turned into the coach's template; the arc's spine | coach-session-prep (last session + what's open), coach-billing (a real session is a billable unit), coach-practice-review |
| `session_prep_generated` | coach-session-prep (Phase 2) — one receipt per prep pack built | usage-report (did the scheduled prep actually fire) |
| `arc_pattern_flagged` | coach-session-capture (Phase 2) — a long-arc observation, e.g. a commitment promised twice without motion | coach-session-prep (surfaces the pattern in the next prep, which is the whole point of the arc) |
| `cohort_session_captured` | coach-group-pack (Phase 3) — one per GROUP session, with per-member items inside the record; never one event per attendee | coach-session-prep (cohort prep), coach-billing (seat-level units for the period) |
| `cohort_member_added` | coach-group-pack, enable-coach (Phase 2/3) — a seat joins; `{cohort_thread_id, person_id, joined_at}` | coach-billing (the seat enters the period), coach-renewal (roster size at renewal) |
| `cohort_member_departed` | coach-group-pack, enable-coach (Phase 2/3) — a seat leaves; a departure with no date is rejected at the writer (it can't be billed to a period boundary) | coach-billing (the seat leaves the period), coach-renewal |
| `material_surfaced` | coach-toolbox (Phase 5) — a piece of the coach's own material was surfaced into a session or prep; names the material, NEVER another client's situation (§12 firewall) | coach-practice-review (which material actually gets used) |
| `billable_session_logged` | coach-billing (Phase 4) — a unit CONFIRMED by the coach, including informal contact that never hit the calendar. Never written from a silent inference | coach-billing itself (the period tally), coach-practice-review (practice economics) |
| `invoice_drafted` | coach-billing (Phase 4) — the assembled draft, one per payer per period, itemized per person and per cohort seat | coach-practice-review, value-receipt |
| `invoice_sent` | coach-billing (Phase 4) — written only after a per-invoice explicit confirm; one confirm, one invoice | coach-practice-review, value-receipt |
| `renewal_window_opened` | coach-renewal (Phase 6) — a real `term_end` / `renewal_date` came into range; not a dormancy inference | morning-briefing (it belongs in the day), coach-practice-review |
| `referral_moment_flagged` | coach-renewal (Phase 6) — a win the coach could ask a referral off | relationship-moves (it owns the ask), coach-practice-review |
| `member_artifact_delivered` | coach-member-pack (Phase 3) — a member-facing artifact went out in the coach's name (§9, the channel) | coach-practice-review, value-receipt |

Hard rules:

- **Draft, then send (M ruling 7).** `invoice_sent` may only follow an explicit
  per-invoice confirm. There is no batch or scheduled send path, and
  `workspace.coach.billing.invoice_posture` is single-valued (`draft_then_send`)
  so one cannot be selected into existence.
- **Never a silent billable.** `billable_session_logged` records the coach's
  confirmation. Candidate unbilled contact is surfaced as a proposal through the
  action widget and is dismissible; the proposal is not the event.
- **Group means group.** A cohort session is ONE `cohort_session_captured` with
  per-member items in the payload — never one event, and never one recap email,
  per attendee. Eight personalized sends read as automation and cost the coach
  credibility.
- **Email stays email-writer's monopoly (Rule 30).** Every type here is a
  content/state event; none of them sends anything. The pack produces content
  and delegates the draft.
- **Cross-client firewall (§12).** `material_surfaced` names material. A payload
  that identifies another client's situation is the defect this lane's review
  looks for first.
- **No `coach_session` reuse.** The pre-existing `coach_session` type belongs to
  `command-room-coach` (the skill that coaches the USER on Command Room) and is
  unrelated. Use `session_captured` / `cohort_session_captured`.

## Commitment-family append contract (gate-enforced)

- `type: decision` (cr1#1011): `data.id` is minted as `dec_<ulid>` at write
  time when absent; a top-level `id` an older writer set is carried into
  `data.id` instead. A non-string id, or one spelled like the readers' seq
  fallback (`decision_seq_<n>` or bare digits), is rejected. A
  `decision_resolved` or `decision_superseded` must name a decision (id chain
  or seq chain, below) and, when the ledger is in hand, one that exists in the
  ledger or anywhere in the same batch. It lands the way the readers match:
  an id equal to the decision's own id (`decision_seq_<n>` only for a
  decision written with no id), or an integer seq equal to its seq.
- Stored direction (cr1#1011, owner ruling 2026-11-11, option b): on every
  `type: commitment` whose owner and primary user are both known, the gate
  stores `data.owed_direction` (`you_owe` or `owed_to_you`) with
  `owed_direction_owner` and `owed_direction_user`, the owner and user it was
  worked out for. A `commitment_reassigned` or `commitment_updated` carrying
  `new_owner_id` gets the same three as `new_owed_direction`,
  `new_owed_direction_owner` and `new_owed_direction_user`, and the open-row
  fold copies them onto the row; `not mine` clears them. The gate is the only
  writer: a caller's value is replaced, and dropped when the gate cannot work
  one out (no ledger path, no owner, or no primary user). Readers go through
  `owed_direction.stored_direction`, which ignores a value whose owner or user
  no longer matches the row, so a stored direction is never stale.
- `type: commitment` — `data.id` is minted as `cmt_<ulid>` at write time when
  absent (never synthesized-only); `data.kind` is required, one of
  `promise | task | scheduling | agenda` (ratified 2026-07-01). A missing
  kind is stamped `promise` (the behavior-preserving default) until Phase 2
  Stage D migrates every producer to emit kind explicitly; an invalid kind is
  rejected.
  **CTS1 §5 consistency check (warn-level, NEW writes only — never rejects):**
  the gate warns to stderr when `kind: task` carries a counterparty signal
  (a task is self-owed by definition — someone waiting means it's a promise)
  or when `kind: promise` carries NO counterparty signal and no
  `pending_review` (it will render "counterparty unresolved" on My Plate —
  link the counterparty at capture when known). The signal test goes through
  `commitment_parties` (the MC1 ids/names union) plus `requester_*` /
  `owner_external`. ~49 live rows predate this check and violate the promise
  half — they converge via the CTS1 §8.2 drip/batch fixup, never via a
  substrate-wide warning sweep. CTS1 introduces NO new event types: the two
  surfaces (Waiting On / My Plate) are read-side filters
  (`shared/scripts/surface_split.py`) over the projected open set, and every
  kind change rides the existing additive `commitment_reclassified` marker.
  **Routine writers (the capture legs, all four through the ONE shared gate
  `capture_gate.gate_commitment_data`):** `meeting_capture` (transcripts),
  `sent_capture` (the user's own sent mail — owner is always the user),
  `slack_capture` (Slack), and — INCAP1 v5.12.1 — `inbound_capture` (inbound
  mail; the only leg that writes BOTH directions, owner = the sender for a
  counterparty's promise and owner = the user for a reply-shaped commitment
  the CEO owes an answer on). INCAP1 introduces NO new event types: it is the
  missing WRITER for the existing `commitment` / `commitment_observed` shapes,
  and it is the only routine producer of `data.thread_ref` on items the user
  does not own — the population REPLYCLOSE's reply bases read. It never writes
  a closure of any kind (`inbound_capture.assert_writer_only` enforces that on
  the composed batch).
- `type: commitment_resolved` — MUST carry a readable id in one of
  `data.commitment_id` (preferred), `data.id`, `data.target_id` (legacy),
  `data.commitment_seq`, `data.source_event_seq`. An id-less closure is
  rejected at append time (EventGateError): it would be a dead letter — 291
  of them existed in the live substrate when this gate shipped. As of Phase 2
  Stage C the seq aliases are also READ: `load_open_commitments` and
  `close_commitment`'s idempotency both resolve `commitment_seq` /
  `source_event_seq` → the commitment at that seq (F3 amnesty; ~252 historic
  dead letters recovered read-side, no history rewrite).
- **The title SNAPSHOT on a close (EODFIX1, 2026-08-17) — ADDITIVE and
  OPTIONAL.** `close_commitment` stamps `data.title` — what the commitment was
  CALLED at the moment it closed — onto the parent tombstone and every cascade
  child. Never required and never backfilled: every close already on disk
  predates it, and a later retitle does not rewrite history. Readers must still
  join by id when it is absent (`end_of_day.compute_wins` /
  `closures_since` do). It exists because a tombstone that names only an id is
  a tombstone every downstream surface has to re-join the log to render, which
  is how the End of Day's wins block ended up structurally blind to the one
  thing this product writes most of.
- **How identity was established (CLOSEID1, 2026-08-23) — ADDITIVE and
  OPTIONAL.** `close_commitment` stamps `data.resolved_by_match` when the
  caller states it: `id` (the surface embedded the id), `number` (a row on a
  receipt whose positions that fire rendered itself), `title` (a human's
  words, matched), or `session` (CLOSEID2 — the session resolved the id
  itself; the value exists so a caller can say so honestly, and the closure
  writer refuses it every time, so it never reaches disk on a closure — its
  one legitimate disk home is the ambiguity row, where
  `propose_ambiguous_close(resolved_by_match="session")` records that the
  QUESTION's candidates came from the session's own scan rather than from a
  human's words). Absent =
  unstated, which is what every close already on disk
  says and what every programmatic closer still writes — readers must never
  treat absence as `id`. It exists because a tombstone recorded THAT something
  closed and never HOW its target was chosen, and the one wrong-close observed
  in the live substrate (an End of Day fire closed one promise against another
  promise's evidence, reopened it, and closed the second — three events in one
  fire) was invisible in the ledger for exactly that reason. Two values are
  policed by the writer: `title` refuses (`AmbiguousTargetError`) unless
  the user confirmed AND the words resolve to exactly one open item, and
  `session` always refuses — a session-resolved id never inherits the
  pre-confirmed status of a surface-resolved one (CLOSEID2, 2026-08-24: a
  Skip on a hand-built picker closed three live items through the unstated
  default). In the session lane (`SESSION_RESOLVED_SOURCES`, today the
  workspace-manager catch-all) absence itself refuses at the writer — a chat
  close must state which door it came through.
  **`match` (POLICY1-A, 2026-09-04 — CLOSEID2 R6):** the closer resolved
  the id by SCORING THE SUBSTRATE (the transcript pass, the sent-mail and
  reply rails). It is the honest door for a matcher — never `id`, which
  means a rendered surface embedded the id. The writer requires a numeric
  `data.match_score` and a non-empty quote beside it, and refuses the
  retired fixed evidence string `Past meeting transcript (…)` from any
  transcript-rail or `match`-door close (`FixedEvidenceError`): evidence is
  the completion turn, verbatim, or nothing closes.
- **The machine confirmation (POLICY1-A, M ruling 2026-09-03) — `confirmed_by`.**
  A capture the extractor flagged `pending_review` may now be closed by
  EVIDENCE rather than by a person: `close_commitment(confirmed_by=
  "transcript", …)` lifts the pending guard for that one call, `user_confirmed`
  stays False, and the closure carries `data.confirmed_by: "transcript"` with
  `data.resolution_reason: auto_closed_transcript_evidence`
  (`event_types.AUTO_TRANSCRIPT_CLOSE_REASON`), the verbatim completion turn as
  `data.evidence`, a real `data.source_ref`, and the run's batch so one `undo`
  reverses it. The door REFUSES without the quote or without the pointer.
  `event_types.is_automatic_transcript_close(data)` is the one reader that
  tells such a close from a human one — Loop-4 calibration uses it to keep the
  machine from grading its own bar. A transcript close also
  carries `data.brain_batch_id` (the fire's `cru_<UTC>-<8hex>`) +
  `data.brain_change_class: commitment_close`, so `brain_undo` lists and
  reverses the fire, and `data.signal` (completion | schedule_shift |
  new_ask | title_match).
- **Proposal lifecycle (POLICY1-A D4/D15).** A `commitment_review_proposed`
  written by a rail carries `data.source_ref` (the evidence's own pointer —
  the second key of "ONE proposal per (item, source_ref), ever"),
  `data.signal`, and — on a RE-SCORE of the same pair — a TOP-LEVEL
  `supersedes_seq` naming the prior proposal (`match_score` is never edited;
  readers take the newest and treat the superseded seq as closed). The
  inbound-mail rail's proposals carry `data.evidence_ref` instead of
  `data.source_ref` (cr1#763): the message the proposal rests on, read by
  `evidence_answered` (`answered_evidence`, and
  `messages_used_for_proposals`: such a message stays a proposal on every
  item, cr1#764), and absent from `source_ref` because that key arms the
  chip timeout. The calendar closer's proposals on a task-captured item
  carry the meeting's pointer there the same way (cr1#765). The tasks leg's closes and proposals carry
  `data.evidence_version` (the board item's done and updated times), so an
  owner's answer is to the item as it stood and a later change still applies.
  A `commitment_review_dismissed` written by the review-expiry job's retract
  leg carries `data.proposal_seq` (exactly which proposal is withdrawn),
  `data.resolution_reason: policy_retracted` and `data.brain_batch_id`; it
  is a dismissal, never a closure. A legacy seq-less dismissal keeps its
  pre-POLICY1 meaning (every open proposal on the commitment).
- **A proposal that waits for the owner (cr1#751, cr1#756).** One written
  because a connector's `close_mode` is `propose`, or because a transcript's
  report was not tight (`exit_doors.tight_close_basis`), carries `data.close_mode_reason`
  (why it asks) and `data.auto_close_blocked: true`, so the review-expiry job
  retracts it and never closes it. `close_mode_dial.propose_closes` asks once
  per (commitment, source_ref), ever; the sent and chat rails read the same
  pairs through `close_mode_dial.asked_evidence`.
- **The ambiguity row (CLOSEID1).** A refused name-close lands as exactly ONE
  `commitment_review_proposed` via `commitment_state.propose_ambiguous_close`
  — an ambiguity is one either/or question, never one yes/no row per
  candidate, because N rows carrying the SAME evidence read as independent and
  a bulk confirm over them closes every side of the either/or. That row adds
  `ambiguous_query` (the words), `ambiguous_candidates` (the full
  `[{id, title}]` set), `ambiguous_truncated`, and `auto_close_blocked`, and
  `brain_proposals._adapt_commitment_reviews` renders them as the row's ask.
  **`data.commitment_id` on such a row is an identity ANCHOR, not a close
  target** — the queue keys rows by commitment id and the ambiguity belongs to
  no single commitment, so a reader that closes the anchor because it is the
  anchor has reintroduced the first-hit close. The row's `evidence` names it a
  title match in the words `watch_gate.weakness_reason` reads, so
  `screen_bulk_accept` HOLDS it in every bulk gesture; `has_completion_signal`
  is `false` for the same purpose by a second, independent route.
- **Writing closures (Phase 2 Stage B):** `commitment_resolved` is written
  ONLY through `commitment_state.close_commitment()` — the single closure
  path (legacy-id normalization via seq lookup, loud `CommitmentIdError` on
  no match, idempotency over the full resolved-id set, `pending_review`
  floor, `data.resolution` in done | dropped | superseded).
  `cru_match.build_commitment_resolved_event` is a legacy shape helper —
  construction-only, never build-and-append in new code.
- **Source pointers on the close family (PROV1, 2026-08-16) — ADDITIVE and
  OPTIONAL.** Every close-family writer — `close_commitment` (and its cascade
  child-closer), `supersede_commitment`, `split_commitment`, `resolve_thread`,
  plus the `commitment_updated` / `commitment_partial_received` writes that
  assert an EXTERNAL fact — takes a `source_ref` keyword and stamps exactly
  one additive `data` key: `source_ref` (the canonical Layer A4
  `provider:native_id` key, canonicalized by the writer via
  `connector_adapters/provenance.py`) or `provenance_missing: true`. A close
  is NEVER blocked for want of a pointer — a human/chat close passes its
  `session:<receipt>` and a machine close with nothing in hand lands marked —
  but a MALFORMED pointer is refused loudly (`provenance.SourceRefError`)
  before anything is written; in the batch path the refusal is per-row.
  **PROV2 (2026-08-16):** the stored pointer preserves the native id's case
  (the provider half is still normalized), because Outlook and Drive ids are
  case-sensitive and a lowercased pointer resolved to nothing on those
  backends. Readers hand it to a resolver byte-identical and NEVER compare two
  stored refs raw — identity comes from `provenance.dedup_key_of`, so a legacy
  lowercased row and a case-preserved one are one artifact with no migration.
  **Carve-out — the chat lane.** `chat_reconcile` mints its pointer as
  `chat.source_ref_string` = `chat_ref_key`, which case-folds the room id AND
  the message id before the writer sees it, and `canonical_source_ref` cannot
  un-lowercase what it is handed. So on a chat-evidenced close the primary
  `data.source_ref` is the REDUCED dedup-form key, not a resolvable pointer,
  and the byte-identical-pass-through rule does not apply to it. The
  case-preserving resolvable form on that lane is `data.chat_source_ref`,
  written alongside by `chat.pointer_fields` and guaranteed present —
  `chat_reconcile.assert_pointer_or_refuse` raises without it, on both the
  close and the proposal branch. Resolve chat rows from `chat_source_ref`; use
  `source_ref` there for identity only. Every other lane's `source_ref` is
  case-preserved. (Minting the chat string half case-preserving is a sequenced
  writer change, owed before any Teams/M365-backed promote.)
  **PROVMINT1 (2026-08-17) — the module-side floor and the `ref_grain` field.**
  Three writers no longer leave a close unsourced: `close_commitment` (with its
  cascade child-closer and the `close_commitments` batch), `clear_review_flags`
  and `reopen_commitment` MINT `session:<source_skill>:<now to the second>` when
  nothing reaches them, and stamp the additive `data.ref_grain:
  "surface_minted"` beside it. `provenance_missing` is UNREACHABLE from those
  three; `supersede_commitment` and `resolve_thread` are deliberately outside
  the set and still stamp the marker. `ref_grain` is written ONLY on a mint, so
  its ABSENCE means caller-passed — which every pre-PROVMINT1 row is, so the
  boundary needs no backfill and reclassifies nothing. Readers that must tell
  the two apart use `provenance.is_surface_minted`; the coverage metric splits
  on it (`caller_passed` / `surface_minted`, summing to `with_pointer`) so the
  headline number cannot climb to a fake 100% just because the mint shipped.
  Two writers pass NO pointer BY DESIGN and keep doing so — `watch_gate.
  close_as_assumed` (an expiry close has nothing to cite) and
  `repair_commitment_closures.apply_repairs` (provenance cannot be
  retrofitted); they land on the minted floor, which points at the act that
  wrote them and never claims evidence they never had.
  `clear_review_flags` / `reopen_commitment` gained `source_ref` here: they
  structurally could not carry one before, which is why the walk found six
  unmarked `commitment_updated` events.
  **Legacy rows carry neither key and are never an error** (same posture as
  Layer A4's missing `account_id`); provenance is saved at write time or it is
  gone, so no backfill exists. Full contract:
  `shared/COMMITMENT_SCHEMA.md` § Resolution. Coverage metric:
  `closure_index.pointer_coverage` / `pointer_coverage_line`, rendered by
  usage-report and operator-report. NO new event type — `source_ref` and
  `ref_grain` are data fields, not types.
- `thread_resolved` — written through `commitment_state.resolve_thread()`
  (PROV1), which owns the envelope log-resolution used to hand-compose
  (`data.id` / `data.kind` / `data.source_artifact`) and carries the pointer
  contract above. Commitments still close through `close_commitment`.
- `commitment_superseded` — the MERGE closer (v4.6.0 C4) and the SPLIT closer
  (v4.6.0 S4). Written ONLY through
  `commitment_state.supersede_commitment()` (merge: closes a duplicate in
  favor of a survivor) or `commitment_state.split_commitment()` (split: closes
  the original in favor of its N parts — `data.split_into` lists the child
  commitment ids, `data.superseded_by` names the first child, evidence says
  "split into …"; each child `commitment` event carries
  `data.source_event_seq` → the original + `data.split_from`, and the
  survivor-provenance fold below is SKIPPED when `split_into` is present).
  For merges: `data.commitment_id` + `data.commitment_seq` reference the
  superseded item through the standard closer chains; `data.superseded_by`
  names the survivor; `data.merged_source_refs` is the provenance union.
  **Named consumers:** `load_open_commitments` (closer since v3.14.5 + the C4
  survivor-provenance fold — `data.merged_source_refs`/`data.merged_from` on
  the survivor's in-memory copy), `close_commitment`'s idempotency index,
  `email_outcomes`. Suspected duplicates are
  FLAGGED at capture by `shared/scripts/commitment_dedup.py` (hooked inside
  the single append path, same doctrine as the gate): the new commitment
  lands with `data.pending_review: true` + `data.suspected_duplicate_of` —
  never silently dropped, never silently merged; the confirm flow (W4b) or
  the "merge those two" chat phrase (commitment-triage) adjudicates.
- `commitment_observed` — the set-aside tier (v4.6.1 W4c, the volume fix):
  a commitment-shaped item the relevance gate kept on file WITHOUT opening —
  third-party↔third-party, or attribution the extraction couldn't confidently
  resolve (amber is silent by default). Deliberately a SEPARATE type from
  `commitment`, not a tier field on it: every open-set reader filters
  `type == "commitment"`, so observed items are excluded from counts, triage,
  chase, and CRU candidacy BY CONSTRUCTION — the same doctrine that keeps
  reminders out (W4a). **Writers:** every capture leg via
  `capture_gate.build_observed_event` / `observed_from_commitment_event`
  (session_sweep routes automatically; scan-for-commitments' meeting/Slack
  legs per its Step 3.5). The builder REFUSES items carrying a due date or a
  money amount — the asymmetric caution rail opens those instead, in every
  mode. `data.id` is deterministic `obs_<sha256[:12]>(source_ref|title)`
  (re-scan idempotent). **Named consumers:** `capture_gate.observed_counts`
  (the weekly cleanup "N items set aside — review" line),
  `capture_gate.prep_context_observed` (call-prep context with a track-it
  affordance), `capture_gate.find_corroborations` / `promote_observed`
  (promotion appends a REAL `commitment` with `data.pending_review: true` +
  `data.promoted_from` → the confirm flow picks it up by data contract),
  transcript-search (observed items are part of the searchable record),
  **and the CONFIRM QUEUES (OBSERVED1, 2026-08-24)**:
  `needs_review_queue.build_queue_view` and `watch_gate.build_watching_view`
  render LIVE rows (`capture_gate.live_observed` — unexpired, never
  promoted) with confirm/drop verbs, and `needs_review_queue.confirm_items`
  / `drop_items` dispatch an `obs_` id through the tier's one defined
  transition — `promote_observed`, then `clear_review_flags` (confirm) or
  `close_commitment(resolution="dropped")` (drop). There is NO
  `commitment_confirmed` type and never was — the tier's confirm transition
  IS promotion followed by the standard writers; before OBSERVED1 nothing
  dispatched it, so observed rows fed prep while no surface could answer
  one. Capture policy (modes + per-org overrides) is SCL1 directives under
  `scan-for-commitments`; full contract in `COMMITMENT_SCHEMA.md`
  § Observed tier.
- **POLICY1-B DD-5 — the three undo keys on every AUTOMATIC act** (transcript
  closes, chip closes, sweep closes, calendar closes, quiet-lane parks):
  `brain_batch_id` is the GROUP batch (`<run>-<8hex>`, one per meeting /
  project / source — `commitment_policy.group_stamps`), `parent_batch_id` the
  run, `undo_group` the key the group was formed on. `brain_undo` resolves a
  run ref to every group under it and a group ref to that group alone; the
  bare-`undo` listing nests groups under runs.
- **POLICY1-B DD-7 — the calendar closer's vocabulary (fix round 1, RV-2):**
  `confirmed_by: "calendar"` (`event_types.AUTO_CLOSE_CONFIRMED_BY_CALENDAR`,
  reader `is_automatic_calendar_close`) on a `commitment_resolved` written by
  `calendar_close` for an OBSERVED-tier scheduling guess — the machine door,
  beside `transcript`, never `user_confirmed`; the close also carries
  `calendar_close: true`, `meeting_seq`, `from_observed: true`, `observed_id`
  and `brain_change_class: commitment_close_from_observed` (its own class:
  `brain_undo.REVERSERS` runs `calendar_close.reverse_observed_close`, which
  writes NO reopen). That reverser's marker is a `commitment_updated` carrying
  **`promotion_reversed: true`** + `observed_id` + `meeting_seq` +
  `reversed_by` on the promoted row: `capture_gate._promoted_ids` reads it
  (the guess is live on its tier again; `live_observed`, `promote_observed`,
  `find_corroborations` inherit), `calendar_close._undone_pairs` reads it (a
  standing answer on that meeting), and `closure_index.reversed_closer_positions`
  reads it as the REVERSAL of that close for every closed-in-window reader
  (`end_of_day.closures_since`, `plate_view._delta`, `change_feed`) — reversed
  set only; `ClosureIndex.is_closed` still says the promoted row is closed.
  A second marker is never written (`already_reversed`). The job's `pack_run`
  receipt (`task_id: calendar-close`) carries **`data.offered`** — one
  `{commitment_id, meeting_seq, tier, n_offers_before}` per (row, meeting)
  pair the fire OFFERED rather than closed; `calendar_close.offers_so_far`
  reads it back as the per-row confirm-first counter (three offers, then the
  close), and **`data.proposed`** / `data.n_proposed`: the task-captured
  items the fire asked about instead (cr1#765). Book-tier calendar closes carry `calendar_close: true` +
  `meeting_seq` with the ordinary `commitment_close` class.
- **EXIT1 — the three exit rails' vocabulary (SPEC_FLOW1 Lane B, 2026-09-07).**
  Each rail writes under its OWN name as both `source_skill` and the actor
  field (`exit-own-word` / `exit-proof` / `exit-silence`), which is POLICY1-B's
  existing "the actor IS the rail" convention and is what makes every one of
  these a MACHINE act to `change_feed._machine_resolved` and to ATTRIB2's
  reader — no customer surface says "you" about one of them. Every act carries
  `data.exit_route` (`own_word` / `fact` / `silence`) and a `brain_batch_id`.
  * **Own word** — `commitment_resolved`, `resolution: done`,
    `confirmed_by: "own_word"` (the POLICY1-A machine door, so a verbatim
    quote in `evidence` and a real `source_ref` are REQUIRED),
    `resolved_by_match: "match"` + `match_score`,
    `brain_change_class: commitment_close`. The `confirmed_by` value is a
    DOOR, not a label: `commitment_state.close_commitment` refuses it to any
    `source_skill` but `exit-own-word` (`OwnWordCloseWithheldError`) and
    refuses it entirely while `exit.own_word_closes` is off. Read by
    `change_feed` as its own line ("Closed N items you said you had
    finished"), NEVER folded into the transcript closer's line — that closer
    is off, and saying "your meetings said this was done" about an own-word
    close would report a pass that never ran.
  * **Paid or signed** — `commitment_resolved`, `resolution: done`,
    `exit_route: "fact"`, `proof: "payment_or_agreement"`, `deal_seq` (the
    `deal_won` / `org_promoted` row that proved it),
    `brain_change_class: commitment_close`. A win a later `deal_won_reversed`
    took back proves nothing and is never read.
  * **Silence** — two acts, two batches, because they are two reversals. The
    REST is a `commitment_updated` with `status_hint: parked`,
    `park_reason: "no movement 45 days"`, `parked_by: exit-silence`,
    `brain_change_class: commitment_park` (the shipped park reverser
    un-parks it) and `days_quiet`. The LET-GO is a `commitment_resolved` with
    `resolution: dropped` (never `done` — nothing says it was finished, only
    that nobody touched it), `exit_route: "silence"` and
    `brain_change_class: commitment_close`. Neither is ever written for a row
    that is overdue or due inside seven days.
  * **Their word puts it back** (FIX ROUND 2) — `commitment_reopened` with
    `reopened_by` / `source_skill` = the mail rail that read the reply,
    `brain_change_class: counter_evidence_reopen`, a `cev_` `brain_batch_id`,
    and the closure it undid recorded verbatim (`prior_resolved_by`,
    `prior_evidence`, `prior_resolution`, `prior_source_ref`,
    `prior_source_skill`) so `undo` closes the item again word for word.
    Read by `change_feed` as its own line ("Put N items back"). Eligible
    closes are the three rails' AND the calendar leg's (`calendar-close`,
    `exit_route: "fact"`); a close the CUSTOMER made is never eligible.
  * **Their own move** (FIX ROUND 2) — `email_received`, written by the
    inbound mail rail against the row it is about
    (`data: {commitment_id, message_ref, sender_person_id, matched_on}`,
    `person_ids: [the sender]`). THE writer for the event
    `commitment_activity.COUNTERPARTY_ACTIVITY_EVENT_TYPES` already named
    and nothing wrote, which is what makes "nobody has touched this in six
    weeks" true. One marker per (row, message), for ever. No close, no
    proposal, no question. An automated message — an out-of-office, a read
    receipt, a delivery notice, a daemon sender
    (`exit_doors.is_automated_message`) — is never their move and never
    counter-evidence.
  * **The un-rest** (FIX ROUND 2) — `commitment_updated` with
    `status_hint: null`, `unparked: true`,
    `brain_change_class: counter_evidence_unrest`, an `unr_`
    `brain_batch_id`, and the rest it undid recorded (`prior_park_reason`,
    `prior_parked_by`) so `undo` rests it again with the same words. Only a
    rest THIS rail made is ever undone this way.
  * **The job's receipt** — `pack_run`, `task_id: exit-doors`, carrying
    `n_closed_deal`, `n_parked`, `n_let_go`, `silence_enabled` and the
    `proof_census` (how many open rows each proof kind accounts for — the
    number that says how many rows no message can ever finish).
- `commitment_update` is drift; the gate rewrites it to `commitment_updated`.
- `commitment_updated` — writers: the `push to [date]` verb via
  `commitment_state.apply_later`'s defer leg
  (`data: {commitment_id, new_due, prior_due, pushed_by, reason,
  brain_change_class: commitment_due, brain_batch_id?, hidden_until}`;
  `hidden_until`, cr1#1292, is the UTC instant the owner's own item stays
  hidden until, read by `mute_ledger.item_snoozes` only while this is the
  item's newest due change). It is THE writer for that
  verb since APPLYAUDIT1, which retired the per-surface hand-appends that
  preceded it (their shape carried no `pushed_by`); **POLICY1-B (b):
  `prior_due` is the row's effective due at write time, `null` when it had
  none, and is what the reverser restores.** The sanctioned CLEAR /
  RESTORE: `commitment_state.restore_due` writes the same type with
  `new_due: <the prior date>` or `new_due: null` + **`due_cleared: true`**
  (undated again), carrying the due it replaced as `prior_due`; the
  `commitment_due` reverser in `brain_undo` calls it, and so does a surface's
  per-item undo off `apply_later`'s returned `prior_due`. **cr1#1383
  (owner ruling 2026-11-19, option B) — the DATE EDIT:** `due_set.set_due`
  (through `due_set:due_from_chat` on the write door) writes the same type
  with `data: {commitment_id, new_due, prior_due, set_by, reason,
  brain_change_class: commitment_due_set, brain_batch_id, hidden_until?}`,
  on the owner's items and on items owed to the owner alike; it never hides
  the item (`hidden_until` is only a live Later hide carried over, so the
  item is not brought back early either). Its reverser
  (`commitment_due_set`) puts the date back through `restore_due`, and is
  refused whole when any newer row touched the item. **POLICY1-B DD-6 —
  the PARK HINT:** `commitment_state.park_commitment` writes the same type
  with `status_hint: "parked"` + `park_reason` (+ `brain_change_class:
  commitment_park`, `brain_batch_id` / `parent_batch_id` / `undo_group` when
  an automatic leg parked it); `unpark_commitment` writes `status_hint: null`
  + `unparked: true` with the movement in `reason`. The loader folds the
  NEWEST update carrying the `status_hint` key (null ends the hint) onto the
  projected row as `status_hint` / `park_reason` / `status_hint_ts`;
  `plate_view` renders PARKED from that projection; the `commitment_park`
  reverser un-parks. The row is never closed by a park. The CRU schedule-shift
  path (`cru_match.build_commitment_updated_event`,
  `data: {commitment_id, change_summary, evidence}`), and the S4 `fix wording`
  verb (`commitment_state.edit_commitment_wording`,
  `data: {commitment_id, new_title?, new_summary?, edited_by}`). **Named
  consumer (Phase 2 Stage A + v4.6.0 S4):** the commitment-state projector —
  `cru_match.load_open_commitments` folds the latest `data.new_due` (variants
  `due` / `due_date` accepted) into the returned commitment's effective
  `data.due`, so a deferred item stops rendering overdue — and, since
  POLICY1-B (b), folds an explicit `due_cleared: true` as `due: null`
  (undated again; a scope-only update still erases nothing), and folds the latest
  `data.new_title` / `data.new_summary` (each field independently, newest
  wins) into the projected item's wording — the original text stays in
  history, append-only (mis-extracted summaries were uncorrectable before
  S4). `change_summary` is informational prose describing WHAT changed
  (schedule shifts) and is deliberately NEVER folded into wording. Updates
  that carry none of the folded fields affect no fold.
  **Two MARKER families ride this same type and are never movement** — the
  WATCHGATE pair (`watch_gate.park_in_watch` / `clear_watch`,
  `data.watch_set` / `watch_cleared`) and the SPEC OVERDUE1 pair
  (`commitment_state.mark_asked` / `clear_asked`, `data.asked_set` +
  `data.asked` / `asked_cleared`). **Named consumers:** the projector
  (`cru_match.load_open_commitments` stamps `data.watch` / `data.asked` onto
  the in-memory copy — the item stays `status: "open"` and stays in every
  count) and `end_of_day.compute_slipped`, which reads the asked stamp to ask
  an overdue item once and then rest it. `commitment_activity.
  _is_bookkeeping_update` excludes both pairs from movement, so the act of
  noticing an item has gone quiet cannot reset the clock that measures how
  quiet it has been; a substantive key riding along makes the write movement
  again, and also clears the asked fold (that update IS the answer). Neither
  marker stamps `primary_thread_id` — a mark is the system talking to itself
  and must not make a silent thread read as touched. **The two families part
  company in exactly one place:** `needs_review_queue`'s un-confirm bar treats
  a watch park as an independent touch (a person parked it — a decision) and
  DELIBERATELY EXEMPTS a pure overdue ask (`_is_system_question`), because
  refusing the user's undo of their own confirm on the grounds that a
  scheduled fire asked a question overnight is the wrong direction.
  **Reference integrity (REFINT1, 2026-08-24):** the gate refuses a
  `commitment_updated` (and a `commitment_review_proposed`) whose
  `data.commitment_id` resolves to no CREATED commitment — same wall, same
  resolver, and same batch-local amnesty as the closer family
  (`event_gate._check_commitment_ref_resolves`). The class it kills: an
  event contract with a read and no producer — three live proposals sat
  past the amnesty bar, invisible to every surface, because the read side
  joins `commitment` events and nothing behind the row means no count and
  no list (the seq-2191 tell was a writer UPDATING a commitment that was
  never created). `commitment_review_dismissed` is deliberately outside the
  wall: a dismissal claims no work exists, and the residue drain
  (`commitment_backlog_sweep.dangling_review_drain`, wired into cleanup's
  Phase 2) terminally closes each pre-existing orphan with one — built by
  the CANONICAL builder (`cru_match.build_commitment_review_dismissed_event`,
  the same writer shape the queue's Skip uses) and carrying the lapse reason
  under the SHARED key: `data.resolution_reason: "target_never_created"`
  (`event_types.RESOLUTION_REASON_KEY` / `DANGLING_TARGET_REASON`, a member
  of `NON_DISMISSAL_RESOLUTION_REASONS`) plus `data.dangling_proposal_seqs`.
  **Named reader:** `confidence_calibration.load_review_outcomes` excludes
  lapse-reason dismissals via `is_non_dismissal_closure` — a system drain is
  not the CEO saying "not relevant", and counting it would move the
  calibration bands off events no human ever adjudicated. The exit is an
  event that says why, never a silent deletion.
- `inbound_reconcile` (REPLYCLOSE, 2026-07) — **writer:**
  `reconcile_inbound_commitments.reconcile_and_receipt`'s inbound twin,
  `reconcile_inbound_and_receipt`, which is the ONE orchestrator behind both
  inbound fires (inbox-triage's Phase 5.5 and the Waiting-On backstop's
  Phase 2.6). One audit row per fire, always — a 0-scan run writes one too.
  `data: {kind, status, fired_via, batch_id, inbound_scanned_count, n_closed,
  n_pending, n_updated, n_partial_receipts, signal_fields, coverage}`.
  `status` is `complete` on a real read and **`blocked`** when the inbound read
  could not happen at all (TRAINFIX F-4 — the inbound mirror of MAILSEAM item
  8); a blocked row adds `blocked_reason` in plain language, closes nothing and
  queues no confirm. Before it, a fire that read NOTHING wrote the same clean
  `inbound_scanned_count: 0` row as a fire that read everything and found
  nothing, and the validator passed it.
  **Named consumer:** `reconcile_inbound_commitments.validate_inbound_reconcile_ran`,
  which both call sites run as their mandatory self-validation — a narrated
  "checked your inbox" with no row here is a fire that did not happen.
  `signal_fields` answers "did the reply checks RUN" (presence of the thread /
  attachment fields on the fetch, counted separately from their truth) and
  `coverage` answers "how much of the open set can this rail reach at all"
  (items with no resolvable owner can never be closed by a reply, and the
  receipt says so rather than implying full coverage). On BOTH mail rails the
  basis counters inside `signal_fields` come in PAIRS: `n_graded_on_*` is what
  the matcher PROPOSED, `n_closed_on_*` is what the closure path actually
  WROTE, and `n_graded_close_refused` + `close_refusals` name the gap. Reading
  only the graded half is how a receipt came to carry `n_closed_on_delivery: 1`
  beside `n_closed: 0` (live `sent_reconcile` seq 9561/9617) — which reads as a
  lost write and is really the pending-review floor doing its job.
  This is an AUDIT TRACE,
  not a task receipt: it carries no `task_id`, `receipts.count_runs` never
  sees it, and the host task still writes its own `pack_run`.
- `backlog_sweep` (SWEEPBACK, 2026-07-30) — **writer:**
  `commitment_backlog_sweep.scan`, the ON-DEMAND historical backlog sweep
  (`commitment-backlog-sweep` skill; never scheduled, registers no task). ONE
  audit row per run, ALWAYS — including a dry run, whose row is the only thing
  that run writes. `data: {kind, status, blocked_reason, dry_run, batch_id,
  window_start, window_days, age_out_days, mail_provider, item_cap,
  n_open_total, n_scanned, n_reachable_total, has_more, resume_after,
  n_auto_closed, n_proposed, n_merge_groups, n_age_out, auto_closed, coverage,
  signal_fields}`. `status` is `complete` or `blocked` (the historical mail read
  could not happen), same discipline as both mail rails.
  **Named consumers:** `commitment_backlog_sweep.validate_sweep_ran`, the
  ungameable half — a narrated "swept your backlog" with no row here is a sweep
  that did not happen, and a `blocked` row is refused with its reason; and
  `commitment_backlog_sweep.last_scan`, which reads `resume_after` off the newest
  row so a capped run resumes where it stopped instead of re-reading its own head
  (the CATCHUP1 precedent — the resume point lives on the receipt, not in a side
  file). `coverage` states the population the sweep could NOT reach and why
  (items with no counterparty, items with no mail anchor, the thread-anchored
  count it actually found, the meeting-sourced pile), because a receipt claiming
  full coverage of the open set would be lying by omission. This is an AUDIT
  TRACE, not a task receipt: no `task_id`, `receipts.count_runs` never sees it,
  and there is no host task — the sweep only ever runs because a human asked.
  The closures a sweep applies are ordinary `commitment_resolved` /
  `commitment_superseded` rows stamped `brain_batch_id: swb_<UTC>-<8 hex>` +
  `brain_change_class`, so `undo` lists and reverses a sweep with the reversers
  that already exist.

### `seq_repaired` (BUG-8330 item 7c, 2026-08-10)

| type | writer | readers |
|------|--------|---------|
| `seq_repaired` | `seq_health.detect_and_mark(apply=True)` — the ONLY writer (cleanup's weekly pass) | `seq_health.detect_and_mark` (its own dedup memory — an already-marked duplicate seq is not re-reported), cleanup's Monday note + system-health's report line (render the counts) |

One additive marker per NEWLY-detected duplicated seq (`data.duplicate_seq`,
`n_occurrences`, `event_types`). The events holding the duplicate stay exactly
as written — history is never rewritten. Post-A1 the appender allocates seq
inside the writer lock, so a NEW marker indicates a real writer bug worth
eyes, which is exactly what the Monday note surfaces.

### `fixture_rows_set_aside` (cr1#1240, 2026-11-14)

| type | writer | readers |
|------|--------|---------|
| `fixture_rows_set_aside` | `set_aside_fixture_rows.apply(write=True)`, the ONLY writer, run by hand with the book owner's word | `seq_health.scan_gaps` (a recorded repair: `data.quarantined_seqs` names every seq taken, so each gap it leaves is `repair`, not `removed`); `set_aside_fixture_rows` itself (refuses a second receipt for the same seqs) |

One receipt per pass that sets aside well-formed rows a battery wrote into a
real book (the nested-checkout bug). Rows are named by seq and must all match
`data.selector` (`type`, `source_skill`); the pass refuses on any mismatch,
missing seq or count different from `--expect`. Fields: `quarantined_seqs`,
`quarantined_count`, `quarantine_file` (the rows taken), `backup_file` (the
whole log before the pass), `selector`, `reason`, `tool_version`. Malformed
lines are not this receipt's job: that is `corruption_recovery`.

### `seq_gap_marked` (LEDGERFENCE1, 2026-09-07)

| type | writer | readers |
|------|--------|---------|
| `seq_gap_marked` | `seq_health.detect_and_mark_gaps(apply=True)` — the ONLY writer (cleanup's weekly pass) | `seq_health.detect_and_mark_gaps` (its own dedup memory — an already-marked hole is not re-reported), cleanup's Monday note + system-health's report line (both render `seq_health.gap_notice`), and system-health ALONE for the standing line `seq_health.gap_standing_line` (fix round 3, REVIEW F-16 — the earliest marker of a stretch nothing accounts for is what dates it, so an irreversible removal is still answerable on demand after the one Monday it was news) |

One additive marker per NEWLY-detected run of missing seq numbers, WHATEVER
its class (`data.gap_after`, `data.gap_before`, `data.n_missing`,
`data.classification`). A duplicate seq means two events were written with the
same number; a gap means numbers that are not in the file.

NOT EVERY GAP IS A REMOVAL, AND ABSENCE OF EVIDENCE IS NOT INNOCENCE
(LEDGERFENCE1 fix rounds 1 and 2, review findings F-1 and F-10).
`seq_health.scan_gaps` classifies each run as:

- `renumbered` — the numbering VISIBLY restarts: the timestamps run backwards
  across the boundary AND a new contiguous run of numbers begins at it;
- `repair` — a recorded repair NAMES the numbers it set aside and this
  stretch is inside that list (`corruption_recovery.data.quarantined_seqs`,
  written since fix round 2, or the quarantine sidecar it points at). For
  repairs written before the numbers were recorded, the fallback is bounded on
  both sides: the repair RAN inside this stretch's own window AND set aside at
  least as many lines as are missing. A `.seqregression.json` record whose
  file maximum is exactly the last missing number also qualifies. Proximity
  never does — round 1 cleared a hole for any repair row within three rows,
  which silenced five rows a reviewer deleted by hand;
- `removed` — everything else.

Two round-1 classes are gone. `reserved_not_used` rested on no receipt: the
allocator has taken one number per row it writes, inside the lock, since the
reserve-then-write pattern was removed, so nothing anywhere records "reserved
N, wrote fewer". `never_arrived` rested on the writers either side differing,
which is equally consistent with a deletion.

EVERY class is marked and EVERY class renders — `gap_notice` says one plain
sentence per class on cleanup's Monday note and system-health's report, most
serious first (CONTRACT Rule 31). The marker changes nothing about the hole;
it is the detector's memory, so each sentence is said once and the weekly note
only ever reports what is new.

## Receipt contract (v4.5.2 R1)

Scheduled-task run receipts (`pack_run`, `sent_reconcile`, `chat_reconcile`,
`session_sweep_run`, `cleanup_run`, `operator_report_generated`, ...) have their
own schema layer on
top of this registry: canonical task_id spellings, the `late_tier` field name,
`fired_via`, `machine`, and the one shared writer/reader. See
`shared/RECEIPT_CONTRACT.md` + `shared/scripts/receipts.py`. Writers call
`log_receipt()` — never hand-rolled receipt JSON; readers go through
`iter_receipts()` / `count_runs()` — never per-reader matchers.

**`pack_run.data.timings` and `maintenance_run.data.timings` (cr1#1602) — ADDITIVE.**
The timed tasks (`cockpit-prep`, `cockpit-inbox`, `cockpit-update`,
`morning-brief`, `maintenance`, and the retired `cockpit-apply` and
`cockpit-refresh`, cr1#1722) carry their run's per-phase
timings, measured by code: `{measured, total_s, between_steps_s, phases: {phase:
{s, calls[, shared][, failed_calls][, failed][, by_job]} | {not_run: true} |
{writes_receipt: true}}, measured_by, plugin_version[, gaps, largest_gaps, after_last_s[, gaps_dropped]]}`. `plugin_version` (cr1#1808) is the version in the `plugin.json` shipped beside the code that ran (the staged runtime's copy on a merged seat), `unknown` when it cannot be read, never a guess. `gaps` is, for each step of the run in order, `{name, before_s}`: the seconds from the previous step's end to this one's start (the first is 0), at most 120 (`gaps_dropped` says how many more); `largest_gaps` names the three widest, each `{name, before_s, step}`, and the wait after the last step as `{name: "after_last", before_s}` when it is among them; `after_last_s` is that wait. Helper names and numbers only, never an argument, a path or text. `by_job` sums a phase's seconds by the key its steps carry: a Maintenance job id, or (cr1#1843) a stage's `<fire>:<kind>`, both closed words, never an argument as given. With calls in a row the gaps and `after_last_s` add up to `between_steps_s`; with two calls at once `between_steps_s` subtracts the overlap twice and reads short, and the gaps are the truer number. `failed` (cr1#1808) names each failed call of the phase as `{name, code}`, at most ten: the helper and one code: a word from a fixed list (one of the door's own refusal reasons, or an exception's type name), `other` for anything else that came back, and `unknown` when the row kept no code; never a message, an argument, content or a helper's own word. `total_s` runs from the run's first door
step to the receipt; `between_steps_s` is the time not inside a timed door call (the
model's own turns and waits between calls, and the door's `read`, `write` and
`append_jsonl`, which are not timed: only `run_helper` and `run_writer` are). Read from the door's step log
(`task_timings`, the runtime cache `_hq/.cache/task-steps.jsonl`, which only the
door writes) by `receipts.log_receipt` and, for the Hub inbox run, by
`inbox_helpers._compose_fire_receipt`; a `timings` a caller hands in is replaced.
The Morning Brief's and the merged Maintenance run's rows are computed by code
(`plan_combined_receipt`, `plan_maintenance_receipt`) and carried unchanged by the
model's one `append_jsonl`. A run the door never saw, or a window longer than its
cap, says `measured: false` with `why`. Older readers ignore it.

**`pack_run.data.receipt_id` (EODFIX1, 2026-08-17) — ADDITIVE and OPTIONAL.**
The End of Day's receipt carries an id of its own, minted by
`end_of_day.mint_receipt_id` as `eod_<UTC to the second>-<8 hex>` (the `swb_` /
`di_` shape). Every one-tap gesture resolved against that fire points at it —
`session:<receipt_id>:<gesture>` — so two acts of one evening cannot share a
pointer. Receipts written before EODFIX1 carry none, and `end_of_day.choice_map`
falls back to `session:end-of-day:<the receipt's own timestamp>` rather than a
null pointer. No other receipt writer mints one today; nothing requires it.

**`pack_run.data.sections_check` (cr1#148) - ADDITIVE and OPTIONAL.**
The morning brief's receipt, on a fire that ran and saved a snapshot at
`digest_path`, carries `{expected, missing}`: the org sections the brief owed
(`brief_sections.expected_org_sections`, the same list as the pack's
`expected_sections`) and the ones the saved snapshot does not carry. Written
by `morning_brief_helpers.plan_combined_receipt` from the file, never from the
composer's own `sections_rendered`. It is the record that a brief dropped an
org section; no code reads it yet (the ledger and the receipt are where a
person or a later health check finds it). Absent on a
degrade-tier fire, on a receipt with no `digest_path`, and when the snapshot
cannot be read.

### `chat_reconcile` (SPEC CHATSCAN1 §B, 2026-08-08)

| type | writer | readers |
|------|--------|---------|
| `chat_reconcile` | `chat_reconcile._log_receipt` -> `receipts.log_receipt` (task_id `reconcile-chat`) — the ONLY writer | `chat_reconcile.validate_chat_reconcile_ran` (the leg's own success validator), `maintenance_dispatcher` due-ness via `receipts.last_receipt_times`, `task_watchdog.check_maintenance_jobs` |

The chat closure leg's per-fire receipt. Deliberately a DIFFERENT type from
`sent_reconcile` even though the two legs run in the same fire and carry the
same shape: `validate_reconcile_ran` reads "the latest `sent_reconcile`
event", so a chat leg writing that type would have satisfied the mail leg's
validator, and a mail leg that never fired would have read as healthy. The two
legs must not be able to vouch for each other.

Written on EVERY terminal state, which is the whole point:
`status: "skipped"` (no chat backend declared — the leg correctly did nothing,
and without a receipt that is indistinguishable from a sweep that found
nothing), `status: "blocked"` (a declared backend whose read could not happen —
the cursor does not advance and the validator refuses it), `status: "degraded"`
(a real run on the partial per-conversation path — carries `scan_mode` and a
plain-language `coverage_note` so no surface claims a full reconcile), and
`status: "complete"`.

The closures it produces are ordinary `commitment_resolved` rows stamped
`resolved_by: "chat_reconcile"`, each carrying BOTH spellings of one pointer:
`data.source_ref` (the canonical `<provider>:<room>:<message id>` string every
existing reader and the dedup index already understand) and
`data.chat_source_ref` (the structured `{provider, kind, chat_or_channel_id,
message_id, ts}` — provider and kind explicit, because Slack addresses a
message as channel+ts and Teams as chat+message-id, and a reader must know
which shape it holds). `connector_adapters.chat.pointer_fields` emits both
together so a writer cannot produce one half without the other. No pointer, no
close.

### `surface_failed` (SPEC SURFACES2_11c Lane 3 item 6, 2026-09-14)

| type | writer | readers |
|------|--------|---------|
| `surface_failed` | `surface_drivers.log_surface_failed` -> `receipts.log_receipt` — the ONLY writer. Registered on the three tasks that HAVE a failure path — `past-meetings` (the End of Day fire), `morning-brief`, and `friday-wrap` (added 2026-09-15, REVIEW_NIGHT11C H-4: the wrap had no failure vocabulary at all, so a dead wrap left a receipt-less silence the watchdog reads as a job that never fired) — and on `end-of-day`, the day-close's COUNTING bucket: `receipts.count_runs` buckets a receipt by the task its `data.surface` names, so that row governs every day-close receipt whichever id it was written under. Four rows in all; `tests/run_eod2_test.py [5]` pins each one. `data: {surface, failure_class, status: "surface_failed", fired_via, surfaced: 0}` plus the receipt layer's own fields. `surface` is the fire that could not render (`end-of-day` / `morning-brief` / `friday-wrap`); `failure_class` is the exception's CLASS NAME and never its message, which routinely carries a path, an id or a payload and is read back by surfaces that render. | `receipts.iter_receipts` / `receipts.receipt_task_id` (the type resolves to its task exactly as `pack_run` does), `receipts.last_receipt_times` — the watchdog's freshness signal, which is why a failed fire still counts as a fire — `receipts.count_runs`, and through those `maintenance_dispatcher` due-ness, `task_watchdog`, the operator report and system-health. |

A fire that could not render has a TYPE of its own rather than a status word on
a `pack_run`. The status spelling every receipt already on disk carries
(`pack_run` + `data.status: "surface_failed"`) keeps reading for one release —
both spellings are pinned in `tests/run_eod2_test.py [5]` — so no reader has to
change on the day the writer does.

The freshness readers deliberately treat it as a run: a failed fire IS a fire,
and a type that disappeared from `last_receipt_times` would make the job look
never-run and re-fire it on the spot. What the type buys is the other half — a
reader counting SUCCESSFUL runs no longer has to know one status word to tell
the two apart.

## Read-side timestamp contract

Writers emit `ts` only (auto-stamped inside the writer lock). History is
additive-only forever — the 156 `timestamp` and 17 `date` spellings already
in live substrates are never rewritten. Every reader that orders or filters
events by time goes through `shared/scripts/event_time.py`
(`event_time` / `event_dt`), which resolves `ts` → `timestamp` → `date` in
priority order.

## Decision-review lane (WALKFIX1 FR-2, 2026-08-10) — ⚠ M-STRIKEABLE

- `decision_supersede_proposed` — **writer:**
  `decision_match.build_decision_supersede_proposal_event`, appended by the
  past-meetings Phase 4.6.b decision-CRU pass in place of the
  `decision_superseded` it used to auto-write. `data: {decision_id,
  proposed_action, evidence, status, score, title}`. `proposed_action` is
  always `decision_superseded`; `status` is always `proposed`.
  **Named consumer:** `render_decision_log._categorize_decisions` →
  `proposals_map`, which `_format_decision_line` renders as a
  `[SUPERSEDE PROPOSED]` note ON THE DECISION'S OWN LINE — the person who owns
  the decision adjudicates it where the decision lives, rather than the fire
  closing it for them.

  **This event NEVER changes a decision's status.** That is the whole point:
  one 2026-08-10 fire read two transcripts and auto-wrote nineteen
  `decision_superseded` events, four of four sampled being plainly wrong (a
  client onboarding call recorded as reversing an unrelated internal meeting
  time, an office-lease decision, another person's login preference and
  another client's video platform). The matcher scores a whole transcript
  against a short title with an overlap coefficient and ANDs it with a
  whole-transcript reversal boolean, with no locality requirement — a signal
  strong enough to propose on and far too weak to write closures on. The full
  argument and the complete strike set live at `RECOMMEND_ONLY_SUPERSEDES` in
  `shared/scripts/decision_match.py`.

  **A proposal rests on one transcript line (SUPERSEDE-TOPICAL1, cr1#1280).**
  `data.evidence_line` is that line, in the transcript's own words, and
  `data.evidence_line_no` its 1-based number. The line carries a reversal
  phrase and shares the decision title's own words
  (`decision_match.locate_reversal_line`). A reversal match with no such line
  is no proposal, so a call that only uses ordinary turns of phrase about
  other things writes none. Rows written before this field existed lack it.

### Decision-supersede target shapes (SUPERSEQ1, walk finding F-11, 2026-08-29)

A decision is retired as superseded through TWO write shapes, and every
accepted spelling of both is honored by every reader:

- **The overlay shape** — a `decision_superseded` event naming its target by
  `data.decision_id`, by a data-scope seq spelling (`original_decision_seq` /
  `supersedes_seq` / `decision_event_seq`), or by the schema's TOP-LEVEL
  `supersedes_seq` field ("if this event corrects or overrides an earlier
  event, its seq number").
- **The restamp shape** — a NEW `decision` event carrying `supersedes_seq`
  (top level per the schema, or the data-scope drift twin) linking the ruling
  it replaces. This is decision-revisit's documented write contract
  ("`supersedes_seq` field links the two"); the new ruling stays active and
  the old one folds to superseded. A decision naming its own seq folds
  nothing.

**One vocabulary home:** the chains live in `shared/scripts/event_types.py`
(`DECISION_SUPERSEDE_ID_CHAIN` / `DECISION_SUPERSEDE_SEQ_CHAIN` /
`DECISION_RESTAMP_SEQ_CHAIN`), walked by `decision_supersede_targets`. Both
readers — `render_decision_log._categorize_decisions` (the status fold) and
`decision_match.load_open_decisions` (the matcher's open list) — bind to that
one implementation; never re-derive these fields in a reader. This is the
THIRD instance of writer/reader field drift (BUG-8330 item 3, the 2026-08-13
decision-log drift): a ruling superseded ONLY via the top-level field
rendered TWICE — old and new both active — and stayed "open" to the matcher.
The SUPERSEQ1 guard suite (`tests/run_superseq1_supersede_shapes_test.py`
§1) asserts chain coverage against the schema and drives BOTH readers
through every limb; extend the chains there, and the sweep exercises the new
limb automatically.

### Decision closure and status shapes (DECSHAPES1, 2026-09-02)

SUPERSEQ1 fixed the supersede TARGET shapes and listed two status shapes it
did not fix. Both are closed here, in the same vocabulary home.

**A decision closes three ways, and every reader honors all three:**

1. **An overlay closer names it** — `decision_superseded` (replaced by a later
   ruling) or `decision_resolved` (carried out). Both read the SAME accepted
   target vocabulary — the id chain plus every seq spelling, both scopes —
   because both are decision overlay events, the gate checks both the same way
   (a target is named and exists; cr1#1011), and the schema's top-level `supersedes_seq` is accepted on both. Chains:
   `DECISION_RESOLVE_ID_CHAIN` / `DECISION_RESOLVE_SEQ_CHAIN`, walked by
   `decision_resolve_targets`.
2. **A restamp retires it** — the SUPERSEQ1 shape above.
3. **Its OWN record says so** — a `decision` event whose `data.status` (or
   `data.state`, or either at top level) reads `superseded` or `resolved`,
   case- and whitespace-insensitive. Chain:
   `DECISION_SELF_STATUS_CHAIN`, read by `decision_self_status`; the closing
   values live in `DECISION_CLOSING_SELF_STATUSES`.

**The self-status is a SIGNAL, never a verdict.** It is stamped at CREATE time
and nothing in the vocabulary rewrites an appended event, so a reader that
honors it unconditionally makes it TERMINAL — re-opening, in a shape no repair
event can even point at, the defect WALKFIX1 FR-3 closed for supersede. So it
folds **dated at the decision's own event time**, into the same
latest-signal-wins ordering as every other closer: a LATER `decision_reaffirmed`
out-ranks it and restores the ruling; an EARLIER one does not.

**Latest signal wins, across kinds.** Supersede, resolve, and self-status are
ordered together against the newest reaffirm, and the newest closing signal's
KIND names the status — not a fixed precedence, which would let a stale signal
out-rank a fresh one purely by type. An exact tie resolves to `superseded`:
only that reading answers "so what governs now?" by pointing at the
replacement.

**Status taxonomy is FIVE buckets**, not four: `active` / `reaffirmed` /
`snoozed` / `resolved` / `superseded`. Before DECSHAPES1 there was no
`resolved` bucket at all, so a decision the ledger said was carried out
rendered under **Active** — 202 of the operator's 963 decisions on the day
this shipped.

**Standing asymmetry, deliberately unchanged:** `decision_match` has no
reaffirm-restore on any path, so a closed-then-reaffirmed ruling is open in
the renderer and closed for the matcher. Pre-existing (SUPERSEQ1 flagged it),
pinned by the DECSHAPES1 suite §4 so a later build changes it knowingly.

Guard: `tests/run_decshapes1_test.py` §1 pins the chains, pins
`decision_match`'s own status alias table equal to the shared chain, asserts
both readers are bound by object identity, and drives every limb through
both; §4 drives both readers over one fixture and compares closed sets.
Mutation pins D7/D8/D9 in
`tests/run_decision_log_field_drift_mutation_test.py` — D8 specifically makes
the NAIVE terminal fold go red.

## Style lane (SPEC STYLE1, 2026-08-25; STYLEROUTE1, 2026-08-26)

- `style_changed` — **writers:** `workspace-manager` (the "tune how [name]
  talks" / "tune my style" / "recalibrate my style" verbs AND any in-passing
  style correction with no tune verb — "never open with X", "stop saying Y" —
  ALWAYS after an explicit user confirm), `command-room-onboarding` (exactly
  once, the D7 provisional initial set — the ONLY unconfirmed write this lane
  permits), and, until cr1#1098 deleted it, `migrate_style_claude_md.py` (history: the STYLEROUTE1
  one-shot, supervised — `--apply` only, never scheduled — that migrates a
  freelanced CLAUDE.md style rule into this store; origin `asked`, same as
  workspace-manager's tune path). Events are BUILT by
  `chat_persona.build_style_changed_event` and appended via
  `event_gate.append_event`; nothing hand-shapes the payload.
  `data: {layer: chat_persona|output_profile, origin: inferred_provisional|
  inferred_confirmed|asked|recalibrated, changes: [{knob, from, to}],
  evidence?}`. One event per confirmed batch per layer.
  **Named consumers:** the "show my style" card (per-knob provenance column is
  read straight off this lane), `usage-report` (style adoption), `cleanup`
  (weekly config lint cross-check).

  **Hard rules (D4/D5/D7):** no automated path may write this lane — there is
  NO drift watch, and inference (`style_inference.py`) is read-only by
  construction. Outside onboarding's single provisional set, a write without
  a user confirm is a bug, not a style choice. The lane records TONE/SHAPE
  changes only; nothing in it may alter contract-guaranteed output machinery
  (EXEC1 header, ASK block, leak scan, receipts, canonical actions).

## Routing corrections (SPEC ROUTEMISS1, 2026-09-02)

The catch-all promised for five months that a routing correction would be
appended to a `_hq/ROUTER_MISSES.md` log "reviewed weekly" — a prose contract
with no trigger, no writer and no reviewer; the file never existed on any
workspace. ROUTEMISS1 replaces the prose file with ONE typed event and ONE
rendered view. The correction verb is a chat verb (no hook): the verb
handler re-dispatches the CEO's real request in the same turn and logs the
miss as a side effect.

| Type | Writer | Named consumers |
|---|---|---|
| `router_miss` | `router_miss.log_router_miss` ONLY (builds the row through `router_miss.build_router_miss_event`, appends via `event_gate.append_event`) — fired by workspace-manager's "Routing corrections" handler when the CEO's correction remainder re-dispatched to a DIFFERENT skill than the one that just ran. Never after a draft (a voice correction — "no, I meant 'regards'"), never after a disambiguation question ("no, I meant the other Acme"), never with an empty `meant` (the handler asks instead). `data: {said, meant, resolved_to, routed_to, source: "user", session_ref}`. **`routed_to` is null unless the previous turn was a scheduled fire** — `router_miss.previous_turn_skill` returns the newest event's task id iff that event is a `pack_run`, else None; there is no session-local state and the field is never inferred from the phrase (DD-2). | `shared/scripts/render_router_misses.py` — the OWNER-facing `_hq/views/ROUTER_MISSES.md` view (reads through `events_io.load_events_owner_scoped`; regenerated changed-only by cleanup Phase 3.5d4 as the weekly backstop) and its `monday_note_line` — cleanup's Monday-note leg: ≥3 corrections resolving to the same skill in 28 days → one plain-English sentence naming the skill and the phrases; below that, silence. `tests/run_no_jargon_in_rendered_views_test.py` renders and scans the view. |

Hard rules:

- **The payload is the CEO's own words.** `said` / `meant` may carry any name.
  Only owner-facing surfaces read this type; no org, board, client or external
  composer may — and a `router_miss` payload NEVER becomes a
  `tests/triggers.yaml` row without a human rewriting it into placeholder
  vocabulary. `tests/gen_negative_rows.py` reads FENCES from skill
  descriptions, never events.
- **No auto-tuning.** Nothing edits a skill description from this data — the
  view and the Monday line are pointers for a reviewed change (SKILLMERGE1's
  fold ledger is the downstream), never a writer.
- **Never narrated by name.** The acknowledgement clause in the verb handler
  and the Monday-note line say "redirect" / "correction" in plain English; the
  event type is not customer vocabulary.
- **Not the fossil `correction`.** The pre-registry fossil list carries an
  unrelated `correction` type; it stays a fossil. This is a new, consumed type.

## Quiet lane (SPEC QUIET1 — correct when ignored, 2026-09-05)

A seat that reads a five-line brief and does nothing else stays correct:
the preset ladder, the silence step-down and the weekly question budget
live in `shared/scripts/quiet.py`. Two typed rows carry their receipts.

| Type | Writer | Named consumers |
|---|---|---|
| `interaction_posture` | `quiet.write_posture_event` ONLY. Written by the `binding-gauge` job's interaction leg (`binding_gauge.run_gauge_refresh_job` → `quiet.gauge_leg`) on a CHANGE run when the effective preset MOVES: `data.action: "step_down"` (fourteen silent days — `from_preset` → `to_preset`, one level, never up) or `"restore"` (the person answered; back to `configured_preset`). Also `"restore"` with `by_user: true` + `triggered_by` from `quiet.restore_effective` — the person said `ask me more` on a stepped seat and the effective preset returned to the stored one on the spot (REVIEW_QUIET1 F-1); this by-user row IS an answer for the silence clock. And by `quiet.step_down_narration` with `data.action: "narrated"` + `data.narrates_seq` the ONE time the morning brief hands out the step-down line. And by `quiet.stamp_onboarding_preset` with `data.action: "onboarding_kept"` (CUT-D R2, 2026-09-06) — the onboarding Q5 stamp found a posture already stored (an `engaged` seat re-running onboarding, or the update bridge's `light` landing first) and left it alone: ONE row per seat, `from_preset == to_preset == configured_preset` (a receipt of a skip, not a move), `triggered_by: "onboarding Q5: <answer>"` + `answer` so the setup answer is never lost; not an answer for the silence clock, not a step. `data: {action, from_preset, to_preset, configured_preset, days_silent, narrates_seq?, triggered_by?, answer?}`. | `quiet.step_down_narration` (the once-only marker: a step_down whose seq is already named by a `narrated` row is never narrated again; a restore resets), `quiet.effective_preset` (the verdict itself rides the gauge artifact's `interaction` block — this row is its receipt), the QUIET1 replay report. |
| `question_budget_spent` | `quiet.submit_questions` ONLY — one row per submission that asked or deferred anything (drop-empty), from the four askers `meeting_card` (`attribution_doors.card_questions`), `overdue_ask` (`end_of_day.apply_overdue_ask` with a workspace root), `age_out_offer` (`commitment_backlog_sweep.run_age_out_job`'s offer line), and `eod_confirm` (FOLD1A, 2026-09-07 — `eod_question_budget.eod_confirm_candidates`, End of Day's ≤2 needs-review questions, RENDERED and answerable since fix round 2 — R-N10-3). `data: {asker, preset, limit, used_before, n_submitted, n_asked, n_deferred, asked_ids, deferred_ids}`. A POLICY1 chip is NOT a question and never appears here (`quiet.NOT_QUESTIONS`, refused by name). | `quiet.question_budget` (`used` = distinct (asker, id) pairs in the rolling week), `quiet.wrap_sections` ("still waiting"), `quiet.return_summary` ("N need you"), `value_receipt._window_metrics` via `quiet.receipt_counters` ("asked you M questions"). |
| `sync_conflicts_run` | `sync_conflict_copies.run` ONLY (cr1#724, cr1#385), run by every scheduled Maintenance fire on its way in (`maintenance_dispatcher._sync_conflict_sweep`, beside the fire-start marker; no registry row) and by the hand-run `python3 shared/scripts/sync_conflict_copies.py --workspace <ws> --apply`. One row per run that FOUND a sync conflict copy of the book beside a live file (`events-<Computer>.jsonl`, `entities (1).json`, a Dropbox `conflicted copy`, a Syncthing `.sync-conflict-`); a quiet sweep writes nothing. cr1#1376: also one row per run that found a stray `events.jsonl` at the TOP of the workspace (beside `_hq/`), which it moves with its `events.jsonl.*` sidecars into `_archive/cleanup-<date>/stray-root-log/` (never deleted, never merged; never moved when `_hq/data` holds no log, then only reported). `data: {n_found, n_recovered, n_review, n_text_lines, line, held, refused, archived}` plus `stray_root: {n_rows, moved, left, held, locks, real_log}` (names only) when a stray was found, plus the receipt layer's own fields. `n_recovered` entries were appended through the one append path with fresh numbers, their original time and `data.recovered_from: {copy, seq}`; `held` names a copy that holds everything the live log holds and more (cr1#385's overwrite case: nothing merged, the owner decides); `line` is the one sentence the brief says. | `receipts.receipt_task_id` (its registered receipt type), `substrate_health.substrate_alarm_lines` (names a copy still waiting or held), the morning brief (reads `line`) |
| `computer_log_owner_set` | `computer_logs.set_owner` ONLY (cr1#1061 slice 3), run by the owner by hand: `python3 shared/scripts/computer_logs.py --workspace <ws> --own-live-log` on the computer that should own the activity log. One row per switch. `data: {owner, previous}`: the mark now pinned in `_hq/data/computers/owner.json`, and the mark that owned the log before. | `computer_logs.health` (reads the pin file, not this row); the history of who owns the log |
| `computer_logs_folded` | `computer_logs.undo` ONLY (cr1#1061 slice 3), run by hand: `python3 shared/scripts/computer_logs.py --workspace <ws> --undo`. One row per undo run that folded at least one entry (a run that folded nothing writes nothing). `data: {folded: {<mark>: n_folded}, waiting: [<mark>], held: [<mark>]}`. Each folded entry was appended through the one append path with a fresh number, its original time and `data.recovered_from: {computer, seq, computer_count}` (`recovered_by: computer-logs-undo`). A computer is `waiting` until it has acknowledged the off switch and its log has been quiet ten minutes; `held` when an entry elsewhere points at a number only its log holds (nothing of it folded). | `computer_logs.health` (the "still has N entries to fold back" line reads the folders, not this row); the history of the undo |
| `question_expiry_run` | `question_ttl.run_question_expiry` ONLY — one row per expiry RUN that settled anything (drop-empty). `data: {batch_id, n_expired, n_tracked, n_held_important, by_class, lifetimes}` plus the ATTRIB2 actor stamp (`actor_id` = the engine's own rail name, `actor_kind: machine` — an expiry is never the customer's gesture). The `batch_id` is the ONE `qex_` batch the whole run wrote under, so a bare `undo` reverses the run. | `question_ttl.decided_for_you_lines` (the Friday wrap's "Decided for you" block, via `quiet.wrap_sections`), `brain_undo.recent_auto_batches` (the batch listing), and — since TTL1 fix round 3 — `receipts.receipt_task_id` (it is the `question-expiry` JOB's registered receipt type, one writer, so the maintenance dispatcher's due rule and the watchdog's job-freshness check both read it; written only on a run that settled something, so a quiet day leaves the job due) |
| `flow_measure` | `flow_measure.write_measure_rows` ONLY, called by `flow_measure.run_measure_job` — the `daily-measure` job inside the `maintenance` task (MEASURE1, SPEC_FLOW1 Lane D). ONE row per workspace per COMPLETE workspace-local day; a day that already carries a row is never measured again, so FOLD1-A's three-to-four fires a day write nothing after the first (no superseding row exists or is needed — a closed day's input does not change on the clock). `data: {measure_date, in, in_open, in_held, in_reopened, out, out_by_route: {fact, own_word, silence, tap, lapse}, out_other, open, pages, plate_source, plate_as_of, plate_backfilled, plate_note, routes_without_marker}`. `in` is `in_open + in_held + in_reopened` — a REOPEN is a row arriving back on the plate and is counted in, never netted off an `out` written in an earlier window (fix round 1, reviewer F-4). `open`/`pages` are COPIED from `plate_view`'s one projection (`plate_leg`) and never computed here; `pages` is null on a tree whose `plate_view` states no page number, and a null is left out of every sentence rather than printed as zero. A BACKFILLED day carries NO plate reading at all — `open`/`pages`/`plate_as_of` null, `plate_backfilled` true and `plate_note` "not measured" — because the plate is a snapshot of now and cannot be reconstructed for a past midnight (fix round 1, reviewer F-5); the one day the reading belongs to carries it with the reading's real time in `plate_as_of`. A route whose marker does not exist yet in the tree counts 0 and is named in `routes_without_marker`, so a zero is never mistaken for a fact. | `flow_measure.measured_days` (the job's own memory — which days are done), `flow_measure.wrap_line` (the weekly wrap's one line), `flow_measure.operator_block` (the operator report's flow block), and the MEASURE1 replay. |
| `eod_question_answered` | `eod_question_budget.apply_eod_answers` ONLY — ONE row per evening's answer to the day-close's ≤2 pre-picked confirms (FOLD1A fix round 2, REVIEW_FOLD1A R-2). NARRATION, never a change: it carries the `brain_batch_id` the two real writes were stamped with and deliberately NO `brain_change_class`, so `brain_undo._changes_for_brain_batch` does not count it as a phantom extra change in its own batch. The writes themselves are the queue's (`needs_review_queue.confirm_items` / `drop_items`), stamped `commitment_confirm` / `commitment_close`, which is why this surface registers no reverser of its own. `data: {brain_batch_id, n_confirmed, n_dropped, n_skipped, n_held, answered_by, undo, source_ref?}`. A `skip` writes nothing but is counted here. | `brain_undo` (via the batch id on the queue's own events), and any reader counting what the evening's questions actually settled. |
| `coaching_answer` | `eod_question_budget.apply_coach_answer` ONLY — ONE row per self-scored answer to the day-close's coaching question, on a named or coached seat (SPEC SURFACES2_11c Lane 3 item 3). The seat's own reading of their own behaviour: `data: {behaviour, score, for_date, brain_batch_id, answered_by, undo, source_ref?}`, score a whole number one to ten. NO `brain_change_class` and NO reverser, by ruling R-5's default: nothing changed, so there is nothing to put back, and the `undo` field says exactly that in words rather than promising a reversal no code performs. Registering a reverser is two lines in `brain_undo.py`, which no lane owned on this train. | `eod_question_budget.coach_answered_on` — the evening does not ask a question the seat already answered today, and a re-fire spends no second question out of the week to find that out. |

Hard rules:

- **Never a question class.** The budget ranks and cuts questions the product
  already asks (M ruling 2026-09-03: no new question classes). Nothing may
  submit a candidate that is not already one of the (now four, FOLD1A-cited)
  askers' own rows.
- **Never a step up on its own.** `interaction_posture` with `action:
  step_down` is written only from a configured posture to the one below it;
  `restore` only back to the configured one. `ask me more` / `ask me less`
  and the manifest stamp change the STORED key through
  `skill_config_writer.save_skill_config` (batch-stamped, class
  `commitment_preset`, reverser registered) — they never write this row.
- **The closing-on-evidence switch (CUT-A, M ruling R-A 2026-09-06).** The
  same store carries a second key, `auto_close_from_transcript` (default
  OFF, read by identity — anything but the literal `true` is off). Written
  ONLY by `commitment_policy_pass.set_transcript_closes` (`turn on / off
  closing on evidence`) as a `skill_reconfigured` / `skill_first_run_configured`
  row stamped `brain_batch_id: qtc_…` + `brain_change_class:
  commitment_transcript_closes` + `prev_config` — the `commitment_preset`
  reverser puts the previous config back exactly. Readers:
  `commitment_policy.transcript_closes_enabled` (the one reader) through
  `commitment_policy_pass._closes_enabled`, consulted by
  `apply_transcript_results`, `resolve_stale_chips`,
  `calendar_close.run_calendar_close_job` and `change_feed.changes_since`.
  A preset stamp carries this key over untouched.
- **Narrated once.** The brief prints the step-down line the first time
  `quiet.step_down_narration` hands it out; the `narrated` marker is written
  in the same call, so a re-run says nothing.

## Account instructions lane (FILECARD1, cr1#611, 2026-11-03)

The block a client pastes into the account-level Claude instructions is
generated per seat by `shared/scripts/claude_instructions.py`, saved at
`_hq/Claude_Instructions.txt` through the write door, and shown once by the
update bridge (Phase 5.5) and by onboarding (6a3), then again on "show my
Claude instructions". One row records each showing with the block's hash.

| Type | Writer (phase) | Named consumers |
|---|---|---|
| `claude_instructions_shown` | command-room-update-bridge Phase 5.5 and its show door; command-room-onboarding 6a3 (through `plan append_jsonl`; `claude_instructions.shown_row` is the shape) | `claude_instructions.shown_status` (the bridge's print-once gate: a second update with the same hash prints nothing); usage-report |

## Bug lane (cr1#852, 2026-11-06; split from #117)

A logged bug is a `bug_reported` row (written by report-bug when it drafts
a report) or a `bug_received` row (written by the maintainer's own tooling
into a seat's ledger). Nothing closed one until this lane: every logged bug
stayed open forever. `bug_log.open_bugs` is the one reader; a bug with a
`bug_resolved` row pointing at its seq is closed. `bug_self_fixed` (report-bug
Step 4a) was never linked to a seq and closes nothing by itself.

| Type | Writer | Named consumers |
|---|---|---|
| `bug_resolved` | `bug_log.resolve_bug` (report-bug, on `mark bug <number> resolved`, through the write door; ONE row, `data.bug_seq` = the bug row's seq, optional `data.note`; an unknown number or an already-resolved bug writes nothing) | `bug_log.open_bugs` (`bug_log.resolve_bug`'s own check, and system-health's self-report line through `bug_log:open_bug_count`) |

## Rules lane (cr1#1016, train 7, 2026-11-11)

Every learned and standing rule lives in one folder in one shape
(`_hq/rules/rules.json`, rebuilt by `rules_store.rebuild`). A rule the owner
states, once the chat has confirmed it with its scope, is a `rule_stated` row;
a later row with the same `rule_id` amends it and `rule_retired` retires it. A
correction recorded against what it corrects (a wording, a term, a figure, a
rule or a way of working) is a `rule_corrected` row; one naming a `rule_id` is
attached to that rule's record and counted as a repeat when it came after the
rule. Learned rules stay the learning job's (`voice_block_updated`) and are
read in place. Every skill reads the rules through `context_loader.load_context`
only.

| Type | Writer | Named consumers |
|---|---|---|
| `rule_stated` | `rules_store.state_rule` (through the write door, after the chat confirmed the rule once with its scope; `data`: `rule_id`, `rule`, `why`, `applies_to`, `tier`, `origin`, `said`, optional `moved_from`) | `rules_store.rules` (the fold `context_loader.load_context` and `rules_store.rebuild` read) |
| `rule_retired` | `rules_store.retire_rule` (`data`: `rule_id`, `reason`) | `rules_store.rules` |
| `rule_corrected` | `rules_store.record_correction` (`data`: `kind`, `said`, `skill`, `target`, optional `rule_id`) | `rules_store.rules` (attached to the rule's record; `n_repeat`), `rules_store.repeat_corrections` |

## Craft scope lane (SPEC CRAFT1 step 1, cr1#396, 2026-11-11)

A craft file is filed under a scope: the kind of work it describes. The fixed
starting list (the core of eight since cr1#1391: review, decide, write, run a
meeting, win business, follow up, prioritize, delegate; sell became win
business) lives in code; the
owner extends it, and each extension is a row here, because the log is the
record and the list is rebuilt from it (owner ruling A1; spec AC10, no new
store). No file holds the list.

| Type | Writer | Named consumers |
|---|---|---|
| `craft_scope_added` | `craft_contract.add_scope` ONLY, on the owner's word (`user_confirmed=True` is required; nothing adds a scope on its own), through `event_gate.append_event`. `data: {slug, label, user_confirmed: true, readers, triggers, parent, rule_evidence, brain_batch_id, brain_change_class: "craft_scope"}` (cr1#1391: refused with no declared reader or no cited rule; a row written before the declaration existed has no `readers`, `triggers`, `parent` or `rule_evidence`); an already-known scope writes nothing | `craft_contract.known_scopes` (folds added and removed rows in order; read by `validate_craft`, `craft_path` and `render_craft_view`), `brain_undo` (the `craft_scope` reverser and the bare-`undo` batch listing) |
| `craft_scope_moved` | `craft_capture.move_renamed_scope_files` ONLY, on the owner's word, through `event_gate.append_event`, after the files moved. `data: {moves: [{from, to, kept_at, sha_new, old_removed}], user_confirmed: true, brain_batch_id, brain_change_class: "craft_scope_move"}` (cr1#1391) | `craft_capture.reverse_scope_move` (the move it takes back), `brain_undo` (the `craft_scope_move` reverser and the bare-`undo` batch listing) |
| `craft_scope_move_reversed` | `craft_capture.reverse_scope_move` ONLY, called by `brain_undo`'s `craft_scope_move` reverser. Additive: `data: {reversal_of: <seq of the move row>, undone_by, restored, skipped}`; the move row stays in history | `craft_capture.reverse_scope_move` (a move already reversed is not reversed twice) |
| `craft_scope_removed` | `craft_contract.reverse_scope_added` ONLY, called by `brain_undo`'s `craft_scope` reverser. Additive: `data: {slug, reversal_of: <seq of the added row>, undone_by}`; the added row stays in history | `craft_contract.known_scopes` (a removal takes the slug off the list) |

## Craft capture lane (SPEC CRAFT1 step 3, cr1#398, 2026-11-11)

`capture how [name] does [scope]` gathers what the workspace holds about a
person, a business or the owner, previews the rules the model extracted for
the owner to confirm, edit or dismiss, tests the confirmed rules on one
held-out artifact, and writes the craft file. The file is the record of the
method; this row is the record that a capture happened.

| Type | Writer | Named consumers |
|---|---|---|
| `craft_captured` | `craft_capture.write_craft` ONLY, through the write door (`run_writer craft_capture:write_craft`), after the owner confirmed at least one rule and the file landed; ONE row per write, through `event_gate.append_event`. `data: {subject_id, scope, path, action: create\|amend, status, rule_count, rules_added, rules_amended, steps_added, dismissed, tested, verdict, held_out, sources: [{kind, count, first, last}], evidence_refs, capture?}` (`capture`: the confirm page's id when the save came from the page, cr1#1649; a second save of the same id is refused); nothing is appended when nothing was written | `craft_capture.last_capture` (the gather step's "last captured" date for an existing file, read by `craft_capture.gather_sources`) |

## Craft files adjust over time (SPEC CRAFT1 step 6, cr1#401, 2026-11-12)

New material that contradicts a confirmed craft rule becomes an amend
proposal on the Hub's Review tab; the file is unchanged until the owner
answers. These rows are the record of the contradictions, the answers and
the corrections the learning job attaches to a rule.

| Type | Writer | Named consumers |
|---|---|---|
| `craft_rule_contradicted` | `craft_adjust.propose_amend` ONLY, through `event_gate.append_event`, when new material contradicts a confirmed rule, carries an evidence pointer and passes the craft privacy refusal. `data: {craft_path, rule, subject_id, scope, old_text, new_text, evidence: [{ref, date}], date, question}` | `craft_adjust.rule_state` (the count since the owner last answered, the confidence it brings the rule to, superseded pending the owner at three, the open question) |
| `craft_amended` | `craft_adjust.answer_amend` ONLY, after the owner answered an amend proposal on the Review tab and the file landed. `data: {craft_path, rule, outcome: applied\|kept, proposal_id, contradictions, old_text, new_text, confidence, date, resolved_by}` | `craft_adjust.rule_state` (resets the rule's contradiction count) |
| `craft_evidence_attached` | `craft_adjust.run_craft_leg` ONLY, the `learning` job's craft leg, once per correction and rule. `data: {craft_path, rule, correction, draft_ref, skill, correction_type, corrected_at, reading: "unsettled", batch_id, date}` | `craft_adjust.review_list` (the Review tab's craft list), `craft_adjust.run_craft_leg` (never attaches one twice) |

## Missed-something lane (cr1#1017, train 8 behaviour 6, 2026-11-13)

The Hub's top bar carries one Ask on every tab, pressed as "Something is
wrong" (cr1#1591; it was "Something wrong?", cr1#1288, and before that
"Missed something?"). Its press saves no choice: it opens a chat with the
owner's words, and report-bug's Step 0 (cr1#1315) looks for a missing item
there, answers where it was found and why it was missed, and files it as a
to-do and records the miss here only on the owner's yes, through the same
writer. A "Missed something?" press saved before the change is still answered
by the apply run. The record is the lesson (what was missed and why) and what
the week's wrap counts; the Done tab's "problems reported" counts every press
on the page itself.

| Type | Writer | Named consumers |
|---|---|---|
| `hub_meeting_saved` | `hub_meeting.apply_one` ONLY, through `cockpit_helpers.apply_hub_choices` (the Hub's `meeting` choice, cr1#1632 slice 1: a meeting's live prep page saved with "Meeting done, save this", or that save taken back). A save is written after its records' own writers landed: each picked decision as a `decision` row in decision-log's shape (`meeting_capture.build_decision_event`, source `decision-log`), each answer as one fact on the person the meeting is with (`people_writer.record_person_fact`, source `user:hub_meeting:<press>`); covered points and what is left are kept on this row. `data: {hub_choice, meeting_id, title?, start?, person_ids?, decisions?, fact_seqs?, fact_person?, answers?, asked?, covered?, carried?, line?, undoes_choice?, failed?}`. The undo retracts each fact through `brain_undo.REVERSERS["entity_fact_structured"]` and appends its own row with `undoes_choice`, so nothing it carried carries any more; cr1#1694: an undo that could not retract every fact marks its row `failed: true` (a row written before the marker is known by its line, "The save for <title> could not be taken back in full;"), and then the save still stands, still carries, keeps `prep_saved` with `undo_failed` (that row's line) and answers a fresh save `already`, until a retry from the page retracts what is left (it skips facts already retracted) or every one of its `fact_seqs` has an `entity_fact_retracted` row (an undo in a chat); the decisions it recorded stay (a decision has no reverser, and a `decision_superseded` with nothing in its place is forbidden), and its line says so. An off-limits person is never named on it | `hub_meeting.saved_for` (feed/today's `prep_saved`), `hub_meeting.carried_points` (the next brief's "Carried From Last Time", through call-prep) |
| `hub_meeting_wrapped` | `hub_meeting.apply_one` ONLY, through `cockpit_helpers.apply_hub_choices` (the Hub's `meeting` choice, `wrap` or `unwrap`, cr1#1632 slice 3: a past meeting's wrap-up page). A wrap is written after each change's own writer landed: a promise of the owner's placed Today or This week through `due_set.set_due`, one marked Not mine through `commitment_state.disown_commitment`, a promise of theirs ticked to track through `needs_review_queue.confirm_items` (only when it still waited for a yes). `data: {hub_choice, meeting_id, title?, start?, person_ids?, wrote?, wrong?, follow?, carried?, line?, undoes_choice?}`: `wrong` lists the decisions the owner said were not right, a correction only (the decision row stands, a decision gives way only to a newer one); `follow` is sent, drafts or none. Put it back (`unwrap`) takes each change back through its writer's own undo (`due_set.undo_set_due`, `commitment_state.undo_disown`, `commitment_state.restore_review_flags`) and appends its own row with `undoes_choice` | `hub_meeting.wrapped_for` (feed/today's past rows, `wrap.wrapped` and `wrap.state`; by the occurrence's `start` when both name one, cr1#1668) |
| `hub_meeting_applied` | `hub_meeting.apply_one` ONLY (verb `meetapply`), through `cockpit_helpers.apply_hub_choices` (cr1#1787 part D, ruling 125g: a processed meeting's Apply, only what the owner changed). The row is checked against the gate before anything changes; then each change goes through its own writer: an Ignore closes a heard commitment through `commitment_state.close_commitment` (resolution `dropped`, with a reason; nothing deleted), a star tracks it through `needs_review_queue.confirm_items` when it still waited for a yes, then adds it through `hub_focus.add`. `data: {hub_choice, meeting_id, ref, title?, wrote?, wrong?, not_done?, line?}`: `ref` is the write-up's, checked against a `meeting_processed` row; `wrong` lists decisions marked not right (a correction only, the decision row stands; never recorded twice for one write-up); `not_done` names each choice that could not be made (`{id, act}`), said in the line. Never sends anything; no undo | `hub_meeting.apply_one` (the same press id answers from its row), `hub_meeting._wrong_said` |
| `followup_draft` | `followup_draft.record_draft` ONLY (cr1#1745), called by Maintenance's meeting-capture step after a meeting it processed: the follow-up email the step drafted in the owner's voice through email-writer's rules (the follow-up-ritual path), kept for the owner's one press on the Hub's wrap-up page. No mail connector is called and nothing is sent or put in the mailbox: the page's "Put in my drafts" or "Send" does that, recorded at Apply through `record_page_sends` (which writes the `followup_pack_drafted` row marking the meeting followed up; from cr1#1787 a press naming its draft carries `draft_id`, and marks only that draft). One row per meeting ref and chosen email (cr1#1787: `email_id` names one of the owner's chosen emails in `_hq/data/hub-meetplan.json`, `""` for the automatic run's own draft). Who attended is read from the book, never from the caller: the ref must name a processed meeting (its `meeting_processed` receipt) whose own `meeting` row says who was on it and which calendar it is on (`data.calendar`, stamped by `meeting_capture.build_meeting_event` where the meeting is captured). Refused, writing nothing, for a ref with no processed meeting or no `meeting` row, a meeting whose row does not say `business` (personal, or no calendar on the row: older meetings get none), a solo block (by the row, or by the caller, who can only add a refusal), a meeting a skip rule matches, anyone on the meeting off limits or with a personal tie (even when left off the recipients), a recipient who was not on the meeting (cr1#1787: lifted only for a person the owner's plan puts on that same email; a recipient the plan took off, a recipient off limits whatever the plan says, an email not in the plan, a recipient the plan did not put on that email, and the automatic draft to anyone on a chosen email are refused too; an unreadable plan writes nothing), a draft with nobody else on it, a subject, body or title that names someone hidden (any way their record is written, or their address), or a wall that cannot be read. `person_ids` the recipients. `data: {meeting_id, ref, start, title, to_person_ids, subject, body, recurring, meeting_key?, email_id?, kind?, voice?, voice_block_sha256?}` (cr1#1787: `meeting_key` the calendar key, `kind` the kind of email, `voice` `main` or `learned` (with the learned block's hash) or `""`; review 2 of #1814: `planned` whether it was written under the owner's plan, `instruction_sha256` the hash of a chosen email's own words, so a later change of the plan, an Undo back to no plan included, writes it again; the voice stamp is stored only when it is the voice on disk; a meeting a plan may be and is not exactly is held, writing nothing) | `followup_draft.feed_followups` (feed/followups, one row per draft from cr1#1787: the words; the meeting's people, the words and the skip rules checked again at read time; a followed-up meeting left out), `followup_draft.waiting_refs` / `hub_meeting.wrap_for` (the wrap-up's `draft` mark, or `nodraft` when a skip rule matches), `cockpit_helpers.record_page_sends` (a page follow-up row is recorded only when it names a draft kept for that meeting and only that draft's people, in to, cc and bcc) |
| `followup_held` | `followup_draft._record_held` ONLY (cr1#1787 part C, cr1#1838), from `followup_draft.record_draft` and `followup_draft.record_held` when a written-up meeting's drafting is held: the owner's follow-up plan could not be matched to it for certain (`plan_unsure`), or the meeting is tied to no calendar event while a plan exists for a meeting that workspace day (`no_binding`). Never on the caller's word: the plan is looked up again. A re-run that finds the same hold standing writes nothing. No names: `data: {ref, meeting_key, meeting_id, start, reason}`, `reason` a short code, `person_ids` empty. | `followup_draft.held_rows` / `followup_draft.feed_followups` (feed/followups `held`, each with its plain line): shown until a later `followup_draft` row for the meeting or a later change to a plan under its key or id supersedes it, and never for a meeting followed up as a whole |
| `hub_edit` | `hub_edit.apply_one` ONLY, through `cockpit_helpers.apply_hub_choices` (the Hub's `stream_edit`, `person_edit` and `priority_edit` choices, cr1#1383 part 2, and `commitment_edit`, slice 4), after the record's own writer landed the change (`cockpit_helpers._create_stream`, `thread_writer.update_thread`, `people_writer.create_person` / `rename_person` / `set_person_field` (a person's role, email or company, cr1#1433), `objective_state.create_objective` / `update_objective`, `commitment_state.edit_commitment_wording` for a commitment's wording and its undo, `due_set.set_due` for its due date and `due_set.undo_set_due` for that date's undo (slice 4 PR 2: one press may carry both; `field` is `title`, `due` or `title,due`, with `old_due` (empty when none), `new_due` and `due_seq`, the date row), `commitment_state.add_commitment_note` for a note added to a commitment (`commitment_edit` `context`, cr1#1383 Add context: the note as `new`, its row as `note_seq`; an older page's `commitment` `context` row keeps its `orphan_note` path) and, on its undo, `brain_undo.REVERSERS["commitment_note"]`, a thread's notes through `thread_writer.update_thread(notes=)` and a person's note through `people_writer.record_person_fact` (Add context, cr1#1383, on `stream_edit` and `person_edit` only: an explicit user fact, category `other`, `source_ref` `user:hub_context:<press>`, no batch stamp), and on an undo `thread_archive.archive_thread`, `people_writer.update_person`, `brain_undo.undo_batch`, `objective_state.archive_objective` or, for a person's note, `brain_undo.REVERSERS["entity_fact_structured"]`). `data: {hub_choice, kind, action, target_id, field?, old?, new?, old_value?, new_value?, batch_id?, line?, undoes_choice?, wrote_seqs?}`; `action` is `add`, `rename`, `set`, `context` or `undo` (a `context` row carries the note as `new`, and for a thread the notes it replaced and wrote as `old_value` / `new_value`). Names its record as `target_id`, never as a thread key, so it is no thread's activity. cr1#1540 adds `update` (`stream_edit` only: a short dated note the owner posts on a thread from the Work tab; this row IS the record, the note as `new`, and no other writer is called, so it does not replace Add context), `order` (`priority_edit` only: the owner's order for his priorities as `order`, the one it replaced as `old_order`, `target_id` `priority_order`; no priority's own record is written, so none reads as moved) and `star` (`priority_edit` only: a thread made a priority through `objective_state.create_objective`, refused once five are open; `target_id` the new priority, `thread_id` the thread). Each is taken back by `undo`, and the log keeps both rows. cr1#1632 adds `meeting_edit` `attach`: a link or a file the owner attached to a meeting on the Hub; this row IS the record (no other writer is called): `target_id` the meeting's calendar id, `attached` `{kind: link, name, url}` or `{kind: file, name, asset, size, content_type}` (a file is kept in the Hub page's own store; `asset` is that store's id, never the bytes), `with_ids` the meeting's attendees from its newest prep brief's receipt with anyone off limits or personal cut, and `start` the meeting's start as the page sent it; refused before any write when its name or address names someone off limits or personal (`meeting_attach.screen`, the imports' wall). Its Remove is `undo` (`undoes_choice` the attach press) | `hub_edit.apply_one` (a press applied twice answers from its first row; an undo is judged against the press's row and any newer row on the same record), `hub_edit.undo_seqs` / `thread_cards._fold` (the writer rows an undo made are not the thread moving), `hub_edit.taken_back_seqs` / `commitment_activity.derive_commitment_movement` (slice 4 PR 2: a commitment Edit press that was taken back, and its Undo, are not the item moving), `hub_work.stored_order` / `starred` / `updates` (cr1#1540: the Work tab's order, stars and updates on `feed/projects`, a taken-back row left out), `meeting_attach.standing` / `by_meeting` / `for_brief` (cr1#1632: a meeting's attachments on `feed/mine` and in call-prep's Attached section, a removed one left out, a walled one left out and counted) |
| `hub_miss_reported` | `cockpit_helpers.apply_hub_choices` ONLY (the `miss` / `tell` choice: a saved press, or the "Something wrong?" chat's on the owner's yes, cr1#1315; through `_apply_miss` and `event_gate.append_event`). `data: {hub_choice, text, why, line, found_seq?, found_id?, found_source?, filed_id?, terms?, found_where?, filter?, rule?, searched?, held?}`; held (cr1#1937, decisions 158cy and 158do; cr1#1943) counts the matches held because they name someone off limits or personal: the live mail and meeting hits that could have answered, plus one when the book's own match names them, judged on its uncut title and thread name (its title, thread and pointer are then left out of the line and the row), a number only, never a name or a title; `why` is one of `listed`, `waiting`, `snoozed`, `closed`, `heard`, `mentioned`, `not_found`, and for an item found only by the live search (cr1#1202) `filtered`, `closed_thread`, `never_fetched`, `inbox`, `meeting_unprocessed`, `meeting_no_promise`; `found_where` is `mail` or `meeting`, `filter` the Inbox feed's Filtered group, `rule` the mail rule in plain words, `searched` what the run searched | `flow_measure.wrap_line` (the week's "you told me I missed N"), `cockpit_helpers._miss_written` (a press applied twice answers from its first write) |
| `meeting_changed` | `cockpit_helpers.record_calendar_changes` ONLY, on the Hub Apply run (cr1#1539): the book's record of a meeting the owner moved, cancelled or took back on the Hub page, one row per change. The page made the change on the calendar on the owner's press; this writer calls no calendar and sends nothing. `data: {page_choice_id, change, calendar_event_id, title, from_start?, from_end?, to_start?, to_end?, put_back?, sent_from}`; `change` is `moved`, `cancelled` or `removed` (a Hub booking taken back). Names no thread and no person | `cockpit_helpers.record_calendar_changes` (a change applied twice answers from its first row, by `page_choice_id`) |
| `meeting_scheduled` (from the Hub) | calendar-writer's own type, written also by `cockpit_helpers.record_calendar_changes` (cr1#1539) for a meeting the owner booked on the Hub page: `data: {calendar_event_id, scheduled_at_ts, duration_minutes, attendee_person_ids, title, page_choice_id, sent_from: "hub"}` | `cockpit_helpers.record_calendar_changes` (replay, by `page_choice_id`); every reader of calendar-writer's `meeting_scheduled` rows (`substance_events`, the provenance lookup) |
| `morning_message_claimed` | `morning_message.plan_send` ONLY, under its lock, before anything is sent (cr1#1017 behaviour 1). `data: {day, digest}`: the seal on the exact plan | `morning_message.check_self_send` (the seam sends only the claimed plan), `morning_message.record` (a send is recorded only for it), `morning_message.sent_on` (a claimed day is not planned again) |
| `morning_message_sent` | `morning_message.record` ONLY, after the morning run sent the morning message through `inbox_helpers.mail_seams(self_send=...)` (cr1#1017 behaviour 1, the one named exception to IDENT1 I-12). `data: {day, to, via, subject?, n_need?}`; `to` is always the owner's own business-primary address | `morning_message.sent_on` (one send a workspace day: `plan_send` and `check_self_send` refuse a second) |
| `morning_message_skipped` | `morning_message.record` ONLY: a morning that sent nothing. `data: {day, reason, line?}`, `reason` one of `already_sent`, `no_hub`, `no_owner_address`, `unverified_binding`, `address_unconfirmed` (cr1#1249: Gmail's own Sent mail did not confirm the business address), `walled`, `read_only`, `no_send_tool`, `send_failed`, `unreadable`, `refused` (cr1#1877: the work mail job is refused; `line` is the refusal's own words), `unset`, `not_bound` (cr1#1877 slice 2: no work mail is set, so it asks; or the business address is not linked on the work mail connector), `busy`, `not_today`, `not_the_owner`, `not_the_plan`, `not_the_morning_message` (cr1#1464 P3); never an address | the health check: `morning_message.unsent_notice` names the newest morning (today or yesterday) that did not go out, in plain words, through `staff_meeting_helpers.health_report` `lines` (cr1#1464 P3); `already_sent` is never said, `busy` only when no run claimed that day |

## Project folder lane (cr1#1582, ruling 3 of cr1#1579, 2026-11-22)

A project the owner makes (chat "new project", the Hub's New work stream,
onboarding's project build) gets its folder in the same act; a project a
background job makes stays folderless until the owner's "Make its folder".
`project_folder` is the one place a project folder is made, and only an
owner's act reaches it. These rows say which folder was made (not matched),
so an Undo takes back only a folder it made.

| Type | Writer | Named consumers |
|---|---|---|
| `project_folder_made` | `project_folder.make_project_folder` (through `create_project`, `make_project_folders` and both Hub adds of a work stream, `cockpit_helpers._create_stream`), after the folder is recorded on the project; and `project_folder.create_project` once more when the project was started but its folder could not be made (`folder_name: null`, `made: false`, `with_project: true`, so its Undo can still take the record back). `data: {primary_thread_id, folder_name, made, with_project, also}`: `folder_name` is the project's folder, workspace-relative as on its record;: `made` true when this act made the folder, false when one already there was matched; `with_project` true when the project was started in the same act; `also` the threads recorded with the same folder (a work stream's own first thread) | `project_folder.take_back_folder` and `project_folder.undo_create_project` (only a folder made here is taken back; only a project started here is undone), `cockpit_helpers._made_stream_free` (the Hub's own row, never other work on the stream), `hub_edit._record` (the Work tab add's own row, in its `wrote_seqs`) |
| `project_folder_taken_back` | `project_folder.take_back_folder` ONLY (an Undo: `undo_create_project`, or the Hub's two Undos of a new work stream, `cockpit_helpers._undo_home` and `hub_edit._put_back`). Nothing is written when the folder stays: one already there, or one another live project records. Additive: `data: {primary_thread_id, folder_name, outcome, kept_as, reversal_of: <seq of the made row>}` (both workspace-relative); `outcome` is `removed` (it was empty), `archived` (moved whole to `kept_as` under `_archive/project-undo-<date>/`) or `gone`; the made row stays in history | `project_folder.take_back_folder` (a folder already taken back is not taken back twice), `cockpit_helpers._made_stream_free` |
